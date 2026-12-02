"""packet-v21 formatting, condition slots, guise, mode/rest, and excerpt/state secret gates."""

from __future__ import annotations

from typing import Any
from xml.sax.saxutils import quoteattr
import dataclasses
import re

from collections.abc import Callable, Collection, Iterable, Mapping

from ..entities import norm
from ..facts import (
    HISTORY_CUE,
    SITUATIONAL_ADDRESS_MAX,
    STANDING,
    _started_before,
    claim_entry,
    earlier,
    fact_entry,
    fact_line,
    fact_text,
    first as first_version,
)
from ..packet import (
    Excerpt,
    LABEL_POLICIES,
    Line,
    SLOT_BUNDLE,
    StateItem,
    V21_POLICIES,
    _similar_fact_content,
    hidden_entry,
    secret_line,
    secret_text,
)
from ..predicates import CONDITIONED_PREDICATES
from ..repairs import slot as condition_slot
from .. import overuse, scene, source_time, summaries

from .options import Gathered, RecallOptions, Shown
from .casting import _side_names
# packet-v21: a question about when, or about a time the story dates (3년 전 겨울, last winter): a fact's own
# `when_happened` then counts among its words for relevance
TEMPORAL_CUE_V21 = re.compile(source_time.CUE.pattern + "|" + HISTORY_CUE.pattern
                              + r"|\d+\s*(?:년|달|개월|주일?|일|시간)\s*(?:전|뒤|후)|작년|재작년|지난\s*(?:해|봄|여름|가을|겨울|달|주)"
                              r"|어릴\s*때|어렸을|봄|여름|가을|겨울|\bago\b|\blast (?:year|month|week|winter|summer|spring|autumn|fall)\b",
                              re.IGNORECASE)


def fact_pool_v21(rows: list[dict[str, Any]], query: str, in_context: set[str], history_start: int | None,
                  marks: bool) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
    """packet-v21: `rows` as `relevant_facts` should score them, and {id(stand-in): the row} for each one changed. A
    temporal question (TEMPORAL_CUE_V21) scores a row's `when_happened` among its words. A question about the past
    (`history_start`, the window's start, given for HISTORY_CUE without FIRST_CUE) keeps a standing fact whose message
    is in context as a candidate when it started before the window (`_started_before`): its earlier history is not in
    the prompt. The rows themselves are never changed; the caller maps the ranking back."""
    temporal = bool(TEMPORAL_CUE_V21.search(query))
    out: list[dict[str, Any]] = []
    back: dict[int, dict[str, Any]] = {}
    for f in rows:
        row = f
        if temporal and f.get("when_happened"):
            row = {**row, "value": f"{row.get('value') or ''} {f['when_happened']}".strip()}
        if (history_start is not None and f.get("predicate") in STANDING and f.get("host_logical_id") in in_context
                and not f.get("held_off") and _started_before(f, history_start, in_context, marks)):
            row = {**row, "host_logical_id": None}
        if row is not f:
            back[id(row)] = f
        out.append(row)
    return out, back


FEELING_INTENSITY = ("faint", "clear", "strong")


FEELING_VALENCE = ("positive", "negative")


def feeling_inline(f: dict[str, Any]) -> str:
    """packet-v21: a `feels_toward` fact's feeling detail (extract-v18, PHASE-58) as a short tail on its line, e.g.
    " [strong, positive; under: 원망 (faint, negative)]"; nothing when it has none. Only the stored words are used, and
    an intensity or valence outside the extractor's own words is left out."""
    d = f.get("feeling")
    if f.get("predicate") != "feels_toward" or not isinstance(d, Mapping):
        return ""

    def how(x: Mapping[str, Any]) -> list[str]:
        return [v for v, allowed in ((x.get("intensity"), FEELING_INTENSITY), (x.get("valence"), FEELING_VALENCE))
                if isinstance(v, str) and v in allowed]

    parts = ", ".join(how(d))
    under = d.get("under")
    if isinstance(under, Mapping) and isinstance(under.get("value"), str) and under["value"].strip():
        detail = ", ".join(how(under))
        parts += ("; " if parts else "") + f"under: {under['value'].strip()}" + (f" ({detail})" if detail else "")
    return f" [{parts}]" if parts else ""


def present_leaks(text: str | None, secrets: list[dict[str, Any]] | None,
                  present: frozenset[str]) -> list[dict[str, Any]]:
    """The secrets `text` repeats (`summaries.leaks`) that are kept from someone in the scene (`present`, normalized)."""
    if not text or not secrets:
        return []
    return [s for s in summaries.leaks(text, secrets, present) if any(norm(n) in present for n in s.get("open") or ())]


def slot_key(f: Mapping[str, Any]) -> tuple | None:
    """packet-v21: the (subject, predicate, object) whose condition slots go together (PHASE-66: a conditioned
    predicate's rows, one per `repairs.slot`), or None for any other row."""
    if f.get("predicate") not in CONDITIONED_PREDICATES:
        return None
    side = lambda role: (f.get(f"{role}_entity") or {}).get("id") or norm(f.get(role) or "")  # noqa: E731
    return (side("subject"), f["predicate"], side("object"))


def slot_siblings(f: Mapping[str, Any], rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """`f` and the rows of its `slot_key` in `rows` when one of them holds in a condition (not the default slot), the
    newest first after `f`, situational slots at most `facts.SITUATIONAL_ADDRESS_MAX` (as addresses are); [f] when
    nothing is conditioned."""
    key = slot_key(f)
    if key is None:
        return [f]  # type: ignore[list-item]
    group = [x for x in rows if slot_key(x) == key and x.get("polarity") != "negative"]
    if not any(condition_slot(x) != ("default",) for x in group) or len(group) < 2:
        return [f]  # type: ignore[list-item]
    group.sort(key=lambda x: (x is not f, -x["position"]))
    out, situational = [], 0
    for x in group:
        if condition_slot(x)[0] == "situational":
            if situational >= SITUATIONAL_ADDRESS_MAX and x is not f:
                continue
            situational += 1
        out.append(x)
    return out


def with_slot_siblings(selected: list[dict[str, Any]], rows: list[dict[str, Any]], in_context: set[str],
                       r: Any) -> list[dict[str, Any]]:
    """packet-v21: the selected facts with each conditioned one's other slots right after it (a public "friend" without
    its private "lover" would mislead), none whose message the prompt holds; nothing else changes."""
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    situational: dict[Any, int] = {}  # per (subject, predicate, object), whoever selected it
    live = [x for x in rows if x.get("host_logical_id") not in in_context or x.get("held_off")]
    for f in selected:
        for x in slot_siblings(f, live) if id(f) not in seen else ():
            if id(x) in seen:
                continue
            k = slot_key(x)
            if k is not None and condition_slot(x)[0] == "situational":
                if situational.get(k, 0) >= SITUATIONAL_ADDRESS_MAX:
                    continue
                situational[k] = situational.get(k, 0) + 1
            seen.add(id(x))
            out.append(x)
    return out


def bundled(lines: list[Line], rows: list[dict[str, Any]], r: Any) -> list[Line]:
    """packet-v21: each line of a conditioned fact whose other slots are offered with it carries one bundle mark
    (`packet.SLOT_BUNDLE`), so the compiler places them together or not at all."""
    by_id = {x["id"]: x for x in rows}
    keys = [slot_key(by_id[line.ref.get("assertion")]) if line.ref.get("assertion") in by_id else None
            for line in lines]
    counts: dict[Any, int] = {}
    conditioned: set[Any] = set()  # a group none of whose lines holds in a condition is no bundle
    for line, k in zip(lines, keys):
        if k is not None:
            counts[k] = counts.get(k, 0) + 1
            if condition_slot(by_id[line.ref.get("assertion")]) != ("default",):
                conditioned.add(k)
    return [dataclasses.replace(line, marks={**line.marks, SLOT_BUNDLE: f"slot:{k}"})
            if k in conditioned and counts[k] > 1 else line for line, k in zip(lines, keys)]


COUSINS = frozenset({"vital_status", "lives_in", "holds_rank", "cover_identity", "disguised_as", "contained_in"})


def named_cousins(facts: list[dict[str, Any]], query: str, r: Any,
                  aliases: dict[str, frozenset[str]] | None) -> set[str]:
    """packet-v21: extract-v21's own predicates a name alone names, as it names its older cousins (`NOW`, `STANDING`):
    the selected facts of COUSINS whose subject the message names (PHASE-34 Q1: required)."""
    said = " ".join(query.casefold().split())
    return {str(f["id"]) for f in facts if f["predicate"] in COUSINS
            and any(n in said for n in _side_names(f, "subject", r, aliases))}


GUISE_MARK = " toward_guise="


def guise_row(f: dict[str, Any], view: Mapping[str, Any]) -> dict[str, Any]:
    """packet-v21: a fact held toward a guise (`toward_guise`, PHASE-66 part 2) as the packet reads it: kept, as its
    disguise is, from those the disguise is kept from (`kept_from`), and known to everyone else (public_except), so
    it goes to <Private> while one of them is present and its line may name the wearer. Any other row as it is."""
    tg = f.get("toward_guise")
    if not isinstance(tg, Mapping):
        return f
    d = next((d for d in view.get("disguises") or () if str(d.get("id")) == str(tg.get("disguise"))), None)
    kept = list((d or {}).get("kept_from") or ())
    if not kept:
        return f
    return {**f, "knowledge": "limited", "knowledge_scope": "public_except", "known_by": None,
            "hidden_from": list(dict.fromkeys([*(f.get("hidden_from") or ()), *kept]))}


def guise_marked(line: Line, f: Mapping[str, Any]) -> Line:
    """packet-v21: a guise-held fact's line names the guise and its wearer on its tag (`toward_guise="G" wearer="X"`):
    how someone who does not know treats X in the guise G. One character, not two (soft: no hard POV isolation)."""
    tg = f.get("toward_guise")
    if not isinstance(tg, Mapping) or not tg.get("guise"):
        return line
    attrs = f"{GUISE_MARK}{quoteattr(str(tg['guise']))} wearer={quoteattr(str(tg.get('of') or ''))}"

    def marked(xml: str) -> str:
        if not xml or GUISE_MARK in xml:
            return xml
        tag, sep, rest = xml.partition(">")
        return tag + attrs + sep + rest

    return dataclasses.replace(line, xml=marked(line.xml), private_xml=marked(line.private_xml))


def public_except(f: Mapping[str, Any], r: Any = None) -> bool:
    """An extract-v21 row everyone knows but the characters in `hidden_from` (`knowledge_scope = public_except`; stored
    as `limited`, PHASE-66), as the scene reads it (`scene._except`: a group named there reads as limited)."""
    return f.get("knowledge_scope") == "public_except" and bool(f.get("hidden_from")) and (
        r is None or scene._except(dict(f), r) is not None)


def _private(f: dict[str, Any], cast: dict[str, str], r: Any, v21: bool) -> bool:
    """`scene.private`. A public-except row (extract-v21) is read there for every policy: private only when someone it
    is kept from is in the scene (`scene._except`); `v21` is kept for the call sites only."""
    return scene.private(f, cast, r)


PUBLIC_EXCEPT_MARK = 'knowledge="public_except"'


def _scoped(line: Line, f: Mapping[str, Any], v21: bool) -> Line:
    """packet-v21: a public-except row's line says so (`knowledge="public_except"` before its `hidden_from`), in its
    opening tag only, so the Note can say everyone else knows it; any other line as it is."""
    if not v21 or not public_except(f):
        return line

    def marked(xml: str) -> str:
        if not xml or PUBLIC_EXCEPT_MARK in xml:
            return xml
        tag, sep, rest = xml.partition(">")  # quoteattr escapes ">" in a value: the first one ends the tag
        tag = re.sub(r" known_by=\"[^\"]*\"", "", tag)  # known by everyone but hidden_from, not only by known_by
        return tag.replace(" hidden_from=", f" {PUBLIC_EXCEPT_MARK} hidden_from=", 1) + sep + rest

    return dataclasses.replace(line, xml=marked(line.xml), private_xml=marked(line.private_xml))


def claim_v21(c: dict[str, Any], private: bool, cause: bool, shown: Shown | None) -> Line:
    """`claim_entry`; under packet-v21 (`shown` set) a claim every present character may read leaves out its stated
    cause when that cause repeats a secret kept from someone present (`present_leaks`)."""
    if shown is None:
        return claim_entry(c, private, cause)
    if not private and cause and c.get("because") and present_leaks(c["because"], shown.secrets, shown.present):
        cause = False
    return _scoped(claim_entry(c, private, cause, strip_valueless=True), c, True)


def entry_v21(f: dict[str, Any], private: bool, before: bool, cause: bool, marks: bool, shown: Shown | None, *,
              gone: bool = False, happened: bool = False) -> Line:
    """`fact_entry`, under packet-v21 (`shown` set): a line every present character may read (not private) leaves out
    its `because` and its `disputed_by` clause when that clause repeats a secret kept from someone present
    (`present_leaks`), and a `feels_toward` line ends its text with the feeling detail (`feeling_inline`). Its ledger
    text, content and marks stay `fact_entry`'s, so echo, rest and restate keys are unchanged. With `shown` None it is
    `fact_entry` exactly."""
    if shown is None:  # exactly the call v20 makes
        return (fact_entry(f, private, before, cause, marks, gone=True, happened=happened) if gone
                else fact_entry(f, private, before, cause, marks, happened=happened))
    row = f
    if not private:
        drop: dict[str, Any] = {}
        if cause and f.get("because") and present_leaks(f["because"], shown.secrets, shown.present):
            drop["because"] = None
        if (against := f.get("disputed_by")) and present_leaks(fact_text(against, strip_valueless=True), shown.secrets, shown.present):
            drop["disputed_by"] = None
        if drop:
            row = {**f, **drop}
        if before and any(present_leaks(fact_text(h, strip_valueless=True), shown.secrets, shown.present)
                          for h in (earlier(f, marks), first_version(f, marks)) if h):
            before = False  # its `before` and `first` clauses would say the secret: the line names neither
    cond_attr = bool(shown.v22)
    line = fact_entry(row, private, before, cause, marks, gone=gone, happened=happened,
                      strip_valueless=True, condition_attr=cond_attr)
    if inline := feeling_inline(f):
        line = dataclasses.replace(line, xml=fact_line(row, before, cause, marks, gone, happened,
                                                       body=fact_text(row, strip_valueless=True) + inline,
                                                       strip_valueless=True, condition_attr=cond_attr))
    return guise_marked(_scoped(line, f, True), f)


CUT_RISK = 0.5  # packet-v21: a form this share of a secret's bar or more may cross it once cut shorter


def _leak_margin(text: str | None, secrets: list[dict[str, Any]], present: frozenset[str]) -> float:
    """How close `text` comes to repeating a secret, as the largest share of its `summaries.leaks` bar."""
    if not text:
        return 0.0
    return max((summaries.leak_score(s, text) / (summaries.LEAK_NEAR if any(norm(n) in present for n in s["open"])
                                                 else summaries.LEAK_MIN)
                for s in secrets if s.get("open")), default=0.0)


def gate_excerpts_v21(g: Gathered, secrets: list[dict[str, Any]], present: frozenset[str], gated: Collection[str],
                      options: RecallOptions) -> None:
    """packet-v21: every excerpt and quote against the secrets still kept from someone (`summaries.leaks`), not only the
    ones the keyword and quote routes alone found (`gated`, checked before as they were). A strict or narrator chat
    leaves out one that repeats a secret (`secret_gate`). Otherwise one that repeats a secret kept from someone in the
    scene (`present_leaks`) is fenced in <Private>, with the secret's holders and those present it is kept from as its
    knowledge marks; one that comes close may not be cut (a shorter form can cross the bar)."""
    withhold = options.strict or bool(options.narrator)
    kept: list[Excerpt] = []
    for e in g.ranked:
        if e.revision_id in gated:  # the keyword-only gate checked its forms; they are the only ones placed
            kept.append(e)
            continue
        forms = [f for f in (e.text, e.short) if f]
        if withhold:
            if any(summaries.leaks(f, secrets, present) for f in forms):
                g.excerpts_withheld += 1
                if options.policy in LABEL_POLICIES:
                    g.hidden_entries.append(hidden_entry("quote" if e.quote else "excerpt",
                                                         {"revision": e.revision_id}, e.turn, "secret_gate"))
                continue
        else:
            hits = [s for f in forms for s in present_leaks(f, secrets, present)]
            if hits:
                holders = tuple(dict.fromkeys(n for s in hits for n in s.get("holders") or ()))
                hidden = tuple(dict.fromkeys(n for s in hits for n in s.get("open") or () if norm(n) in present))
                kept.append(dataclasses.replace(e, known_by=holders, hidden_from=hidden))
                g.excerpts_fenced += 1
                continue
        if e.cut_ok and max(_leak_margin(f, secrets, present) for f in forms) >= CUT_RISK:
            e = dataclasses.replace(e, cut_ok=False)
        kept.append(e)
    g.ranked = kept


STATE_GATE_LETTERS = 3  # packet-v21: a status value with fewer letters ("30", "우물") says too little to repeat a secret


def _letters(text: str) -> int:
    """The letters of `text`: no digit, space or sign (a number alone shares a trigram with any secret holding it)."""
    return sum(1 for ch in text if ch.isalpha())


def gate_state_v21(g: Gathered, secrets: list[dict[str, Any]], present: frozenset[str], options: RecallOptions) -> None:
    """packet-v21: a <State> item or <StateHistory> line whose value repeats a secret still kept from someone is left
    out (`secret_gate`), as a recalled excerpt's source clock is: against the scene (`present`), or in a strict or
    narrator chat against everyone any secret is kept from."""
    who = (frozenset(norm(n) for s in secrets for n in s.get("open") or ())
           if options.strict or options.narrator else present)
    kept: list[StateItem] = []
    for item in g.state:
        values = [item.value, item.since_previous or "", *(v for _, v in item.history)]
        if any(_letters(v) >= STATE_GATE_LETTERS and summaries.leaks(v, secrets, who) for v in values if v):
            g.state_withheld += 1
            if options.policy in LABEL_POLICIES:
                g.hidden_entries.append(hidden_entry("state_history" if item.history else "state", {"key": item.key},
                                                     item.turn, "secret_gate"))
            continue
        kept.append(item)
    g.state = kept


def quiet_feeling(row: Mapping[str, Any]) -> bool:
    """packet-v21: a feeling its holder keeps to themselves (`feels_toward`, limited, kept from no one by name), not a
    secret the story plots: strict mode leaves it readable in <Private>, since an opaque <Secret> would leave the model
    playing that character without their own feeling. Never a previous timeline's line (a regression row)."""
    return (row.get("predicate") in ("feels_toward", "believes") and row.get("knowledge") == "limited"
            and not row.get("hidden_from") and not row.get("timeline"))


def _moded(lines: list[Line], rows: list[dict[str, Any]], g: Gathered, r: Any, options: RecallOptions) -> list[Line]:
    """This chat's memory mode applied to offered lines (ADR 0035). A first-person narrator drops what the
    narrator is not shown to know. Strict mode replaces a private line with a Secret line naming its holders
    and the characters present who are not shown to know it, one per such pair."""
    if not options.narrator and not options.strict:
        return lines
    by_id = {row["id"]: row for row in rows}
    out: list[Line] = []
    seen = g.secret_pairs
    for line in lines:
        row = by_id.get(line.ref.get("assertion"))
        if row is None:
            out.append(line)
            continue
        if options.narrator and not scene.narrator_knows(row, options.narrator, r):
            g.withheld += 1
            g.withheld_lines.append(line)
            if options.policy in LABEL_POLICIES:
                g.hidden_entries.append(hidden_entry(line.kind, line.ref, line.turn, "mode_withheld"))
            continue
        if (options.strict and line.private and r is not None and options.policy in V21_POLICIES
                and quiet_feeling(row)):
            out.append(line)  # packet-v21: an unspoken feeling is not a plotted secret; its <Private> line stays
            continue
        if options.strict and line.private and r is not None:
            holders, absent = scene.missing(row, g.cast, r)
            g.withheld += 1
            g.withheld_lines.append(line)
            if options.policy in LABEL_POLICIES:
                g.hidden_entries.append(hidden_entry(line.kind, line.ref, line.turn, "mode_withheld"))
            pair = (frozenset(holders), frozenset(absent))
            if pair in seen:
                continue
            seen.add(pair)
            # Not private itself: its content is withheld, so it needs no Private rule (and no room for one).
            out.append(Line("secret", secret_line(holders, absent, line.turn), line.ref, line.turn,
                            secret_text(holders, absent), "", {"not_known_by": absent}))
            continue
        out.append(line)
    return out


def _risky_last(rows: list[dict[str, Any]], view: dict[str, Any], named: set[str]) -> list[dict[str, Any]]:
    """`rows` with the risky ones last (PHASE-34 Q1: a disputed or contradicted line is offered after the other
    supportive ones), applied before the limits so that it never takes an ordinary line's slot (a review's
    follow-up). A named, private or secret line keeps its place: it is required."""
    contradicted = {str(c["fact"]) for c in view.get("conflicts") or [] if c.get("fact") is not None}

    def risky(r: dict[str, Any]) -> bool:
        return (bool(r.get("disputed_by")) or str(r["id"]) in contradicted) and str(r["id"]) not in named \
            and not (r.get("hidden_from") or r.get("known_by"))
    return [r for r in rows if not risky(r)] + [r for r in rows if risky(r)]


def _rested(rows: list[Any], kind: str, rest: frozenset[tuple[str, str]], g: Gathered,
            ident: Callable[[Any], str] = lambda r: str(r["id"]),
            hit: Callable[[Any], bool] = lambda r: False, *, v21: bool = False, settled: bool = False) -> list[Any]:
    """`rows` without the tired ones (PHASE-34 Q3, amended: a resting line is left out; moved behind the others it was
    placed anyway whenever the budget had room, which on S1 was nearly always). A line the question names (`named`;
    for an excerpt, `hit`: the question's words found it, lexically or by keyword) is required and never rests; one a
    reply used is not tired (`overuse.tired` reads the echo)."""
    if not rest:
        return rows
    def tired(r: Any) -> bool:
        if kind != "excerpt" and (r.get("hidden_from") or r.get("known_by")):
            return False  # a knowledge boundary is required wherever it is placed (Private, Secret): it never rests
        if v21 and kind in ("fact", "thread") and overuse.exempt_from_rest(kind, r.get("predicate"), settled):
            return False  # packet-v21: how two stand, and a thread just settled, hold for every reply
        return (kind, ident(r)) in rest and ident(r) not in g.named and not hit(r)
    awake = [r for r in rows if not tired(r)]
    g.rested += len(rows) - len(awake)
    return awake


def _row_dedup_key(f: Mapping[str, Any]) -> tuple[Any, ...]:
    """Entity-ID-aware semantic grouping key for packet-v22 pre-cap fact deduplication."""
    sid = (f.get("subject_entity") or {}).get("id") or norm(f.get("subject") or "")
    oid = (f.get("object_entity") or {}).get("id") or norm(f.get("object") or "")
    tg = f.get("toward_guise")
    guise_id = str(tg.get("disguise")) if isinstance(tg, Mapping) and tg.get("disguise") else None
    return (
        sid,
        f.get("predicate"),
        oid,
        f.get("polarity") or "positive",
        condition_slot(f),
        guise_id,
        f.get("knowledge"),
        tuple(sorted(f.get("known_by") or ())),
        tuple(sorted(f.get("hidden_from") or ())),
        f.get("knowledge_scope"),
        bool(f.get("gone")),
        bool(f.get("disputed_by")),
        f.get("when_happened") or "",
        f.get("timeline"),
    )


def _row_priority(f: Mapping[str, Any]) -> int:
    """Preference among near-duplicate facts: locked > story > carried > canon."""
    if f.get("locked"):
        return 3
    if not f.get("canon") and not f.get("carried"):
        return 2
    if f.get("carried"):
        return 1
    return 0


def dedup_facts_v22(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """packet-v22 (PHASE-76): entity-ID-aware pre-cap deduplication so paraphrased or canon/story duplicate facts do
    not consume `facts_limit` / `events_limit` slots. Strictly respects polarity, condition slot, guise, knowledge
    boundaries, and event turn distance (`|Δturn| > 1` events are never merged)."""
    if len(rows) < 2:
        return rows
    kept: list[dict[str, Any]] = []
    by_key: dict[tuple[Any, ...], list[int]] = {}
    for row in rows:
        k = _row_dedup_key(row)
        val = str(row.get("value") or "")
        dup_idx: int | None = None
        for idx in by_key.get(k, ()):
            prev = kept[idx]
            if row.get("predicate") == "event":
                t1, t2 = prev.get("turn"), row.get("turn")
                if t1 is not None and t2 is not None and abs(int(t1) - int(t2)) > 1:
                    continue
            pval = str(prev.get("value") or "")
            if (not val and not pval) or _similar_fact_content(pval, val):
                dup_idx = idx
                break
        if dup_idx is None:
            by_key.setdefault(k, []).append(len(kept))
            kept.append(row)
        elif _row_priority(row) > _row_priority(kept[dup_idx]):
            kept[dup_idx] = row
    return kept


def soft_order_threads_v22(
    picked: list[dict[str, Any]],
    streaks: Mapping[tuple[str, str], int],
    rest_after: int,
    g: Gathered,
    *,
    settled: bool = False,
) -> list[dict[str, Any]]:
    """packet-v22 (K45): soft-decay ordering for supportive threads. Fresh threads keep priority; streaks in
    `[rest_after, rest_after + HARD_FATIGUE_EXTRA)` are demoted behind fresher threads rather than hard-banned;
    only streaks `>= rest_after + HARD_FATIGUE_EXTRA` take a 1-turn cool-down."""
    if not streaks:
        return picked
    cap = rest_after + overuse.HARD_FATIGUE_EXTRA
    fresh: list[dict[str, Any]] = []
    decayed: list[tuple[int, int, dict[str, Any]]] = []
    for idx, t in enumerate(picked):
        tid = str(t["id"])
        exempt = (
            bool(t.get("hidden_from") or t.get("known_by"))
            or overuse.exempt_from_rest("thread", t.get("predicate"), settled)
            or tid in g.named
        )
        streak = 0 if exempt else streaks.get(("thread", tid), 0)
        if streak >= cap:
            g.rested += 1
            continue
        if streak >= rest_after:
            decayed.append((streak, idx, t))
        else:
            fresh.append(t)
    decayed.sort(key=lambda x: (x[0], x[1]))
    return fresh + [t for _, _, t in decayed]


def soft_order_story_v22(
    story_lines: list[Line],
    streaks: Mapping[tuple[str, str], int],
    rest_after: int,
    g: Gathered,
) -> list[Line]:
    """packet-v22 (K45): soft-decay ordering for `<Story>` scene summaries (story-so-far never decays or rests)."""
    if not streaks or not story_lines:
        return story_lines
    cap = rest_after + overuse.HARD_FATIGUE_EXTRA
    fresh: list[Line] = []
    decayed: list[tuple[int, int, Line]] = []
    for idx, line in enumerate(story_lines):
        if '<Summary kind="story"' in line.xml:
            fresh.append(line)
            continue
        streak = streaks.get(overuse.key(line.kind, line.ref), 0)
        if streak >= cap:
            g.rested += 1
            continue
        if streak >= rest_after:
            decayed.append((streak, idx, line))
        else:
            fresh.append(line)
    decayed.sort(key=lambda x: (x[0], x[1]))
    return fresh + [line for _, _, line in decayed]
