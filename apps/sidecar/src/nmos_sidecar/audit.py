"""Packet audit (ADR 0027): what a request's packet held, whether the reply that followed echoed it, and
the same request compiled again as of the moment it was answered (replay).

Every retrieval records a ledger: each line it offered (state, thread, fact, claim, excerpt), with its
provenance, its cost, whether it was placed and why not. Three things follow from the ledger and the
immutable source ledger, without a model call:

- **Echo.** The reply to a request is the message right after the request's last position. A line is
  echoed when the reply reuses a span of its content (the words it adds beyond names) that the request
  itself did not contain. For Korean (or other CJK) content that is a run of 4 characters, spaces
  ignored, whose first or last 3 characters occur in neither the user's message nor the previous reply
  (so a word of the question with another particle does not count); for Latin-script content, a word of
  at least 4 letters, not a common one, that neither of them holds. Replies reuse the key
  phrase, not the line ("보라일곱이야" for an excerpt of two sentences), so a share of the whole line would
  miss them (measured, docs/perf/phase9-packets.md). It is a surface measure of use: a line can matter
  without being echoed (a secret the reply rightly keeps), and a reply can repeat what the prompt held
  anyway. Placed secrets that are echoed are flagged, since that may be a leak (K11). Never used for
  ranking in Phase 9.
- **Replay.** A trace records its inputs: query, previous reply, the ids the prompt already held, budget,
  recall options, generations and the head position. Gathering again with the head cut at that position
  and only what NMOS had derived by the trace's time reproduces the packet, as long as the story before
  that position is unchanged. The same inputs can be compiled by another policy: an offline A/B of
  memory selection on real requests.
- **Report.** Over many traces, how two policies differ: tokens, what they place, how often an excerpt
  gets in, and how many of the lines the real reply echoed each policy keeps.
"""

from __future__ import annotations

import dataclasses
import math
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from . import carry, normtext, overuse, spans
from .carry import Carried
from .facts import LIVE
from .packet import CARRY_POLICIES, POLICIES, REST_POLICIES, V21_POLICIES, V22_POLICIES
from .retrieval import RECORDED, RecallOptions, compile_gathered, filled, gather, rested

echo, echoed = spans.reuse, spans.reused


def prefix_intact(conn: psycopg.Connection, conversation: UUID, commit: UUID, head: UUID, upto: int) -> bool:
    """Whether the head still shows the story up to `upto` exactly as `commit` did: it is `commit`, or
    descends from it through commits that changed only later positions (a reroll of the reply, an edit
    after the request). Appends never change earlier positions."""
    if commit == head:
        return True
    rows = {r["id"]: r for r in conn.execute(
        "SELECT id, parent_commit_ids, delta FROM worldline_commit WHERE conversation_id = %s", (conversation,))}
    at = rows.get(head)
    while at is not None and at["id"] != commit:
        if any((c.get("position") if c.get("position") is not None else -1) <= upto
               for c in (at["delta"] or {}).get("changes", [])):
            return False
        at = rows.get(at["parent_commit_ids"][0]) if at["parent_commit_ids"] else None
    return at is not None


def _trace(conn: psycopg.Connection, trace_id: UUID) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT t.*, c.head_commit_id FROM retrieval_trace t JOIN conversation c ON c.id = t.conversation_id"
        " WHERE t.id = %s", (trace_id,)).fetchone()


def normalizer_of(t: dict[str, Any]) -> str:
    """The normalizer a recorded request was served from (PHASE-66 part 3 / PHASE-76): traces that omit the key
    predate the setting (or were served under `LEGACY_NORMALIZER` = `clean-v3`) and always replay under `clean-v3`."""
    n = (t.get("recall_options") or {}).get("normalizer")
    return n if n in normtext.CLEANERS else normtext.LEGACY_NORMALIZER


def reply_after(conn: psycopg.Connection, t: dict[str, Any]) -> tuple[str, str | None]:
    """(status, reply text) for a trace: `ok`, `pending` (no reply on the head yet), `not_a_reply` (the
    next message is not the character's), `changed` (the story up to the request changed since) or
    `not_recorded` (a trace from before migration 0020)."""
    if t.get("upto_position") is None or t.get("commit_id") is None:
        return "not_recorded", None
    head = t["head_commit_id"]
    if head is None or not prefix_intact(conn, t["conversation_id"], t["commit_id"], head, t["upto_position"]):
        return "changed", None
    row = conn.execute(
        "SELECT sr.metadata->>'role' AS role, rt.clean_content FROM active_membership am"
        " JOIN source_revision sr ON sr.id = am.source_revision_id"
        " LEFT JOIN revision_text rt ON rt.source_revision_id = sr.id"
        " WHERE am.commit_id = %s AND am.position = %s ORDER BY rt.normalizer = %s DESC, rt.normalizer DESC LIMIT 1",
        (head, t["upto_position"] + 1, normalizer_of(t))).fetchone()  # the text its packet was read from first
    if row is None:
        return "pending", None
    if row["role"] != "char":
        return "not_a_reply", None
    return "ok", row["clean_content"] or ""


def audit(conn: psycopg.Connection, trace_id: UUID) -> dict[str, Any] | None:
    """The trace's ledger with each line's echo in the reply that followed, and a summary."""
    t = _trace(conn, trace_id)
    if t is None:
        return None
    status, reply = reply_after(conn, t)
    lines = [dict(e) for e in t.get("lines") or []]
    offered = [e for e in lines if e.get("label") != "hidden"]
    summary = {"offered": len(offered), "placed": sum(e["placed"] for e in offered), "reply": status}
    if reply is not None:
        request = (t.get("query"), t.get("previous_ai"))
        for e in offered:
            e["echo"] = round(echo(e.get("content") or e.get("text"), reply, request), 3)
            e["echoed"] = e["echo"] > 0
            if e["echoed"] and e["placed"] and (e.get("marks") or {}).get("hidden_from"):
                e["possible_leak"] = True
        summary.update(
            placed_echoed=sum(1 for e in offered if e["placed"] and e["echoed"]),
            unplaced_echoed=sum(1 for e in offered if not e["placed"] and e["echoed"]),
            possible_leaks=sum(1 for e in offered if e.get("possible_leak")))
    return {"trace": str(t["id"]), "policy": t.get("policy"), "budget_tokens": t.get("budget_tokens"),
            "tokens": t["token_estimate"], "summary": summary, "lines": lines}


def _same(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> bool:
    keys = ("kind", "ref", "turn", "tok", "placed", "why", "text", "form")
    return [{k: x.get(k) for k in keys} for x in a] == [{k: x.get(k) for k in keys} for x in b]


def _canon_of(t: dict[str, Any]) -> dict[str, Any]:
    """The canon a recorded request read its names and facts from (ADR 0046, 0047): exactly the manifests it used, none
    included; a request recorded before that was kept reads the manifest it named."""
    options = t.get("recall_options") or {}
    out: dict[str, Any] = {"canon_manifest": t.get("canon_manifest_id")}
    if "canon_names" in options:
        out = {"canon_manifest": options["canon_names"], "canon_exact": True}
    if "canon_key" in options:  # and exactly the manifest whose facts it read, none included (ADR 0047)
        out["canon_facts"] = options.get("canon_facts")
    return out


def _recorded_rerank(t: dict[str, Any]) -> dict[str, float] | None:
    """Recorded per-candidate rerank scores when the request used a reranker (ADR 0084 item 5); None otherwise."""
    if not (t.get("recall_options") or {}).get("rerank_used"):
        return None
    scores: dict[str, float] = {}
    for c in t.get("candidates") or ():
        if isinstance(c, dict) and "rerank" in c and c.get("revision_id") is not None:
            val = c["rerank"]
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
                scores[str(c["revision_id"])] = float(val)
    return scores or None


def _carried_of(conn: psycopg.Connection, t: dict[str, Any], policy: str, at: datetime,
                notes: list[str]) -> Carried | None:
    """What a replay under `policy` carries (PHASE-60 S6, ADR 0085 item 7). Under CARRY_POLICIES: the link the trace
    recorded, removed since or not (deleted with its chat: none, and the note says so); none when the trace recorded
    none under a policy that reads links (it had none); for an older trace, the link that was in force at `at`. Every
    other policy: none."""
    if policy not in CARRY_POLICIES:
        return None
    recorded = (t.get("recall_options") or {}).get("carry")
    if recorded:
        link = carry.by_id(conn, recorded["link"])
        if link is None:
            notes.append("carry link gone")
            return None
        return carry.target_rows(link)
    if t["policy"] in CARRY_POLICIES:
        return None
    link = carry.as_of(conn, t["conversation_id"], at)
    return carry.target_rows(link) if link is not None else None


def _recorded_rerank_items(t: dict[str, Any]) -> dict[str, float] | None:
    """Recorded per-fact/claim cross-type rerank scores under packet-v22 (PHASE-76); None otherwise."""
    opts = t.get("recall_options") or {}
    if not opts.get("rerank_used"):
        return None
    raw = opts.get("rerank_items")
    if not isinstance(raw, dict):
        return None
    out: dict[str, float] = {}
    for k, val in raw.items():
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
            out[str(k)] = float(val)
    return out or None


def replay(conn: psycopg.Connection, trace_id: UUID, options: RecallOptions, policy: str | None = None,
           known_at: datetime | None = None, query: str | None = None, budget: int | None = None,
           projection: str | None = None, recent: list[Any] | None = None,
           normalizer: str | None = None, **overrides: Any) -> dict[str, Any] | None:
    """`_replay` read as the normalizer the request was served from (PHASE-66 part 3, ADR 0027): its text, its
    excerpts' offsets and its vectors' spans are that normalizer's whatever NMOS_NORMALIZER says now.
    Optional `normalizer` (PHASE-76) overrides the active normalizer for zero-call A/B replays."""
    if normalizer is not None and normalizer not in normtext.CLEANERS:
        raise ValueError(f"unknown normalizer: {normalizer}")
    t = _trace(conn, trace_id)
    recorded_norm = normalizer_of(t) if t is not None else None
    target_norm = normalizer if normalizer is not None else recorded_norm
    norm_changed = normalizer is not None and recorded_norm is not None and normalizer != recorded_norm
    with normtext.reading(target_norm):
        return _replay(conn, trace_id, options, policy, known_at, query, budget, projection, recent,
                       norm_changed=norm_changed, **overrides)


def _replay(conn: psycopg.Connection, trace_id: UUID, options: RecallOptions, policy: str | None = None,
            known_at: datetime | None = None, query: str | None = None, budget: int | None = None,
            projection: str | None = None, recent: list[Any] | None = None, *,
            norm_changed: bool = False, **overrides: Any) -> dict[str, Any] | None:
    """Compile a recorded request again, as of its time, with its own recall options, generations and
    budget; `policy`, `query` (a probe in place of the request's user message, as the request would have sent
    it), `budget` (tokens) and `overrides` (RecallOptions fields) change what is being tested. `options` gives
    the embedder: vectors are searched only when it serves the trace's projection, or `projection` (an evaluation
    of a copy embedded again since: that projection's vectors are searched as they are now, with its model's query
    prefix from `options`; everything else is still read as of the request). `vectors` in the result says whether vector search ran ("on"), was off, or
    fell back and why. Read-only."""
    t = _trace(conn, trace_id)
    if t is None:
        return None
    if t.get("lines") is None or t.get("upto_position") is None:
        return {"trace": str(t["id"]), "status": "not_recorded"}
    # A probe (`query`) takes the place of the request's own message, so only the story before it must be intact, and
    # only that story is gathered: a harness that sends a probe and deletes it again changes that one position, and
    # whatever stands there now must not reach the replay (PHASE-18 step 2).
    kept = t["upto_position"] - 1 if query is not None else t["upto_position"]
    if t["head_commit_id"] is None or not prefix_intact(conn, t["conversation_id"], t["commit_id"],
                                                         t["head_commit_id"], kept):
        return {"trace": str(t["id"]), "status": "changed"}
    policy = policy or t["policy"]
    if policy not in POLICIES:
        raise ValueError(f"unknown packet policy: {policy}")
    notes: list[str] = []
    recorded = {k: v for k, v in (t.get("recall_options") or {}).items() if k in RECORDED}
    recorded.setdefault("canon_key", None)  # a request from before canon facts read none (ADR 0047)
    recorded.setdefault("lexical_keywords", False)  # nor did one from before the keyword route (ADR 0052)
    recorded.setdefault("source_clock", False)  # PHASE-42: old packets did not attach source clocks
    recorded.setdefault("keyword_particles", False)  # PHASE-41: preserve historical keyword matching
    recorded.setdefault("state_changes", False)  # PHASE-43 S4: old packets withheld in-context status and told it whole
    recorded.setdefault("state_pins", ())
    recorded.setdefault("first_cue", False)  # nor one from before the first cue (ADR 0056)
    recorded.setdefault("history_marks", False)  # nor one from before history under its marks (ADR 0038 am. 1)
    recorded.setdefault("name_variants", False)  # nor one from before given and romanized names (ADR 0058)
    recorded.setdefault("excerpt_anchor", "focus")  # the anchor every request had before packet-v11's Q1b (ADR 0063)
    opts = dataclasses.replace(options, **recorded, extractor_key=t["extractor_key"],
                               rules_version=t["rules_version"] or "none", policy=policy)
    wanted = projection or t["embed_projection"]
    other = bool(projection) and projection != t["embed_projection"]
    if other:  # its model's query prefix, and its vectors as they are now: a copy embedded again since the request
        opts = dataclasses.replace(opts, query_prefix=options.query_prefix)
        notes.append("projection changed")
    if wanted and not (options.embedder is not None and options.embed_projection == wanted):
        opts = dataclasses.replace(opts, embedder=None)
        notes.append("vectors of the trace's projection unavailable: lexical only")
    elif not wanted:
        opts = dataclasses.replace(opts, embedder=None)
    if overrides:
        opts = dataclasses.replace(opts, **overrides)
        notes.append("options changed: " + ", ".join(sorted(overrides)))
    opts = dataclasses.replace(opts, reranker=None)  # ADR 0084 item 5: a replay never calls a reranker
    if query is not None:
        query = normtext.clean(query)  # as the live request normalizes it: the trace's normalizer (`replay`)
        notes.append("query replaced")
    if norm_changed:
        notes.append("normalizer changed")
    if recent is None and policy in REST_POLICIES and policy in V21_POLICIES:
        # packet-v21/v22: as the live request reads them, rerolls as one request and none of its own attempts
        hist_n = (max(opts.rest_after + overuse.HARD_FATIGUE_EXTRA + 1, overuse.SOFT_HISTORY_WINDOW)
                  if policy in V22_POLICIES else opts.rest_after + 1)
        recent = overuse.recent(conn, t["conversation_id"], t["head_commit_id"], before=t["created_at"],
                                n=hist_n, dedupe_positions=True, exclude_position=t["upto_position"])
    elif recent is None and policy in REST_POLICIES:  # the requests before it, as it read them (PHASE-34 Q5)
        recent = overuse.recent(conn, t["conversation_id"], t["head_commit_id"], before=t["created_at"],
                                n=opts.rest_after + 1)
    recorded_coverage = (t.get("recall_options") or {}).get("coverage")
    # PHASE-60 S8 (ADR 0087 item 4): the pins it recorded, never the message's `@name`s or the pins in force again; a
    # trace without them had none
    recorded_pins = list((t.get("recall_options") or {}).get("pins") or [])
    # PHASE-60 S5 (ADR 0084 item 1): embed the recorded sem_query; a trace without the key replays with it off.
    raw_sem = (t.get("recall_options") or {}).get("sem_query")
    recorded_sem: Any = LIVE if query is not None else (raw_sem if isinstance(raw_sem, str) and raw_sem.strip() else None)
    recorded_rerank = None if query is not None else _recorded_rerank(t)
    recorded_rerank_items = None if query is not None else _recorded_rerank_items(t)
    carried = _carried_of(conn, t, policy, known_at or t["created_at"], notes)
    g = gather(conn, t["head_commit_id"], t["query"] if query is None else query, t["previous_ai"] or "",
               set(t["in_context"] or []), filled(opts, t["budget_tokens"] if budget is None else budget),
               upto=kept, known_at=known_at or t["created_at"],
               canon_held=t.get("canon_held") or (), vectors_now=other, recent=recent,
               coverage_info=recorded_coverage, pins=recorded_pins, recorded_sem_query=recorded_sem,
               rerank_scores=recorded_rerank, carried=carried, rerank_item_scores=recorded_rerank_items,
               **_canon_of(t))
    if opts.embedder is not None and g.vector_note != "on":
        notes.append(f"vectors {g.vector_note}")  # an embedder that failed now cannot reproduce the request
    if budget is not None:
        notes.append("budget changed")
    c = compile_gathered(g, t["budget_tokens"] if budget is None else budget, policy)
    out = {"trace": str(t["id"]), "status": "ok", "policy": policy, "recorded_policy": t["policy"],
           "text": c.text, "tokens": c.tokens, "lines": c.ledger, "notes": notes, "rested": rested(g, c),
           "vectors": g.vector_note if opts.embedder is not None else "off",
           # lexical recall's outcome (PHASE-18): the whole-message and keyword routes' modes, and how many candidates
           # either found; a candidate found by vectors only has neither score
           "lexical": g.lexical_note, "keywords": g.keyword_note,
           "lexical_found": sum(1 for x in g.candidates
                                if float(x.get("user_score") or 0) > 0 or float(x.get("keyword_score") or 0) > 0)}
    if policy == t["policy"] and not notes:
        out["reproduced"] = _same(c.ledger, t["lines"])
    return out


def _key(e: dict[str, Any]) -> tuple:
    return (e["kind"], tuple(sorted((e.get("ref") or {}).items())))


def compare(conn: psycopg.Connection, trace_ids: list[UUID], options: RecallOptions,
            policies: tuple[str, ...] = POLICIES, *, normalizer: str | None = None) -> dict[str, Any]:
    """Replay each trace under each policy and aggregate (ADR 0027): the offline A/B. Lines are matched
    by provenance. `echo_kept` counts, over traces whose reply is on the head, the lines the recorded
    packet placed and the reply echoed, and how many of them each policy places (a policy cannot be
    credited for lines the real reply never had the chance to use: those are counted as `new_lines`)."""
    per: dict[str, dict[str, Any]] = {p: {"packets": 0, "tokens": 0, "placed": {}, "excerpt_offered": 0,
                                          "excerpt_placed": 0, "echoed_recorded": 0, "echo_kept": 0,
                                          "new_lines": 0, "reproduced": 0, "replayed_same_policy": 0}
                                      for p in policies}
    skipped: dict[str, int] = {}
    for tid in trace_ids:
        a = audit(conn, tid)
        norm_kw = {"normalizer": normalizer} if normalizer is not None else {}
        runs = {p: replay(conn, tid, options, p, **norm_kw) for p in policies}
        if any(r is None or r["status"] != "ok" for r in runs.values()):
            status = next(r["status"] if r else "missing" for r in runs.values() if r is None or r["status"] != "ok")
            skipped[status] = skipped.get(status, 0) + 1
            continue
        recorded = [e for e in a["lines"] if e.get("label") != "hidden"] if a else []
        recorded_placed = {_key(e) for e in recorded if e["placed"]}
        echoed = {_key(e) for e in recorded if e["placed"] and e.get("echoed")}
        for p, r in runs.items():
            s = per[p]
            offered = [e for e in r["lines"] if e.get("label") != "hidden"]
            placed = [e for e in offered if e["placed"]]
            keys = {_key(e) for e in placed}
            s["packets"] += 1
            s["tokens"] += r["tokens"]
            for e in placed:
                s["placed"][e["kind"]] = s["placed"].get(e["kind"], 0) + 1
            if any(e["kind"] == "excerpt" for e in offered):
                s["excerpt_offered"] += 1
                s["excerpt_placed"] += any(e["kind"] == "excerpt" for e in placed)
            s["echoed_recorded"] += len(echoed)
            s["echo_kept"] += len(echoed & keys)
            s["new_lines"] += len(keys - recorded_placed)
            if "reproduced" in r:
                s["replayed_same_policy"] += 1
                s["reproduced"] += bool(r["reproduced"])
    for s in per.values():
        s["tokens_mean"] = round(s["tokens"] / s["packets"]) if s["packets"] else 0
    return {"traces": len(trace_ids), "skipped": skipped, "policies": per}
