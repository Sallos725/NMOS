"""Recall options, section caps, budget fill, and packet compilation helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import dataclasses
import math
import re

from ..facts import HISTORY_CUE, HISTORY_CUE_V22, WHY_V22, lexically_related
from ..llm import Embedder
from ..packet import (
    Compiled,
    DEFAULT_POLICY,
    Excerpt,
    FILL_FACTS_MAX,
    LABEL_POLICIES,
    Line,
    MAX_EXCERPT_CHARS,
    StateItem,
    compile_lines,
    fill,
)
from ..rerank import Reranker
from .. import source_time
CANDIDATE_LIMIT = 50


# packet-v17 (PHASE-39 Q3b): a message that asks how a status value changed: the past (HISTORY_CUE), when, how much,
# since, or a word of change.
STATE_CHANGE_CUE = re.compile(HISTORY_CUE.pattern + r"|언제|얼마나|부터|동안|바뀌|바꼈|변화|변했|올랐|올라갔|늘었|늘어났|줄었"
                              r"|줄어들|떨어졌|\bwhen\b|\bsince\b|how much|how many|\bchanged?\b|went (?:up|down)"
                              r"|\brose\b|\bdropped\b|\bgained\b|\blost\b", re.IGNORECASE)
# packet-v22 (PHASE-76): relational/standing intent cue for dynamic section budget allocation.
RELATIONAL_INTENT_CUE = re.compile(
    r"사이|관계|호칭|뭐라고\s?불|어떻게\s?생각|감정|좋아해|싫어해|정체|누구|어떤\s?사람|"
    r"\brelationship\b|\bfeel(?:s|ing)? about\b|\bwho is\b|\bcalls?\b",
    re.IGNORECASE,
)


def classify_intent(query: str, *, forensic: bool = False, state_asked: bool = False,
                    history_cue: bool = False, why_cue: bool = False) -> str:
    """packet-v22 (PHASE-76): deterministic query intent classifier selecting fixed monotonic budget shares in
    `packet.INTENT_SHARES`: `forensic`, `state`, `history`, `relational`, or `default`."""
    if forensic:
        return "forensic"
    if state_asked:
        return "state"
    if history_cue or bool(HISTORY_CUE_V22.search(query)):
        return "history"
    if why_cue or bool(WHY_V22.search(query)) or bool(RELATIONAL_INTENT_CUE.search(query)):
        return "relational"
    return "default"


def _turn_of(entry: dict[str, Any], by_turn: bool) -> int | None:
    return entry["turn"] if by_turn else entry["position"]


# Words a status bar and a message use for the same key (PHASE-39 Q3b): a card's bar is often in English while its
# chat is in Korean ("Level", "레벨 언제 올랐어?"). Each group names one thing; a key in a group is asked about by any
# word of it.
STATUS_WORDS = tuple(frozenset(g) for g in (
    ("level", "lv", "lvl", "레벨"), ("exp", "xp", "experience", "경험치"), ("hp", "health", "체력", "생명력"),
    ("mp", "mana", "마나", "마력"), ("sp", "stamina", "스태미나", "기력"),
    ("gold", "money", "coin", "coins", "currency", "currencies", "골드", "재화", "소지금", "코인"),
    ("item", "items", "inventory", "아이템", "인벤토리", "소지품"), ("statpoints", "statpoint", "스탯포인트"),
    ("weapon", "weapons", "무기"), ("armor", "armour", "방어구", "갑옷"), ("skill", "skills", "스킬"),
    ("quest", "quests", "퀘스트"), ("location", "place", "위치", "장소"), ("time", "시간"), ("date", "날짜"),
    ("mood", "기분"), ("weather", "날씨")))


def asked_keys(query: str, keys: list[str], every_window: bool = False) -> list[str]:
    """The status keys a message names (PHASE-39 Q3b), in the order it names them: a key of two characters or more as
    the bar writes it, case and spacing aside, or a word of its STATUS_WORDS group; a word where a word starts ("HP",
    not the "hp" of another word; 마나, not the 마나 of 얼마나), a Korean one with any particle after it; a sim bot's
    "<character>.<key>" when the message names both. With `every_window` (`packet-v21`, PHASE-65), a message that
    names no character any key is prefixed with asks that key of every character ("HP 얼마야?" with two characters'
    windows); earlier policies keep asking none there, so their recorded requests replay as they were."""
    text = query.casefold()

    def at(word: str) -> int:
        word = re.sub(r"\s+", "", word.casefold())
        if len(word) < 2:
            return -1
        spaced = r"\s*".join(map(re.escape, word))  # spacing aside: "stat points", "스탯 포인트"
        m = re.search(rf"(?<![a-z0-9]){spaced}(?![a-z0-9])" if word.isascii() else rf"(?<![가-힣]){spaced}", text)
        return m.start() if m else -1

    def first(name: str) -> int:
        plain = re.sub(r"\s+", "", name.casefold())
        words = {name, *(w for g in STATUS_WORDS if plain in g for w in g)}
        return min((x for x in map(at, words) if x >= 0), default=-1)

    found = []
    for key in keys:
        entity, _, name = key.rpartition(".")
        where = first(name)
        # a character's key ("하나.HP") is asked when the message names that character; with `every_window`, also
        # when it names no character any key is prefixed with (status windows are prefixed only when one reply holds
        # two characters' windows, or by a sim bot's rule)
        if where >= 0 and (not entity or at(entity) >= 0 or (
                every_window and not any(at(k.rpartition(".")[0]) >= 0 for k in keys if "." in k))):
            found.append((where, -len(name), key))
    return [k for _, _, k in sorted(found)]


@dataclass(frozen=True)
class RecallOptions:
    top_k: int = 5
    threshold: float = 0.4
    rules_version: str = "none"
    facts_limit: int = 8
    events_limit: int = 3  # `event` facts among them (PHASE-7 Q4)
    threads_limit: int = 3  # open promises (PHASE-7 Q5)
    embedder: Embedder | None = None
    embed_projection: str = ""  # corpus vectors of this projection only (D20)
    extractor_key: str | None = None  # facts of this extractor generation only (D20)
    embed_timeout_ms: int = 300
    lexical_timeout_ms: int = 300
    rest_after: int = 2  # packet-v14: a supportive line rests after this many placements in a row (PHASE-34 Q2)
    vector_min_sim: float = 0.42
    query_prefix: str = ""
    policy: str = DEFAULT_POLICY  # packet compiler (ADR 0027)
    strict: bool = False  # this chat's memory mode (ADR 0035): withhold what only some of the scene know
    replies_only: bool = False  # this chat remembers the AI's replies only (PHASE-48): no user message is a candidate
    narrator: str | None = None  # this chat is told in this character's first person (ADR 0035)
    summarize_key: str | None = None  # summaries of this generation in <Story> (packet-v8, ADR 0043); None: off
    canon_key: str | None = None  # canon facts of this generation (ADR 0047); None: off
    lexical_keywords: bool = True  # the keyword route (ADR 0052); a trace that did not record it replays with it off
    source_clock: bool = True  # PHASE-42: source-status clock on temporal questions; old traces default off
    keyword_particles: bool = True  # PHASE-41: v18 exact Korean particle hits; old traces default off
    # PHASE-43 S4: under STATUS_CHANGE_POLICIES (packet-v18, -v19), the status as core values and changes, placed
    # even when its bar's message is in context (presets strip status bars from the prompt); old traces default off.
    # `state_pins`: keys always told.
    state_changes: bool = True
    state_pins: tuple[str, ...] = ()
    # PHASE-43 S2: each card's pinned status keys, from the configuration; a request takes its card's as `state_pins`
    # (recorded). Not recorded itself.
    pins_by_card: tuple[tuple[str, tuple[str, ...]], ...] = ()
    first_cue: bool = True  # how it started, when the message asks (ADR 0056); a trace without it replays with it off
    history_marks: bool = True  # earlier versions only under marks that cover them (ADR 0038 amendment 1); same replay rule
    name_variants: bool = True  # a given name, a Hangul spelling of a romanized name (ADR 0058); same replay rule
    # PHASE-60 S8: `@name` pins a character for the request (packet-v20). Not recorded: a request records its pins.
    pin_at_mentions: bool = False
    # PHASE-60 S5 (ADR 0084): the configured reranker, None when off. Never recorded: it holds a credential.
    reranker: Reranker | None = None
    # packet-v11's tie-break anchor for the excerpt's best sentence (PHASE-27 Q1b, ADR 0063): "keywords", the question's
    # keywords alone — the question itself when it has none — (the prototype's; the default since step 3, measured: with
    # "focus" the forbidden total rose 93 → 96 over twelve sets, with "keywords" it fell to 87), or "focus", the question
    # and the previous reply (`packet-v10`'s, which ignores this option; `tools/eval_rp.py --anchor focus` for an
    # evaluation). Recorded; a trace without it replays with "focus", the anchor every request had before.
    excerpt_anchor: str = "keywords"
    excerpt_chars: int = MAX_EXCERPT_CHARS  # an excerpt's length at most; derived from the budget (`filled`), not recorded
    fill_facts: int = 0  # fact slots the budget adds, for facts kept from no one (`filled`, ADR 0049), not recorded


# What a trace records of its RecallOptions, so a replay compiles with the same ones (ADR 0027).
RECORDED = ("top_k", "threshold", "facts_limit", "events_limit", "threads_limit", "vector_min_sim", "query_prefix",
            "embed_timeout_ms", "lexical_timeout_ms", "strict", "narrator", "summarize_key", "canon_key",
            "lexical_keywords", "keyword_particles", "state_changes", "state_pins", "source_clock", "first_cue", "history_marks", "name_variants", "excerpt_anchor", "rest_after",
            "replies_only")


CAST_MAX = 4  # scene characters with a <Cast> group (PHASE-12 Q4)


CAST_GOALS, CAST_ITEMS = 2, 3


CAST_PREDICATES = ("located_in", "has_status", "feels_toward", "possesses")


GONE_MAX = 8  # packet-v20: gone characters pinned at most (PHASE-60 S3)


TOLD_MAX = 2  # packet-v20: lines of who told whom at most (PHASE-60 S8, proposal)


PIN_EXTRA = 3  # packet-v20: <Cast> groups for pinned characters beyond the cast's own CAST_MAX (PHASE-60 S8)


REGRESSION_MAX = 6  # packet-v20: lines of a previous timeline in one packet at most (PHASE-60 S6, ADR 0085 item 5)


def recorded_options(options: RecallOptions) -> dict[str, Any]:
    return {k: getattr(options, k) for k in RECORDED}


def filled(options: RecallOptions, budget: int) -> RecallOptions:
    """The recall a budget buys under the options' policy (packet-v9, ADR 0049): the configured excerpt count and each
    excerpt's length times `packet.fill`, and fact slots up to the fact limit times that factor (at most FILL_FACTS_MAX)
    in `fill_facts`: `gather` gives them only to facts kept from no one, so secrets and <Private> do not grow. A limit of
    0 stays 0. Every other limit, and every policy before packet-v9, is left as it is. A request records its configured
    limits, so its replay grows them again from the budget it compiles at."""
    f = fill(budget, options.policy)
    if f == 1.0:
        return options
    return dataclasses.replace(options, top_k=math.floor(options.top_k * f),
                               fill_facts=math.floor(options.facts_limit * min(f, FILL_FACTS_MAX)) - options.facts_limit,
                               excerpt_chars=math.floor(MAX_EXCERPT_CHARS * f))


def unrelated_question(query: str, named: set[str], facts: list[dict[str, Any]]) -> bool:
    """A question (it ends with a question mark) that names no one (`named`, the facts its names select) and shares no
    fact's words at the lexical bar (PHASE-46). Narration without a name is not one: measured on the trial install, a
    rule without the question mark changed 14 of 80 real requests."""
    return query.rstrip().endswith(("?", "？")) and not named and not lexically_related(facts, query)


def _grown(base: list[dict[str, Any]], ranked: list[dict[str, Any]], extra: int) -> list[dict[str, Any]]:
    """`base` (what the configured limit selects) and up to `extra` more from `ranked` (every candidate, best first):
    facts kept from no one and not events (packet-v9, ADR 0049): secrets, <Private> and events keep their limits.
    In ranked order."""
    if extra <= 0:
        return base
    chosen = {id(f) for f in base}
    more = [f for f in ranked if id(f) not in chosen and f.get("knowledge") != "limited" and not f.get("hidden_from")
            and f["predicate"] != "event"][:extra]
    order = {id(f): i for i, f in enumerate(ranked)}
    return sorted(base + more, key=lambda f: order.get(id(f), -1))


_QUOTED = re.compile(r"['\"‘’“”「」『』](.+?)['\"‘’“”「」『』]")


@dataclass
class Gathered:
    """Everything a request offers the packet, before the budget (ADR 0027)."""
    ranked: list[Excerpt] = field(default_factory=list)
    source_clocks: dict[str, source_time.Clock] = field(default_factory=dict)
    state: list[StateItem] = field(default_factory=list)
    threads: list[Line] = field(default_factory=list)
    lead: list[Line] = field(default_factory=list)  # how the cast stand with each other (ADR 0026)
    facts: list[Line] = field(default_factory=list)  # other facts, then claims
    candidates: list[dict[str, Any]] = field(default_factory=list)
    excluded: list[dict[str, Any]] = field(default_factory=list)
    timings: dict[str, float] = field(default_factory=dict)
    lexical_note: str = "off"
    keyword_note: str = "off"  # the keyword route (ADR 0052): "on", "none", "too_broad", "timeout" or "off"
    rerank_note: str = "off"  # reranker outcome: "on", "http_NNN", "timeout", "busy", "error", "skipped_budget", "off"
    keyword_withheld: int = 0  # excerpts only the keyword route found, left out for repeating a secret (ADR 0052)
    quote_only: set[str] = dataclasses.field(default_factory=set)  # messages only the quote route found (ADR 0067)
    named: set[str] = dataclasses.field(default_factory=set)  # assertions the question names: required (PHASE-34 Q1)
    rested: int = 0  # candidates left out while they rest (PHASE-34 Q3)
    below_floor: int = 0  # supportive excerpts under EXCERPT_FLOOR (PHASE-34 Q4)
    risky: set[str] = dataclasses.field(default_factory=set)  # disputed or contradicted assertions (PHASE-34 Q1)
    quote_withheld: int = 0  # quotes from them left out for repeating a secret, as the keyword route's (ADR 0067)
    vector_note: str = "off"
    cast: dict[str, str] = field(default_factory=dict)  # scene cast, entity key → name (ADR 0034)
    note: str = ""  # added to the packet's Note (a first-person narrator, ADR 0035)
    withheld: int = 0  # lines and excerpts the chat's memory mode left out or replaced (ADR 0035)
    replaced: int = 0  # excerpts left out for stating a value a selected fact's current version replaced (packet-v12)
    ended: int = 0  # ended roles left out of a question about now (packet-v12, PHASE-31 Q2)
    path: str = "normal"  # "forensic" when the message asked what was said (packet-v13, PHASE-33 Q4)
    quote_note: str = "off"  # the quote route's own search: "on", "none" or "timeout"
    quotes: int = 0  # <Quote> lines offered (packet-v13)
    canon_names: str | None = None  # the canon manifest whose names the read used (ADR 0046)
    canon_facts: str | None = None  # the canon manifest whose facts it used; None: none (ADR 0047)
    withheld_lines: list[Line] = field(default_factory=list)
    hidden_entries: list[dict[str, Any]] = field(default_factory=list)
    secret_pairs: set[tuple[frozenset[str], frozenset[str]]] = field(default_factory=set)  # (holders, absent) given a Secret line
    story: list[Line] = field(default_factory=list)  # summaries (packet-v8, ADR 0043)
    cast_lines: list[tuple[str, list[Line]]] = field(default_factory=list)  # each scene character's state (packet-v8)
    secrets: list[dict[str, Any]] | None = None  # head secrets from view, reused by coverage without a second read
    gone: list[Line] = field(default_factory=list)  # gone characters' status lines not in <Cast> (packet-v20, PHASE-60 S3)
    cast_marks: dict[str, str] = field(default_factory=dict)  # <Cast> name → back_after value (packet-v20, PHASE-60 S4)
    settled: list[Line] = field(default_factory=list)  # threads closed lately, after the open ones (packet-v20, PHASE-60 S4)
    # packet-v20 (PHASE-60 S8): the characters pinned for the request, in pin order (`pinned_characters`); those only a
    # pin put in the scene's cast; and the facts only a pin named (required, but not the message's own: PHASE-46's fill)
    pins: list[dict[str, Any]] = field(default_factory=list)
    pin_only: set[str] = field(default_factory=set)
    pin_named: set[str] = field(default_factory=set)
    sem_query: str | None = None  # packet-v20 (PHASE-60 S5, ADR 0084): reply tail + short message for embedding only
    rerank_used: bool = False  # PHASE-60 S5 (ADR 0084): whether reranking reordered eligible candidates
    regression: list[Line] = field(default_factory=list)  # a previous timeline the named remember (packet-v20, PHASE-60 S6)
    regression_names: tuple[str, ...] = ()  # the characters a regression link names, in its order
    # packet-v21: excerpts fenced in <Private>, excerpts and state items withheld for repeating a secret
    excerpts_fenced: int = 0
    excerpts_withheld: int = 0
    state_withheld: int = 0
    # packet-v22 (PHASE-76): dynamic intent classification, recorded cross-type rerank item scores, and 2-hop count
    intent: str = "default"
    rerank_items: dict[str, float] = field(default_factory=dict)
    two_hop_added: int = 0


@dataclass(frozen=True)
class Shown:
    """packet-v21's way of writing a fact line (`entry_v21`): the open secrets and who is in the scene, so a public
    line drops a clause that would say a secret aloud, and whether to write the feeling detail. Under packet-v22
    (`v22=True`), conditioned facts also emit an explicit `condition="public|private|situational"` XML attribute."""
    secrets: list[dict[str, Any]] = field(default_factory=list)
    present: frozenset[str] = frozenset()
    v22: bool = False


def compile_gathered(g: Gathered, budget: int, policy: str) -> Compiled:
    """One request's packet from what `gather` offered (the request and its replay compile alike)."""
    compiled = compile_lines(g.ranked, budget, state=g.state, threads=g.threads, facts=g.facts, policy=policy, lead=g.lead,
                             note=g.note, story=g.story, cast=g.cast_lines, named=frozenset(g.named),
                             risky=frozenset(g.risky), gone=g.gone, cast_marks=g.cast_marks, settled=g.settled,
                             regression=g.regression, regression_names=g.regression_names, intent=g.intent)
    compiled = source_time.supplement(compiled, g.ranked, g.source_clocks, budget, policy)
    if policy in LABEL_POLICIES:
        # Diagnostics never take part in selection, token fitting or the rest/echo calculation.
        compiled.ledger.extend(dict(e) for e in g.hidden_entries)
    return compiled


def rested(g: Gathered, compiled: Compiled) -> int:
    """Lines left out resting (PHASE-34 Q3): those gather left out, and the excerpts the compiler did (a resting
    excerpt is offered marked and placed only when it holds the reserved first place)."""
    return g.rested + sum(1 for e in compiled.ledger if e.get("why") == "resting")


def below_floor(g: Gathered, compiled: Compiled) -> int:
    """Excerpts under the activation threshold (PHASE-34 Q4), left out by the compiler as resting ones are."""
    return g.below_floor + sum(1 for e in compiled.ledger if e.get("why") == "below_floor")
