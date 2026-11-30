"""Extraction and scene-summary coverage readers (PHASE-60 S1, S2.1).

A turn is *served* when an undiscarded extraction of any generation matches its anchor's `turn_hash`
(D20, ADR 0008, ADR 0014). A turn is *covered* when an extraction serves it and a current, not-held
scene summary holds it (D52, ADR 0042).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

import psycopg

from . import facts, summaries
from .entities import norm

_SERVED_TURNS = """
SELECT DISTINCT am.turn
FROM active_membership am
JOIN source_revision sr ON sr.id = am.source_revision_id
JOIN extraction e ON e.source_revision_id = am.source_revision_id
                 AND e.window_hash = am.turn_hash
JOIN projection_generation g ON g.key = e.extractor_key
WHERE am.commit_id = %(head)s
  AND am.turn_hash IS NOT NULL
  AND (%(upto)s::int IS NULL OR am.position <= %(upto)s::int)
  AND sr.lifecycle = 'accepted'
  AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
  AND """ + facts._KNOWN.format(t="e")

_LATEST_REPLIED_TURN = """
SELECT max(am.turn) AS turn
FROM active_membership am
WHERE am.commit_id = %(head)s
  AND am.turn_hash IS NOT NULL
  AND (%(upto)s::int IS NULL OR am.position <= %(upto)s::int)
"""


@dataclass(frozen=True)
class Coverage:
    """Extraction and summary coverage of a conversation head as of a request."""

    recorded_through_turn: int | None
    covered_through_turn: int | None
    latest_replied_turn: int | None = None
    served_turns: frozenset[int] = frozenset()
    covered_turns: frozenset[int] = frozenset()

    def response_dict(self) -> dict[str, int | None]:
        return {
            "recorded_through_turn": self.recorded_through_turn,
            "covered_through_turn": self.covered_through_turn,
        }

    def recorded_dict(self) -> dict[str, int | None]:
        return {
            "recorded_through_turn": self.recorded_through_turn,
            "covered_through_turn": self.covered_through_turn,
            "latest_replied_turn": self.latest_replied_turn,
        }


def contiguous_through(turns: set[int] | frozenset[int]) -> int | None:
    """Largest T >= 0 such that every turn 0..T is in `turns`, or None when 0 is absent."""
    t = 0
    while t in turns:
        t += 1
    return t - 1 if t > 0 else None


def extraction_state(
    conn: psycopg.Connection,
    head: UUID,
    upto: int | None = None,
    known_at: datetime | None = None,
) -> tuple[frozenset[int], int | None]:
    """(turns served by any extractor generation, latest replied turn) on `head` as of `upto` and `known_at`."""
    params = {"head": head, "upto": upto, "known_at": known_at}
    served = frozenset(r["turn"] for r in conn.execute(_SERVED_TURNS, params).fetchall())
    latest = conn.execute(_LATEST_REPLIED_TURN, {"head": head, "upto": upto}).fetchone()["turn"]
    return served, latest


def read(
    conn: psycopg.Connection,
    conv_id: UUID,
    head: UUID,
    summarize_key: str | None = None,
    *,
    extractor_key: str | None = None,
    secrets: list[dict[str, Any]] | None = None,
    upto: int | None = None,
    known_at: datetime | None = None,
    served: frozenset[int] | None = None,
    latest_replied: int | None = None,
    read_view: bool = True,
    carried: Any = None,
) -> Coverage:
    """Read extraction and summary coverage for `head` up to `upto` (as of `known_at` for a replay).

    With `read_view=False` (the request path once its packet is compiled) and no `secrets` at hand, no memory view
    is read to tell held summaries apart: no summary counts as covering, so coverage is under-reported, never over.
    `carried` (`carry.target_rows`): the link the packet reads, so its carried secrets hold summaries here too.
    """
    if served is None:
        served, latest_replied = extraction_state(conn, head, upto=upto, known_at=known_at)
    recorded = max(served) if served else None
    summarized: set[int] = set()
    if summarize_key and served and (read_view or secrets is not None):
        if summaries.current is summaries._ORIG_CURRENT:
            if secrets is None and extractor_key:
                # Only read memory_view when at least one non-empty scene summary exists to hold back
                ws_all = summaries.scene_coverage_windows(conn, conv_id, head, summarize_key, None, frozenset(),
                                                          upto=upto, known_at=known_at)
                if ws_all:
                    secrets = facts.memory_view(conn, head, extractor_key, upto, known_at, carried=carried)["secrets"]
                    everyone = frozenset(norm(n) for s in secrets or () if s.get("open") for n in s["open"])
                    kept = (summaries.scene_coverage_windows(conn, conv_id, head, summarize_key, secrets, everyone,
                                                             upto=upto, known_at=known_at)
                            if secrets else ws_all)
                    for w in kept:
                        summarized.update(range(w.first_turn, w.last_turn + 1))
            else:
                everyone = frozenset(norm(n) for s in secrets or () if s.get("open") for n in s["open"])
                for w in summaries.scene_coverage_windows(conn, conv_id, head, summarize_key, secrets, everyone,
                                                          upto=upto, known_at=known_at):
                    summarized.update(range(w.first_turn, w.last_turn + 1))
        else:
            view = summaries.current(conn, conv_id, head, summarize_key, None, upto=upto, known_at=known_at)
            # an empty summary (a window too short to summarize, or one stored before an empty reply failed its job)
            # tells nothing, so it covers nothing
            have = [x for x in view["scenes"] if x["summary"] is not None and str(x["summary"].get("text") or "").strip()]
            if have:
                if secrets is None and extractor_key:
                    # with the carry link the packet reads (`carried`): a summary it would hold covers nothing
                    secrets = facts.memory_view(conn, head, extractor_key, upto, known_at, carried=carried)["secrets"]
                # At LEAK_NEAR, as a scene with one a secret is kept from holds it: a turn its summary may not tell in
                # such a scene is not covered, so a trim does not cut it away.
                everyone = frozenset(norm(n) for s in secrets or () if s.get("open") for n in s["open"])
                for x in have:
                    if not secrets or not summaries.held(x["summary"], secrets, everyone):
                        w = x["window"]
                        summarized.update(range(w.first_turn, w.last_turn + 1))
    covered = frozenset(served & summarized)
    return Coverage(
        recorded_through_turn=recorded,
        covered_through_turn=contiguous_through(covered),
        latest_replied_turn=latest_replied,
        served_turns=served,
        covered_turns=covered,
    )


@dataclass(frozen=True)
class TrimCut:
    """Result of the pure trim boundary decision (PHASE-60 S1, ADR 0083 item 5)."""

    cut: int | None
    reason: Literal["short", "uncovered", "no_summaries"] | None


def decide_trim(
    now: int | None,
    keep_recent_turns: int,
    step: int,
    window_turns: Sequence[tuple[int, bool]],
    summaries_on: bool,
) -> TrimCut:
    """Decide the step-quantized trim cut for a fresh head. Pure.

    `window_turns` lists the prompt window's turns as `(turn, covered)` pairs.
    `raw_cut = floor((now - keep_recent_turns) / step) * step`.
    If any window turn below `raw_cut` is uncovered, `cut` is lowered to
    `floor(first_uncovered / step) * step`. Returns reason `short` when `raw_cut`
    already leaves nothing before it in the window, or `uncovered` when lowering
    for an uncovered turn is what left nothing before it.
    """
    if not summaries_on:
        return TrimCut(None, "no_summaries")
    if now is None or not window_turns:
        return TrimCut(None, "short")
    ordered = sorted(window_turns, key=lambda item: item[0])
    first_turn = ordered[0][0]
    raw_cut = ((now - keep_recent_turns) // step) * step
    if raw_cut <= first_turn:
        return TrimCut(None, "short")
    first_uncovered = next((t for t, cov in ordered if t < raw_cut and not cov), None)
    if first_uncovered is not None:
        cut = (first_uncovered // step) * step
        if cut <= first_turn:
            return TrimCut(None, "uncovered")
        return TrimCut(cut, None)
    return TrimCut(raw_cut, None)


def window_turns(
    conn: psycopg.Connection,
    head: UUID,
    in_context_ids: Iterable[str],
    upto: int | None = None,
) -> list[int]:
    """Distinct turn numbers of `head` (up to `upto`) present in `in_context_ids`, ascending."""
    ids = list(in_context_ids)
    if not ids:
        return []
    rows = conn.execute(
        "SELECT DISTINCT am.turn FROM active_membership am"
        " JOIN source_revision sr ON sr.id = am.source_revision_id"
        " JOIN source_object so ON so.id = sr.source_object_id"
        " WHERE am.commit_id = %(head)s AND am.turn IS NOT NULL"
        " AND (%(upto)s::int IS NULL OR am.position <= %(upto)s::int)"
        " AND so.host_logical_id = ANY(%(ids)s)"
        " ORDER BY am.turn ASC",
        {"head": head, "upto": upto, "ids": ids},
    ).fetchall()
    return [r["turn"] for r in rows]


def trim_boundary(
    conn: psycopg.Connection,
    head: UUID,
    cut: int,
    upto: int | None = None,
) -> tuple[str | None, set[str]]:
    """(host_logical_id of the first head message at turn `cut`, host_logical_ids of head messages with turn < `cut`)."""
    first = conn.execute(
        "SELECT so.host_logical_id FROM active_membership am"
        " JOIN source_revision sr ON sr.id = am.source_revision_id"
        " JOIN source_object so ON so.id = sr.source_object_id"
        " WHERE am.commit_id = %(head)s AND am.turn = %(cut)s"
        " AND (%(upto)s::int IS NULL OR am.position <= %(upto)s::int)"
        " ORDER BY am.position ASC LIMIT 1",
        {"head": head, "cut": cut, "upto": upto},
    ).fetchone()
    if first is None:
        return None, set()
    before = conn.execute(
        "SELECT so.host_logical_id FROM active_membership am"
        " JOIN source_revision sr ON sr.id = am.source_revision_id"
        " JOIN source_object so ON so.id = sr.source_object_id"
        " WHERE am.commit_id = %(head)s AND am.turn < %(cut)s"
        " AND (%(upto)s::int IS NULL OR am.position <= %(upto)s::int)",
        {"head": head, "cut": cut, "upto": upto},
    ).fetchall()
    return first["host_logical_id"], {r["host_logical_id"] for r in before}
