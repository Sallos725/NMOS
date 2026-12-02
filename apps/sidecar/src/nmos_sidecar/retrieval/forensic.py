"""Forensic quote-route database queries and speaker attribution lookups."""

from __future__ import annotations

from typing import Any
from uuid import UUID
import math

from datetime import datetime
from psycopg import sql
import psycopg

from ..entities import norm
from .. import normtext, quotes

from .lexical import REPLIES_ONLY, _apply
def _turn_messages(conn: psycopg.Connection, head: UUID, lo: int, hi: int, upto: int | None,
                   cut: int, replies: bool = False) -> list[dict[str, Any]]:
    """The messages of turns lo…hi on the head (PHASE-33 Q3), as candidates are shaped; none at or before the
    `allBefore` cut (invariant 7), as lexical and vector recall."""
    return conn.execute(
        """
        SELECT sr.id, am.position, am.turn, so.host_logical_id, rt.clean_content AS clean,
               sr.metadata->>'role' AS role, sr.metadata->>'name' AS name
        FROM active_membership am
        JOIN source_revision sr ON sr.id = am.source_revision_id
        JOIN source_object so ON so.id = sr.source_object_id
        JOIN revision_text rt ON rt.source_revision_id = sr.id AND rt.normalizer = %(norm)s
        WHERE am.commit_id = %(head)s AND am.turn BETWEEN %(lo)s AND %(hi)s
          AND am.position > %(cut)s AND am.position <= %(upto)s
          AND sr.lifecycle = 'accepted'
          AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
          AND coalesce(sr.metadata->>'isComment', 'false') <> 'true'
        """ + REPLIES_ONLY + """
        ORDER BY am.position LIMIT 20
        """,
        {"head": head, "lo": lo, "hi": hi, "norm": normtext.active(), "cut": cut,
         "upto": 2**31 - 1 if upto is None else upto, "replies": replies}, prepare=False).fetchall()


def _first_met(conn: psycopg.Connection, head: UUID, keys: list[list[str]], upto: int | None,
               cut: int, replies: bool = False) -> int | None:
    """The turn by which every one of these characters (each a list of its normalized names) had been named in the
    chat: where they met. None when one of them never was, when there is nobody, or past the route's time slice."""
    keys = [k for k in keys if k]
    if not keys:
        return None
    turns = []
    try:
        with conn.transaction():
            previous = conn.execute("SELECT current_setting('statement_timeout') AS t").fetchone()
            _apply(conn, {"statement_timeout": str(quotes.TIMEOUT_MS)})
            for names in keys:
                forms = sorted({f for n in names for f in ((n, n[:1].upper() + n[1:]) if n.isascii() else (n,))})
                row = conn.execute(sql.SQL(
                    """
                    SELECT min(am.turn) AS t FROM active_membership am
                    JOIN source_revision sr ON sr.id = am.source_revision_id
                    JOIN revision_text rt ON rt.source_revision_id = sr.id AND rt.normalizer = %(norm)s
                    WHERE am.commit_id = %(head)s AND am.position > %(cut)s AND am.position <= %(upto)s
                      AND sr.lifecycle = 'accepted'
                      AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
                      AND ({named})
                    """ + REPLIES_ONLY).format(named=sql.SQL(" OR ").join(  # strpos, as the route's search
                        sql.SQL("strpos(rt.clean_content, {}) > 0").format(sql.Literal(f)) for f in forms)),
                    {"head": head, "norm": normtext.active(), "cut": cut,
                     "upto": 2**31 - 1 if upto is None else upto, "replies": replies}, prepare=False).fetchone()
                if row["t"] is None:
                    turns = []
                    break
                turns.append(row["t"])
            _apply(conn, {"statement_timeout": previous["t"]})
    except psycopg.errors.QueryCanceled:
        return None
    return max(turns) if turns else None


_QUOTE_MARKS = ('"', "“", "「", "『")
_QUOTE_MARKS_V22 = ('"', "“", "「", "『", "'", "‘")  # packet-v22: aligns SQL prefilter with QUOTE_V21 single quotes


def _quote_messages(conn: psycopg.Connection, head: UUID, words: list[str], upto: int | None,
                    cut: int, replies: bool = False, *, v22: bool = False,
                    first: bool = False) -> tuple[list[dict[str, Any]], dict[str, float], str]:
    """The quote route's own search (PHASE-33 Q2): messages on the head that hold a quote and the question's words,
    rarest words first, lexically (quotes prefer lexical to embeddings, original §78), and each word's rarity on the
    head: ln(1 + N/df) / ln(1 + N), 1 for a word one message holds, 0 for one none does. Abstains on its time slice.

    Two passes: which words each message holds (`strpos`, no text returned: ILIKE and carrying the text cost three
    times as much at 10,000 messages), then the text of the best SEARCHED. A Latin word is matched as written and
    capitalized; Korean has no case.

    Under `v22=True`:
    - When `first=True`, also keeps up to 10 earliest (`position ASC`) quoted multi-word matches so common places
      or character names ("조류각", "서하") still reach their first meeting turn instead of being crowded out by later
      messages matching a different verb.
    - For top matched `role == 'user'` messages, pairs their immediate assistant reply (`position + 1`, same `turn`)
      via an $O(1)$ lookup on the already-fetched `marks` scan (zero extra SQL round-trips) and attaches `parent_clean`
      so an NPC's spoken response to a user's scene-setting turn is scorable."""
    if not words:
        return [], {}, "none"
    words = words[:8]

    def holds(w: str) -> sql.Composable:
        forms = {w, w[:1].upper() + w[1:]} if w.isascii() else {w}
        return sql.SQL("({})").format(sql.SQL(" OR ").join(
            sql.SQL("strpos(rt.clean_content, {}) > 0").format(sql.Literal(f)) for f in sorted(forms)))

    quoted = sql.SQL(" OR ").join(sql.SQL("strpos(rt.clean_content, {}) > 0").format(sql.Literal(m))
                                  for m in (_QUOTE_MARKS_V22 if v22 else _QUOTE_MARKS))
    extra_cols = ", am.turn, sr.metadata->>'role' AS role" if v22 else ""
    try:
        with conn.transaction():
            previous = conn.execute("SELECT current_setting('statement_timeout') AS t").fetchone()
            _apply(conn, {"statement_timeout": str(quotes.TIMEOUT_MS)})
            marks = conn.execute(sql.SQL(
                """
                SELECT sr.id, am.position""" + extra_cols + """, ARRAY[{hits}] AS hit, ({quoted}) AS quoted
                FROM active_membership am
                JOIN source_revision sr ON sr.id = am.source_revision_id
                JOIN revision_text rt ON rt.source_revision_id = sr.id AND rt.normalizer = %(norm)s
                WHERE am.commit_id = %(head)s AND am.position > %(cut)s AND am.position <= %(upto)s
                  AND sr.lifecycle = 'accepted'
                  AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
                  AND coalesce(sr.metadata->>'isComment', 'false') <> 'true'
                """ + REPLIES_ONLY).format(hits=sql.SQL(", ").join(holds(w) for w in words), quoted=quoted),
                {"head": head, "norm": normtext.active(), "cut": cut, "upto": 2**31 - 1 if upto is None else upto,
                 "replies": replies}, prepare=False).fetchall()
            total = len(marks)
            df = [sum(1 for m in marks if m["hit"][i]) for i in range(len(words))]
            weight = [0.0 if not n else math.log(1 + total / n) / math.log(1 + max(total, 1)) for n in df]
            best = sorted((m for m in marks if m["quoted"] and any(m["hit"])),
                          key=lambda m: (-sum(w for w, h in zip(weight, m["hit"]) if h), m["position"]))
            ids = [m["id"] for m in best[:quotes.SEARCHED]]
            reply_parent: dict[Any, Any] = {}  # reply revision_id -> user parent revision_id
            if v22:
                seen_ids = set(ids)
                earliest_marks: list[Any] = []
                if first and best:
                    min_hits = min(2, len(words))
                    earliest = sorted(
                        (m for m in marks if m["quoted"] and sum(1 for h in m["hit"] if h) >= min_hits),
                        key=lambda m: m["position"],
                    )[:8]
                    # Also keep the earliest 5 quoted matches for each individual query word (up to 15 total),
                    # since on a first-meeting turn a character may still be unnamed ("여자가...") while the
                    # place/topic word ("조류각") already appears.
                    per_word: list[Any] = []
                    for wi in range(len(words)):
                        hits_w = sorted((m for m in marks if m["quoted"] and m["hit"][wi]),
                                        key=lambda m: m["position"])[:5]
                        per_word.extend(hits_w)
                    for m in earliest + per_word[:15]:
                        if m["id"] not in seen_ids:
                            ids.append(m["id"])
                            seen_ids.add(m["id"])
                        earliest_marks.append(m)
                # Pair top matched (and earliest-first) user turns with their immediate assistant reply
                # (position + 1, same turn)
                by_pos = {m["position"]: m for m in marks}
                user_seeds = [m for m in marks if any(m["hit"]) and m.get("role") == "user"]
                if user_seeds:
                    user_seeds.sort(
                        key=lambda m: (-sum(w for w, h in zip(weight, m["hit"]) if h), m["position"])
                    )
                    seed_pool = user_seeds[:8] + [m for m in earliest_marks if m.get("role") == "user"][:6]
                    for um in seed_pool:
                        nxt = by_pos.get(um["position"] + 1)
                        if (nxt is not None and nxt.get("turn") == um.get("turn")
                                and nxt.get("role") != "user" and nxt["quoted"]):
                            if um["id"] not in seen_ids:
                                ids.append(um["id"])
                                seen_ids.add(um["id"])
                            if nxt["id"] not in seen_ids:
                                ids.append(nxt["id"])
                                seen_ids.add(nxt["id"])
                            reply_parent.setdefault(nxt["id"], um["id"])
            rows = conn.execute(
                """
                SELECT sr.id, am.position, am.turn, so.host_logical_id, rt.clean_content AS clean,
                       sr.metadata->>'role' AS role, sr.metadata->>'name' AS name
                FROM active_membership am
                JOIN source_revision sr ON sr.id = am.source_revision_id
                JOIN source_object so ON so.id = sr.source_object_id
                JOIN revision_text rt ON rt.source_revision_id = sr.id AND rt.normalizer = %(norm)s
                WHERE am.commit_id = %(head)s AND sr.id = ANY(%(ids)s)
                """, {"head": head, "norm": normtext.active(), "ids": ids}, prepare=False).fetchall()
            _apply(conn, {"statement_timeout": previous["t"]})
    except psycopg.errors.QueryCanceled:
        return [], {}, "timeout"
    if v22 and reply_parent:
        by_id = {r["id"]: r for r in rows}
        for rid, pid in reply_parent.items():
            if rid in by_id and pid in by_id:
                by_id[rid]["parent_clean"] = by_id[pid]["clean"]
    order = {i: n for n, i in enumerate(ids)}
    rows.sort(key=lambda r: order[r["id"]])
    return rows, dict(zip(words, weight)), "on"


def _quote_speakers(conn: psycopg.Connection, ids: list[Any], extractor_key: str | None,
                    known_at: datetime | None = None, *, any_generation: bool = False) -> dict[str, str]:
    """Normalized quoted words → the speaker an extraction of the generation in use named for them (PHASE-45 S3): live
    then (with `known_at`, a replay: not written since, or discarded since). A line two extractions name differently
    names nobody. Only extract-v17 writes speakers: with another generation in use there are none.

    `any_generation` (packet-v21): a change of model, of `extract_target_chars` or of compiler makes a new generation
    that may write no speakers, and the records the earlier one wrote for the same messages were lost to the quote
    route. Every live extraction serving those messages with speakers counts then, by generation: the one in use
    first, then the newest activated; each line is named by the first generation that names it, and a line that
    generation names differently names nobody."""
    if not ids:
        return {}
    if any_generation:
        return _quote_speakers_any(conn, ids, extractor_key, known_at)
    if not extractor_key:
        return {}
    seen: dict[str, set[str]] = {}
    for row in conn.execute(
            "SELECT speakers FROM extraction WHERE extractor_key = %(key)s AND speakers IS NOT NULL"
            " AND members && %(ids)s::uuid[] AND created_at <= coalesce(%(at)s::timestamptz, now())"
            " AND (discarded_at IS NULL OR discarded_at > coalesce(%(at)s::timestamptz, now()))",
            {"key": extractor_key, "ids": [str(i) for i in ids], "at": known_at}, prepare=False).fetchall():
        for item in row["speakers"] or ():
            if isinstance(item, dict) and item.get("q") and item.get("speaker"):
                seen.setdefault(norm(str(item["q"])), set()).add(str(item["speaker"]))
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def _quote_speakers_any(conn: psycopg.Connection, ids: list[Any], extractor_key: str | None,
                        known_at: datetime | None) -> dict[str, str]:
    """`_quote_speakers` over every generation (packet-v21), the one in use first, then the newest activated."""
    by_generation: dict[str, dict[str, set[str]]] = {}
    order: list[str] = []
    for row in conn.execute(
            "SELECT x.extractor_key AS key, x.speakers FROM extraction x"
            " LEFT JOIN projection_generation pg ON pg.key = x.extractor_key"
            " WHERE x.speakers IS NOT NULL AND x.extractor_key IS NOT NULL AND x.members && %(ids)s::uuid[]"
            " AND x.created_at <= coalesce(%(at)s::timestamptz, now())"
            " AND (x.discarded_at IS NULL OR x.discarded_at > coalesce(%(at)s::timestamptz, now()))"
            " ORDER BY (x.extractor_key IS NOT DISTINCT FROM %(key)s) DESC, pg.activated_at DESC NULLS LAST,"
            " x.extractor_key, x.created_at DESC",
            {"key": extractor_key, "ids": [str(i) for i in ids], "at": known_at}, prepare=False).fetchall():
        if row["key"] not in by_generation:
            by_generation[row["key"]] = {}
            order.append(row["key"])
        seen = by_generation[row["key"]]
        for item in row["speakers"] or ():
            if isinstance(item, dict) and item.get("q") and item.get("speaker"):
                seen.setdefault(norm(str(item["q"])), set()).add(str(item["speaker"]))
    out: dict[str, str] = {}
    decided: set[str] = set()
    for key in order:
        for q, who in by_generation[key].items():
            if q in decided:
                continue
            decided.add(q)
            if len(who) == 1:
                out[q] = next(iter(who))
    return out
