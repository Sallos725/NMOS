"""Hybrid retrieval pipeline: lexical, keyword/particle, vector, forensic quote, and packet assembly.

Decomposed into a 6-layer acyclic sub-package in Phase 74 (W2-5) while preserving 100% of
the legacy `nmos_sidecar.retrieval` public/private symbol surface and transparent monkeypatch
propagation across submodules."""

from __future__ import annotations

import sys
import time
import types
from typing import Any

from .. import (
    absence,
    carry,
    coverage,
    generations,
    mentions,
    normtext,
    overuse,
    quotes,
    rerank,
    scene,
    source_time,
    spans,
    statechange,
    summaries,
    variants,
)
from ..facts import FUNCTION_SYLLABLES, memory_view, relevant_facts
from ..keywords import keywords, particle_lookup
from ..vectors import vector_candidates

from . import embedding as _mod_embedding
from . import options as _mod_options
from . import casting as _mod_casting
from . import lexical as _mod_lexical
from . import forensic as _mod_forensic
from . import gating as _mod_gating
from . import stale as _mod_stale
from . import cast_section as _mod_cast_section
from . import epistemic as _mod_epistemic
from . import graph as _mod_graph
from . import pipeline as _mod_pipeline
from . import runner as _mod_runner

from .embedding import (
    EMBED_CALL_FACTOR,
    PREFETCH_CALL_MIN_MS,
    PREFETCH_TTL_S,
    Prefetched,
    QUERY_EMBED_MAX_INFLIGHT,
    QWEN3_QUERY_INSTRUCTION,
    QueryEmbedding,
    SEM_QUERY_ELLIPSIS_MAX_CHARS,
    SEM_QUERY_MAX_CHARS,
    SEM_QUERY_REPLY_TAIL,
    _QUERY_EMBED_SLOTS,
    needs_sem_query,
    prefetched,
    query_prefix,
    sem_query,
    sem_query_for,
)
from .options import (
    CANDIDATE_LIMIT,
    CAST_GOALS,
    CAST_ITEMS,
    CAST_MAX,
    CAST_PREDICATES,
    GONE_MAX,
    Gathered,
    PIN_EXTRA,
    RECORDED,
    REGRESSION_MAX,
    RELATIONAL_INTENT_CUE,
    RecallOptions,
    STATE_CHANGE_CUE,
    STATUS_WORDS,
    Shown,
    TOLD_MAX,
    _QUOTED,
    _grown,
    _turn_of,
    asked_keys,
    below_floor,
    classify_intent,
    compile_gathered,
    filled,
    recorded_options,
    rested,
    unrelated_question,
)
from .casting import (
    CAST_TURNS_V21,
    ENTITY_NOTES_MAX,
    PERSONA_THREAD_KINDS,
    TITLE_MAX_CHARS,
    TITLE_STOP_WORDS_V22,
    _aliases,
    _join_pins,
    _scene_cast,
    _side,
    _side_names,
    _thread_marks,
    _with_titles,
    entity_note_lines,
    persona_question_names,
    persona_threads,
    pinned_characters,
    recorded_pins,
    subject_names,
    title_aliases,
    title_aliases_v22,
)
from .lexical import (
    AI_TIEBREAK_WEIGHT,
    BROAD_LIMIT,
    HEAD_FIRST_CHARS,
    HEAD_FIRST_MAX,
    KEYWORD_SLICE_MS,
    KEYWORD_THRESHOLD,
    PARTICLE_PREFILTER,
    REPLIES_ONLY,
    RERANK_DOC_PAD,
    RRF_K,
    SINGLE_ROUTE_PEAK_RRF,
    _HIT_WHERE,
    _MATCHES,
    _MATCHES_HEAD,
    _PARTICLE_MATCHES,
    _RESTORED,
    _apply,
    _cut,
    _head_first,
    _head_ids,
    _head_last,
    _head_turn,
    _keyword_lexical,
    _keyword_only,
    _last_position,
    _lexical,
    _lexical_candidates,
    _lexical_matches,
    _matches_params,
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
from .forensic import (
    _QUOTE_MARKS,
    _QUOTE_MARKS_V22,
    _first_met,
    _quote_messages,
    _quote_speakers,
    _quote_speakers_any,
    _turn_messages,
)
from .gating import (
    COUSINS,
    CUT_RISK,
    FEELING_INTENSITY,
    FEELING_VALENCE,
    GUISE_MARK,
    PUBLIC_EXCEPT_MARK,
    STATE_GATE_LETTERS,
    TEMPORAL_CUE_V21,
    _leak_margin,
    _letters,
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
    feeling_inline,
    gate_excerpts_v21,
    gate_state_v21,
    guise_marked,
    guise_row,
    named_cousins,
    present_leaks,
    public_except,
    quiet_feeling,
    slot_key,
    slot_siblings,
    soft_order_story_v22,
    soft_order_threads_v22,
    with_slot_siblings,
)
from .stale import (
    CALLED,
    MARKED,
    PLACE_MARKS,
    WHERE,
    _ended_role,
    _flat,
    _has,
    _replaced_judge,
    _said,
    _value_marks,
    asks_about_old,
    ended_role_kept,
    named_facts,
    replaced_marks,
    replaced_values,
    states_marked,
    states_replaced,
)
from .cast_section import (
    CAST_ONTOLOGY,
    CAST_PEERS,
    CAST_PREDICATES_V21,
    PERSONA_CAST_PREDICATES,
    PRESENCE_PREDICATES,
    _extra,
    _gone_status,
    appearances,
    cast_facts,
    cast_facts_v21,
    cast_groups,
    closing_marks,
    gone_lines,
    gone_rows,
    persona_cast_facts,
    pin_gone,
    presence_rows,
    return_marks,
    says_gone,
    settled_lines,
    told_lines,
)
from .epistemic import (
    BELIEFS_MAX,
    FORGOT_MAX,
    belief_line,
    belief_lines,
    carried_story,
    carry_record,
    forgot_lines,
    read_carry,
    regression_lines,
)
from .graph import (
    BRIDGE_PREDICATES,
    TWO_HOP_CAUSE_SCORE,
    TWO_HOP_ENTITY_SCORE,
    TWO_HOP_ENTITY_SEEDS_MAX,
    TWO_HOP_MAX,
    expand_two_hop,
)
from .pipeline import (
    EXCERPT_RERANK_SLICE,
    gather,
)
from .runner import (
    NULL_COVERAGE,
    _log,
    retrieve,
)

_SUBMODULES = (
    _mod_embedding,
    _mod_options,
    _mod_casting,
    _mod_lexical,
    _mod_forensic,
    _mod_gating,
    _mod_stale,
    _mod_cast_section,
    _mod_epistemic,
    _mod_graph,
    _mod_pipeline,
    _mod_runner,
)
_SUBMODULE_NAMES = (
    frozenset({'runner', 'casting', 'options', 'lexical', 'cast_section', 'gating', 'embedding', 'epistemic',
               'forensic', 'stale', 'graph', 'pipeline'})
    | frozenset({f'_mod_{s}' for s in ['embedding', 'options', 'casting', 'lexical', 'forensic', 'gating',
                                       'stale', 'cast_section', 'epistemic', 'graph', 'pipeline', 'runner']})
)


class _RetrievalModule(types.ModuleType):
    """Propagate monkeypatch/setattr updates on `nmos_sidecar.retrieval` into all submodules."""

    def __setattr__(self, name: str, value: Any) -> None:
        super().__setattr__(name, value)
        if name.startswith("__") or name in _SUBMODULE_NAMES:
            return
        for mod in _SUBMODULES:
            if name in mod.__dict__:
                setattr(mod, name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        if name.startswith("__") or name in _SUBMODULE_NAMES:
            return
        for mod in _SUBMODULES:
            if name in mod.__dict__:
                delattr(mod, name)


sys.modules[__name__].__class__ = _RetrievalModule
