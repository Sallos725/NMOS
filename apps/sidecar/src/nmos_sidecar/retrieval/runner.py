"""Top-level retrieve() orchestrator and trace logging."""

from __future__ import annotations

from typing import Any
from uuid import UUID
import dataclasses
import logging
import time

from collections.abc import Callable, Mapping
from psycopg.types.json import Jsonb
import psycopg

from ..facts import LIVE, memory_view, readonly_memory_view
from ..ids import uuid7
from ..ledger import find_conversation
from ..packet import (
    COVERAGE_POLICIES,
    Compiled,
    MEMORY_KINDS,
    PIN_POLICIES,
    REST_POLICIES,
    SEM_QUERY_POLICIES,
    TOLD_POLICIES,
    V21_POLICIES,
    V22_POLICIES,
    cut_lines,
    fill,
    fits_at,
    kept_counts,
)
from ..state import CARD_SQL
from .. import coverage, normtext, overuse

from .options import Gathered, RecallOptions, below_floor, compile_gathered, filled, recorded_options, rested
from .casting import recorded_pins
from .lexical import _head_last, _head_turn
from .epistemic import carry_record, read_carry
from .pipeline import gather
_log = logging.getLogger("nmos.retrieval")


NULL_COVERAGE = {"recorded_through_turn": None, "covered_through_turn": None}


def retrieve(conn: psycopg.Connection, request: Any, options: RecallOptions) -> dict[str, Any]:
    started = time.perf_counter()
    trim_req = getattr(request, "trim", None)
    conv = find_conversation(conn, request.host, request.chat_id)
    if conv is None or conv.head_commit_id is None:
        out: dict[str, Any] = {
            "freshness": "unknown_conversation", "trace_id": None, "text": "", "tokens": 0, "count": 0,
            "coverage": {"recorded_through_turn": None, "covered_through_turn": None},
        }
        if trim_req is not None:
            out["trim"] = {"keep_from_id": None, "keep_from_turn": None, "reason": "stale"}
        return out
    # The head, its manifest hash and its end in one statement, and every read below bounded by that end: recall
    # takes no conversation lock, and a concurrent sync's append extends the head commit in place (D4).
    snap = conn.execute(
        f"SELECT head_commit_id, head_manifest_hash, {CARD_SQL} AS card, (SELECT max(position) FROM active_membership am"
        " WHERE am.commit_id = c.head_commit_id) AS head_end FROM conversation c WHERE c.id = %s", (conv.id,)).fetchone()
    head, upto = snap["head_commit_id"], snap["head_end"]
    fresh = (request.active_commit is None or request.active_commit == head) and (
        request.manifest_hash is None or request.manifest_hash == snap["head_manifest_hash"]
    )
    # The query side is normalized like the corpus, by the active normalizer (PHASE-66 part 5): reasoning blocks in the
    # previous AI turn must not steer lexical scores, fact relevance or excerpt focus either. The trace records them as
    # cleaned, so a replay reads them as this request did.
    query = normtext.clean(request.query or "")
    previous_ai = normtext.clean(request.previous_ai or "")
    options = dataclasses.replace(options, strict=conv.memory_strict, narrator=conv.memory_narrator,
                                  replies_only=conv.replies_only,
                                  state_pins=dict(options.pins_by_card).get(snap["card"] or "", ()))
    original_in_context = set(request.in_context_ids)
    in_context = original_in_context
    cov: coverage.Coverage | None = None
    served: frozenset[int] | None = None
    latest_replied: int | None = None
    cov_for_gather: dict[str, int | None] | None = None
    trim_out: dict[str, Any] | None = None
    trim_trace: dict[str, Any] | None = None
    # Coverage reads fail open (PHASE-60 S1 review): any error leaves the request its packet, with null coverage and,
    # for a trim request, no boundary. Each read runs in a savepoint so a database error cannot spoil the trace
    # insert, and its time is counted (`latency_ms.coverage`).
    cov_ms = 0.0
    cov_error: str | None = None

    def guarded(read: Callable[[], Any]) -> Any:
        nonlocal cov_ms, cov_error
        t0 = time.perf_counter()
        try:
            with conn.transaction():
                return read()
        except Exception as exc:  # noqa: BLE001  (fail open)
            cov_error = cov_error or type(exc).__name__
            return None
        finally:
            cov_ms += (time.perf_counter() - t0) * 1000

    has_budget = request.budget_tokens > 0
    carried, carry_record = read_carry(conn, conv.id, options.policy) if (fresh and has_budget) else (None, None)
    pre_view: dict[str, Any] | None = None
    # Phase 73 W0-2: compute sidecar-side remaining client budget when supplied (explicit budget_ms or
    # client_timings_ms deadline_ms - before_retrieve) so the reranker fails open before the plugin's deadline.
    budget_ms: float | None = getattr(request, "budget_ms", None)
    if budget_ms is None:
        ct = getattr(request, "client_timings_ms", None) or {}
        if isinstance(ct, Mapping) and isinstance(ct.get("deadline_ms"), (int, float)):
            before_r = ct.get("before_retrieve")
            spent = float(before_r) if isinstance(before_r, (int, float)) else 0.0
            if float(ct["deadline_ms"]) > 0:
                budget_ms = max(0.0, float(ct["deadline_ms"]) - spent)
    deadline_at = started + (float(budget_ms) / 1000.0) if budget_ms is not None else None
    if trim_req is not None and has_budget:
        now_turn = _head_turn(conn, head, upto)
        if not fresh:
            trim_out = {"keep_from_id": None, "keep_from_turn": None, "reason": "stale"}
            trim_trace = {"keep_recent_turns": trim_req.keep_recent_turns, "step": trim_req.step,
                          "now": now_turn, "cut": None, "keep_from_id": None, "reason": "stale"}
        else:
            def decide() -> tuple[coverage.Coverage, str | None, int | None, str | None, set[str], dict[str, Any] | None]:
                # Phase 73 W0-1: compute `memory_view` once (when summaries & extractor are active) with the exact
                # gather inputs and share it with `coverage.read()` and `gather()` instead of reading 2-3x.
                shared_view: dict[str, Any] | None = None
                if options.summarize_key and options.extractor_key:
                    with readonly_memory_view():
                        shared_view = memory_view(
                            conn, head, options.extractor_key, upto, None,
                            getattr(request, "canon_manifest_id", None), False, options.canon_key, LIVE,
                            told=options.policy in TOLD_POLICIES and options.facts_limit > 0,
                            carried=carried,
                        )
                c = coverage.read(conn, conv.id, head, options.summarize_key,
                                  extractor_key=options.extractor_key,
                                  secrets=shared_view["secrets"] if shared_view is not None else None,
                                  upto=upto, read_view=shared_view is None, carried=carried)
                last_id = _head_last(conn, head, upto)
                window_ids = original_in_context | ({last_id} if last_id is not None else set())
                w_turns = coverage.window_turns(conn, head, window_ids, upto)
                decision = coverage.decide_trim(
                    now_turn, trim_req.keep_recent_turns, trim_req.step,
                    [(t, t in c.covered_turns) for t in w_turns],
                    # a narrator chat's packet carries no <Story> (gather), so no summary stands in for cut dialogue
                    bool(options.summarize_key) and not options.narrator,
                )
                kid: str | None = None
                kturn: int | None = None
                why: str | None = decision.reason
                before: set[str] = set()
                if decision.cut is not None:
                    kid, before = coverage.trim_boundary(conn, head, decision.cut, upto)
                    if kid is not None:
                        kturn = decision.cut
                    else:
                        why, before = "short", set()
                return c, kid, kturn, why, before, shared_view

            decided = guarded(decide)
            if decided is not None:
                cov, keep_from_id, keep_from_turn, reason, before_ids, pre_view = decided
                in_context = original_in_context - before_ids
                if options.policy in COVERAGE_POLICIES:
                    cov_for_gather = cov.recorded_dict()
            else:  # coverage unknown: nothing is known covered, so no boundary and nothing left out
                keep_from_id, keep_from_turn, reason = None, None, "uncovered"
            trim_out = {"keep_from_id": keep_from_id, "keep_from_turn": keep_from_turn, "reason": reason}
            trim_trace = {"keep_recent_turns": trim_req.keep_recent_turns, "step": trim_req.step,
                          "now": now_turn, "cut": keep_from_turn, "keep_from_id": keep_from_id, "reason": reason}
    elif fresh and has_budget and options.policy in COVERAGE_POLICIES:
        state = guarded(lambda: coverage.extraction_state(conn, head, upto))
        if state is not None:
            served, latest_replied = state
            cov_for_gather = {
                "recorded_through_turn": max(served) if served else None,
                "latest_replied_turn": latest_replied,
            }
    served_now = cov.served_turns if cov is not None else served  # read once; the return gap reuses it (PHASE-60 S4)
    v21 = options.policy in V21_POLICIES
    v22 = options.policy in V22_POLICIES
    hist_n = max(options.rest_after + overuse.HARD_FATIGUE_EXTRA + 1, overuse.SOFT_HISTORY_WINDOW) if v22 else options.rest_after + 1
    history = ((overuse.recent(conn, conv.id, head, n=hist_n, dedupe_positions=True,
                               exclude_position=upto) if v21
                else overuse.recent(conn, conv.id, head, n=options.rest_after + 1))
               if options.policy in REST_POLICIES and fresh and has_budget else None)
    g = (gather(conn, head, query, previous_ai, in_context, filled(options, request.budget_tokens), upto,
                canon_manifest=getattr(request, "canon_manifest_id", None),
                canon_held=getattr(request, "canon_held", None) or (), recent=history,
                coverage_info=cov_for_gather, served_turns=served_now, carried=carried,
                precomputed_view=pre_view, deadline_at=deadline_at) if (fresh and has_budget) else Gathered())
    def compile_at(budget: int) -> Compiled:
        return compile_gathered(g, budget, options.policy)

    compiled = compile_at(request.budget_tokens)
    if fresh and trim_out is not None and trim_out["keep_from_id"] is not None and not compiled.text:
        # Empty packet cannot safely drop dialogue (PHASE-60 S1): revert to the unmodified in-context set so the
        # returned packet and trace match what the request without trimming would have produced.
        in_context = original_in_context
        trim_out = {"keep_from_id": None, "keep_from_turn": None, "reason": "empty_packet"}
        trim_trace = {**trim_trace, "cut": None, "keep_from_id": None, "reason": "empty_packet"}
        g = gather(conn, head, query, previous_ai, in_context,
                   dataclasses.replace(filled(options, request.budget_tokens), reranker=None), upto,
                   canon_manifest=getattr(request, "canon_manifest_id", None),
                   canon_held=getattr(request, "canon_held", None) or (), recent=history,
                   coverage_info=cov_for_gather, served_turns=served_now, carried=carried,
                   precomputed_view=pre_view)
        compiled = compile_at(request.budget_tokens)
    kept = kept_counts(compiled.ledger)
    # Memory the budget left out, and the budget that would hold it all: the panel suggests it (ADR 0036).
    fit_started = time.perf_counter()
    cut = cut_lines(compiled.ledger)
    fit = fits_at(compile_at, request.budget_tokens) if cut else None
    memory = {"offered": sum(1 for e in compiled.ledger if e["kind"] in MEMORY_KINDS
                            and e["why"] != "restates" and e.get("label") != "hidden"),
              "cut": cut, "fits_at": fit}
    fit_ms = round((time.perf_counter() - fit_started) * 1000, 2)
    if cov is None and fresh and cov_error is None:
        # Read only, after the packet: never a memory view of its own (no view at hand -> summaries not counted, so
        # coverage is under-reported, never over). A stale request reads nothing and answers null coverage.
        cov = guarded(lambda: coverage.read(conn, conv.id, head, options.summarize_key,
                                            extractor_key=options.extractor_key, secrets=g.secrets, upto=upto,
                                            served=served, latest_replied=latest_replied, read_view=False))
    timings = {**g.timings, "fit": fit_ms, "coverage": round(cov_ms, 2),
               "sidecar_total": round((time.perf_counter() - started) * 1000, 2)}

    def brief(c: dict[str, Any]) -> dict[str, Any]:
        out = {"revision_id": str(c["id"]), "position": c["position"], "host_logical_id": c["host_logical_id"],
               "score": round(float(c.get("score") or 0), 4), "user_score": round(float(c.get("user_score") or 0), 4),
               "sim": None if c.get("sim") is None else round(float(c["sim"]), 4),
               "keyword_score": round(float(c.get("keyword_score") or 0), 4), "rrf": round(float(c.get("rrf") or 0), 5)}
        if "rerank" in c:
            out["rerank"] = float(c["rerank"])
        return out

    trace_options: dict[str, Any] = {
        **recorded_options(options), "canon_names": g.canon_names, "canon_facts": g.canon_facts,
        "fill": fill(request.budget_tokens, options.policy),  # the growth its budget bought (ADR 0049)
    }
    if fresh and options.policy in COVERAGE_POLICIES and cov_for_gather is not None:
        # what gather was fed (its Note sentence), so the replay compiles the same packet whatever the tail read did
        trace_options["coverage"] = {**cov_for_gather,
                                     "covered_through_turn": cov.covered_through_turn if cov is not None else None}
    if fresh and options.policy in PIN_POLICIES and g.pins:  # the names its pins resolved to (ADR 0087 item 4)
        trace_options["pins"] = recorded_pins(g.pins)
    if fresh and options.policy in SEM_QUERY_POLICIES:  # ADR 0084 item 1: recorded only under SEM_QUERY_POLICIES
        trace_options["sem_query"] = g.sem_query
    if fresh and options.reranker is not None:  # ADR 0084 item 5: absent when unconfigured
        trace_options["rerank_used"] = g.rerank_used
        trace_options["rerank_ms"] = g.timings.get("rerank", 0.0)
        trace_options["rerank_mode"] = g.rerank_note
        if v22 and g.rerank_items:
            trace_options["rerank_items"] = g.rerank_items
    if trim_trace is not None:
        trace_options["trim"] = trim_trace
    if carry_record is not None:  # PHASE-60 S6: the link it read, for its replay (ADR 0085 item 7)
        trace_options["carry"] = carry_record
    if normtext.active() != normtext.LEGACY_NORMALIZER:  # PHASE-66/76: always record non-legacy normalizer (ADR 0027)
        trace_options["normalizer"] = normtext.active()
    if fresh and options.policy in V21_POLICIES:  # packet-v21: what the secret gates did
        trace_options["secret_gate"] = {"excerpts_fenced": g.excerpts_fenced, "excerpts_withheld": g.excerpts_withheld,
                                        "state_withheld": g.state_withheld}
    if fresh and v22:
        trace_options["intent"] = g.intent
        if g.two_hop_added:
            trace_options["two_hop_added"] = g.two_hop_added
    placed = [e for e in compiled.ledger if e["placed"]]
    trace_id: UUID = uuid7()
    if cov_error is not None:  # the type only: a database message may quote chat text
        _log.warning("coverage read failed trace=%s error=%s; answered null coverage", trace_id, cov_error)
    conn.execute(
        "INSERT INTO retrieval_trace (id, conversation_id, commit_id, query, candidates, selected, excluded_in_context,"
        " token_estimate, latency_ms, freshness, policy, budget_tokens, upto_position, previous_ai, in_context,"
        " extractor_key, embed_projection, rules_version, recall_options, lines, canon_manifest_id, canon_held)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            trace_id, conv.id, head, query,
            Jsonb([brief(c) for c in g.candidates]),
            Jsonb([{"revision_id": e.revision_id, "turn": e.turn, "score": round(e.score, 5)} for e in compiled.excerpts]),
            Jsonb([brief(c) for c in g.excluded]),
            compiled.tokens,
            Jsonb({**timings, "lexical_mode": g.lexical_note, "keyword_mode": g.keyword_note,
                   **({"rerank_mode": g.rerank_note} if options.reranker is not None else {}),
                   "keyword_withheld": g.keyword_withheld, "quote_withheld": g.quote_withheld,
                   "rested": rested(g, compiled), "below_floor": below_floor(g, compiled),
                   "vector_mode": g.vector_note,
                   "state_items": len(g.state), "facts": len(g.lead) + len(g.facts), "threads": len(g.threads),
                   "kept_state": kept["state"], "kept_facts": kept["facts"], "kept_threads": kept["threads"],
                   "placed": {k: sum(1 for e in placed if e["kind"] == k)
                              for k in ("state", "state_history", "thread", "fact", "claim", "secret", "summary",
                                        "excerpt", "quote", "source_time")},
                   "path": g.path, "quotes": g.quotes, "quote_mode": g.quote_note,  # the forensic path (PHASE-33 Q4)
                   "cast": sum(1 for e in placed if e.get("section") == "cast"),
                   "scene_cast": sorted(g.cast.values()), "memory_mode_withheld": g.withheld,
                   "replaced_left_out": g.replaced, "ended_left_out": g.ended,  # packet-v12 (PHASE-31 Q1, Q2)
                   "memory_cut": cut, "fits_at": fit,
                   "embedding_projection": options.embed_projection[:20] if options.embedder else None,
                   "extractor": (options.extractor_key or "")[:20] or None,
                   **{f"client_{k}": v for k, v in request.client_timings_ms.items()}}),
            "fresh" if fresh else "stale",
            options.policy, request.budget_tokens, upto if fresh else None, previous_ai,
            Jsonb(sorted(in_context)), options.extractor_key,
            options.embed_projection if options.embedder else None, options.rules_version,
            Jsonb(trace_options),
            Jsonb(compiled.ledger),
            getattr(request, "canon_manifest_id", None),  # ADR 0045
            Jsonb(sorted(set(getattr(request, "canon_held", None) or []))),
        ),
    )
    result: dict[str, Any] = {
        "freshness": "fresh" if fresh else "stale", "trace_id": trace_id, "text": compiled.text,
        "tokens": compiled.tokens, "count": len(compiled.excerpts), "memory": memory, "conversation_id": conv.id,
        "vectors": ("fallback" if g.vector_note.startswith("fallback") else g.vector_note) if fresh else None,
        "coverage": cov.response_dict() if cov is not None else dict(NULL_COVERAGE),
    }
    if trim_out is not None:
        result["trim"] = trim_out
    return result
