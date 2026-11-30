"""Belief/forgot epistemic lines and carry/regression story helpers."""

from __future__ import annotations

from typing import Any
from uuid import UUID
from xml.sax.saxutils import escape as xml_escape, quoteattr
import dataclasses

from collections.abc import Collection, Mapping
import psycopg

from ..carry import Carried
from ..entities import norm
from ..facts import STANDING, _knowledge_attrs, _ref as assertion_ref, fact_entry, relevant_facts, thread_entry
from ..packet import (
    ABOUT_POLICIES,
    CARRY_POLICIES,
    CAUSE_POLICIES,
    LABEL_POLICIES,
    Line,
    V21_POLICIES,
    hidden_entry,
)
from ..threads import relevant_threads
from .. import carry, scene, summaries, variants

from .options import Gathered, REGRESSION_MAX, RecallOptions
from .casting import _side_names
from .gating import _moded, _private, _rested, _scoped, present_leaks
BELIEFS_MAX = 2  # packet-v21: lines of what someone believes, at most


FORGOT_MAX = 2  # packet-v21: lines of what someone no longer remembers, at most


def belief_line(b: dict[str, Any]) -> str:
    """A held belief as its own line (PHASE-66): who believes it and what, with the row's knowledge marks; never a
    <Fact>."""
    who = b.get("subject") or "?"
    if b.get("timeline"):  # a previous timeline's (a regression link): nobody here knows it (ADR 0085 item 5)
        where = f" timeline={quoteattr(b['timeline'])}"
    elif b.get("carried"):  # what an earlier chat this one continues had its holder believe (ADR 0085 item 4)
        where = ' source="carried"'
    else:
        where = f" turn=\"{b['turn'] if b.get('turn') is not None else b['position']}\""
    return (f"    <Belief by={quoteattr(who)}{where}{_knowledge_attrs(b)}>"
            f"{xml_escape(who + ' believes: ' + (b.get('value') or ''))}</Belief>")


def belief_lines(g: Gathered, view: dict[str, Any], r: Any, query: str, previous_ai: str, in_context: set[str],
                 options: RecallOptions, aliases: dict[str, frozenset[str]] | None = None,
                 rest: frozenset[tuple[str, str]] = frozenset()) -> list[Line]:
    """packet-v21: at most BELIEFS_MAX held beliefs (`view["beliefs"]`, `status == "held"`; an ended one never) of a
    character in the scene or named, ranked as facts are, then the newest. Each is a <Belief> line: what that
    character believes, never narration. Private as a fact of that character's mind is (a strict chat keeps one kept
    from no one readable in <Private>, as an unspoken feeling, `quiet_feeling`); one that repeats a secret kept from
    someone present is left out (`secret_gate`)."""
    if r is None:
        return []
    present = scene.names(g.cast, r, aliases)
    keys = set(g.cast)
    held = [b for b in view.get("beliefs") or () if b.get("status", "held") == "held"  # carried: held when carried
            and b.get("subject") and (b.get("carried") or b.get("host_logical_id") not in in_context)]
    held = [b for b in held if scene.key(r, b["subject"]) in keys
            or any(n in norm(query) for n in _side_names(b, "subject", r, aliases))]
    held = _rested(held, "belief", rest, g, v21=True)  # supportive: a tired one rests as a fact does
    if not held:
        return []
    ranked = relevant_facts(held, query, previous_ai, in_context, len(held), persona=r.persona_names, present=present,
                            aliases=aliases, named=g.named, ontology=True)
    chosen = {id(b) for b in ranked}
    ranked += sorted((b for b in held if id(b) not in chosen), key=lambda b: b["position"], reverse=True)
    picked: list[dict[str, Any]] = []
    for b in ranked:
        if len(picked) >= BELIEFS_MAX:
            break
        if not _private(b, g.cast, r, True) and present_leaks(b.get("value"), view.get("secrets") or [], present):
            if options.policy in LABEL_POLICIES:
                g.hidden_entries.append(hidden_entry("belief", {"assertion": b["id"]}, b.get("turn"), "secret_gate"))
            continue
        picked.append(b)
    lines = [_scoped(Line("belief", belief_line(b), assertion_ref(b), None if b.get("carried") else b.get("turn"),
                          f"{b['subject']} believes: {b.get('value') or ''}", b.get("value") or "",
                          {"hidden_from": list(b["hidden_from"])} if b.get("hidden_from") else {},
                          _private(b, g.cast, r, True)), b, True) for b in picked]
    return _moded(lines, picked, g, r, options)


def forgot_lines(g: Gathered, view: dict[str, Any], r: Any, options: RecallOptions,
                 in_context: Collection[str] = (), rest: frozenset[tuple[str, str]] = frozenset(),
                 aliases: dict[str, frozenset[str]] | None = None) -> list[Line]:
    """packet-v21: what a character in the scene no longer remembers (`view["forgotten"]`, each entry's `withdrew`),
    at most FORGOT_MAX lines, the newest first, as <Forgot> lines. Each takes the budget class of the fact it withdrew
    (`marks["class"]`: lead for how two stand, facts otherwise). A withdrawn text that repeats a secret kept from
    someone present is left out (`secret_gate`). Private and moded as the forgetting row itself is."""
    if r is None or not view.get("forgotten"):
        return []
    present = scene.names(g.cast, r, aliases)
    out: list[Line] = []
    rows: list[dict[str, Any]] = []
    stored = {x["id"]: x for x in (view.get("assertions") or view["facts"])}
    for e in _rested(list(view["forgotten"]), "forgot", rest, g, v21=True):
        if len(out) >= FORGOT_MAX:
            break
        who = e.get("who") or e.get("subject")
        if (not who or e.get("carried") or scene.key(r, who) not in g.cast
                or (e.get("host_logical_id") in in_context and not e.get("held_off"))):  # D3: the prompt says it
            continue
        for w in e.get("withdrew") or ():
            if len(out) >= FORGOT_MAX:
                break
            text = w.get("text") or ""
            if not text:
                continue
            turn = e["turn"] if e.get("turn") is not None else e.get("position")
            # the line says what was known: it is as private as that fact was (its marks as stored, before the
            # forgetting took the forgetter out of known_by), or as the forgetting is when the fact was not limited
            src = stored.get(w.get("id")) or {}
            marked = ({**e, **{k: src.get(k) for k in ("knowledge", "known_by", "hidden_from", "knowledge_scope")}}
                      if src.get("knowledge") == "limited" else e)
            if marked.get("known_by"):  # whoever forgot it no longer knows it: never listed as knowing
                gone_from = {scene.key(r, n) for n in (who, *(src.get("forgotten_by") or ()))}
                marked = {**marked, "known_by": [n for n in marked["known_by"]
                                                 if scene.key(r, n) not in gone_from] or None}
            # a line every present character may read must not say a secret kept from one of them (a private one is
            # isolated by its marks, as the fact it withdrew was)
            if not _private(marked, g.cast, r, True) and present_leaks(text, view.get("secrets") or [], present):
                if options.policy in LABEL_POLICIES:
                    g.hidden_entries.append(hidden_entry("forgot", {"assertion": e["id"], "withdrew": w.get("id")},
                                                         e.get("turn"), "secret_gate"))
                continue
            xml = (f"    <Forgot by={quoteattr(who)} turn=\"{turn}\"{_knowledge_attrs(marked)}>"
                   f"{xml_escape(who + ' does not remember: ' + text)}</Forgot>")
            ref = {**assertion_ref(e), "withdrew": w.get("id")}
            out.append(_scoped(Line("forgot", xml, ref, e.get("turn"), f"{who} does not remember: {text}", text,
                                    {"class": "lead" if w.get("predicate") in STANDING else "facts",
                                     **({"hidden_from": list(marked["hidden_from"])} if marked.get("hidden_from")
                                        else {})},
                                    _private(marked, g.cast, r, True)), marked, True))
            rows.append({**marked, "id": e["id"]})
    return _moded(out, rows, g, r, options)


def regression_lines(g: Gathered, view: dict[str, Any], r: Any, query: str, previous_ai: str, in_context: set[str],
                     options: RecallOptions, aliases: dict[str, frozenset[str]] | None = None) -> list[Line]:
    """packet-v20 (PHASE-60 S6, ADR 0085 item 5): what the characters a regression link names remember of the previous
    timeline (`view["regression"]`), as the lines of its own <Regression> group. Facts are ranked as facts are
    (`relevant_facts`), threads as threads are (`relevant_threads`: open and mentioned); the two are merged by how the
    message names them (in the user's message, then in the previous reply, then by its words only), then each list's own
    order, the newer source position first on a tie; at most REGRESSION_MAX. Each line says timeline="previous" and its
    rememberers as known_by, and no turn (none of this chat's); private (limited knowledge), through this chat's memory
    mode (`_moded`: strict mode withholds it as a Secret line, a narrator who does not remember it never sees it). Its
    marks name its rememberers (`remembered_by`), a Secret line's too. None of them is a fact, a <Cast> line, a gone pin,
    a thread, a settled line or a return mark. Every other policy: none."""
    if options.policy not in CARRY_POLICIES or r is None or not view.get("regression"):
        return []
    rows = [{**x, "timeline": "previous"} for x in view["regression"]]
    persona = r.persona_names
    facts = relevant_facts([x for x in rows if x["line"] == "fact"], query, previous_ai, in_context, len(rows),
                           options.events_limit, persona, scene.names(g.cast, r, aliases),
                           causes=options.policy in CAUSE_POLICIES, aliases=aliases,
                           **({"ontology": True} if options.policy in V21_POLICIES else {}))
    thread_rows = [x for x in rows if x["line"] == "thread"]
    # packet-v21: what the rememberers believed in that timeline, as beliefs (`line: "belief"`), never as facts
    believed = (relevant_facts([x for x in rows if x["line"] == "belief"], query, previous_ai, in_context, len(rows),
                               persona=persona, present=scene.names(g.cast, r, aliases), aliases=aliases,
                               ontology=True)
                if options.policy in V21_POLICIES else [])
    if options.policy in V21_POLICIES:  # packet-v21: a promise kept or broken in that timeline is remembered too
        threads = carry.regression_threads(thread_rows, query, previous_ai, in_context, len(rows), persona,
                                           about=options.policy in ABOUT_POLICIES, aliases=aliases)
    else:
        threads = relevant_threads(thread_rows, query, previous_ai, in_context, len(rows),
                                   persona, about=options.policy in ABOUT_POLICIES, aliases=aliases)
    said, before = norm(query), norm(previous_ai)

    def mention(x: dict[str, Any]) -> int:
        names = {n for n in variants.widened(x.get("names") or [], aliases) if len(n) >= 2} - persona
        return 2 if any(n in said for n in names) else (1 if any(n in before for n in names) else 0)

    ranked = ([(x, i) for i, x in enumerate(facts)] + [(x, i) for i, x in enumerate(threads)]
              + [(x, i) for i, x in enumerate(believed)])
    ranked.sort(key=lambda p: (-mention(p[0]), p[1], -(p[0].get("position") or 0)))
    picked = [x for x, _ in ranked[:REGRESSION_MAX]]
    cause = options.policy in CAUSE_POLICIES
    lines = []
    for x in picked:
        if x["line"] == "belief":
            line = Line("belief", belief_line(x), assertion_ref(x), None,
                        f"{x.get('subject')} believes: {x.get('value') or ''}", x.get("value") or "", {}, True)
        else:
            line = (fact_entry(x, True, False, cause, options.history_marks) if x["line"] == "fact"
                    else thread_entry(x, True))
        lines.append(dataclasses.replace(line, turn=None, marks={**line.marks,
                                                                 "remembered_by": list(x.get("known_by") or ())}))
    by_id = {x["id"]: x for x in picked}
    out: list[Line] = []
    for line in _moded(lines, picked, g, r, options):
        row = by_id.get(line.ref.get("assertion"))
        if row is not None and "remembered_by" not in line.marks:  # a strict Secret line still says who remembers
            line = dataclasses.replace(line, marks={**line.marks, "remembered_by": list(row.get("known_by") or ())})
        out.append(line)
    return out


def carried_story(view: Mapping[str, Any], secrets: list[dict[str, Any]], present: frozenset[str],
                  hidden_entries: list[dict[str, Any]] | None = None) -> Line | None:
    """packet-v20 (PHASE-60 S6, ADR 0085 item 4): the story so far of the earlier chat a `continue` link carries, as one
    <Summary scope="earlier chat"> line (its provenance the link and the source's summary). Like this chat's own
    summaries, none when it repeats a secret this chat still keeps from someone (`summaries.leaks`, PHASE-12 Q3)."""
    held = (view.get("carried") or {})
    story = held.get("story")
    if not story or not story.get("text"):
        return None
    text = str(story["text"])
    ref = {"carried": held["link"], "summary": (story.get("from") or {}).get("summary")}
    if summaries.leaks(text, secrets, present):
        if hidden_entries is not None:
            hidden_entries.append(hidden_entry("summary", ref, None, "secret_gate"))
        return None
    return Line("summary", f'    <Summary scope="earlier chat">{xml_escape(text)}</Summary>', ref, None,
                f"earlier chat: {text}", text)


def carry_record(link: Mapping[str, Any]) -> dict[str, Any]:
    """What a trace records of the carry link its request read (PHASE-60 S6, ADR 0085 item 7): ids as strings, the
    cutoff its reading was taken at, its mode and the characters who remember."""
    return {"link": str(link["id"]), "source": str(link["source_conversation_id"]),
            "commit": str(link["cutoff_commit_id"]), "position": link["cutoff_position"], "mode": link["mode"],
            "names": [str(n) for n in link.get("entity_names") or ()]}


def read_carry(conn: psycopg.Connection, conversation: UUID, policy: str) -> tuple[Carried | None, dict[str, Any] | None]:
    """The chat's carry link in force, as (what it carries, its record), under CARRY_POLICIES only; (None, None)
    otherwise or without a link: nothing read, nothing recorded."""
    if policy not in CARRY_POLICIES:
        return None, None
    link = carry.in_force(conn, conversation)
    return (carry.target_rows(link), carry_record(link)) if link is not None else (None, None)
