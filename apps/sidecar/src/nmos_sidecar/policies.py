"""Declarative packet policy capability registry (Phase 74 W2-5).

Single source of truth for every packet policy (`packet-v0`..`packet-v22`). All legacy
`*_POLICIES` frozensets, `POLICIES`, `NON_ASCII`, and `_V8` are derived directly from
`POLICY_SPECS` and re-exported by `nmos_sidecar.packet` with zero behavior change.

Pure stdlib leaf module: must never import `normtext`, `facts`, `retrieval`, or `api`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class PolicySpec:
    """Immutable capability flags for one packet compiler policy."""

    name: str
    version: int
    reserving: bool = False
    non_ascii: float = 1.5
    private: bool = False
    fold: bool = False
    about: bool = False
    before: bool = False
    cause: bool = False
    turn: bool = False
    story: bool = False
    cast: bool = False
    fill: bool = False
    grow: bool = False
    span: bool = False
    change: bool = False
    quote: bool = False
    unextracted: bool = False
    label: bool = False
    rest: bool = False
    anchor: bool = False
    named: bool = False
    state_history: bool = False
    persona_question: bool = False
    status_change: bool = False
    source_clock: bool = False
    keyword_particle: bool = False
    related_fill: bool = False
    coverage: bool = False
    gone: bool = False
    return_gap: bool = False
    settled: bool = False
    pin: bool = False
    sem_query: bool = False
    happened: bool = False
    told: bool = False
    carry: bool = False
    entity_note: bool = False
    v21: bool = False
    v22: bool = False


def _build_specs() -> tuple[PolicySpec, ...]:
    """Construct the monotonic policy chain from `packet-v0` through `packet-v22`."""
    deltas: tuple[tuple[int, dict[str, object]], ...] = (
        (0, {}),
        (1, {"reserving": True}),
        (2, {"non_ascii": 1.2}),
        (3, {"private": True}),
        (4, {"fold": True, "about": True}),
        (5, {"before": True}),
        (6, {"cause": True}),
        (7, {"turn": True}),
        (8, {"story": True, "cast": True}),
        (9, {"fill": True}),
        (10, {"grow": True}),
        (11, {"span": True}),
        (12, {"change": True}),
        (13, {"quote": True, "unextracted": True}),
        (14, {"label": True, "rest": True}),
        (15, {"anchor": True}),
        (16, {"named": True}),
        (17, {"state_history": True}),
        (18, {"persona_question": True, "status_change": True, "source_clock": True, "keyword_particle": True}),
        (19, {"related_fill": True}),
        (20, {
            "coverage": True, "gone": True, "return_gap": True, "settled": True,
            "pin": True, "sem_query": True, "happened": True, "told": True,
            "carry": True, "entity_note": True,
        }),
        (21, {"v21": True}),
        (22, {"v22": True}),
    )
    out: list[PolicySpec] = []
    cur = PolicySpec(name="packet-v0", version=0)
    for ver, changes in deltas:
        cur = replace(cur, name=f"packet-v{ver}", version=ver, **changes)  # type: ignore[arg-type]
        out.append(cur)
    return tuple(out)


_SPECS: tuple[PolicySpec, ...] = _build_specs()
POLICY_SPECS: Mapping[str, PolicySpec] = MappingProxyType({s.name: s for s in _SPECS})
_FALLBACK_SPEC = PolicySpec(name="", version=-1, reserving=True, non_ascii=1.5)


def policy_spec(policy: str) -> PolicySpec:
    """Return the immutable `PolicySpec` for `policy` (safe conservative fallback if unregistered)."""
    return POLICY_SPECS.get(policy, _FALLBACK_SPEC)


def _with_flag(attr: str) -> frozenset[str]:
    return frozenset(s.name for s in _SPECS if getattr(s, attr))


POLICIES: tuple[str, ...] = tuple(s.name for s in _SPECS)
DEFAULT_POLICY = "packet-v22"  # PHASE-76 (2026-11-30, zero-call 3-round replay gate; previous: packet-v19)
NON_ASCII: dict[str, float] = {s.name: s.non_ascii for s in _SPECS}  # estimated tokens per non-ASCII char
_V8: tuple[str, ...] = tuple(s.name for s in _SPECS if s.version >= 8)  # packet-v8 and what builds on it

PRIVATE_POLICIES = _with_flag("private")
FOLD_POLICIES = _with_flag("fold")
ABOUT_POLICIES = _with_flag("about")  # promises the message is about first (ADR 0019 am. 1)
BEFORE_POLICIES = _with_flag("before")  # standing facts name what they replaced (ADR 0038)
CAUSE_POLICIES = _with_flag("cause")  # facts and claims carry the cause the story states (ADR 0040)
TURN_POLICIES = _with_flag("turn")  # excerpts and state carry their message's turn index (ADR 0041)
STORY_POLICIES = _with_flag("story")  # summaries in a <Story> section (ADR 0043)
CAST_POLICIES = _with_flag("cast")  # each scene character's state in a <Cast> section (ADR 0043)
FILL_POLICIES = _with_flag("fill")  # recall grows with the budget (ADR 0049)
GROW_POLICIES = _with_flag("grow")  # an excerpt grows to its length from its best sentence (ADR 0053)
SPAN_POLICIES = _with_flag("span")  # a word hit with a qualifying vector excerpts within its chunk (ADR 0063)
CHANGE_POLICIES = _with_flag("change")  # replaced values, ended roles, the one-character tie-break (PHASE-31)
QUOTE_POLICIES = _with_flag("quote")  # the forensic path's <Quote> lines (PHASE-33, ADR 0067)
UNEXTRACTED_POLICIES = _with_flag("unextracted")  # a turn extraction has not reached is raw evidence (PHASE-33 Q5)
LABEL_POLICIES = _with_flag("label")  # PHASE-34 Q1's four labels
REST_POLICIES = _with_flag("rest")  # an overused supportive line rests; supportive excerpts meet a bar (Q2–Q4)
ANCHOR_POLICIES = _with_flag("anchor")  # an excerpt anchors on what the question asks, not when (PHASE-35)
NAMED_POLICIES = _with_flag("named")  # a name alone makes only a now or standing fact required (PHASE-36)
STATE_HISTORY_POLICIES = _with_flag("state_history")  # a status key's last changes for a question about them (PHASE-39 Q3b)
PERSONA_QUESTION_POLICIES = _with_flag("persona_question")  # explicit persona questions (PHASE-40)
STATUS_CHANGE_POLICIES = _with_flag("status_change")  # the status as core values and changes (PHASE-43 S4)
SOURCE_CLOCK_POLICIES = _with_flag("source_clock")  # a recalled excerpt's status-window clock (PHASE-42)
KEYWORD_PARTICLE_POLICIES = _with_flag("keyword_particle")  # exact Korean particle hits (PHASE-41)
RELATED_FILL_POLICIES = _with_flag("related_fill")  # the budget fills facts and claims only for a related message (PHASE-46)
COVERAGE_POLICIES = _with_flag("coverage")  # Note states how far extraction has recorded when a replied turn is newer (PHASE-60 S2.1)
GONE_POLICIES = _with_flag("gone")  # a character who is gone: their status line pinned, marked (PHASE-60 S3)
RETURN_GAP_POLICIES = _with_flag("return_gap")  # a <Cast> character back after a long absence is marked (PHASE-60 S4)
SETTLED_POLICIES = _with_flag("settled")  # threads closed lately, after the open ones (PHASE-60 S4)
PIN_POLICIES = _with_flag("pin")  # a character the owner or an `@name` pins is present (PHASE-60 S8)
SEM_QUERY_POLICIES = _with_flag("sem_query")  # a short message embeds with the previous reply's tail (PHASE-60 S5)
HAPPENED_POLICIES = _with_flag("happened")  # when it happened, beside the turn that told it (PHASE-60 S7)
TOLD_POLICIES = _with_flag("told")  # at most two lines of who told whom (PHASE-60 S8)
CARRY_POLICIES = _with_flag("carry")  # a request reads the chat's carry link and records it (PHASE-60 S6)
V21_POLICIES = _with_flag("v21")  # packet-v21 (PHASE-65) and later
V22_POLICIES = _with_flag("v22")  # packet-v22 (PHASE-76): W1-1 + W2-2 next-gen recall
ENTITY_NOTE_POLICIES = _with_flag("entity_note")  # PHASE-70 (ADR 0096): owner entity notes under packet-v20+
