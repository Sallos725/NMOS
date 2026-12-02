"""Replaced-value and ended-role stale filtering for current-state questions."""

from __future__ import annotations

from typing import Any
import re

from collections.abc import Callable

from ..facts import STANDING
from ..packet import REPEATS, V21_POLICIES, V22_POLICIES
from .. import spans

from .options import RecallOptions, _QUOTED
from .casting import _aliases, _side, _side_names, subject_names
def _said(fact: dict[str, Any]) -> tuple[str, ...]:
    return tuple(t for t in (fact.get("object"), fact.get("value")) if t)


def replaced_values(facts: list[dict[str, Any]]) -> list[tuple[int, tuple[str, ...], tuple[str, ...]]]:
    """For each selected fact with an earlier version of its own predicate: its current turn, what its earlier versions
    said (object, value) and what it says now (PHASE-31 Q1)."""
    out = []
    for f in facts:
        if f.get("turn") is None:
            continue
        old = tuple(t for h in f.get("history") or ()
                    if h.get("outcome") == "superseded" and h["position"] < f["position"]
                    and h["predicate"] == f["predicate"] for t in _said(h))
        if old:
            out.append((f["turn"], old, _said(f)))
    return out


def _prepare_replaced(replaced: list[tuple[int, tuple[str, ...], tuple[str, ...]]],
                      names_req: spans.PreparedRequest) -> list[tuple[int, tuple[spans.PreparedText, ...],
                                                                      tuple[spans.PreparedText, ...],
                                                                      spans.PreparedRequest]]:
    return [
        (
            cur_turn,
            tuple(spans.prepare_text(t) for t in old),
            tuple(spans.prepare_text(t) for t in now),
            spans.merge_requests(spans.prepare_request(now), names_req),
        )
        for cur_turn, old, now in replaced
    ]


def _states_replaced_prepared(reply: spans.PreparedText, turn: int,
                              prepared: list[tuple[int, tuple[spans.PreparedText, ...],
                                                   tuple[spans.PreparedText, ...], spans.PreparedRequest]],
                              ignore_now: bool = False) -> bool:
    for cur_turn, old_p, now_p, old_req in prepared:
        if turn >= cur_turn or (not ignore_now and any(spans.reuse_prepared(t, reply) >= REPEATS for t in now_p)):
            continue
        if any(spans.reuse_prepared(t, reply, old_req) >= REPEATS for t in old_p):
            return True
    return False


def states_replaced(text: str, turn: int | None, replaced: list[tuple[int, tuple[str, ...], tuple[str, ...]]],
                    names: tuple[str, ...] = (), ignore_now: bool = False) -> bool:
    """An excerpt from before a fact's current version that repeats what that version replaced and not what it says
    now, by the measure that drops an excerpt restating a withheld line (`spans.reuse`, PHASE-31 Q1). Spans of the
    current value and of characters' names are not the old value's."""
    if turn is None or not replaced:
        return False
    reply = spans.prepare_text(text)
    if not reply.squashed:
        return False
    names_req = spans.prepare_request(names)
    for cur_turn, old, now in replaced:
        if turn >= cur_turn or (not ignore_now and any(spans.reuse_prepared(spans.prepare_text(t), reply) >= REPEATS
                                                       for t in now)):
            continue
        old_req = spans.merge_requests(spans.prepare_request(now), names_req)
        if any(spans.reuse_prepared(spans.prepare_text(t), reply, old_req) >= REPEATS for t in old):
            return True
    return False


PLACE_MARKS = frozenset({"located_in"})  # a replaced place: its name's words are marks too (PHASE-31 Q1, amended)


MARKED = STANDING | PLACE_MARKS  # facts the question names that judge what changed although the packet leaves them out


# A place's words are marks only when the question asks where (measured: M0 main lost two answers whose excerpts named
# rooms the characters had passed through, on questions not about where anyone is)
WHERE = re.compile(r"어디|\bwhere\b", re.IGNORECASE)


# A form of address's quoted forms are marks only when the question asks what someone is called (measured: an old
# '도윤 씨' is in the dialogue of most excerpts, and questions about a promise or a key lost them)
CALLED = re.compile(r"부르|불러|부름|호칭|\bcalls?\b|\bcalled\b", re.IGNORECASE)


def _flat(text: str | None) -> str:
    return "".join((text or "").casefold().split())


def _value_marks(fact: dict[str, Any], names: frozenset[str], places: bool = True,
                 calls: bool = True) -> tuple[set[str], set[str]]:
    """What sets one version apart (PHASE-31 Q1, amended 2026-10-05): its quoted forms ('서 선생', '도윤 씨'; not one
    that is only a character's name; for a form of address only when the question asks what someone is called,
    `calls`), and for a place (`located_in`), when the question asks where (`places`), the words of the place's name
    (갈매기, 여관; no character's name). Prose words (친구, 말투) are none: an older excerpt says them about anything.
    Returns (quoted forms, spaces squashed; words)."""
    text = " ".join(t for t in (fact.get("object"), fact.get("value")) if t)
    quoted = {_flat(q) for q in _QUOTED.findall(text)} if calls or fact.get("predicate") != "addresses" else set()
    words: set[str] = set()
    if places and fact.get("predicate") in PLACE_MARKS:
        words = {w.casefold() for w in re.findall(r"\w+", fact.get("object") or "") if len(w) >= 2}
    return ({q for q in quoted if len(q) >= 2 and q not in names},
            {w for w in words if not any(w in n or n in w for n in names)})


def replaced_marks(facts: list[dict[str, Any]], names: frozenset[str], places: bool = True,
                   calls: bool = True) -> list[tuple[int, set[str], set[str], set[str], set[str]]]:
    """For each fact with an earlier version of its own predicate: its current turn, the marks of what its earlier
    versions said that the current one does not (quoted, words), and the current version's own (quoted, words).
    For conditional `addresses` (PHASE-64), a quoted form still active in another current condition slot for the same
    pair is not treated as replaced."""
    active_addr: dict[tuple[str, str], str] = {}
    if calls:
        for f in facts:
            if f["predicate"] == "addresses" and f.get("polarity", "positive") != "negative":
                pair = (_flat(str((f.get("subject_entity") or {}).get("id") or f.get("subject") or "")),
                        _flat(str((f.get("object_entity") or {}).get("id") or f.get("object") or "")))
                active_addr[pair] = active_addr.get(pair, "") + " " + _flat(f.get("value"))
    out = []
    for f in facts:
        if f.get("turn") is None:
            continue
        now_q, now_w = _value_marks(f, names, places, calls)
        cur = _flat(" ".join(t for t in (f.get("object"), f.get("value")) if t))
        if calls and f["predicate"] == "addresses":
            pair = (_flat(str((f.get("subject_entity") or {}).get("id") or f.get("subject") or "")),
                    _flat(str((f.get("object_entity") or {}).get("id") or f.get("object") or "")))
            cur = cur + " " + active_addr.get(pair, "")
        old_q: set[str] = set()
        old_w: set[str] = set()
        for h in f.get("history") or ():
            if h.get("outcome") == "superseded" and h["position"] < f["position"] and h["predicate"] == f["predicate"]:
                q, w = _value_marks(h, names, places, calls)
                old_q |= {m for m in q if m not in cur}
                old_w |= {m for m in w if m not in cur}
        if old_q or old_w:
            out.append((f["turn"], old_q, old_w, now_q, now_w))
    return out


def _has(text: str, quoted: set[str], words: set[str]) -> bool:
    """A quoted form anywhere (spaces ignored), or a word at the start of one of the text's words (a particle after it:
    여관이)."""
    flat = _flat(text)
    return any(q in flat for q in quoted) or any(t.startswith(w) for t in re.findall(r"\w+", text.casefold())
                                                for w in words)


def states_marked(text: str, turn: int | None, marks: list[tuple[int, set[str], set[str], set[str], set[str]]],
                  ignore_now: bool = False) -> bool:
    """An excerpt from before a fact's current version that holds a mark of what that version replaced and none of the
    current version's (PHASE-31 Q1, amended). `ignore_now`: whether it holds an old mark at all."""
    if turn is None or not marks:
        return False
    flat = _flat(text)
    text_words: tuple[str, ...] | None = None

    def has(quoted: set[str], words: set[str]) -> bool:
        nonlocal text_words
        if quoted and any(q in flat for q in quoted):
            return True
        if not words:
            return False
        if text_words is None:
            text_words = tuple(re.findall(r"\w+", text.casefold()))
        return any(t.startswith(w) for t in text_words for w in words)

    return any(turn < cur_turn and has(old_q, old_w) and (ignore_now or not has(now_q, now_w))
               for cur_turn, old_q, old_w, now_q, now_w in marks)


def asks_about_old(fact: dict[str, Any], query: str, names: frozenset[str]) -> bool:
    """The question names what a fact's earlier version said and its current one does not ("왜 여관에서 나왔어?"): it
    asks about the change, so that fact leaves the old excerpts in (PHASE-31 Q1, amended; measured on the synthetic cut
    at turn 120). A word of two or more characters at the start of a word of the question; no character's name."""
    cur = _flat(" ".join(t for t in (fact.get("object"), fact.get("value")) if t))
    olds = {w.casefold() for h in fact.get("history") or ()
            if h.get("outcome") == "superseded" and h["predicate"] == fact["predicate"]
            for w in re.findall(r"\w+", " ".join(t for t in (h.get("object"), h.get("value")) if t))}
    olds = {w for w in olds if len(w) >= 2 and w not in cur and not any(w in n or n in w for n in names)}
    return any(t.startswith(w) for t in re.findall(r"\w+", query.casefold()) for w in olds)


# packet-v22: first-person pronouns referring to the persona as subject/object ("서하가 나를 뭐라고 불러?").
_FIRST_PERSON_REF_V22 = re.compile(
    r"(?<![가-힣])(?:나를|날|나한테|내게|내가|나는|저를|절|저한테|제게|제가|저는)(?![가-힣])|\b(?:me|my|myself|i)\b",
    re.IGNORECASE,
)


def named_facts(facts: list[dict[str, Any]], query: str, r: Any,
                aliases: dict[str, frozenset[str]] | None, *, v22: bool = False) -> list[dict[str, Any]]:
    """Standing facts and places the question names (both of a pair; a place's subject), whether or not the packet
    holds them: the prompt may hold the current version, and the excerpt of the replaced one would contradict it
    (PHASE-31 Q1, amended). The persona's names count here (and first-person pronouns under `v22=True`)."""
    q = " ".join(query.casefold().split())
    persona = {" ".join(n.casefold().split()) for n in (r.persona_names if r is not None else ())}
    has_fp = v22 and bool(_FIRST_PERSON_REF_V22.search(query))

    def named(f: dict[str, Any], role: str) -> bool:
        side = _side_names(f, role, r, aliases)
        if r is not None and f.get(role) and r.is_persona(f.get(f"{role}_type"), f.get(role)):
            if has_fp:
                return True
            side |= {n for n in persona if len(n) >= 2}
        return any(n in q for n in side)

    return [f for f in facts if f["predicate"] in MARKED and f.get("history") and named(f, "subject")
            and (f["predicate"] in PLACE_MARKS or named(f, "object"))]


def _ended_role(f: dict[str, Any]) -> bool:
    return f.get("predicate") == "role_toward" and f.get("polarity") == "negative"


def ended_role_kept(f: dict[str, Any], facts: list[dict[str, Any]], query: str, r: Any = None,
                    aliases: dict[str, frozenset[str]] | None = None) -> bool:
    """An ended role a question about now still gets (PHASE-31 Q2): no fact about the same two is current, and the
    question names both. Then the ended role is all there is to say about them."""
    pair = {_side(f, "subject"), _side(f, "object")}
    if any(g is not f and g.get("polarity") != "negative" and {_side(g, "subject"), _side(g, "object")} == pair
           for g in facts):
        return False
    q = " ".join(query.casefold().split())
    return all(any(n in q for n in _side_names(f, role, r, aliases)) for role in ("subject", "object"))


def _replaced_judge(view: dict[str, Any], selected: list[dict[str, Any]], query: str, previous_ai: str,
                    options: RecallOptions, names_of: dict[int, Any]) -> Callable[..., bool] | None:
    """packet-v12's test for an excerpt that says a value a fact's current version replaced (PHASE-31 Q1, amended), or
    None when no fact gives one: the selected facts by reused spans, the facts the question names by marks (a place's
    words only when it asks where, a form of address's quoted forms only when it asks what someone is called); a fact
    whose old value the question itself names is not judged."""
    r = view["resolution"]  # characters' names are never an old value's spans or marks
    people = (*r.persona_names, *(n for e in r.entities() if e.get("type") == "character"
                                  for n in (e["name"], *e.get("names", ())))) if r is not None else ()
    flat_names = frozenset(_flat(n) for n in people if len(_flat(n)) >= 2)
    replaced = replaced_values([f for f in selected if not asks_about_old(f, query, flat_names)])
    named = named_facts(view["facts"], query, r, _aliases(r, query, previous_ai, options, view, names_of)
                        if r is not None else None, v22=options.policy in V22_POLICIES)
    marks = replaced_marks([f for f in named if not asks_about_old(f, query, flat_names)], flat_names,
                           bool(WHERE.search(query)), bool(CALLED.search(query)))
    if not replaced and not marks:
        return None
    people_req = spans.prepare_request(people)
    if options.policy in V21_POLICIES:  # packet-v21: a replaced value counts only in an excerpt about its subject
        aliases = _aliases(r, query, previous_ai, options, view, names_of) if r is not None else None
        judged = [f for f in selected if not asks_about_old(f, query, flat_names)]
        by_subject = [(_prepare_replaced(rv, people_req), names)
                      for f in judged if (rv := replaced_values([f])) and (names := subject_names(f, r, aliases))]

        def stale_v21(text: str, turn: int | None, ignore_now: bool = False) -> bool:
            if turn is None:
                return False
            if by_subject:
                flat = " ".join(text.casefold().split())
                reply: spans.PreparedText | None = None
                for prep, names in by_subject:
                    if not any(turn < cur_turn for cur_turn, _, _, _ in prep):
                        continue
                    if not any(n in flat for n in names):
                        continue
                    if reply is None:
                        reply = spans.prepare_text(text)
                        if not reply.squashed:
                            break
                    if _states_replaced_prepared(reply, turn, prep, ignore_now):
                        return True
            return states_marked(text, turn, marks, ignore_now)
        return stale_v21

    prepared = _prepare_replaced(replaced, people_req)

    def stale(text: str, turn: int | None, ignore_now: bool = False) -> bool:
        if turn is None:
            return False
        if prepared and any(turn < cur_turn for cur_turn, _, _, _ in prepared):
            reply = spans.prepare_text(text)
            if reply.squashed and _states_replaced_prepared(reply, turn, prepared, ignore_now):
                return True
        return states_marked(text, turn, marks, ignore_now)
    return stale
