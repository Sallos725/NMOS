"""Scene summaries and the story so far (PHASE-12, ADR 0042): a rebuildable `summarize` projection.

A scene is a fixed window of WINDOW turns of the head (turns 0–7, 8–15, …; turns as ADR 0008 counts them). It is
summarized once it is complete and LAG more turns have a reply, so the turns still being rerolled or edited are not.
A scene summary is keyed by its window's member revisions in order: an edit, delete, swipe or disable inside the
window gives the window another key, so the old summary stops being current at once (invariant 7) and the window is
queued again. A delete or insert that renumbers turns moves every later window.

The story so far is one summary of the current scene summaries, keyed by their ids in order, made once every due
window has one. A story stays current while every scene it was made from is current, so it keeps serving while the
newest window waits for its summary.

Summaries are derived rows with their generation and members (invariants 2, 10) and never replace raw text
(invariant 1). The worker writes them; nothing here runs on the request path except scheduling.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Any
from xml.sax.saxutils import escape
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from . import generations, normtext
from .config import Settings
from .entities import norm
from .facts import memory_view
from .generations import Generation
from .ids import uuid7
from .llm import NO_CALL, LLMError, metered
from .packet import Line, hidden_entry
from .predicates import EXTENSIONS, REGISTRY
from .threads import _grams, _overlap, similarity

log = logging.getLogger("nmos.summaries")

VERSION = "summarize-v3"  # v2: OPEN SECRETS in the prompt, checked when read (PHASE-12 Q3); v3: late secrets, story
WINDOW = 8  # turns per scene (PHASE-12 Q1)
LAG = 4  # replied turns after a window before it is summarized: the last turns still change
ARC_SIZE = 5  # consecutive complete scenes per immutable arc rollup (40 turns/arc, PHASE-78 W2-4 K35)
MESSAGE_CHARS = 6000  # normalized chars of each message the model sees, as extraction's target turn: the default; a
#                        generation's own is its spec's `message_chars` (`NMOS_EXTRACT_TARGET_CHARS`, PHASE-62 S1b)
MIN_CONTENT_CHARS = 12
SCENE_CHARS = 1200  # a stored scene summary's cap
ARC_CHARS = 1800  # a stored arc summary's cap (PHASE-78 W2-4)
STORY_CHARS = 2400
STORY_INPUT_CHARS = 24000  # hard cap on total arc+scene text fed to story_prompt (PHASE-78 K35)
OPEN_SECRETS = 12  # listed in a summary's prompt, newest first
# Secrets stated up to this many turns after a window can be about it: a character's knowledge of an event is often
# extracted a few turns after the event (Phase 12 step 5: one and five turns after, on the owner's chat). A summary
# written before such a secret is held until it is written again with the secret listed.
NEAR = WINDOW
# Trigram containment of a secret's content in a summary, names left out of both, that holds the summary back
# (PHASE-12 Q3). It catches a secret copied into a summary (0.76 in the real-model tier), not one reworded (0.3), and
# a summary that leaves the secret out but keeps its setting ("세나가 잠든 사이 …") scored 0.59 (0.68 with names).
LEAK_MIN = 0.7
# The same check when a character the secret is kept from is in the scene (owner, 2026-09-28, the secret gate): a
# reworded secret scores about 0.3 (a plan told in other words to the one it is kept from: 0.34), and the
# owner's summaries that left every secret out scored below it but for two scenes, which such a scene then goes without.
LEAK_NEAR = 0.3
LIVE_PRIORITY = 300  # after extraction's live and recent work (100–250)
BACKFILL_PRIORITY = 950  # after extraction's history (900); claimed oldest first

SCENE_PROMPT = """You summarize one scene of a role-play chat for its long-term memory. The scene is a run of
consecutive turns, given in order.

Write what happens in it: who is there, what they do and say that matters later, what changes (places, possessions,
relationships, plans, promises), and how the scene ends. Plain past-tense narration in the language of the chat, at
most 5 sentences. Name characters as the chat names them; the user's character is named as the chat names it.
Only what the scene shows: no guesses, no judgments, nothing from before or after it, no out-of-character notes, no
formatting.

If OPEN SECRETS are listed, each is something the characters it is kept from do not know. Never write a secret's
content, not even in other words or as a hint, and leave out the object or act it is about; the summary is read with
those characters present. At most say that the holders keep something from them, or leave the moment out.

Answer with JSON only: {"summary": "..."}"""

STORY_PROMPT = """You write "the story so far" of a role-play chat for its long-term memory, from the summaries of its
scenes, given in order.

Keep what still matters: the main events in order, what changed between the characters, and what is still
unresolved. Plain past-tense narration in the language of the chat, at most 8 sentences. Only what the summaries
say: no guesses, no judgments, no formatting.

If OPEN SECRETS are listed, never write a secret's content, not even in other words or as a hint, and leave out the
object or act it is about: the story is read with the characters it is kept from present.

Answer with JSON only: {"summary": "..."}"""

ARC_PROMPT = """You summarize one story arc of a role-play chat for its long-term memory, from consecutive scene
summaries given in order.

Keep what shapes the longer story: the key events in order, character arrivals and departures, major changes in
relationships, possessions, locations or status, and unresolved promises or goals. Plain past-tense narration in the
language of the chat, at most 6 sentences. Only what the scenes say: no guesses, no judgments, no formatting.

If OPEN SECRETS are listed, each is something the characters it is kept from do not know. Never write a secret's
content, not even in other words or as a hint, and leave out the object or act it is about: the arc summary is read
with those characters present.

Answer with JSON only: {"summary": "..."}"""


@dataclass(frozen=True)
class Window:
    index: int
    first_turn: int
    last_turn: int
    members: tuple[UUID, ...]  # member revisions, oldest first
    key: str


@dataclass(frozen=True)
class ArcChunk:
    """One complete block of ARC_SIZE consecutive scene summaries rolled up into an immutable arc (PHASE-78)."""
    index: int
    first_turn: int
    last_turn: int
    members: tuple[UUID, ...]  # ARC_SIZE scene summary ids, oldest first
    key: str


def members_key(ids: list[UUID] | tuple[UUID, ...]) -> str:
    return hashlib.sha256("\n".join(str(i) for i in ids).encode()).hexdigest()[:32]


# What a summary is written from and kept by (PHASE-66 part 5, owner decision 2026-11-25), as `extraction.REVISION` is
# for a turn's rows: `revision` in the spec, a bump alone a carry-on (no window is summarized again; a summary of the
# earlier value keeps serving, and whether it must be written again stays the secrets it listed: `unlisted`).
# 0 (no field): the production base, Phase 64 (`cdf2c9a`).
# 1 (Tier 1 and its review fixes), against the base:
#   - OPEN SECRETS gives a secret with only an object as that object (`content`), and a summary records it so (an
#     earlier record of the whole line still counts: `_legacy_key`); it lists the continue link's carried secrets;
#   - the story prompt leaves out a scene that repeats a secret at the bar for a kept-from character present;
#   - an empty `summary` fails its job instead of being stored as covering its turns.
REVISION = 1


def summarizer(settings: Settings) -> Generation | None:
    """The summarize generation the settings describe (credentials excluded), or None when off. Summaries use the
    extraction model and endpoint (PHASE-12 Q6)."""
    if not (settings.summaries and settings.llm_url and settings.llm_model):
        return None
    return generations.make(
        "summarize", settings.llm_url, settings.llm_model, version=VERSION,
        prompt=generations.fingerprint(SCENE_PROMPT + STORY_PROMPT), normalizer=normtext.active(),
        json_mode=settings.llm_json_mode, window=WINDOW, lag=LAG, message_chars=settings.extract_target_chars,
        **generations.request_spec(settings.llm_extra_body, settings.llm_no_temperature),
        **generations.revision(REVISION),
    )


def replied_turns(conn: psycopg.Connection, head: UUID, upto: int | None = None) -> int:
    """Turns of the head (up to position `upto`) that have a reply (their anchor carries a turn hash, ADR 0008)."""
    return conn.execute("SELECT coalesce(max(turn), -1) + 1 AS n FROM active_membership"
                        " WHERE commit_id = %s AND turn_hash IS NOT NULL AND (%s::int IS NULL OR position <= %s::int)",
                        (head, upto, upto)).fetchone()["n"]


def due(turns: int) -> int:
    """How many windows are complete and LAG turns old."""
    return max(0, turns - LAG) // WINDOW


def next_scene(turns: int) -> dict[str, int]:
    """The next scene window that is not due yet, and how many more replied turns it needs (WINDOW + LAG)."""
    turns = max(0, int(turns))
    idx = due(turns)
    first = idx * WINDOW
    last = first + WINDOW - 1
    ready_turns = (idx + 1) * WINDOW + LAG
    return {"index": idx, "first_turn": first, "last_turn": last, "ready_turn": ready_turns - 1,
            "remaining": ready_turns - turns, "replied_turns": turns}


def windows(conn: psycopg.Connection, head: UUID, first: int = 0, upto: int | None = None) -> list[Window]:
    """The due windows of the head (as of position `upto`), from window `first` on."""
    n = due(replied_turns(conn, head, upto))
    if n <= first:
        return []
    rows = conn.execute(
        "SELECT turn, source_revision_id AS rid FROM active_membership WHERE commit_id = %s AND turn >= %s"
        " AND turn < %s ORDER BY position", (head, first * WINDOW, n * WINDOW)).fetchall()
    grouped: dict[int, list[UUID]] = {}
    for r in rows:
        grouped.setdefault(r["turn"] // WINDOW, []).append(r["rid"])
    return [Window(i, i * WINDOW, i * WINDOW + WINDOW - 1, tuple(ids), members_key(ids))
            for i, ids in sorted(grouped.items())]


# A row current at `known_at` (a replay, ADR 0027), or now: written by then and not yet discarded then. A summary written
# again after a late secret discards the old row without changing the head, so a replay from before needs it back.
_AS_OF = ("(%s::timestamptz IS NULL OR created_at <= %s::timestamptz)"
          " AND (discarded_at IS NULL OR (%s::timestamptz IS NOT NULL AND discarded_at > %s::timestamptz))")


_COLUMNS = ("id, conversation_id, generation, level, window_key, members, first_turn, last_turn, text, coverage,"
            " created_at, discarded_at")  # not the model's raw answer


# The same columns and time test with the summary table named `s`, for the reads that join its generation.
_COLUMNS_S = ", ".join("s." + c.strip() for c in _COLUMNS.split(","))
_AS_OF_Q = _AS_OF.replace("created_at", "s.created_at").replace("discarded_at", "s.discarded_at")
# A generation that serves a window (PHASE-57 A2, ADR 0014 for summaries): the given one, else the most recently
# activated other summarizer; one generation per window. Without `fallback`, the given one only.
_SERVES = "(s.generation = %(key)s OR (%(fallback)s AND g.kind = 'summarize'))"
_PREFER = "s.generation = %(key)s DESC, g.activated_at DESC"


def _scenes(conn: psycopg.Connection, conv: UUID, key: str, ws: list[Window],
            known_at: datetime | None = None, fallback: bool = True) -> dict[str, dict[str, Any]]:
    """The scene summary each of these windows is served by, by window key (PHASE-57 A2: `key`'s, else the newest
    earlier summarizer's that covers the window; with `fallback` off, `key`'s only)."""
    if not ws:
        return {}
    rows = conn.execute(
        "SELECT DISTINCT ON (s.window_key) " + _COLUMNS_S + " FROM summary s"
        " JOIN projection_generation g ON g.key = s.generation"
        " WHERE s.conversation_id = %(conv)s AND s.level = 'scene' AND s.window_key = ANY(%(keys)s) AND " + _SERVES
        + " AND " + _AS_OF_Q.replace("%s", "%(at)s") + " ORDER BY s.window_key, " + _PREFER
        + ", s.created_at DESC, s.id DESC",
        {"conv": conv, "keys": [w.key for w in ws], "key": key, "fallback": fallback, "at": known_at}).fetchall()
    return {r["window_key"]: r for r in rows}


def _arc_chunks(scenes: list[dict[str, Any]]) -> list[ArcChunk]:
    """Each complete block of ARC_SIZE consecutive scene windows whose scene summaries all exist (PHASE-78)."""
    chunks: list[ArcChunk] = []
    n_blocks = len(scenes) // ARC_SIZE
    for idx in range(n_blocks):
        block = scenes[idx * ARC_SIZE : (idx + 1) * ARC_SIZE]
        if not all(x["summary"] is not None for x in block):
            continue
        mids = tuple(x["summary"]["id"] for x in block)
        first = block[0]["summary"]["first_turn"]
        last = block[-1]["summary"]["last_turn"]
        chunks.append(
            ArcChunk(
                index=idx,
                first_turn=block[0]["window"].first_turn if first is None else first,
                last_turn=block[-1]["window"].last_turn if last is None else last,
                members=mids,
                key=members_key(mids),
            )
        )
    return chunks


def _arcs(conn: psycopg.Connection, conv: UUID, key: str, chunks: list[ArcChunk],
          known_at: datetime | None = None, fallback: bool = True) -> dict[str, dict[str, Any]]:
    """The arc summary each complete block of ARC_SIZE scenes is served by, by window key (PHASE-78)."""
    if not chunks:
        return {}
    rows = conn.execute(
        "SELECT DISTINCT ON (s.window_key) " + _COLUMNS_S + " FROM summary s"
        " JOIN projection_generation g ON g.key = s.generation"
        " WHERE s.conversation_id = %(conv)s AND s.level = 'arc' AND s.window_key = ANY(%(keys)s) AND " + _SERVES
        + " AND " + _AS_OF_Q.replace("%s", "%(at)s") + " ORDER BY s.window_key, " + _PREFER
        + ", s.created_at DESC, s.id DESC",
        {"conv": conv, "keys": [ch.key for ch in chunks], "key": key, "fallback": fallback, "at": known_at}).fetchall()
    return {r["window_key"]: r for r in rows}


def _story(conn: psycopg.Connection, conv: UUID, key: str, have: list[UUID],
           known_at: datetime | None = None, fallback: bool = True) -> dict[str, Any] | None:
    """The newest story made only from current scene and/or arc summaries (`have`). Per generation the newest; of those
    (PHASE-57 A2, PHASE-78) the one covering the most scenes (`coverage->>'scenes'`, else `cardinality(members)`),
    `key`'s first, then the most recently activated generation's."""
    row = conn.execute(
        "SELECT * FROM (SELECT DISTINCT ON (s.generation) " + _COLUMNS_S + ", g.activated_at AS served_by_at"
        " FROM summary s JOIN projection_generation g ON g.key = s.generation"
        " WHERE s.conversation_id = %(conv)s AND s.level = 'story' AND cardinality(s.members) > 0"
        " AND s.members <@ %(have)s::uuid[] AND " + _SERVES + " AND " + _AS_OF_Q.replace("%s", "%(at)s")
        + " ORDER BY s.generation, s.created_at DESC, s.id DESC) t"
        " ORDER BY coalesce((t.coverage->>'scenes')::int, cardinality(t.members)) DESC,"
        " t.generation = %(key)s DESC, t.served_by_at DESC, t.created_at DESC LIMIT 1",
        {"conv": conv, "have": list(have), "key": key, "fallback": fallback, "at": known_at}).fetchone()
    if row is not None:
        row.pop("served_by_at")
    return row


def current(conn: psycopg.Connection, conv: UUID, head: UUID, key: str | None,
            secrets: list[dict[str, Any]] | None = None, upto: int | None = None,
            known_at: datetime | None = None, present: frozenset[str] = frozenset(),
            fallback: bool = True, *, include_story: bool = True) -> dict[str, Any]:
    """What the head's summaries are: each due scene window with its current summary (or None), each complete block of
    ARC_SIZE scenes with its immutable arc summary (PHASE-78), and the newest story made only from current scene/arc
    summaries (it may not cover the newest windows yet). With the head's `secrets` (facts.memory_view), each summary
    that repeats one still kept from someone is marked `held`: no packet may use it. `upto` and `known_at` read them
    as an earlier request saw them (ADR 0027 replay). A window `key` has not summarized is served by an earlier
    summarizer's summary of it (PHASE-57 A2) unless `fallback` is off."""
    ws = windows(conn, head, upto=upto) if key else []
    by_key = _scenes(conn, conv, key, ws, known_at, fallback) if key else {}
    scenes = [{"window": w, "summary": by_key.get(w.key)} for w in ws]
    ids = [s["summary"]["id"] for s in scenes if s["summary"]]
    chunks = _arc_chunks(scenes) if key else []
    arcs_by_key = _arcs(conn, conv, key, chunks, known_at, fallback) if (key and chunks) else {}
    arcs = [{"chunk": ch, "summary": arcs_by_key.get(ch.key)} for ch in chunks]
    arc_ids = [a["summary"]["id"] for a in arcs if a["summary"]]
    have_ids = ids + arc_ids
    story = _story(conn, conv, key, have_ids, known_at, fallback) if (have_ids and include_story) else None
    for x in scenes:
        x["held"] = held(x["summary"], secrets, present) if x["summary"] and secrets else []
    for a in arcs:
        a["held"] = held(a["summary"], secrets, present) if a["summary"] and secrets else []
    arcs_due = len(ws) // ARC_SIZE
    expected_members: list[UUID] = []
    if ids and len(ids) == len(ws) and len(arcs) == arcs_due and len(arc_ids) == arcs_due:
        tail_ids = [s["summary"]["id"] for s in scenes[arcs_due * ARC_SIZE :]]
        expected_members = arc_ids + tail_ids
    story_current = (
        bool(story)
        and bool(expected_members)
        and [str(m) for m in story["members"]] == [str(m) for m in expected_members]
    )
    return {
        "scenes": scenes,
        "arcs": arcs,
        "story": story,
        "due": len(ws),
        "done": len(ids),
        "arcs_due": arcs_due,
        "arcs_done": len(arc_ids),
        "story_members": expected_members,
        "story_current": story_current,
        "story_held": held(story, secrets, present) if story and secrets else [],
    }


_HELD_LOCK = threading.Lock()
_HELD_CACHE: OrderedDict[tuple[str, str], bool] = OrderedDict()
_HELD_CACHE_MAX = 8192


def _secrets_fp(secrets: list[dict[str, Any]], present: frozenset[str]) -> str:
    """Deterministic fingerprint of the active open secrets and present names for held-summary caching."""
    items = sorted(
        (
            str(s.get("id") or ""),
            s.get("turn"),
            s.get("position"),
            str(s.get("subject") or ""),
            str(s.get("predicate") or ""),
            str(s.get("text") or ""),
            tuple(sorted(str(x) for x in (s.get("holders") or ()))),
            tuple(sorted(str(x) for x in (s.get("open") or ()))),
        )
        for s in secrets
        if s.get("open")
    )
    h = hashlib.sha256()
    for it in items:
        h.update(repr(it).encode())
        h.update(b"\x00")
    h.update(b"|")
    for name in sorted(present):
        h.update(name.encode())
        h.update(b"\x00")
    return h.hexdigest()[:32]


def scene_coverage_windows(
    conn: psycopg.Connection,
    conv: UUID,
    head: UUID,
    key: str,
    secrets: list[dict[str, Any]] | None,
    present: frozenset[str],
    *,
    upto: int | None = None,
    known_at: datetime | None = None,
    fallback: bool = True,
) -> list[Window]:
    """Current non-empty, not-held scene windows for `coverage.read()` (Phase 73 W0-1).

    Skips `_story()`, avoids fetching summary `text`/`coverage` for cache hits, and caches immutable
    `(summary_id, secrets_fingerprint) -> bool` held results.
    """
    ws = windows(conn, head, upto=upto) if key else []
    if not ws:
        return []
    rows = conn.execute(
        "SELECT DISTINCT ON (s.window_key) s.id, s.window_key, s.last_turn,"
        " (btrim(coalesce(s.text, '')) <> '') AS has_text FROM summary s"
        " JOIN projection_generation g ON g.key = s.generation"
        " WHERE s.conversation_id = %(conv)s AND s.level = 'scene' AND s.window_key = ANY(%(keys)s) AND " + _SERVES
        + " AND " + _AS_OF_Q.replace("%s", "%(at)s") + " ORDER BY s.window_key, " + _PREFER
        + ", s.created_at DESC, s.id DESC",
        {"conv": conv, "keys": [w.key for w in ws], "key": key, "fallback": fallback, "at": known_at},
    ).fetchall()
    by_key = {r["window_key"]: r for r in rows if r["has_text"]}
    if not by_key:
        return []
    if not secrets:
        return [w for w in ws if w.key in by_key]

    fp = _secrets_fp(secrets, present)
    use_cache = held is _ORIG_HELD
    resolved: dict[str, bool] = {}
    missing_ids: list[UUID] = []
    if use_cache:
        with _HELD_LOCK:
            for r in by_key.values():
                ck = (str(r["id"]), fp)
                hit = _HELD_CACHE.get(ck)
                if hit is not None:
                    _HELD_CACHE.move_to_end(ck)
                    resolved[str(r["id"])] = hit
                else:
                    missing_ids.append(r["id"])
    else:
        missing_ids = [r["id"] for r in by_key.values()]

    if missing_ids:
        fetched = conn.execute(
            "SELECT id, last_turn, text, coverage FROM summary WHERE id = ANY(%s::uuid[])",
            (missing_ids,),
        ).fetchall()
        computed: dict[str, bool] = {}
        for row in fetched:
            sid = str(row["id"])
            computed[sid] = bool(held(row, secrets, present))
        if use_cache:
            with _HELD_LOCK:
                for sid, is_held in computed.items():
                    ck = (sid, fp)
                    _HELD_CACHE[ck] = is_held
                    _HELD_CACHE.move_to_end(ck)
                    while len(_HELD_CACHE) > _HELD_CACHE_MAX:
                        _HELD_CACHE.popitem(last=False)
        resolved.update(computed)

    return [w for w in ws if (r := by_key.get(w.key)) is not None and not resolved.get(str(r["id"]), True)]


def inspect(conn: psycopg.Connection, conv: UUID, head: UUID, key: str,
            secrets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """What the Inspector shows of a chat's summaries (PHASE-12 step 6): `current`, and for each due window and the
    story why a summary is or is not used: its latest job (queued, running, dead with its error); an earlier summary of
    the window from before an edit, swipe or delete in it (`changed`); the secrets it repeats (`leaks`) or was written
    before (`unlisted`, written again); and the secrets that keep it out of a packet only while a character they are
    kept from is in the scene (`near`, ADR 0042 amendment 3)."""
    view = current(conn, conv, head, key, secrets)
    jobs: dict[tuple[str, str], dict[str, Any]] = {}
    story_job = None
    for j in conn.execute(
            "SELECT payload->>'level' AS level, payload->>'window_key' AS window_key, status, attempts, last_error"
            " FROM job WHERE kind = 'summarize' AND conversation_id = %s AND payload->>'generation' = %s"
            " AND status <> 'obsolete' ORDER BY updated_at, id", (conv, key)).fetchall():
        jobs[(j["level"], j["window_key"])] = j  # the newest job of a window (a rewrite reuses its window key)
        if j["level"] == "story":
            story_job = j
    keys = {x["window"].key for x in view["scenes"]}
    earlier = {r["first_turn"] for r in conn.execute(
        "SELECT first_turn, window_key FROM summary WHERE conversation_id = %s AND generation = %s AND level = 'scene'"
        " AND discarded_at IS NULL", (conv, key)).fetchall() if r["window_key"] not in keys}
    secrets = secrets or []
    everyone = frozenset(norm(n) for s in secrets for n in s.get("open") or [])

    def why(row: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
        if row is None or not secrets:
            return {"leaks": [], "unlisted": [], "near": []}
        repeats = leaks(row["text"], secrets)
        return {"leaks": repeats, "unlisted": unlisted(row, secrets),
                "near": [s for s in leaks(row["text"], secrets, everyone) if s not in repeats]}

    for x in view["scenes"]:
        w = x["window"]
        x.update(why(x["summary"]), job=jobs.get(("scene", w.key)),
                 changed=x["summary"] is None and w.first_turn in earlier,
                 older=x["summary"] is not None and x["summary"]["generation"] != key)  # PHASE-57 A2
    for a in view.get("arcs") or []:
        ch = a["chunk"]
        a.update(why(a["summary"]), job=jobs.get(("arc", ch.key)), changed=False,
                 older=a["summary"] is not None and a["summary"]["generation"] != key)
    story = view["story"]
    view["story_why"] = {**why(story), "older": story is not None and story["generation"] != key}
    # The story job that matters: one for the story that would replace the shown one, or the only one there is.
    view["story_job"] = story_job if story_job and (story is None or not view["story_current"]
                                                    or view["story_why"]["unlisted"]) else None
    view["next_scene"] = next_scene(replied_turns(conn, head))
    return view


SCENE_MIN = 0.3  # trigram containment of the message in a scene summary that brings that scene (ADR 0043)


def summary_line(level: str, row: dict[str, Any]) -> Line:
    """A summary as a packet line with its provenance (ADR 0027): the summary row, and its text as what a reply can
    echo."""
    turns = f"{row['first_turn']}–{row['last_turn']}"
    return Line("summary", f"    <Summary kind=\"{level}\" turns=\"{turns}\">{escape(row['text'])}</Summary>",
                {"summary": str(row["id"])}, row["last_turn"], f"{level} {turns}: {row['text']}", row["text"])


_GRAMS: dict[str, set[str]] = {}  # a summary's text never changes: its trigrams, by summary id
_GRAMS_MAX = 50_000


def _scene_grams(conn: psycopg.Connection, scenes: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Each scene summary's trigrams, from the cache or its text. The mapping is the request's own: another request
    can clear the shared cache at any time."""
    out: dict[str, set[str]] = {}
    missing = []
    for x in scenes:
        grams = _GRAMS.get(x["id"])
        if grams is None:
            missing.append(x["id"])
        else:
            out[x["id"]] = grams
    if missing:
        if len(_GRAMS) + len(missing) > _GRAMS_MAX:
            _GRAMS.clear()
        for r in conn.execute("SELECT id::text, text FROM summary WHERE id = ANY(%s::uuid[])", (missing,)).fetchall():
            out[r["id"]] = _GRAMS[r["id"]] = _grams(r["text"]) if r["text"] else set()
    return out


# What a request needs of the summaries, in one query (`current`, `_story`, `due`): the head's current scene summaries
# with the last turn of the window each is current for (a delete of whole windows moves a summary to an earlier one),
# the newest story made only from them, and the earliest turn of the messages the prompt holds. A scene summary is
# current when its members are its window's members, compared in the database, which is what its key says
# (`members_key`). A request reads no member lists, and a scene's text only when it has not seen that summary (its
# trigrams are kept by summary id) or would offer it.
_AS_OF_S = ("(%(at)s::timestamptz IS NULL OR s.created_at <= %(at)s::timestamptz) AND (s.discarded_at IS NULL"
            " OR (%(at)s::timestamptz IS NOT NULL AND s.discarded_at > %(at)s::timestamptz))")
_UPTO = "(%(upto)s::int IS NULL OR {0}position <= %(upto)s::int)"
_CURRENT = (
    "WITH c AS (SELECT conversation_id AS id FROM worldline_commit WHERE id = %(head)s),"
    " d AS (SELECT (greatest(0, coalesce(max(turn), -1) + 1 - %(lag)s) / %(w)s) * %(w)s AS e FROM active_membership"
    " WHERE commit_id = %(head)s AND turn_hash IS NOT NULL AND " + _UPTO.format("") + "),"
    " w AS (SELECT array_agg(source_revision_id ORDER BY position) AS members, turn / %(w)s AS i FROM active_membership"
    " WHERE commit_id = %(head)s AND turn >= 0 AND turn < (SELECT e FROM d) GROUP BY i),"
    " f AS (SELECT min(am.turn) AS t FROM active_membership am JOIN source_revision sr ON sr.id = am.source_revision_id"
    " JOIN source_object so ON so.id = sr.source_object_id WHERE am.commit_id = %(head)s"
    " AND so.conversation_id = (SELECT id FROM c) AND so.host_logical_id = ANY(%(ctx)s) AND " + _UPTO.format("am.") + "),"
    " scenes AS (SELECT DISTINCT ON (w.i) s.id, s.level, s.first_turn, s.last_turn, w.i AS scene_idx,"
    " (w.i + 1) * %(w)s - 1 AS window_last"
    " FROM summary s JOIN w ON s.members = w.members JOIN projection_generation g ON g.key = s.generation"
    " WHERE s.conversation_id = (SELECT id FROM c) AND " + _SERVES + " AND s.level = 'scene' AND " + _AS_OF_S
    + " ORDER BY w.i, " + _PREFER + ", s.created_at DESC, s.id DESC),"
    " arc_groups AS (SELECT scene_idx / %(arc_n)s AS ai, array_agg(id ORDER BY scene_idx) AS members"
    " FROM scenes GROUP BY 1 HAVING count(*) = %(arc_n)s),"
    " arcs AS (SELECT DISTINCT ON (ag.ai) s.id, s.level, s.first_turn, s.last_turn,"
    " (ag.ai + 1) * %(arc_n)s * %(w)s - 1 AS window_last"
    " FROM summary s JOIN arc_groups ag ON s.members = ag.members JOIN projection_generation g ON g.key = s.generation"
    " WHERE s.conversation_id = (SELECT id FROM c) AND " + _SERVES + " AND s.level = 'arc' AND " + _AS_OF_S
    + " ORDER BY ag.ai, " + _PREFER + ", s.created_at DESC, s.id DESC),"
    " valid_members AS (SELECT id FROM scenes UNION ALL SELECT id FROM arcs)"
    " SELECT id::text, level, first_turn, last_turn, window_last, NULL::text AS text, NULL::jsonb AS coverage,"
    " (SELECT t FROM f) AS before FROM scenes"
    " UNION ALL SELECT id::text, level, first_turn, last_turn, window_last, NULL::text AS text, NULL::jsonb AS coverage,"
    " NULL FROM arcs"
    " UNION ALL (SELECT t.id::text, t.level, t.first_turn, t.last_turn, NULL,"
    " t.text, t.coverage, NULL FROM (SELECT DISTINCT ON (s.generation) s.*, g.activated_at AS served_by_at"
    " FROM summary s JOIN projection_generation g ON g.key = s.generation"
    " WHERE s.conversation_id = (SELECT id FROM c) AND " + _SERVES + " AND s.level = 'story'"
    " AND cardinality(s.members) > 0 AND s.members <@ ARRAY(SELECT id FROM valid_members) AND " + _AS_OF_S
    + " ORDER BY s.generation, s.created_at DESC, s.id DESC) t"
    " ORDER BY coalesce((t.coverage->>'scenes')::int, cardinality(t.members)) DESC,"
    " t.generation = %(key)s DESC, t.served_by_at DESC, t.created_at DESC LIMIT 1)")


def packet_lines(conn: psycopg.Connection, head: UUID, key: str, secrets: list[dict[str, Any]], query: str,
                 in_context: set[str], upto: int | None = None, known_at: datetime | None = None,
                 present: frozenset[str] = frozenset(),
                 hidden_entries: list[dict[str, Any]] | None = None,
                 *, mask_sentences: bool = False) -> list[Line]:
    """What a request offers <Story> (ADR 0043, PHASE-78): the story so far, and the scene summary (or under
    `mask_sentences`, an arc fallback when no scene matches) the message is about among windows that begin before the
    prompt's own messages (`in_context`, host ids). A summary written before a late secret (`unlisted`) is always held.
    Under `mask_sentences=True` (`packet-v22`, K30), multi-sentence summaries strip only leaking sentences instead of
    blacking out `<Story>` while guaranteeing `leaks(cleaned, secrets, present) == []`; if 0 safe sentences remain,
    the summary is held as before."""
    rows = conn.execute(_CURRENT, {"w": WINDOW, "lag": LAG, "arc_n": ARC_SIZE, "head": head, "key": key,
                                   "at": known_at, "upto": upto, "ctx": list(in_context), "fallback": True}).fetchall()
    scenes = [x for x in rows if x["level"] == "scene"]
    arcs = [x for x in rows if x["level"] == "arc"]
    story = next((x for x in rows if x["level"] == "story"), None)
    before_turn = scenes[0]["before"] if scenes else None

    def usable(row: dict[str, Any]) -> dict[str, Any] | None:
        if row["level"] in ("scene", "arc"):  # text and coverage are read only when offered
            row.update(conn.execute("SELECT text, coverage FROM summary WHERE id = %s::uuid", (row["id"],)).fetchone())
        if not row["text"]:
            return None
        if secrets:
            if not mask_sentences or held is not _ORIG_HELD:
                if held(row, secrets, present):
                    if hidden_entries is not None:
                        hidden_entries.append(hidden_entry("summary", {"summary": str(row["id"])},
                                                           row["last_turn"], "secret_gate"))
                    return None
            else:
                if unlisted(row, secrets):
                    if hidden_entries is not None:
                        hidden_entries.append(hidden_entry("summary", {"summary": str(row["id"])},
                                                           row["last_turn"], "secret_gate"))
                    return None
                cleaned, leaked = mask_leaks(row["text"], secrets, present)
                if leaked:
                    if cleaned:
                        return {**row, "text": cleaned}
                    if hidden_entries is not None:
                        hidden_entries.append(hidden_entry("summary", {"summary": str(row["id"])},
                                                           row["last_turn"], "secret_gate"))
                    return None
        return row

    out: list[Line] = []
    if story and (served_story := usable(story)) is not None:
        out.append(summary_line("story", served_story))
    scene_added = False
    if query.strip() and scenes:
        asked, grams = _grams(query), _scene_grams(conn, scenes)
        scored = sorted(((_overlap(asked, grams[x["id"]]), x["last_turn"], x) for x in scenes
                         if grams.get(x["id"]) and (before_turn is None
                                                    or x["window_last"] - WINDOW + 1 < before_turn)),
                        key=lambda t: (t[0], t[1]), reverse=True)
        for score, _, x in scored:
            if score < SCENE_MIN:
                break
            if (served := usable(x)) is not None:
                out.append(summary_line("scene", served))
                scene_added = True
                break
    if mask_sentences and not scene_added and query.strip() and arcs:
        asked, grams = _grams(query), _scene_grams(conn, arcs)
        arc_span = ARC_SIZE * WINDOW
        scored_arcs = sorted(((_overlap(asked, grams[x["id"]]), x["last_turn"], x) for x in arcs
                              if grams.get(x["id"]) and (before_turn is None
                                                         or x["window_last"] - arc_span + 1 < before_turn)),
                             key=lambda t: (t[0], t[1]), reverse=True)
        for score, _, x in scored_arcs:
            if score < SCENE_MIN:
                break
            if (served := usable(x)) is not None:
                out.append(summary_line("arc", served))
                break
    return out


# As extraction.REQUEUE: a job made obsolete that is wanted again is revived.
_INSERT = ("INSERT INTO job (kind, dedupe_key, conversation_id, payload, priority) VALUES (%s, %s, %s, %s, %s)"
           " ON CONFLICT (dedupe_key) DO UPDATE SET status = 'queued', priority = EXCLUDED.priority, attempts = 0,"
           " run_after = now(), locked_at = NULL, last_error = NULL, updated_at = now() WHERE job.status = 'obsolete'")


def _scene_job(conv: UUID, key: str, w: Window, priority: int, again: str = "") -> tuple:
    return ("summarize", f"summarize:{key}:{conv}:scene:{w.key}{again}", conv,
            Jsonb({"generation": key, "level": "scene", "window_key": w.key, "first_turn": w.first_turn,
                   "last_turn": w.last_turn}), priority)


def _arc_job(conv: UUID, key: str, ch: ArcChunk, priority: int, again: str = "") -> tuple:
    return ("summarize", f"summarize:{key}:{conv}:arc:{ch.key}{again}", conv,
            Jsonb({"generation": key, "level": "arc", "window_key": ch.key,
                   "members": [str(i) for i in ch.members],
                   "first_turn": ch.first_turn, "last_turn": ch.last_turn}), priority)


def schedule(conn: psycopg.Connection, conv: UUID, head: UUID, key: str, full: bool = True,
             priority: int = LIVE_PRIORITY, since: int | None = None) -> int:
    """Queue the due windows that have no summary, and the arcs/story once due windows are ready. Idempotent.

    `full=False` (an append of the messages from position `since` on) looks only at the windows it can have made due:
    an append changes no earlier window, but a long one can complete several. Any other commit, and a generation's
    activation, look at all of them."""
    if full:
        ws = windows(conn, head)
    else:
        n = due(replied_turns(conn, head))
        # Due before the append: its turns up to `since`, less the one whose reply the append may have brought.
        first = n - 1 if since is None else due(max(0, replied_turns(conn, head, since - 1) - 1))
        ws = windows(conn, head, min(first, n - 1)) if n else []
    have = _scenes(conn, conv, key, ws)
    rows = [_scene_job(conv, key, w, priority) for w in ws if w.key not in have]
    if rows:
        with conn.cursor() as cur:
            cur.executemany(_INSERT, rows)
    elif full:
        return schedule_story(conn, conv, head, key, priority)
    return len(rows)


def _again(missing: list[dict[str, Any]]) -> str:
    """A job key suffix for writing a summary again because of these secrets (its first job is done)."""
    return ":" + members_key(sorted(secret_key(s) for s in missing))[:12] if missing else ""


def has_pending_extract(
    conn: psycopg.Connection,
    conv: UUID,
    extract_key: str,
    *,
    exclude_job_id: int | None = None,
) -> bool:
    """True when another active extract job of `extract_key` remains for `conv` (same predicate as `claim()`)."""
    row = conn.execute(
        "SELECT 1 FROM job WHERE conversation_id = %s AND kind = 'extract'"
        " AND payload->>'generation' = %s"
        " AND (status = 'running' OR (status = 'queued' AND (run_after <= now() OR priority <> %s)))"
        " AND (%s::bigint IS NULL OR id <> %s::bigint) LIMIT 1",
        (conv, extract_key, LIVE_PRIORITY, exclude_job_id, exclude_job_id),
    ).fetchone()
    return row is not None


def _queued_scene_ranges(conn: psycopg.Connection, conv: UUID, key: str) -> list[tuple[int, int]]:
    rows = conn.execute(
        "SELECT (payload->>'first_turn')::int AS first_turn, (payload->>'last_turn')::int AS last_turn"
        " FROM job WHERE conversation_id = %s AND kind = 'summarize' AND status = 'queued'"
        " AND payload->>'generation' = %s AND payload->>'level' = 'scene'",
        (conv, key),
    ).fetchall()
    return [(r["first_turn"], r["last_turn"]) for r in rows if r["first_turn"] is not None and r["last_turn"] is not None]


def _has_queued_rollup_inputs(conn: psycopg.Connection, conv: UUID, key: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM job WHERE conversation_id = %s AND kind = 'summarize' AND status = 'queued'"
        " AND payload->>'generation' = %s AND payload->>'level' IN ('scene', 'arc') LIMIT 1",
        (conv, key),
    ).fetchone()
    return row is not None


def schedule_arcs(conn: psycopg.Connection, conv: UUID, head: UUID, key: str, priority: int = LIVE_PRIORITY,
                  secrets: list[dict[str, Any]] | None = None, *, view: dict[str, Any] | None = None) -> int:
    """Queue immutable arc summaries for any complete ARC_SIZE scene blocks missing one or written before a late
    secret (`unlisted`), deferring any arc whose member scenes still have queued scene jobs or unlisted secrets
    waiting to be rewritten. Idempotent (PHASE-78)."""
    v = view if view is not None else current(conn, conv, head, key, include_story=False)
    arcs = v.get("arcs") or []
    if not arcs:
        return 0
    queued_scenes = _queued_scene_ranges(conn, conv, key)
    scene_by_id = {s["summary"]["id"]: s["summary"] for s in v.get("scenes") or [] if s.get("summary")}
    rows = []
    for a in arcs:
        ch = a["chunk"]
        if any(ft >= ch.first_turn and lt <= ch.last_turn for ft, lt in queued_scenes):
            continue
        if secrets and any(
            (sc := scene_by_id.get(mid)) is not None and unlisted(sc, secrets)
            for mid in ch.members
        ):
            continue
        if a["summary"] is None:
            rows.append(_arc_job(conv, key, ch, priority))
        elif secrets and (missing := unlisted(a["summary"], secrets)):
            rows.append(_arc_job(conv, key, ch, priority, _again(missing)))
    if rows:
        with conn.cursor() as cur:
            cur.executemany(_INSERT, rows)
    return len(rows)


def schedule_story(conn: psycopg.Connection, conv: UUID, head: UUID, key: str, priority: int = LIVE_PRIORITY,
                   secrets: list[dict[str, Any]] | None = None) -> int:
    """Queue missing/stale arcs first, then the story of the current arcs + trailing scenes (or all scenes when
    fewer than ARC_SIZE scenes are due) when every due scene and arc exists and no current story covers them."""
    view = current(conn, conv, head, key)
    if not view["due"] or view["done"] < view["due"]:
        return 0
    if arc_n := schedule_arcs(conn, conv, head, key, priority, secrets, view=view):
        return arc_n
    if view["arcs_done"] < view["arcs_due"] or _has_queued_rollup_inputs(conn, conv, key):
        return 0
    if secrets and any(x["summary"] and unlisted(x["summary"], secrets) for x in view["scenes"]):
        return 0
    if secrets and any(a["summary"] and unlisted(a["summary"], secrets) for a in view.get("arcs") or []):
        return 0
    missing = unlisted(view["story"], secrets) if view["story_current"] and secrets else []
    if view["story_current"] and not missing:
        return 0
    ids = view["story_members"]
    if not ids:
        return 0
    story_key = members_key(ids)
    conn.execute(_INSERT, ("summarize", f"summarize:{key}:{conv}:story:{story_key}{_again(missing)}", conv,
                           Jsonb({"generation": key, "level": "story", "window_key": story_key,
                                  "members": [str(i) for i in ids]}), priority))
    return 1


def schedule_stale(conn: psycopg.Connection, conv: UUID, key: str, priority: int = LIVE_PRIORITY) -> int:
    """Queue the summaries written before a secret they must keep, again with it listed (after an extraction that
    may have stated one): scenes first, then arcs, then the story."""
    row = conn.execute("SELECT head_commit_id FROM conversation WHERE id = %s", (conv,)).fetchone()
    if row is None or row["head_commit_id"] is None:
        return 0
    head = row["head_commit_id"]
    secrets = head_secrets(conn, head)
    if not secrets:
        return 0
    view = current(conn, conv, head, key)
    rows = [_scene_job(conv, key, x["window"], priority, _again(missing)) for x in view["scenes"]
            if x["summary"] and (missing := unlisted(x["summary"], secrets))]
    if rows:
        with conn.cursor() as cur:
            cur.executemany(_INSERT, rows)
        return len(rows)  # arcs and the story follow once they are written
    arc_rows = [_arc_job(conv, key, a["chunk"], priority, _again(missing)) for a in view.get("arcs") or []
                if a["summary"] and (missing := unlisted(a["summary"], secrets))]
    if arc_rows:
        with conn.cursor() as cur:
            cur.executemany(_INSERT, arc_rows)
        return len(arc_rows)
    return schedule_story(conn, conv, head, key, priority, secrets)


def schedule_all(conn: psycopg.Connection, key: str, conv: UUID | None = None, redo: int | None = None) -> int:
    """Everything no generation has summarized in every chat (or one), at background priority, newest chats first
    (PHASE-12 Q7): backfill jobs are claimed in the order they are queued. With `redo` (PHASE-57: a release's new
    summarizer, or the owner's "redo the latest N turns"), also the windows of each chat's latest `redo` turns that
    `key` has not summarized itself."""
    heads = conn.execute("SELECT id, head_commit_id FROM conversation WHERE head_commit_id IS NOT NULL"
                         " AND (%s::uuid IS NULL OR id = %s::uuid) ORDER BY created_at DESC, id DESC",
                         (conv, conv)).fetchall()
    with conn.transaction():
        conn.execute("UPDATE job SET status = 'obsolete', updated_at = now() WHERE kind = 'summarize'"
                     " AND status = 'queued' AND payload->>'generation' IS DISTINCT FROM %s", (key,))
        return sum(schedule(conn, h["id"], h["head_commit_id"], key, priority=BACKFILL_PRIORITY)
                   + (schedule_redo(conn, h["id"], h["head_commit_id"], key, redo) if redo else 0) for h in heads)


def schedule_redo(conn: psycopg.Connection, conv: UUID, head: UUID, key: str, turns: int | None,
                  priority: int = BACKFILL_PRIORITY) -> int:
    """Queue the due windows `key` (or a carry-on peer) has not summarized itself, whatever earlier summarizer serves
    them: those that end in the head's latest `turns` turns, or every one (`turns` None: the per-chat "extract all
    history", PHASE-57 A3). The story follows once they are written."""
    ws = windows(conn, head)
    if turns is not None:
        last = replied_turns(conn, head)
        ws = [w for w in ws if w.last_turn >= last - turns]
    own: dict[str, Any] = {}  # `key`'s own; a carry-on peer's counts as its own (`generations.peers`, PHASE-66 part 5)
    for k in generations.peers(conn, key):
        own.update(_scenes(conn, conv, k, ws, fallback=False))
    rows = [_scene_job(conv, key, w, priority) for w in ws if w.key not in own]
    if rows:
        with conn.cursor() as cur:
            cur.executemany(_INSERT, rows)
    return len(rows)


def cut_windows(conn: psycopg.Connection, conv: UUID, head: UUID, gen: Generation) -> dict[str, Any]:
    """This chat's due windows whose serving scene summary (an earlier summarizer's, PHASE-57 A2) read less than the
    window holds, at a cap under the active summarizer `gen`'s (PHASE-62 S3): `windows` the ones "read the cut turns
    again" would write again (no job of `gen` yet, or one made obsolete), `pending` those whose job is queued or
    running, `characters` what the new cap adds and `shown` all it would show (each is a whole call)."""
    cap = int(gen.spec.get("message_chars") or MESSAGE_CHARS)
    ws = windows(conn, head) if cap > MESSAGE_CHARS else []
    served = _scenes(conn, conv, gen.key, ws)
    cut = [(w, s) for w in ws if (s := served.get(w.key)) is not None and s["generation"] != gen.key
           and isinstance(s.get("coverage"), dict) and int(s["coverage"].get("used") or 0) < int(s["coverage"].get("chars") or 0)
           and int(s["coverage"].get("cap") or MESSAGE_CHARS) < cap]
    jobs = {r["dedupe_key"]: r["status"] for r in conn.execute(
        "SELECT dedupe_key, status FROM job WHERE dedupe_key = ANY(%s)",
        ([_scene_job(conv, gen.key, w, 0)[1] for w, _ in cut],)).fetchall()} if cut else {}
    todo, pending, more, shown = [], 0, 0, 0
    for w, s in cut:
        status = jobs.get(_scene_job(conv, gen.key, w, 0)[1])
        if status in ("queued", "running"):
            pending += 1
        elif status in (None, "obsolete"):
            sizes = conn.execute("SELECT coalesce(sum(least(rt.clean_chars, %s)), 0)::int AS shown FROM revision_text rt"
                                 " WHERE rt.source_revision_id = ANY(%s) AND rt.normalizer = %s",
                                 (cap, list(w.members), normtext.active())).fetchone()["shown"]
            todo.append(w)
            shown += sizes
            more += max(0, sizes - int(s["coverage"].get("used") or 0))
    return {"cap": cap, "todo": todo, "windows": len(todo), "pending": pending, "characters": more,
            "shown": shown}


def schedule_cut(conn: psycopg.Connection, conv: UUID, head: UUID, gen: Generation) -> int:
    """Queue `cut_windows`' scene summaries for the active summarizer, at background priority; the story follows once
    they are written. Idempotent."""
    todo = cut_windows(conn, conv, head, gen)["todo"]
    if todo:
        with conn.cursor() as cur:
            cur.executemany(_INSERT, [_scene_job(conv, gen.key, w, BACKFILL_PRIORITY) for w in todo])
    return len(todo)


def _speaker(meta: dict[str, Any]) -> str:
    return meta.get("name") or ("USER" if meta.get("role") == "user" else "CHARACTER")


def _cut(text: str, cap: int) -> str:
    """At most `cap` characters, ending at a sentence end when there is one in the last third."""
    text = " ".join(text.split())
    if len(text) <= cap:
        return text
    head = text[:cap]
    end = max(head.rfind(p) for p in (". ", "! ", "? ", "다. ", "요. ", "。"))
    return head[:end + 1].rstrip() if end >= cap * 2 // 3 else head.rstrip()


def reply_text(parsed: dict[str, Any], cap: int) -> str:
    text = parsed.get("summary")
    if not isinstance(text, str):  # an answer without one fails the job, so it is retried (as G3 for extraction)
        raise LLMError("model reply has no `summary` text")
    if not text.strip():  # an empty one too: stored, it would count as covering turns nothing tells (review F5)
        raise LLMError("model reply has an empty `summary`")
    return _cut(text, cap)


# Predicates whose secret line has no value, only an object ("김하나 possesses 은열쇠"): its content is the object, so
# a summary in the chat's language that names it is compared with it, not with the English predicate.
# Every predicate that takes an object and no value, in any compiler's registry (REGISTRY and EXTENSIONS), as the
# line spells it.
VALUELESS = tuple(sorted({p.name.replace("_", " ") for p in [*REGISTRY.values(),
                                                              *(q for ext in EXTENSIONS.values() for q in ext.values())]
                          if not p.needs_value and p.object_types}, key=lambda n: (-len(n), n)))
_VALUELESS = re.compile(r"^(?P<subject>.+?) (?:" + "|".join(VALUELESS) + r") (?P<object>.+)$", re.DOTALL)


def valueless(secret: dict[str, Any]) -> tuple[str, str] | None:
    """(subject, object) of a secret whose line has no value, only an object ("김하나 possesses 은열쇠"); else None."""
    head, sep, _ = secret["text"].partition(": ")
    if sep:
        return None
    subject, predicate = secret.get("subject"), str(secret.get("predicate") or "").replace("_", " ")
    if subject and predicate in VALUELESS:
        prefix = f"{subject} {predicate} "
        if head.startswith(prefix) and head[len(prefix):].strip():
            return subject, head[len(prefix):]
    m = _VALUELESS.match(head) if not predicate or predicate in VALUELESS else None
    return (m["subject"], m["object"]) if m and m["object"].strip() else None


def content(secret: dict[str, Any]) -> str:
    """What a secret says, without its head ("하나 knows: …" → "…"; "김하나 possesses 은열쇠" → "은열쇠")."""
    head, sep, body = secret["text"].partition(": ")
    if sep:
        return body
    parts = valueless(secret)
    return parts[1] if parts else head


def window_secrets(secrets: list[dict[str, Any]], last_turn: int, limit: int = OPEN_SECRETS) -> list[dict[str, Any]]:
    """The secrets a summary up to `last_turn` must keep: stated by NEAR turns after it and still kept from someone,
    newest first."""
    kept = [s for s in secrets
            if s.get("open") and (s.get("turn") if s.get("turn") is not None else -1) <= last_turn + NEAR]
    return sorted(kept, key=lambda s: s.get("position") or 0, reverse=True)[:limit]


def secret_key(secret: dict[str, Any]) -> str:
    return " ".join(content(secret).casefold().split())


def _legacy_key(secret: dict[str, Any]) -> str:
    """The key a summary listed a valueless secret by before `content` dropped its head (its whole line)."""
    head, sep, body = secret["text"].partition(": ")
    return " ".join((body if sep else head).casefold().split())


def unlisted(row: dict[str, Any], secrets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The secrets a summary must keep that its prompt did not list: stated after it was written. Until it is written
    again with them listed, no packet may use it."""
    listed = (row.get("coverage") or {}).get("secrets")
    listed = set(listed) if isinstance(listed, list) else set()
    return [s for s in window_secrets(secrets, row["last_turn"])
            if secret_key(s) not in listed and _legacy_key(s) not in listed]


def held(row: dict[str, Any], secrets: list[dict[str, Any]], present: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """Why a summary may not be used: the secrets it repeats (`leaks`) or was not told about (`unlisted`)."""
    return leaks(row["text"], secrets, present) + unlisted(row, secrets)


_ORIG_HELD = held
_ORIG_CURRENT = current


def unnamed(text: str, names: list[str] | tuple[str, ...]) -> str:
    for name in sorted({n for n in names if n}, key=len, reverse=True):
        text = text.replace(name, " ")
    return text


def _unnamed_sorted(text: str, names: tuple[str, ...]) -> str:
    for name in names:
        text = text.replace(name, " ")
    return text


def _secret_names(secret: dict[str, Any]) -> tuple[str, ...]:
    return tuple(sorted({n for n in (*secret.get("holders", []), *secret.get("open", [])) if n},
                        key=len, reverse=True))


@lru_cache(maxsize=4096)
def _bare(text: str) -> str:
    return "".join(norm(text).split())


@lru_cache(maxsize=4096)
def _secret_grams(body: str, names: tuple[str, ...]) -> frozenset[str]:
    return frozenset(_grams(_unnamed_sorted(body, names)))


def _score_prepared(secret: dict[str, Any], text: str, text_bare: list[str],
                    text_grams: list[frozenset[str]],
                    unnamed_cache: dict[tuple[str, ...], frozenset[str]]) -> float:
    parts = valueless(secret)
    if parts is not None:
        subject, obj = (_bare(x) for x in parts)
        if not text_bare:
            text_bare.append(_bare(text))
        hay = text_bare[0]
        if subject and "{{" not in subject and subject not in hay:
            return 0.0
        if obj and obj in hay:
            return 1.0
    names = _secret_names(secret)
    sec_grams = _secret_grams(content(secret), names)
    if not names:
        hit: tuple[str, ...] = ()
    elif any(" " in n for n in names):
        hit = names if any(n in text for n in names) else ()
    else:
        hit = tuple(n for n in names if n in text)
    if not hit:
        if not text_grams:
            text_grams.append(frozenset(_grams(text)))
        tg = text_grams[0]
    else:
        tg = unnamed_cache.get(hit)
        if tg is None:
            tg = frozenset(_grams(_unnamed_sorted(text, hit)))
            unnamed_cache[hit] = tg
    return _overlap(sec_grams, tg)


def leak_score(secret: dict[str, Any], text: str) -> float:
    """How much of a secret's content the text repeats, the names of its holders and of those it is kept from left out
    of both: names and a scene's setting are shared with everything written about it."""
    return _score_prepared(secret, text, [], [], {})


def leaks(text: str, secrets: list[dict[str, Any]], present: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """The secrets still kept from someone whose content the text repeats (PHASE-12 Q3). Checked when a summary is read:
    a secret extracted after the summary was written counts too. With a character it is kept from among `present`
    (the scene's names, normalized) the bar is LEAK_NEAR, low enough to catch a secret said in other words."""
    if not text or not secrets:
        return []
    out = []
    text_bare: list[str] = []
    text_grams: list[frozenset[str]] = []
    unnamed_cache: dict[tuple[str, ...], frozenset[str]] = {}
    for s in secrets:
        if not s.get("open"):
            continue
        bar = LEAK_NEAR if any(norm(n) in present for n in s["open"]) else LEAK_MIN
        if _score_prepared(s, text, text_bare, text_grams, unnamed_cache) >= bar:
            out.append(s)
    return out


def leak_margin(text: str | None, secrets: list[dict[str, Any]], present: frozenset[str] = frozenset()) -> float:
    """Largest share of `leaks`'s threshold reached by any open secret against `text` (shared pre-grammed scan)."""
    if not text or not secrets:
        return 0.0
    best = 0.0
    text_bare: list[str] = []
    text_grams: list[frozenset[str]] = []
    unnamed_cache: dict[tuple[str, ...], frozenset[str]] = {}
    for s in secrets:
        if not s.get("open"):
            continue
        bar = LEAK_NEAR if any(norm(n) in present for n in s["open"]) else LEAK_MIN
        ratio = _score_prepared(s, text, text_bare, text_grams, unnamed_cache) / bar
        if ratio > best:
            best = ratio
    return best


_SENT_SPLIT = re.compile(
    r'(?<=[.!?])\s+'
    r'|(?<=[.!?]["\'”’)\]])\s+'
    r'|(?<=[。！？])(?![」』"\'”’)\]])\s*'
    r'|(?<=[。！？][」』"\'”’)\]])\s*'
    r'|\n+'
)


def split_sentences(text: str) -> list[str]:
    """Split summary prose into non-empty sentences (KO/EN/JA + newlines) for K30 sentence-level secret masking."""
    if not text or not text.strip():
        return []
    return [s.strip() for s in _SENT_SPLIT.split(text.strip()) if s.strip()]


def _prepare_secrets(secrets: list[dict[str, Any]], present: frozenset[str]) -> list[tuple[dict[str, Any], float,
                                                                                         tuple[str, str] | None,
                                                                                         tuple[str, ...], bool,
                                                                                         frozenset[str]]]:
    prepared = []
    for s in secrets:
        if not s.get("open"):
            continue
        bar = LEAK_NEAR if any(norm(n) in present for n in s["open"]) else LEAK_MIN
        parts = valueless(s)
        parts_bare = (_bare(parts[0]), _bare(parts[1])) if parts is not None else None
        names = _secret_names(s)
        has_space = any(" " in n for n in names)
        sec_grams = _secret_grams(content(s), names)
        prepared.append((s, bar, parts_bare, names, has_space, sec_grams))
    return prepared


def _score_compiled(parts_bare: tuple[str, str] | None, names: tuple[str, ...], has_space: bool,
                    sec_grams: frozenset[str], text: str, text_bare: list[str],
                    text_grams: list[frozenset[str]],
                    unnamed_cache: dict[tuple[str, ...], frozenset[str]]) -> float:
    if parts_bare is not None:
        subject, obj = parts_bare
        if not text_bare:
            text_bare.append(_bare(text))
        hay = text_bare[0]
        if subject and "{{" not in subject and subject not in hay:
            return 0.0
        if obj and obj in hay:
            return 1.0
    if not names:
        hit: tuple[str, ...] = ()
    elif has_space:
        hit = names if any(n in text for n in names) else ()
    else:
        hit = tuple(n for n in names if n in text)
    if not hit:
        if not text_grams:
            text_grams.append(frozenset(_grams(text)))
        tg = text_grams[0]
    else:
        tg = unnamed_cache.get(hit)
        if tg is None:
            tg = frozenset(_grams(_unnamed_sorted(text, hit)))
            unnamed_cache[hit] = tg
    return _overlap(sec_grams, tg)


def _leaks_compiled(text: str, prepared: list[tuple[dict[str, Any], float, tuple[str, str] | None,
                                                    tuple[str, ...], bool, frozenset[str]]]) -> list[dict[str, Any]]:
    if not text or not prepared:
        return []
    out = []
    text_bare: list[str] = []
    text_grams: list[frozenset[str]] = []
    unnamed_cache: dict[tuple[str, ...], frozenset[str]] = {}
    for s, bar, parts_bare, names, has_space, sec_grams in prepared:
        if _score_compiled(parts_bare, names, has_space, sec_grams, text, text_bare, text_grams, unnamed_cache) >= bar:
            out.append(s)
    return out


_ORIG_LEAKS = leaks


def mask_leaks(
    text: str,
    secrets: list[dict[str, Any]],
    present: frozenset[str] = frozenset(),
) -> tuple[str, list[dict[str, Any]]]:
    """Strip only sentences that repeat a kept secret (PHASE-78 K30), guaranteeing `leaks(cleaned, secrets, present) == []`.

    Returns `(cleaned_text, leaked_secrets)`. Clean text returns `(text, [])` with no regex split. If every sentence
    leaks (including single-sentence summaries) or cross-sentence fragments drain all sentences, returns `("", leaked)`.
    """
    if not text or not secrets:
        return text, []
    if leaks is not _ORIG_LEAKS:
        whole = leaks(text, secrets, present)
        if not whole:
            return text, []
        sents = split_sentences(text)
        if len(sents) <= 1:
            return "", whole
        kept = [s for s in sents if not leaks(s, secrets, present)]
        while kept:
            cleaned = " ".join(kept)
            still = leaks(cleaned, secrets, present)
            if not still:
                return cleaned, whole
            worst_idx = max(
                range(len(kept)),
                key=lambda i: max(leak_score(sec, kept[i]) for sec in still),
            )
            kept.pop(worst_idx)
        return "", whole
    prepared = _prepare_secrets(secrets, present)
    if not prepared:
        return text, []
    whole = _leaks_compiled(text, prepared)
    if not whole:
        return text, []
    sents = split_sentences(text)
    if len(sents) <= 1:
        return "", whole
    kept = [s for s in sents if not _leaks_compiled(s, prepared)]
    while kept:
        cleaned = " ".join(kept)
        still = _leaks_compiled(cleaned, prepared)
        if not still:
            return cleaned, whole
        still_ids = {id(sec) for sec in still}
        still_prep = [p for p in prepared if id(p[0]) in still_ids]
        worst_idx = max(
            range(len(kept)),
            key=lambda i: max(
                _score_compiled(pb, nm, hs, sg, kept[i], [], [], {})
                for _, _, pb, nm, hs, sg in still_prep
            ),
        )
        kept.pop(worst_idx)
    return "", whole


def _sanitize_inputs(items: list[dict[str, Any]], secrets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sanitize scene/arc summaries before feeding them into arc_prompt or story_prompt (PHASE-78 K30).

    Uses sentence-level masking at LEAK_NEAR (for all kept-from characters) so non-leaking sentences survive into
    rollups; falls back to the placeholder only when 0 safe sentences remain.
    """
    if not secrets:
        return items
    everyone = frozenset(norm(n) for s in secrets if s.get("open") for n in s["open"])
    out = []
    for item in items:
        cleaned, leaked = mask_leaks(item["text"], secrets, everyone)
        if not leaked:
            out.append(item)
        elif cleaned:
            out.append({**item, "text": cleaned})
        else:
            out.append({**item, "text": "(left out: it repeats a secret)"})
    return out


def secrets_block(secrets: list[dict[str, Any]]) -> list[str]:
    if not secrets:
        return []
    return (["OPEN SECRETS (never write their content):"]
            + [f"- {', '.join(s['holders'])} keep from {', '.join(s['open'])}: {content(s)}" for s in secrets] + [""])


def scene_prompt(rows: list[dict[str, Any]], w: Window, secrets: list[dict[str, Any]] | None = None,
                 cap: int = MESSAGE_CHARS) -> str:
    """`cap`: the normalized characters of each message shown, the summarizer generation's `message_chars`."""
    lines = secrets_block(secrets or []) + [f"SCENE: turns {w.first_turn}–{w.last_turn}", ""]
    lines += [f"[turn {r['turn']}] {_speaker(r['metadata'])}: {r['content'][:cap]}" for r in rows]
    return "\n".join(lines)


def arc_prompt(scenes: list[dict[str, Any]], secrets: list[dict[str, Any]] | None = None) -> str:
    """Prompt rolling ARC_SIZE consecutive scene summaries into one immutable arc summary (PHASE-78)."""
    return "\n".join(
        secrets_block(secrets or [])
        + ["SCENES:", ""]
        + [f"[turns {s['first_turn']}–{s['last_turn']}] {s['text']}" for s in scenes]
    )


def story_prompt(
    scenes: list[dict[str, Any]],
    secrets: list[dict[str, Any]] | None = None,
    *,
    max_chars: int | None = STORY_INPUT_CHARS,
) -> str:
    """Build the story-so-far prompt from scenes or hierarchical arcs + trailing scenes, bounded by `max_chars` (K35)."""
    has_arcs = any(s.get("level") == "arc" for s in scenes)
    header = "ARCS AND SCENES:" if has_arcs else "SCENES:"
    lines = [f"[turns {s['first_turn']}–{s['last_turn']}] {s['text']}" for s in scenes]
    if max_chars is not None and max_chars > 0 and sum(len(x) + 1 for x in lines) > max_chars:
        marker = "... (earlier arcs omitted for length)"
        # Always preserve the newest entries; keep the earliest origin entry when space permits.
        first_line = lines[0] if len(lines) > 1 else ""
        reserve_first = (len(first_line) + len(marker) + 2) if first_line else 0
        budget = max_chars - reserve_first if max_chars > reserve_first + 200 else max_chars
        tail: list[str] = []
        used = 0
        start_idx = 1 if (first_line and budget < max_chars) else 0
        for line in reversed(lines[start_idx:]):
            cost = len(line) + 1
            if tail and used + cost > budget:
                break
            if not tail and cost > budget:
                tail.append(_cut(line, max(60, budget)))
                used += len(tail[-1]) + 1
                break
            tail.append(line)
            used += cost
        tail.reverse()
        if start_idx == 1 and len(tail) < len(lines) - 1:
            lines = [first_line, marker, *tail]
        elif start_idx == 1:
            lines = [first_line, *tail]
        else:
            lines = [marker, *tail] if len(tail) < len(lines) else tail
    return "\n".join(secrets_block(secrets or []) + [header, ""] + lines)


def _insert(conn: psycopg.Connection, conv: UUID, gen: Generation, level: str, window_key: str, members: list[UUID],
            first: int | None, last: int | None, text: str, raw: str, coverage: dict[str, int] | None,
            usage: dict[str, Any] | None) -> bool:
    return conn.execute(
        "INSERT INTO summary (id, conversation_id, generation, level, window_key, members, first_turn, last_turn,"
        " text, raw, coverage, usage) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT DO NOTHING RETURNING id",
        (uuid7(), conv, gen.key, level, window_key, members, first, last, text, Jsonb({"reply": raw[:20000]}),
         Jsonb(coverage) if coverage is not None else None,
         Jsonb(usage) if usage is not None else None)).fetchone() is not None


def carried_of(conn: psycopg.Connection, head: UUID) -> Any:
    """What the chat at `head` carries from its link in force (`carry.target_rows`, ADR 0085), or None."""
    from . import carry  # carry imports this module

    row = conn.execute("SELECT conversation_id FROM worldline_commit WHERE id = %s", (head,)).fetchone()
    link = carry.in_force(conn, row["conversation_id"]) if row is not None else None
    return carry.target_rows(link) if link is not None else None


def head_secrets(conn: psycopg.Connection, head: UUID) -> list[dict[str, Any]]:
    """The head's secrets as the facts of the active extractor generation fold them (ADR 0033), with those its carry
    link carries (a row kept from someone in the earlier chat is a secret of this one, ADR 0085): the set the packet's
    and the note's views hold a summary by, so a summary that did not list a carried secret is written again."""
    key = generations.active(conn, "extract")
    return memory_view(conn, head, key, carried=carried_of(conn, head))["secrets"] if key else []


def process(conn: psycopg.Connection, job: dict[str, Any], complete: Callable[[str, str], tuple[Any, ...]],
            gen: Generation) -> str:
    """Summarize one scene or the story; returns the final job status. No transaction is held while the model
    answers."""
    payload = job["payload"]
    if payload.get("generation") != gen.key:
        raise ValueError(f"job generation {payload.get('generation')} is not handler generation {gen.key}")
    conv = job["conversation_id"]
    row = conn.execute("SELECT head_commit_id FROM conversation WHERE id = %s", (conv,)).fetchone()
    if row is None or row["head_commit_id"] is None:
        return "obsolete"
    head = row["head_commit_id"]
    if payload["level"] == "scene":
        w = next((w for w in windows(conn, head, payload["first_turn"] // WINDOW)
                  if w.key == payload["window_key"]), None)
        if w is None:
            return "obsolete"  # the head changed inside the window; a newer job covers what it shows now
        secrets = head_secrets(conn, head)
        old = _scenes(conn, conv, gen.key, [w], fallback=False).get(w.key)  # its own, not an earlier model's
        if old is not None and not unlisted(old, secrets):
            return "done"
        rows = conn.execute(
            "SELECT am.turn, sr.id, sr.metadata FROM active_membership am JOIN source_revision sr"
            " ON sr.id = am.source_revision_id WHERE am.commit_id = %s AND am.turn BETWEEN %s AND %s"
            " ORDER BY am.position", (head, w.first_turn, w.last_turn)).fetchall()
        for r in rows:
            r["content"] = normtext.get(conn, r["id"])["clean_content"]
        sizes = [len(r["content"]) for r in rows]
        cap = int(gen.spec.get("message_chars") or MESSAGE_CHARS)  # this generation's (PHASE-62 S1b)
        coverage = {"chars": sum(sizes), "used": sum(min(n, cap) for n in sizes), "messages": len(rows),
                    **({"cap": cap} if cap != MESSAGE_CHARS else {})}  # a row without it was read at 6,000
        kept = window_secrets(secrets, w.last_turn)
        coverage["secrets"] = [secret_key(s) for s in kept]
        if sum(sizes) < MIN_CONTENT_CHARS:
            text, raw, usage = "", "", NO_CALL
        else:
            parsed, raw, usage = metered(complete, SCENE_PROMPT, scene_prompt(rows, w, kept, cap))
            text = reply_text(parsed, SCENE_CHARS)
        with conn.transaction():
            if old is not None:  # written again with the secrets it was not told about (`unlisted`)
                conn.execute("UPDATE summary SET discarded_at = now() WHERE id = %s", (old["id"],))
            _insert(conn, conv, gen, "scene", w.key, list(w.members), w.first_turn, w.last_turn, text, raw, coverage,
                    usage)
        log.info("summarized scene conversation=%s turns=%d-%d chars=%d", conv, w.first_turn, w.last_turn, len(text))
        with conn.transaction():
            queued_arcs = schedule_arcs(conn, conv, head, gen.key, job["priority"], secrets)
            if not queued_arcs:
                schedule_story(conn, conv, head, gen.key, job["priority"], secrets)
        return "done"
    if payload["level"] == "arc":
        view = current(conn, conv, head, gen.key, include_story=False)
        entry = next((a for a in view.get("arcs") or [] if a["chunk"].key == payload["window_key"]), None)
        if entry is None or [str(i) for i in entry["chunk"].members] != payload.get("members"):
            return "obsolete"  # a scene inside this arc changed; a newer arc job covers it
        ch = entry["chunk"]
        secrets = head_secrets(conn, head)
        old = _arcs(conn, conv, gen.key, [ch], fallback=False).get(ch.key)
        if old is not None and not unlisted(old, secrets):
            with conn.transaction():
                schedule_story(conn, conv, head, gen.key, job["priority"], secrets)
            return "done"
        scene_by_id = {s["summary"]["id"]: s["summary"] for s in view["scenes"] if s["summary"]}
        block_scenes = [scene_by_id[mid] for mid in ch.members if mid in scene_by_id]
        if len(block_scenes) != len(ch.members):
            return "obsolete"
        kept = window_secrets(secrets, ch.last_turn)
        if not any((s.get("text") or "").strip() for s in block_scenes):
            text, raw, usage = "", "", NO_CALL
        else:
            told = _sanitize_inputs(block_scenes, secrets)
            parsed, raw, usage = metered(complete, ARC_PROMPT, arc_prompt(told, kept))
            text = reply_text(parsed, ARC_CHARS)
        with conn.transaction():
            if old is not None:
                conn.execute("UPDATE summary SET discarded_at = now() WHERE id = %s", (old["id"],))
            _insert(conn, conv, gen, "arc", ch.key, list(ch.members), ch.first_turn, ch.last_turn,
                    text, raw, {"scenes": len(block_scenes), "secrets": [secret_key(s) for s in kept]}, usage)
        log.info("summarized arc conversation=%s turns=%d-%d scenes=%d chars=%d",
                 conv, ch.first_turn, ch.last_turn, len(block_scenes), len(text))
        with conn.transaction():
            schedule_story(conn, conv, head, gen.key, job["priority"], secrets)
        return "done"
    view = current(conn, conv, head, gen.key)
    ids = view["story_members"]
    if view["done"] < view["due"] or view["arcs_done"] < view["arcs_due"] or [str(i) for i in ids] != payload["members"]:
        return "obsolete"  # the scenes or arcs changed; a newer story job covers them
    secrets = head_secrets(conn, head)
    if view["story_current"] and not unlisted(view["story"], secrets):
        return "done"
    all_scenes = [s["summary"] for s in view["scenes"]]
    arcs = [a["summary"] for a in view["arcs"]]
    tail_scenes = all_scenes[len(arcs) * ARC_SIZE :]
    story_inputs = arcs + tail_scenes
    kept = window_secrets(secrets, all_scenes[-1]["last_turn"])
    told = _sanitize_inputs(story_inputs, secrets)
    parsed, raw, usage = metered(complete, STORY_PROMPT, story_prompt(told, kept))
    text = reply_text(parsed, STORY_CHARS)
    cov_meta: dict[str, Any] = {"scenes": len(all_scenes), "secrets": [secret_key(s) for s in kept]}
    if arcs:
        cov_meta["arcs"] = len(arcs)
        cov_meta["tail_scenes"] = len(tail_scenes)
    with conn.transaction():
        conn.execute("UPDATE summary SET discarded_at = now() WHERE conversation_id = %s AND generation = %s"
                     " AND level = 'story' AND window_key = %s AND discarded_at IS NULL", (conv, gen.key, payload["window_key"]))
        _insert(conn, conv, gen, "story", payload["window_key"], ids, all_scenes[0]["first_turn"], all_scenes[-1]["last_turn"],
                text, raw, cov_meta, usage)
    log.info("summarized story conversation=%s scenes=%d arcs=%d chars=%d", conv, len(all_scenes), len(arcs), len(text))
    return "done"
