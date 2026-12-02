"""Core retrieval gather() pipeline."""

from __future__ import annotations

from typing import Any
from uuid import UUID
import dataclasses
import re
import time

from collections.abc import Iterable, Mapping
from datetime import datetime
import psycopg

from ..carry import Carried
from ..entities import PERSONA, norm
from ..facts import (
    FIRST_CUE,
    HISTORY_CUE,
    HISTORY_CUE_V22,
    LIVE,
    STANDING,
    WHY,
    WHY_V22,
    memory_view,
    readonly_memory_view,
    relevant_facts,
    thread_entry,
)
from ..keywords import keywords
from ..llm import LLMError
from ..packet import (
    ABOUT_POLICIES,
    ANCHOR_POLICIES,
    BEFORE_POLICIES,
    CARRY_POLICIES,
    CAST_POLICIES,
    CAUSE_POLICIES,
    CHANGE_POLICIES,
    CONTENTS,
    COVERAGE_POLICIES,
    CUE_GROW_CHARS,
    ENTITY_NOTE_POLICIES,
    EXCERPT_FLOOR,
    Excerpt,
    GONE_POLICIES,
    GROW_POLICIES,
    HAPPENED_POLICIES,
    KEYWORD_PARTICLE_POLICIES,
    LABEL_POLICIES,
    Line,
    NAMED_POLICIES,
    NUMERIC_QUERY_V22,
    PERSONA_QUESTION_POLICIES,
    QUOTE_POLICIES,
    RELATED_FILL_POLICIES,
    REPEATS,
    REST_POLICIES,
    RETURN_GAP_POLICIES,
    SEM_QUERY_POLICIES,
    SETTLED_POLICIES,
    SLOT_BUNDLE,
    SOURCE_CLOCK_POLICIES,
    SPAN_POLICIES,
    STATE_HISTORY_KEYS,
    STATE_HISTORY_MAX,
    STATE_HISTORY_POLICIES,
    STATUS_CHANGE_POLICIES,
    STORY_POLICIES,
    StateItem,
    TOLD_POLICIES,
    TURN_POLICIES,
    UNEXTRACTED_POLICIES,
    V21_POLICIES,
    V22_POLICIES,
    anchor_rank,
    coverage_note,
    excerpt,
    grown_excerpt,
    hidden_entry,
)
from ..state import current_state, history as state_history, windows as state_windows
from ..threads import relevant_threads
from ..vectors import vector_candidates
from .. import coverage, overuse, quotes, rerank, scene, source_time, spans, statechange, summaries

from .embedding import QueryEmbedding, prefetched, sem_query, sem_query_for
from .options import (
    CANDIDATE_LIMIT,
    Gathered,
    RecallOptions,
    STATE_CHANGE_CUE,
    Shown,
    _grown,
    _turn_of,
    asked_keys,
    classify_intent,
    unrelated_question,
)
from .casting import (
    _aliases,
    _join_pins,
    _scene_cast,
    _side_names,
    entity_note_lines,
    persona_question_names,
    persona_threads,
    title_aliases_v22,
)
from .lexical import (
    _cut,
    _head_ids,
    _head_last,
    _head_turn,
    _keyword_lexical,
    _keyword_only,
    _last_position,
    _lexical,
    _unextracted,
    _window_start,
    anchor_words,
    excerpt_floor_v22,
    fuse,
    one_char_words,
    rerank_doc,
    rerank_doc_v22,
    reranked_above,
    reranked_above_v22,
)
from .forensic import _first_met, _quote_messages, _quote_speakers, _turn_messages
from .gating import (
    _moded,
    _private,
    _rested,
    _risky_last,
    _scoped,
    bundled,
    claim_v21,
    dedup_facts_v22,
    entry_v21,
    fact_pool_v21,
    gate_excerpts_v21,
    gate_state_v21,
    guise_row,
    named_cousins,
    soft_order_story_v22,
    soft_order_threads_v22,
    with_slot_siblings,
)
from .stale import CALLED, _FIRST_PERSON_REF_V22, _ended_role, _replaced_judge, ended_role_kept
from .cast_section import cast_groups, gone_rows, pin_gone, return_marks, settled_lines, told_lines
from .epistemic import belief_lines, carried_story, forgot_lines, regression_lines
from .graph import expand_two_hop

EXCERPT_RERANK_SLICE = 18  # packet-v22: excerpt quota when sharing MAX_CANDIDATES with supportive facts
_HAS_WORD = re.compile(r"\w")  # punctuation-only queries ("...", "?!?") carry no search terms


def _rerankable_fact_indices(lines: list[Line], g: Gathered) -> list[int]:
    """Indices of ordinary supportive `g.facts` lines eligible for packet-v22 cross-type reranking."""
    out: list[int] = []
    for i, line in enumerate(lines):
        if line.kind not in ("fact", "claim") or line.private:
            continue
        if SLOT_BUNDLE in line.marks or 'kind="entity_note"' in line.xml:
            continue
        aid = line.ref.get("assertion")
        if aid is None:
            continue
        sid = str(aid)
        if sid in g.named or sid in g.risky:
            continue
        out.append(i)
    return out


def _apply_fact_rerank(lines: list[Line], indices: list[int], scores: list[float]) -> None:
    """Stably reorder `lines` across `indices` by descending `scores`, leaving every non-selected index untouched."""
    if len(indices) < 2:
        return
    ordered = rerank.reorder([lines[i] for i in indices], scores)
    for pos, line in zip(indices, ordered):
        lines[pos] = line
def gather(conn: psycopg.Connection, head: UUID, query: str, previous_ai: str, in_context: set[str],
           options: RecallOptions, upto: int | None = None, known_at: datetime | None = None,
           canon_manifest: str | None = None, canon_exact: bool = False, canon_held: Iterable[str] = (),
           canon_facts: Any = LIVE, vectors_now: bool = False,
           recent: list[overuse.Recent] | None = None,
           coverage_info: Mapping[str, int | None] | None = None,
           served_turns: frozenset[int] | None = None,
           pins: list[dict[str, Any]] | None = None,
           recorded_sem_query: Any = LIVE,
           rerank_scores: Mapping[str, float] | None = None, carried: Carried | None = None,
           precomputed_view: dict[str, Any] | None = None,
           deadline_at: float | None = None,
           rerank_item_scores: Mapping[str, float] | None = None) -> Gathered:
    """Candidates for one request, already normalized (`clean_text`). `upto` and `known_at` gather them as
    of an earlier request: the head up to that position, and what NMOS had derived by that time. The canon keys the
    prompt held count as in context: the host sent their text, so their facts are not sent again (D3, ADR 0047).
    `vectors_now` searches vectors as they are now whatever `known_at` says (a replay's named projection).
    `served_turns`: the turns an extraction serves as of the request, when the caller has read them (packet-v20's
    return gap); otherwise they are read here, as of `upto` and `known_at`, and only when a gap is possible.
    `pins`: a replay's recorded pins (`recall_options.pins`, ADR 0087 item 4), read instead of the message's `@name`s
    and the owner's pins; None for a live request.
    `carried`: what the chat's carry link carries (`carry.target_rows`, PHASE-60 S6, ADR 0085), read into every memory
    view under CARRY_POLICIES only; every other policy reads as if there were none."""
    started = time.perf_counter()
    g = Gathered()
    v21 = options.policy in V21_POLICIES  # packet-v21 (PHASE-65): every addition below is gated on it
    v22 = options.policy in V22_POLICIES  # packet-v22 (PHASE-76): W1-1 + W2-2 next-gen recall
    hist_cue = HISTORY_CUE_V22 if v22 else HISTORY_CUE
    carried = carried if options.policy in CARRY_POLICIES else None
    # packet-v14 (PHASE-34 Q2, Q3): the supportive lines overused in the requests before this one rest.
    # packet-v22 (PHASE-76, K45): soft exponential decay over streaks, hard cool-down only after deep fatigue.
    # A question about the past or how it started asks for old memory: nothing rests or decays then.
    streak_map: dict[tuple[str, str], int] = {}
    fact_decay: dict[str, float] | None = None
    claim_decay: dict[str, float] | None = None
    if v22:
        if options.policy in REST_POLICIES and not hist_cue.search(query):
            streak_map = overuse.streaks(recent or [])
            rest = overuse.hard_tired_v22(recent or [], options.rest_after)
            fact_decay = {k[1]: overuse.decay_factor(n, options.rest_after)
                          for k, n in streak_map.items() if k[0] == "fact" and n >= options.rest_after} or None
            claim_decay = {k[1]: overuse.decay_factor(n, options.rest_after)
                           for k, n in streak_map.items() if k[0] == "claim" and n >= options.rest_after} or None
        else:
            rest = frozenset()
    else:
        rest = (overuse.tired(recent or [], options.rest_after)
                if options.policy in REST_POLICIES and not HISTORY_CUE.search(query) else frozenset())
    if canon_held:
        in_context = in_context | {"canon:" + k for k in canon_held}
    # The head's last message is always in the prompt (the host sends the latest message; D13 injects
    # only when it is there), whether or not the plugin could anchor it: it skips messages shorter than
    # 16 characters, so a short first message was recalled as memory of itself (seen in the Phase 9
    # real-host smoke, docs/perf/phase9-packets.md).
    if (last := _head_last(conn, head, upto)) is not None:
        in_context = in_context | {last}
    lexical: list[dict[str, Any]] = []
    keyword: list[dict[str, Any]] = []
    vector: list[dict[str, Any]] = []
    pending: QueryEmbedding | None = None
    cut = 0
    focus = f"{query} {previous_ai}"
    # The turn the packet shows: the message's turn index since packet-v7, as facts have it (ADR 0041).
    by_turn = options.policy in TURN_POLICIES
    if options.policy in SEM_QUERY_POLICIES:
        g.sem_query = (sem_query_for(query, previous_ai, options.policy) if v22 else sem_query(query, previous_ai)) \
            if recorded_sem_query is LIVE else recorded_sem_query
    has_query = bool(_HAS_WORD.search(query))
    if has_query:
        if options.embedder is not None:  # asked for first, answered while the reads below run (ADR 0061)
            text = options.query_prefix + (g.sem_query if g.sem_query is not None else query)
            # A live request takes the embedding its sync asked for (item 7); a replay compiles from its own reads.
            pending = (prefetched.take(options.embedder, options.embed_projection, text) if known_at is None
                       else None)
            if pending is not None:
                g.timings["embed_lead"] = round((time.perf_counter() - pending.started) * 1000, 2)
            else:
                pending = QueryEmbedding(options.embedder, text, options.embed_timeout_ms)
        cut = _cut(conn, head, upto)
        head_ids = _head_ids(conn, head, cut, upto)  # ADR 0052 amendment 1: a short head is looked up by its revisions
        lexical, g.lexical_note = _lexical(conn, head, query, previous_ai, cut, options.threshold,
                                           options.lexical_timeout_ms, upto, head_ids, options.replies_only)
        g.timings["lexical"] = round((time.perf_counter() - started) * 1000, 2)
        if options.lexical_keywords:
            t0 = time.perf_counter()
            kw_words = keywords(query, v22=True) if v22 else (keywords(query, v21=True) if v21 else keywords(query))
            kw_flags = {"v22": True} if v22 else ({"v21": True} if v21 else {})
            keyword, g.keyword_note = _keyword_lexical(conn, head, kw_words, cut,
                                                       options.lexical_timeout_ms,
                                                       upto, particles=options.keyword_particles
                                                       and options.policy in KEYWORD_PARTICLE_POLICIES, head_ids=head_ids,
                                                       replies=options.replies_only, **kw_flags)
            g.timings["keywords"] = round((time.perf_counter() - t0) * 1000, 2)
    # State, facts, threads, the scene and the summaries are read before the excerpts are chosen: none of them depends
    # on the candidates, and the query embedding answers meanwhile (ADR 0061). The excerpts follow, then what the
    # memory mode withheld is taken out of them.
    state_asked = False
    if options.rules_version != "none":
        held = current_state(conn, head, options.rules_version, upto)
        if options.state_changes and options.policy in STATUS_CHANGE_POLICIES:
            # PHASE-43 S4: what the status is now, told as changes; its bar is often stripped from the prompt, so
            # "in context" (judged by the prose) is no reason to leave it out
            told = statechange.tell(state_windows(conn, head, options.rules_version, upto, statechange.CORE_WINDOWS),
                                    frozenset(options.state_pins),
                                    frozenset(asked_keys(query, [r["key"] for r in held],
                                                         options.policy in V21_POLICIES)), by_turn)
            g.state = [StateItem(key=t.key, value=t.value, turn=t.turn, since_previous=t.since_previous) for t in told]
        else:
            g.state = [StateItem(key=r["key"], value=r["value"], turn=r["turn"] if by_turn else r["position"])
                       for r in held if r["host_logical_id"] not in in_context]
        # Sim bots track many characters: state of characters mentioned right now gets the budget first.
        g.state.sort(key=lambda i: ("." in i.key and i.key.split(".", 1)[0] in focus), reverse=True)
        if options.policy in STATE_HISTORY_POLICIES and held and STATE_CHANGE_CUE.search(query):
            # packet-v17: the history of each key the message asks about, first: it asked for it. Changes whose bar
            # is still in the prompt count too: the line is the sequence, which the prompt shows only scattered.
            asked = asked_keys(query, [r["key"] for r in held],
                               options.policy in V21_POLICIES)[:STATE_HISTORY_KEYS]
            if asked:
                state_asked = True
            lines = state_history(conn, head, options.rules_version, upto, keys=asked) if asked else {}
            g.state[:0] = [StateItem(key=k, value=lines[k][-1]["value"], turn=_turn_of(lines[k][-1], by_turn),
                                     history=tuple((_turn_of(e, by_turn), e["value"])
                                                   for e in lines[k][-STATE_HISTORY_MAX:]))
                           for k in asked if lines.get(k)]
            if options.state_changes and options.policy in STATUS_CHANGE_POLICIES:  # a key's history line says its value too
                drawn = {k for k in asked if lines.get(k)}
                g.state = [i for i in g.state if i.history or i.key not in drawn]
    view = precomputed_view
    names_of: dict[int, Any] = {}  # one mapping of name variants per view, whichever path asks first (ADR 0058)
    changes = options.policy in CHANGE_POLICIES and not hist_cue.search(query)  # packet-v12, PHASE-31 Q1/Q2
    selected: list[dict[str, Any]] = []  # the facts offered (facts, <Cast>), for packet-v12's replaced values
    if options.facts_limit > 0 or options.threads_limit > 0:
        if view is None:
            with readonly_memory_view():
                view = memory_view(conn, head, options.extractor_key, upto, known_at, canon_manifest, canon_exact,
                                   options.canon_key, canon_facts,
                                   told=options.policy in TOLD_POLICIES and options.facts_limit > 0,  # PHASE-60 S8
                                   carried=carried)
        g.canon_names, g.canon_facts = view.get("canon_names"), view.get("canon_facts_manifest")
        r = view["resolution"]
        persona = r.persona_names if r else frozenset()
        aliases = _aliases(r, query, previous_ai, options, view, names_of)
        # Who is in the scene, so facts only some of them know are marked (packet-v3, ADR 0034).
        now = _head_turn(conn, head, upto)
        g.cast = _scene_cast(view, r, query, previous_ai, now, aliases, options)
        # packet-v20 (PHASE-60 S8, ADR 0087 item 2): a pinned character is present, before any line is judged private
        if v21:
            _join_pins(g, view, r, query, options, pins, aliases)
        else:
            _join_pins(g, view, r, query, options, pins)
        # packet-v21: how a line is written (feeling detail; no public clause that says a secret), and <Cast> and the gone
        # pins chosen before threads and facts, so the lines they take leave their slots to the next ones
        shown21 = Shown(view.get("secrets") or [], scene.names(g.cast, r, aliases), v22=v22) if v21 and r is not None else None
        claimed: set[Any] = set()
        early_cast: tuple[list[tuple[str, list[Line]]], set[Any]] | None = None
        if v21 and options.policy in CAST_POLICIES and r is not None:
            early_cast = cast_groups(view, g.cast, r, query, options, in_context, aliases,
                                     pins=[p["key"] for p in g.pins], added=g.pin_only, shown_v21=shown21)
            claimed |= early_cast[1]
        if v21 and options.facts_limit > 0 and r is not None:
            claimed |= {f["id"] for f in gone_rows(view, r, now, v21=True)}
        if options.threads_limit > 0:
            picked = relevant_threads(view["threads"], query, previous_ai, in_context,
                                      len(view["threads"]) if rest or v21 else options.threads_limit, persona,
                                      about=options.policy in ABOUT_POLICIES, aliases=aliases, named=g.named)
            if v21:
                picked = [t for t in picked if t["id"] not in claimed]
                picked += persona_threads(view["threads"], r, query, in_context, picked, claimed,
                                          **({"v22": True} if v22 else {}))
            if v22:
                picked = soft_order_threads_v22(picked, streak_map, options.rest_after, g)[:options.threads_limit]
            else:
                picked = (_rested(picked, "thread", rest, g, v21=True) if v21
                          else _rested(picked, "thread", rest, g))[:options.threads_limit]
            g.threads = _moded([_scoped(thread_entry(t, _private(t, g.cast, r, v21), options.policy in HAPPENED_POLICIES), t, v21)
                                for t in picked],
                               view["threads"], g, r, options)
        if options.facts_limit > 0:
            causes = options.policy in CAUSE_POLICIES
            persona_questions = options.policy in PERSONA_QUESTION_POLICIES
            persona_entity = (r.entity("character", "{{user}}") or {}).get("id") if persona_questions and r else None
            question_names = persona_question_names(r) if persona_questions else frozenset()
            persona_added: set[str] = set()  # one cap across narrated facts and attributed claims
            # packet-v9 ranks every candidate once: the configured limit's share is its head (relevant_facts keeps
            # its order and event cap at any limit), and the added slots go to what no one is kept from (ADR 0049).
            grow = options.fill_facts > 0
            claims_limit = max(1, options.facts_limit // 2)
            # How it started (ADR 0056): where the window starts, read only when the message asks.
            first = options.first_cue and bool(FIRST_CUE.search(query))
            # packet-v21: a question about the past without a first cue also reads where the window starts
            history = v21 and not first and options.first_cue and bool(hist_cue.search(query))
            start = _window_start(conn, head, in_context, upto) if first or history else None
            fact_pool, pooled = (fact_pool_v21(view["facts"], query, in_context, start if history else None,
                                               options.history_marks) if v21 else (view["facts"], {}))
            # the label policies rank a risky line after the others before the limits choose (PHASE-34 Q1)
            contradicted = (frozenset(str(c["fact"]) for c in view.get("conflicts") or [] if c.get("fact") is not None)
                            if options.policy in LABEL_POLICIES else None)
            # packet-v20 (PHASE-60 S8): a pinned character's names make its now and standing facts named
            pinned = scene.names({p["key"]: p["name"] for p in g.pins}, r, aliases) if g.pins else frozenset()
            v22_fact_kwargs: dict[str, Any] = ({"ontology": True, "v22": True, "decay": fact_decay} if v22
                                               else ({"ontology": True} if v21 else {}))
            ranked = relevant_facts(fact_pool, query, previous_ai, in_context,
                                    len(view["facts"]) if grow or rest or v21 else options.facts_limit,
                                    options.events_limit, persona, scene.names(g.cast, r, aliases), causes=causes,
                                    first_cue=first, window_start=start, marks=options.history_marks, aliases=aliases,
                                    named=g.named, named_by_words=options.policy in NAMED_POLICIES, risky=contradicted,
                                    keep=((lambda f: bool(_rested([f], "fact", rest, g, v21=True))) if v21
                                          else (lambda f: bool(_rested([f], "fact", rest, g)))) if rest else None,
                                    persona_questions=persona_questions, persona_entity=persona_entity,
                                    persona_query_names=question_names, persona_added=persona_added,
                                    pinned=pinned, pin_named=g.pin_named,
                                    **v22_fact_kwargs)  # packet-v21+: extract-v21's NOW/ASKS (+ v22 cues/decay)
            ranked = [pooled.get(id(f), f) for f in ranked] if pooled else ranked
            # packet-v19 (PHASE-46): a question that names no one and shares no fact's words gets no added fact or
            # claim slots; the configured limits still choose (small talk took 30 facts and 8 claims at 4,000 tokens).
            # A pin names no one in the message (PHASE-60 S8): the facts only a pin named do not count.
            is_unrelated = (options.policy in RELATED_FILL_POLICIES and unrelated_question(
                query, g.named - g.pin_named, view["facts"] + view["claims"]))
            fill_facts = 0 if options.fill_facts and is_unrelated else options.fill_facts
            if options.policy in LABEL_POLICIES:  # before the limits: a risky fact never takes an ordinary one's slot
                ranked = _risky_last(ranked, view, g.named)
            if claimed:  # packet-v21: a fact <Cast> or a gone pin says is not said again; the next one takes its slot
                ranked = [f for f in ranked if f["id"] not in claimed]
            if changes:  # an ended role answers a question about the past, not about now (PHASE-31 Q2); the facts
                # after it take its slot
                def now_or_kept(f: dict[str, Any]) -> bool:
                    return not _ended_role(f) or ended_role_kept(f, view["facts"], query, r, aliases)
                g.ended = sum(1 for f in _grown(ranked[:options.facts_limit], ranked, fill_facts)
                              if not now_or_kept(f))
                ranked = [f for f in ranked if now_or_kept(f)]
            if v22:  # packet-v22 (PHASE-76): pre-cap Fact<->Fact dedup frees slots wasted on near-duplicates
                ranked = dedup_facts_v22(ranked)
            facts = _grown(ranked[:options.facts_limit], ranked, fill_facts)
            if v22 and r is not None and CALLED.search(query):
                # packet-v22: when the question asks how someone addresses someone else, a current positive
                # `addresses` fact that `<Cast>` withheld solely because it is private (known_by subset of scene)
                # AND `relevant_facts` skipped solely because its turn is still `in_context` would otherwise fall
                # through the cracks, leaving older recalled excerpts unchallenged. Surface it safely into `facts`
                # so `entry_v21(..., private=True)` fences it inside `<Private>` (Invariant 7 intact).
                q_flat = " ".join(query.casefold().split())
                has_fp = bool(_FIRST_PERSON_REF_V22.search(query))
                have_ids = {f["id"] for f in facts} | claimed
                extra_addr: list[dict[str, Any]] = []
                for f in view["facts"]:
                    if (f["predicate"] != "addresses" or f.get("polarity") == "negative" or f.get("carried")
                            or f["id"] in have_ids or f.get("host_logical_id") not in in_context
                            or not f.get("object")):
                        continue
                    if not _private(f, g.cast, r, v21):
                        continue
                    if options.narrator and not scene.narrator_knows(f, options.narrator, r):
                        continue
                    subj_ok = any(n in q_flat for n in _side_names(f, "subject", r, aliases))
                    obj_side = _side_names(f, "object", r, aliases)
                    obj_ok = (any(n in q_flat for n in obj_side)
                              or (has_fp and r.is_persona(f.get("object_type"), f.get("object"))))
                    if subj_ok and obj_ok:
                        extra_addr.append(f)
                        have_ids.add(f["id"])
                        g.named.add(str(f["id"]))
                if extra_addr:
                    extra_addr.sort(key=lambda f: f["position"], reverse=True)
                    facts = extra_addr + facts
            if v21:  # packet-v21: a conditioned fact's other slots come with it (PHASE-66 read side)
                facts = with_slot_siblings(facts, view["facts"], in_context, r)
            if v22 and not is_unrelated and r is not None:
                # packet-v22 (PHASE-76): Read-Time 2-Hop entity & cause_links graph expansion (0 DB migrations,
                # strictly non-private/non-secret, appended after 1-hop facts so 1-hop never regresses).
                two_hop = expand_two_hop(view, r, query, in_context, facts, claimed, g, options, aliases,
                                         hard_rest=rest)
                if two_hop:
                    before_count = len(facts)
                    facts = dedup_facts_v22(facts + two_hop)
                    g.two_hop_added = max(0, len(facts) - before_count)
            persona_added.intersection_update(str(f["id"]) for f in facts)
            if changes:
                selected = list(facts)
            # Claims after facts, so the budget serves narration first (ADR 0013).
            claim_pool, pooled = (fact_pool_v21(view["claims"], query, in_context, None, options.history_marks)
                                  if v21 else (view["claims"], {}))
            v22_claim_kwargs: dict[str, Any] = ({"ontology": True, "v22": True, "decay": claim_decay} if v22
                                                else ({"ontology": True} if v21 else {}))
            ranked = relevant_facts(claim_pool, query, previous_ai, in_context,
                                    len(view["claims"]) if grow or rest or v22 else claims_limit, persona=persona,
                                    causes=causes, first_cue=first, window_start=start, marks=options.history_marks,
                                    aliases=aliases, named=g.named, named_by_words=options.policy in NAMED_POLICIES,
                                    risky=contradicted, persona_questions=persona_questions,
                                    persona_entity=persona_entity, persona_query_names=question_names,
                                    persona_added=persona_added, **v22_claim_kwargs)
            ranked = [pooled.get(id(f), f) for f in ranked] if pooled else ranked
            ranked = _rested(ranked, "claim", rest, g, v21=True) if v21 else _rested(ranked, "claim", rest, g)
            if options.policy in LABEL_POLICIES:
                ranked = _risky_last(ranked, view, g.named)
            claims = _grown(ranked[:claims_limit], ranked,
                            max(1, (options.facts_limit + fill_facts) // 2) - claims_limit)
            g.risky = ({str(f["id"]) for f in facts + claims if f.get("disputed_by")}
                       | {str(c["fact"]) for c in view.get("conflicts") or [] if c.get("fact") is not None})
            # How the cast stand with each other takes the budget before threads (ADR 0026).
            before, cause = options.policy in BEFORE_POLICIES, causes
            marks = options.history_marks
            happened = options.policy in HAPPENED_POLICIES  # packet-v20 (PHASE-60 S7)
            if v21 and view.get("disguises"):  # packet-v21: what someone unaware holds toward a guise
                facts = [guise_row(f, view) for f in facts]
            g.lead = _moded([entry_v21(f, _private(f, g.cast, r, v21), before, cause, marks, shown21, happened=happened)
                             for f in facts if f["predicate"] in STANDING],
                            facts, g, r, options)
            if v21:
                g.lead = bundled(g.lead, facts, r)
            g.facts = _moded([entry_v21(f, _private(f, g.cast, r, v21), before, cause, marks, shown21, happened=happened)
                              for f in facts if f["predicate"] not in STANDING]
                             + [claim_v21(c, _private(c, g.cast, r, v21), cause, shown21) for c in claims], facts + claims, g, r,
                             options)
            if v21:
                g.facts = bundled(g.facts, facts, r)
                g.named |= named_cousins(facts, query, r, aliases)
                # what a character believes and what they no longer remember, after the facts and claims (PHASE-66)
                g.facts += belief_lines(g, view, r, query, previous_ai, in_context, options, aliases, rest)
                forgot = forgot_lines(g, view, r, options, in_context, rest, aliases)
                g.lead += [line for line in forgot if line.marks.get("class") == "lead"]
                g.facts += [line for line in forgot if line.marks.get("class") != "lead"]
            # packet-v20 (PHASE-60 S8): who told whom, after the ordinary facts and claims; chosen after them, so it
            # changes neither their selection nor the fill decision
            g.facts += told_lines(g, view, r, query, previous_ai, in_context, options, aliases, rest)
        if options.narrator:
            who = scene.display(r, options.narrator) if r is not None else options.narrator
            g.note = f" The story is told in the first person by {who}: only what they know is listed."
        if options.policy in CAST_POLICIES and r is not None:
            g.cast_lines, used = early_cast if early_cast is not None else cast_groups(
                view, g.cast, r, query, options, in_context, aliases, pins=[p["key"] for p in g.pins], added=g.pin_only)
            if changes:
                selected += [f for f in view["facts"] if f["id"] in used]
            if used:  # a line in <Cast> is not said again in another section
                g.lead = [line for line in g.lead if line.ref.get("assertion") not in used]
                g.facts = [line for line in g.facts if line.ref.get("assertion") not in used]
                g.threads = [line for line in g.threads if line.ref.get("assertion") not in used]
        if options.policy in ENTITY_NOTE_POLICIES and options.facts_limit > 0 and r is not None and view.get("entity_notes"):
            # PHASE-70 (ADR 0096): owner reference notes for mentioned/scene entities and carried items; zero-op without notes
            lead_notes, bg_notes = entity_note_lines(g, view, r, query, previous_ai, aliases,
                                                     **({"v22": True} if v22 else {}))
            if lead_notes:
                g.lead = g.lead + lead_notes
            if bg_notes:
                g.facts = bg_notes + g.facts
        if options.policy in GONE_POLICIES and options.facts_limit > 0 and r is not None:
            # packet-v20 (PHASE-60 S3): a gone character's status, whether or not the message names them; like <Cast>,
            # whether or not its message is in the prompt (the mark is what the prompt lacks)
            pin_gone(g, view, r, now, options, aliases)
        if options.policy in RETURN_GAP_POLICIES and g.cast_lines and r is not None and now is not None:
            # packet-v20 (PHASE-60 S4): a <Cast> character back after a long absence; which turns an extraction serves
            # is read only when some character's appearances leave room for a gap
            loaded = [served_turns]

            def served(t: int) -> bool:
                if loaded[0] is None:
                    loaded[0] = coverage.extraction_state(conn, head, upto, known_at)[0]
                return t in loaded[0]

            g.cast_marks = return_marks(view, r, g.cast, g.cast_lines, now, served, options.policy)
        if options.policy in SETTLED_POLICIES and options.threads_limit > 0:
            # packet-v20 (PHASE-60 S4): threads the story closed lately, outside threads_limit
            g.settled = settled_lines(g, view, r, query, now, rest, options, aliases)
        if options.policy in CARRY_POLICIES and view.get("regression") and r is not None:
            # packet-v20 (PHASE-60 S6): what the named remember of a previous timeline, apart from everything above
            g.regression = regression_lines(g, view, r, query, previous_ai, in_context, options, aliases)
            g.regression_names = tuple(view["carried"]["names"])
    if options.policy in COVERAGE_POLICIES and coverage_info is not None:
        g.note += coverage_note(coverage_info.get("recorded_through_turn"), coverage_info.get("latest_replied_turn"))
    if options.policy in STORY_POLICIES and options.summarize_key and not options.narrator:  # ADR 0043, PHASE-12 Q3
        if view is None and options.extractor_key:  # facts and threads off: the secrets still decide what may be told
            with readonly_memory_view():
                view = memory_view(conn, head, options.extractor_key, upto, known_at, canon_manifest, canon_exact,
                                   options.canon_key, canon_facts, carried=carried)
            g.canon_names, g.canon_facts = view.get("canon_names"), view.get("canon_facts_manifest")
        r = view["resolution"] if view else None
        aliases = _aliases(r, query, previous_ai, options, view, names_of) if view else None
        if view and not g.cast and r is not None:
            g.cast = _scene_cast(view, r, query, previous_ai, _head_turn(conn, head, upto), aliases, options)
            if v21:  # facts and threads off: the summaries' scene (PHASE-60 S8)
                _join_pins(g, view, r, query, options, pins, aliases)
            else:
                _join_pins(g, view, r, query, options, pins)
        g.story = summaries.packet_lines(conn, head, options.summarize_key, view["secrets"] if view else [], query,
                                         in_context, upto, known_at,
                                         scene.names(g.cast, r, aliases) if r is not None else frozenset(),
                                         hidden_entries=g.hidden_entries if options.policy in LABEL_POLICIES else None,
                                         mask_sentences=v22)
        if v22:  # packet-v22 (K45): soft decay demotes stale scene summaries before hard fatigue
            g.story = soft_order_story_v22(g.story, streak_map, options.rest_after, g)
        elif rest:  # a scene summary is supportive and rests as the others do (a review); the story so far never rests
            awake = [line for line in g.story
                     if '<Summary kind="story"' in line.xml or overuse.key(line.kind, line.ref) not in rest]
            g.rested += len(g.story) - len(awake)
            g.story = awake
        if options.policy in CARRY_POLICIES and view and (line := carried_story(
                view, view["secrets"], scene.names(g.cast, r, aliases) if r is not None else frozenset(),
                g.hidden_entries if options.policy in LABEL_POLICIES else None)) is not None:
            g.story.append(line)  # offered last: the first one left out when STORY_SHARE is full; emitted first
    if pending is not None:
        t0 = time.perf_counter()
        try:
            qvec = pending.result()
            g.timings["embed_wait"] = round((time.perf_counter() - t0) * 1000, 2)
            g.timings["embed"] = pending.call_ms  # the embedder's own time, mostly spent during the reads
            t0 = time.perf_counter()
            vector = vector_candidates(conn, head, qvec, options.embed_projection, cut, CANDIDATE_LIMIT,
                                       upto, None if vectors_now else known_at, options.replies_only)
            g.timings["vector"] = round((time.perf_counter() - t0) * 1000, 2)
            g.vector_note = "on"
        except (LLMError, ValueError) as exc:  # fail open to lexical-only
            g.timings["embed_wait"] = round((time.perf_counter() - t0) * 1000, 2)
            g.vector_note = f"fallback: {exc}"[:200]
    g.candidates = fuse(lexical, vector, options.threshold, options.vector_min_sim, keyword, v22=v22)
    g.excluded = [c for c in g.candidates if c["host_logical_id"] in in_context]
    eligible = [c for c in g.candidates if c["host_logical_id"] not in in_context]
    words = ((keywords(query, v22=True) if v22 else (keywords(query, v21=True) if v21 else keywords(query)))
             if options.policy in GROW_POLICIES else [])
    span = options.policy in SPAN_POLICIES  # packet-v11 (ADR 0063)
    numeric = v22 and bool(NUMERIC_QUERY_V22.search(query))
    cue = span and bool((WHY_V22 if v22 else WHY).search(query) or CONTENTS.search(query))  # a why or contents question (PHASE-27 Q2)
    # Q1b: the keywords anchor is the question's keywords alone, or the question itself when it has none (the
    # prototype's rule: never the previous reply); every other case anchors on the question and the previous reply
    anchor = (" ".join(words) or query) if span and options.excerpt_anchor == "keywords" else focus
    tie = one_char_words(query) if options.policy in CHANGE_POLICIES else ()  # packet-v12, PHASE-31 Q3
    nouns: tuple[str, ...] = ()  # packet-v15: the question's one-syllable nouns (PHASE-35 Q3)
    if options.policy in ANCHOR_POLICIES:  # packet-v15: the anchor is what the question asks, not when (PHASE-35)
        words, tie = anchor_words(query, words, tie)
        nouns = tuple(w for w in tie if len(w) == 1 and w != "첫")
        anchor = (" ".join(words) or query) if span and options.excerpt_anchor == "keywords" else focus
    if known_at is None and options.reranker is not None:
        t0 = time.perf_counter()
        fact_idxs = _rerankable_fact_indices(g.facts, g) if v22 else []
        should_rerank = has_query and (bool(eligible) or len(fact_idxs) >= 2)
        if should_rerank:
            # Phase 73 W0-2: clamp rerank timeout to remaining client budget (with 150 ms reserve for packet compile
            # + trace write) so a slow reranker fails open to fused order instead of tripping the plugin deadline.
            rerank_timeout_s: float | None = None
            skip_rerank = False
            if deadline_at is not None:
                rem_ms = (deadline_at - t0) * 1000.0 - 150.0
                if rem_ms < 50.0:
                    skip_rerank = True
                    g.rerank_note = "skipped_budget"
                else:
                    rerank_timeout_s = min(options.reranker.timeout_ms, rem_ms) / 1000.0
            if not skip_rerank:
                rerank.clear_last_outcome()
                if v22:
                    # packet-v22 (PHASE-76): single-RTT unified cross-type rerank combining anchor-aligned excerpts
                    # and ordinary supportive facts/claims within MAX_CANDIDATES (30).
                    if eligible and fact_idxs:
                        ex_cap = min(len(eligible), max(EXCERPT_RERANK_SLICE, rerank.MAX_CANDIDATES - len(fact_idxs)))
                        fa_cap = min(len(fact_idxs), rerank.MAX_CANDIDATES - ex_cap)
                    else:
                        ex_cap = min(len(eligible), rerank.MAX_CANDIDATES)
                        fa_cap = min(len(fact_idxs), rerank.MAX_CANDIDATES - ex_cap)
                    top = eligible[:ex_cap]
                    sel_facts = fact_idxs[:fa_cap]
                    docs = ([rerank_doc_v22(c, anchor, words, tie, nouns, numeric=numeric) for c in top]
                            + [g.facts[i].text[:rerank.MAX_DOC_CHARS] for i in sel_facts])
                    scores = rerank.score(options.reranker, g.sem_query or query, docs, timeout_s=rerank_timeout_s)
                    if scores is not None:
                        ex_scores = scores[:len(top)]
                        fa_scores = scores[len(top):]
                        if top:
                            for c, s in zip(top, ex_scores):
                                c["rerank"] = float(s)
                            eligible = rerank.reorder(top, ex_scores) + eligible[ex_cap:]
                            it = iter(eligible)
                            g.candidates = [c if c["host_logical_id"] in in_context else next(it) for c in g.candidates]
                        if sel_facts:
                            g.rerank_items = {str(g.facts[i].ref["assertion"]): float(s)
                                              for i, s in zip(sel_facts, fa_scores)}
                            _apply_fact_rerank(g.facts, sel_facts, fa_scores)
                        g.rerank_used = True
                else:
                    top = eligible[:rerank.MAX_CANDIDATES]
                    docs = [rerank_doc(c) if v21 else c["clean"][:rerank.MAX_DOC_CHARS] for c in top]
                    # packet-v21: the text the query was embedded with (a short message with the reply's tail, ADR 0084)
                    scores = rerank.score(options.reranker, (g.sem_query or query) if v21 else query, docs,
                                          timeout_s=rerank_timeout_s)
                    if scores is not None:
                        for c, s in zip(top, scores):
                            c["rerank"] = float(s)
                        eligible = rerank.reorder(top, scores) + eligible[rerank.MAX_CANDIDATES:]
                        it = iter(eligible)
                        g.candidates = [c if c["host_logical_id"] in in_context else next(it) for c in g.candidates]
                        g.rerank_used = True
                out = rerank.last_outcome()
                g.rerank_note = out["mode"] if out else ("on" if g.rerank_used else "error")
        g.timings["rerank"] = round((time.perf_counter() - t0) * 1000, 2)
    elif rerank_scores or (v22 and rerank_item_scores):
        # Replay (ADR 0084 item 5 / PHASE-76): never calls a reranker; reapplies recorded scores offline.
        if rerank_scores:
            scored = [c for c in eligible if str(c["id"]) in rerank_scores]
            if scored:
                scores = [float(rerank_scores[str(c["id"])]) for c in scored]
                for c, s in zip(scored, scores):
                    c["rerank"] = s
                unscored = [c for c in eligible if str(c["id"]) not in rerank_scores]
                eligible = rerank.reorder(scored, scores) + unscored
                it = iter(eligible)
                g.candidates = [c if c["host_logical_id"] in in_context else next(it) for c in g.candidates]
                g.rerank_used = True
        if v22 and rerank_item_scores:
            sel_facts = [i for i in _rerankable_fact_indices(g.facts, g)
                         if str(g.facts[i].ref.get("assertion")) in rerank_item_scores]
            if sel_facts:
                fa_scores = [float(rerank_item_scores[str(g.facts[i].ref["assertion"])]) for i in sel_facts]
                g.rerank_items = {str(g.facts[i].ref["assertion"]): s for i, s in zip(sel_facts, fa_scores)}
                _apply_fact_rerank(g.facts, sel_facts, fa_scores)
                g.rerank_used = True
    stale = _replaced_judge(view, selected, query, previous_ai, options, names_of) if changes and view is not None else None
    scan_slots = stale is not None or options.policy in UNEXTRACTED_POLICIES
    if not scan_slots:  # older policies keep the original top-k cut
        eligible = eligible[: options.top_k]
    # packet-v13 (PHASE-33 Q5): a turn this generation has not extracted yet (a first sight still catching up) has no
    # fact to restate, so its excerpt is raw evidence; one such excerpt may take one more slot than top_k,
    # even before there are facts to build a stale-value judge, or when a history question disables that judge.
    unextracted = (_unextracted(conn, head, [c["id"] for c in eligible], options.extractor_key, known_at)
                   if options.policy in UNEXTRACTED_POLICIES and options.extractor_key and eligible else set())
    def resting(c: dict[str, Any]) -> bool:  # a tired excerpt is left out while it rests (PHASE-34 Q3) ...
        return bool(rest) and ("excerpt", str(c["id"])) in rest and str(c["id"]) not in g.named \
            and not (c.get("user_score") or c.get("keyword_score"))  # ... unless the question's words found it
    if v22 and streak_map and not g.rerank_used:
        # packet-v22 (K45): demote soft-decayed supportive excerpts behind fresh excerpts rather than hard-banning
        cap = options.rest_after + overuse.HARD_FATIGUE_EXTRA

        def _ex_key(pair: tuple[int, dict[str, Any]]) -> tuple[int, float, int]:
            idx, c = pair
            wh = bool(c.get("user_score") or c.get("keyword_score"))
            st = 0 if (wh or str(c["id"]) in g.named) else streak_map.get(("excerpt", str(c["id"])), 0)
            if st < options.rest_after or st >= cap:
                return (0, 0.0, idx)
            return (1, -(float(c["rrf"]) * overuse.decay_factor(st, options.rest_after)), idx)

        eligible = [c for _, c in sorted(enumerate(eligible), key=_ex_key)]
    if v22:
        rrf_floor, sim_floor = excerpt_floor_v22(eligible, resting) if options.policy in REST_POLICIES else (0.0, 0.0)
        floor = rrf_floor
        reranked_ok = reranked_above_v22(eligible) if g.rerank_used else frozenset()
    else:
        sim_floor = 0.0
        floor = (EXCERPT_FLOOR * max((float(c["rrf"]) for c in eligible if not resting(c)), default=0.0)
                 if options.policy in REST_POLICIES else 0.0)
        # packet-v21: once the reranker ordered the candidates, its own order decides what clears the bar, not the fused
        # score it replaced: its first never falls under it, nor one it scored at least EXCERPT_FLOOR of its best
        reranked_ok = reranked_above(eligible) if v21 and g.rerank_used else frozenset()
    for c in eligible:
        # A resting excerpt is offered marked, outside the count: the compiler places it only when it holds the reserved
        # first place, which is known only after its repeat check and the filters below (a review's follow-up)
        tired = resting(c)
        # the activation threshold (PHASE-34 Q4) is the compiler's too, at the reserved place's stage (third review)
        word_hit = bool(c.get("user_score") or c.get("keyword_score"))
        if v22:
            if g.rerank_used and "rerank" in c:
                low = not word_hit and str(c["id"]) not in reranked_ok
            else:
                sim_low = (c.get("sim") is not None and sim_floor > 0
                           and float(c["sim"]) < max(options.vector_min_sim, sim_floor))
                low = (bool(floor) and not word_hit and str(c["id"]) not in reranked_ok
                       and (float(c["rrf"]) < floor or sim_low))
        else:
            low = (bool(floor) and float(c["rrf"]) < floor and not word_hit and str(c["id"]) not in reranked_ok)
        awake = [e for e in g.ranked if not e.resting and not e.below_floor]
        if scan_slots and len(awake) >= options.top_k + bool(unextracted):
            break
        if scan_slots and not (tired or low) and len(awake) == options.top_k and str(c["id"]) not in unextracted:
            continue  # the one more slot is for an unextracted turn only
        # a lexical or keyword hit is the whole message; a vector-only hit is its chunk; under packet-v11 a word hit
        # whose vector similarity meets the bar excerpts within its chunk too: the chunk is the part of the message
        # the question is about, the words only say the message is relevant (PHASE-27 Q1)
        in_chunk = not word_hit or (span and c.get("sim") is not None and c["sim"] >= options.vector_min_sim
                                    and c.get("text_end") is not None)
        clean = c["clean"][c["text_start"]:c["text_end"]] if in_chunk else c["clean"]
        if (in_chunk and word_hit and nouns
                and anchor_rank(c["clean"], nouns, words, v22=v22) > anchor_rank(clean, nouns, words, v22=v22)):
            clean = c["clean"]  # packet-v15: the whole message says more of what the question names (PHASE-35 Q3)
        if cue:  # packet-v11: by whole sentences up to CUE_GROW_CHARS, no sentence cap (PHASE-27 Q2)
            text, short = grown_excerpt(clean, anchor, words, min(options.excerpt_chars, CUE_GROW_CHARS),
                                        max_sentences=None, tie_words=tie, v22=v22, numeric=numeric)
        elif options.policy in GROW_POLICIES:  # packet-v10: grown to its length from the best sentence (ADR 0053)
            text, short = grown_excerpt(clean, anchor, words, options.excerpt_chars, tie_words=tie,
                                        v22=v22, numeric=numeric)
        else:
            text = excerpt(clean, focus, max_chars=options.excerpt_chars)
            short = excerpt(clean, focus, window=1, max_chars=options.excerpt_chars)
        item = Excerpt(turn=c["turn"] if by_turn else c["position"],
                       speaker=c["name"] or ("user" if c["role"] == "user" else "character"),
                       text=text, score=float(c["rrf"]), revision_id=str(c["id"]), short=short,
                       position=c["position"], unextracted=str(c["id"]) in unextracted, resting=tired,
                       below_floor=low)
        if stale is not None:  # packet-v12 (PHASE-31 Q1): no form of an excerpt says only a replaced value
            if stale(item.text, item.turn):
                g.replaced += 1
                continue
            if item.short and stale(item.short, item.turn):  # its sentence alone would: placed whole or not at all
                item = dataclasses.replace(item, short="", cut_ok=False)
            elif stale(item.text, item.turn, ignore_now=True):  # a cut could keep the old value and lose the new
                item = dataclasses.replace(item, cut_ok=False)
        g.ranked.append(item)
    asks_words = (quotes.asks_for_words(query, v22=True) if v22
                  else (quotes.asks_for_words(query, v21=True) if v21 else quotes.asks_for_words(query)))
    if options.policy in QUOTE_POLICIES and has_query and asks_words:
        # The forensic path (PHASE-33, ADR 0067): the words said, from the messages recall found and the turns a turn
        # number names; placed before the excerpts, never cut. The filters below apply to them as to any excerpt.
        t0 = time.perf_counter()
        g.path = "forensic"
        resolution = (view or {}).get("resolution")
        names = quotes.character_names(resolution.entities()) if resolution is not None else {}
        if v22 and resolution is not None and view is not None:
            # packet-v22 (PHASE-76): let unique title aliases and name variants identify quote speakers too
            for t_key, display in title_aliases_v22(view, resolution).items():
                names.setdefault(t_key, display)
            q_aliases = _aliases(resolution, query, previous_ai, options, view, names_of)
            if q_aliases:
                var_owners: dict[str, set[str]] = {}
                for e in resolution.entities():
                    if e.get("type") != "character" or not e.get("name"):
                        continue
                    for n in [e["name"], *(e.get("names") or [])]:
                        for v in q_aliases.get(norm(n), ()):
                            if len(v) >= 2:
                                var_owners.setdefault(v, set()).add(e["name"])
                for v, owners in var_owners.items():
                    if len(owners) == 1:
                        names.setdefault(v, next(iter(owners)))
        first = bool(quotes.FIRST_QUOTE.search(query)) and quotes.named_turn(query) is None
        found = [c for c in g.candidates if c["host_logical_id"] not in in_context][:quotes.CANDIDATES]
        extra: list[dict[str, Any]] = []
        if (named := quotes.named_turn(query)) is not None:
            extra = _turn_messages(conn, head, named - quotes.TURN_SPAN, named + quotes.TURN_SPAN, upto, cut,
                                   options.replies_only)
        met = None
        if first:  # how it started: the opening, and the turns where everyone the question names had appeared
            asked, others = quotes.named(query, names)
            met = _first_met(conn, head, [[k for k, d in names.items() if d == who] for who in asked | others], upto,
                             cut, options.replies_only)
            if met == 0:
                met = None  # all there from the opening: no meeting to anchor on, the earliness bonus decides
            extra = _turn_messages(conn, head, 0, quotes.TURN_SPAN, upto, cut, options.replies_only)
            if met is not None:
                extra += _turn_messages(conn, head, met, met + quotes.TURN_SPAN, upto, cut, options.replies_only)
        searched, rarity, g.quote_note = _quote_messages(conn, head, quotes.query_words(query, v21=v21, v22=v22),
                                                         upto, cut, options.replies_only,
                                                         **({"v22": True, "first": first} if v22 else {}))
        seen = {str(c["id"]) for c in found}
        g.quote_only = {str(c["id"]) for c in extra + searched} - {str(c["id"]) for c in g.candidates}
        for c in extra + searched:
            if c["host_logical_id"] not in in_context and str(c["id"]) not in seen:
                found.append(c)
                seen.add(str(c["id"]))
        known = (_quote_speakers(conn, [c["id"] for c in found], options.extractor_key, known_at, any_generation=True)
                 if v21 else _quote_speakers(conn, [c["id"] for c in found], options.extractor_key, known_at))  # PHASE-45 S3
        me = (next((e for e in resolution.entities() if e.get("persona") and e.get("name")), None)
              if resolution is not None else None)
        if known and me is not None:  # the speaker rule writes the persona's lines as "{{user}}"
            names = {norm(PERSONA): me["name"], **names}
        picked = quotes.pick(found, query, names, _last_position(conn, head, upto), first, rarity, met, known,
                             **({"v22": True, "persona_name": me["name"] if me else None} if v22
                                else ({"v21": True} if v21 else {})))
        g.quotes = len(picked)
        if v22 and picked:
            quoted_ids = {q.revision_id for q in picked}
            g.ranked = [e for e in g.ranked if e.quote or e.revision_id not in quoted_ids]
        g.ranked = [Excerpt(turn=q.turn if by_turn else q.position, speaker=q.speaker or "", text=q.text,
                            score=q.score, revision_id=q.revision_id, position=q.position, cut_ok=False, quote=True)
                    for q in picked] + g.ranked
        g.timings["quote_route"] = round((time.perf_counter() - t0) * 1000, 2)  # ms; `quotes` is the count placed
    if v22:
        g.intent = classify_intent(
            query,
            forensic=(g.path == "forensic"),
            state_asked=state_asked,
            history_cue=bool(hist_cue.search(query)),
            why_cue=bool(WHY_V22.search(query)),
        )
    if g.withheld_lines:
        # An excerpt that says what the mode withheld would give it back word for word.
        kept = []
        for e in g.ranked:
            if not any(spans.reuse(line.content, e.text) >= REPEATS for line in g.withheld_lines):
                kept.append(e)
            elif options.policy in LABEL_POLICIES:
                g.hidden_entries.append(hidden_entry("quote" if e.quote else "excerpt",
                                                     {"revision": e.revision_id}, e.turn, "mode_withheld"))
        g.withheld += len(g.ranked) - len(kept)
        g.ranked = kept
    # The keyword route adds no raw text that repeats a secret still kept from someone (ADR 0052, owner 2026-09-30):
    # an excerpt only it found is left out when it does, so it places no secret the other routes would not. The same
    # test as a summary's (PHASE-12 Q3), stricter when someone it is kept from is in the scene.
    # The same for a quote from a message only the quote route found (the named turn's, its own search): raw text no
    # other route would place (ADR 0067).
    keyword_only = {str(c["id"]) for c in g.candidates if _keyword_only(c, options)} | g.quote_only
    if keyword_only and any(e.revision_id in keyword_only for e in g.ranked) and options.extractor_key:
        if view is None:
            with readonly_memory_view():
                view = memory_view(conn, head, options.extractor_key, upto, known_at, canon_manifest, canon_exact,
                                   options.canon_key, canon_facts, carried=carried)
        r = view["resolution"]
        aliases = _aliases(r, query, previous_ai, options, view, names_of)
        cast = g.cast
        if not cast and r is not None:  # facts, threads and summaries off: the scene still sets the bar
            cast = _scene_cast(view, r, query, previous_ai, _head_turn(conn, head, upto), aliases, options)
        present = scene.names(cast, r, aliases) if r is not None else frozenset()
        kept = []
        for e in g.ranked:
            if e.revision_id not in keyword_only:
                kept.append(e)
            elif not any(summaries.leaks(form, view["secrets"], present) for form in (e.text, e.short) if form):
                kept.append(dataclasses.replace(e, cut_ok=False))  # the forms checked are the only ones placed
            elif v22 and not options.strict and not options.narrator:
                # packet-v22 (K30): when a 600-char quote/excerpt window swallows an unrelated secret sentence
                # several sentences away, try sentence-level masking (`summaries.mask_leaks`) and re-verify
                # whole-string `summaries.leaks(...) == []` (Invariant 7). If nothing safe (or no quote) survives,
                # hard-withhold exactly as before.
                mt, _ = summaries.mask_leaks(e.text, view["secrets"], present)
                ms = summaries.mask_leaks(e.short, view["secrets"], present)[0] if e.short else ""
                forms_ok = (bool(mt) and len(mt) >= 12
                            and (not e.quote or bool(quotes.QUOTE_V21.search(mt)))
                            and not summaries.leaks(mt, view["secrets"], present)
                            and (not ms or not summaries.leaks(ms, view["secrets"], present)))
                if forms_ok:
                    kept.append(dataclasses.replace(e, text=mt, short=ms, cut_ok=False))
                elif options.policy in LABEL_POLICIES:
                    g.hidden_entries.append(hidden_entry("quote" if e.quote else "excerpt",
                                                         {"revision": e.revision_id}, e.turn, "secret_gate"))
            elif options.policy in LABEL_POLICIES:
                g.hidden_entries.append(hidden_entry("quote" if e.quote else "excerpt",
                                                     {"revision": e.revision_id}, e.turn, "secret_gate"))
        g.quote_withheld = sum(e.quote for e in g.ranked) - sum(e.quote for e in kept)
        g.keyword_withheld = len(g.ranked) - len(kept) - g.quote_withheld
        g.ranked = kept
    if v21 and (g.ranked or g.state) and options.extractor_key:
        if view is None:
            with readonly_memory_view():
                view = memory_view(conn, head, options.extractor_key, upto, known_at, canon_manifest, canon_exact,
                                   options.canon_key, canon_facts, carried=carried)
        if view["secrets"]:
            r = view["resolution"]
            aliases = _aliases(r, query, previous_ai, options, view, names_of)
            cast = g.cast
            if not cast and r is not None:
                cast = _scene_cast(view, r, query, previous_ai, _head_turn(conn, head, upto), aliases, options)
            present = scene.names(cast, r, aliases) if r is not None else frozenset()
            gate_excerpts_v21(g, view["secrets"], present, keyword_only, options)
            gate_state_v21(g, view["secrets"], present, options)
    if (options.policy in SOURCE_CLOCK_POLICIES and options.source_clock and source_time.CUE.search(query)
            and options.rules_version != "none" and g.ranked and not options.strict and not options.narrator):
        started_clock = time.perf_counter()
        clocks = source_time.read(conn, head, options.rules_version,
                                  list(dict.fromkeys(e.revision_id for e in g.ranked)), upto, cut)
        if clocks and options.extractor_key:
            if view is None:
                with readonly_memory_view():
                    view = memory_view(conn, head, options.extractor_key, upto, known_at, canon_manifest, canon_exact,
                                       options.canon_key, canon_facts, carried=carried)
            # A clock is additional text from the source. Conservatively withhold any known secret overlap,
            # including a fabricated parser value, regardless of which characters are in this scene.
            protected = frozenset(norm(n) for secret in view["secrets"] for n in secret.get("open", ()))
            clocks = {rid: clock for rid, clock in clocks.items()
                      if not any(summaries.leaks(value, view["secrets"], protected)
                                 for _, value, _ in clock.fields)}
        g.source_clocks = clocks
        g.timings["source_clock"] = round((time.perf_counter() - started_clock) * 1000, 2)
    if view is not None:
        g.secrets = view["secrets"]
    return g
