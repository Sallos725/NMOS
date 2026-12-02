"""Cast groups, gone/presence tracking, return gaps, settled threads, and told lines."""

from __future__ import annotations

from typing import Any
import dataclasses

from collections.abc import Callable, Collection, Iterable, Mapping

from ..entities import norm
from ..facts import SITUATIONAL_ADDRESS_MAX, fact_entry, relevant_facts, settled_entry, thread_entry, told_entry
from ..gone import is_gone_place, is_gone_status, is_gone_vital
from ..packet import (
    BEFORE_POLICIES,
    CAST_EXTRA,
    CAUSE_POLICIES,
    GONE_POLICIES,
    HAPPENED_POLICIES,
    LABEL_POLICIES,
    Line,
    NAMED_POLICIES,
    RETURN_GAP_POLICIES,
    SETTLED_POLICIES,
    TOLD_POLICIES,
    V21_POLICIES,
    V22_POLICIES,
    hidden_entry,
)
from ..predicates import address_slot
from ..repairs import slot as condition_slot
from ..threads import similarity
from .. import absence, scene, summaries

from .options import (
    CAST_GOALS,
    CAST_ITEMS,
    CAST_MAX,
    CAST_PREDICATES,
    GONE_MAX,
    Gathered,
    PIN_EXTRA,
    RecallOptions,
    Shown,
    TOLD_MAX,
)
from .gating import (
    _moded,
    _private,
    _rested,
    _scoped,
    entry_v21,
    guise_row,
    present_leaks,
    slot_key,
    slot_siblings,
)
CAST_PEERS = 2  # packet-v21: feelings toward and forms of address for other scene characters, per <Cast> group


CAST_PREDICATES_V21 = (*CAST_PREDICATES, "addresses", "vital_status", "holds_rank", "cover_identity")


CAST_ONTOLOGY = ("vital_status", "holds_rank", "cover_identity")  # packet-v21: one each, the newest, as extras


def _select_address_slots(
    rows: Iterable[dict[str, Any]],
    eligible: Callable[[dict[str, Any]], bool],
    limit: int,
    priority_target: Callable[[dict[str, Any]], bool] | None = None,
) -> list[dict[str, Any]]:
    """Select up to `limit` target characters' `addresses` slots (public, private, and up to
    `SITUATIONAL_ADDRESS_MAX` situational slots per target). When `priority_target` is given (packet-v22),
    targets mentioned in the current query are placed ahead of unmentioned ones."""
    ordered = sorted(
        (f for f in rows if f["predicate"] == "addresses" and f.get("polarity") != "negative"
         and f.get("object") and f.get("subject_type") in (None, "character") and eligible(f)),
        key=(lambda f: (bool(priority_target(f)), f["position"])) if priority_target else (lambda f: f["position"]),
        reverse=True,
    )
    whom: list[str] = []
    slots: dict[str, dict[tuple[str, ...], dict[str, Any]]] = {}
    for f in ordered:
        k = norm(f["object"])
        if k not in slots:
            if len(whom) >= limit:
                continue
            whom.append(k)
            slots[k] = {}
        held = slots[k]
        slot = address_slot(f)
        situational = sum(1 for x in held if x[0] == "situational")
        if slot not in held and (slot[0] != "situational" or situational < SITUATIONAL_ADDRESS_MAX):
            held[slot] = f
    return [f for k in whom for f in slots[k].values()]


def cast_facts_v21(facts: list[dict[str, Any]], to_persona: Callable[[dict[str, Any]], bool],
                   to_cast: Callable[[dict[str, Any]], bool],
                   containers: Mapping[str, dict[str, Any]] | None = None,
                   priority_target: Callable[[dict[str, Any]], bool] | None = None,
                   ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """packet-v21's <Cast> group, as (what `cast_facts` picks: the Inspector's rule and packet-v20's group, unchanged;
    the extra lines): the character's newest feeling toward each other scene character (`to_cast`, not the persona), at
    most CAST_PEERS of them, and how they address the persona and each other scene character, at most CAST_PEERS + 1
    of them, newest first (or query-named targets first under packet-v22 via `priority_target`). A form of address is
    one line per condition slot (PHASE-64, `predicates.address_slot`): a pair's public and private forms both show,
    each with its label, and its situational ones at most `facts.SITUATIONAL_ADDRESS_MAX`, the newest, as everywhere
    else."""
    pick = cast_facts(facts, to_persona)
    newest = sorted((f for f in facts if f.get("polarity") != "negative" and f.get("object")
                     and f.get("subject_type") in (None, "character")), key=lambda f: f["position"], reverse=True)
    extra: list[dict[str, Any]] = []
    # a pick with other condition slots (extract-v21): all its slots go together, as an extra bundle
    for f in list(pick):
        group = slot_siblings(f, facts)
        if len(group) > 1:
            pick.remove(f)
            extra += [x for x in group if x not in extra]
    for f in [x for x in pick if x["predicate"] == "possesses"]:  # where each item carried is kept (contained_in)
        if (where := (containers or {}).get(norm(f.get("object") or ""))) is not None and where not in extra:
            extra.append(where)
    for p in CAST_ONTOLOGY:  # whether they live, their rank, their cover: the newest of each
        rows = sorted((f for f in facts if f["predicate"] == p and f.get("polarity") != "negative"),
                      key=lambda f: f["position"], reverse=True)
        extra += rows[:1]
    seen: set[str] = set()
    for f in newest:
        if f["predicate"] == "feels_toward" and to_cast(f) and not to_persona(f) and norm(f["object"]) not in seen \
                and len(seen) < CAST_PEERS:
            seen.add(norm(f["object"]))
            extra.append(f)
    extra += _select_address_slots(
        newest,
        lambda f: to_persona(f) or to_cast(f),
        CAST_PEERS + 1,
        priority_target=priority_target,
    )
    return pick, extra


def persona_address_facts(
    facts: list[dict[str, Any]],
    to_cast: Callable[[dict[str, Any]], bool],
    priority_target: Callable[[dict[str, Any]], bool] | None = None,
) -> list[dict[str, Any]]:
    """packet-v22: how the persona addresses scene characters (query-named targets prioritized first, up to
    `CAST_PEERS + 1` targets, honoring per-condition slots)."""
    return _select_address_slots(facts, to_cast, CAST_PEERS + 1, priority_target=priority_target)


def _extra(line: Line, bundle: Any = True) -> Line:
    """packet-v21: a <Cast> line packet-v20's group never had, marked so the compiler places it after the others and
    within its bound (`packet.CAST_EXTRA`); lines of one `bundle` (a pair's forms of address) are placed together."""
    return dataclasses.replace(line, marks={**line.marks, CAST_EXTRA: bundle})


PERSONA_CAST_PREDICATES = ("located_in", "has_status", "possesses")


def persona_cast_facts(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """packet-v21: the persona's own group in <Cast>: where they are, their condition and what they carry (newest, at
    most CAST_ITEMS), so a reply to a message that never names them (Korean drops the subject) still knows the
    persona is hurt, disguised or armed."""
    rows = sorted((f for f in facts if f["predicate"] in PERSONA_CAST_PREDICATES and f.get("polarity") != "negative"),
                  key=lambda f: f["position"], reverse=True)
    return ([f for f in rows if f["predicate"] == "located_in"][:1] + [f for f in rows if f["predicate"] == "has_status"][:1]
            + [f for f in rows if f["predicate"] == "possesses"][:CAST_ITEMS])


def cast_facts(facts: list[dict[str, Any]], to_persona: Callable[[dict[str, Any]], bool]) -> list[dict[str, Any]]:
    """What <Cast> says of one character (ADR 0043), from their current facts: the newest place and condition, the
    newest feeling toward the persona, and up to CAST_ITEMS things they carry, newest first. The Inspector's state
    block uses the same rule (PHASE-12 step 6)."""
    facts = sorted((f for f in facts if f["predicate"] in CAST_PREDICATES and f.get("polarity") != "negative"
                    and f.get("subject_type") in (None, "character")), key=lambda f: f["position"], reverse=True)
    pick = [f for f in facts if f["predicate"] == "located_in"][:1]
    pick += [f for f in facts if f["predicate"] == "has_status"][:1]
    pick += [f for f in facts if f["predicate"] == "feels_toward" and f.get("object") and to_persona(f)][:1]
    return pick + [f for f in facts if f["predicate"] == "possesses"][:CAST_ITEMS]


def cast_groups(view: dict[str, Any], cast: dict[str, str], r: Any, query: str, options: RecallOptions,
                in_context: set[str] = frozenset(), aliases: dict[str, frozenset[str]] | None = None,
                pins: Iterable[str] = (), added: Collection[str] = (), shown_v21: Shown | None = None
                ) -> tuple[list[tuple[str, list[Line]]], set[Any]]:
    """Each scene character's current state as the lines it is (PHASE-12 Q4, ADR 0043): place, condition, feeling
    toward the persona, what they carry, and, for a character the message names, their open goals, the one the
    message is about first: an open goal can be long over without a turn saying so (K23), and every request would
    carry it. Up to CAST_MAX characters, the persona left out. A line only some of the scene know stays in its section
    (its Private handling), and a narrator's unknowns are left out (ADR 0035). Returns the groups and the assertions
    they use. A canon fact whose text the prompt held is not said again (D3, ADR 0047). With `aliases`
    (`name_variants`, ADR 0058) the characters the user's message names come first: a given name in the previous
    reply brings more characters into the scene, and the one asked about must keep its group.

    `pins` (packet-v20, PHASE-60 S8, ADR 0087 item 2): the request's pinned characters' keys, in pin order; `added`,
    those in `cast` only because they are pinned. The cast's own groups are chosen as before without them; then each
    pinned character without one of those gets a group of the same shape, at most PIN_EXTRA, in pin order, from its
    own chat's rows only (a row carried from another chat never fills one).

    `shown_v21` (packet-v21): each group also holds the character's feelings toward and forms of address for the other
    scene characters (`cast_facts_v21`), lines are written by `entry_v21` (feeling detail, no public clause that says a
    secret), and the persona has a group of its own after the others (`persona_cast_facts`)."""
    v21 = shown_v21 is not None
    v22 = v21 and options.policy in V22_POLICIES
    persona = scene.key(r, scene.PERSONA)
    said = norm(query)
    named_keys = (
        frozenset(k for k in cast if any(n in said for n in scene.names({k: cast[k]}, r, aliases)))
        if v22 and said else frozenset()
    )
    priority_target = (lambda f: scene.key(r, f["object"]) in named_keys) if named_keys else None
    left_out = frozenset(view.get("excluded") or ())  # PHASE-47: not a character, so no <Cast> group
    order = [k for k in cast if k != persona and str(k) not in left_out and k not in added]
    if aliases is not None:
        order.sort(key=lambda k: not any(n in said for n in scene.names({k: cast[k]}, r, aliases)))  # stable
    order = order[:CAST_MAX]
    before, cause = options.policy in BEFORE_POLICIES, options.policy in CAUSE_POLICIES
    happened = options.policy in HAPPENED_POLICIES  # packet-v20 (PHASE-60 S7)

    def shown(row: dict[str, Any]) -> bool:
        if _private(row, cast, r, v21) or (row.get("canon") and row["host_logical_id"] in in_context
                                           and not row.get("held_off")):
            return False
        if row.get("carried"):  # an earlier chat's (ADR 0085): not where a character stands in this one's scene
            return False
        return not options.narrator or scene.narrator_knows(row, options.narrator, r)

    if v21 and view.get("disguises"):  # packet-v21: a guise-held row is read as guise_row reads it
        view = {**view, "facts": [guise_row(f, view) for f in view["facts"]]}
    mine: dict[str, list[dict[str, Any]]] = {}
    unshown_pairs: set[tuple[str, str]] = set()  # packet-v21: a pair with a form of address the scene may not read
    unshown_slots: set[tuple] = set()  # packet-v21: a conditioned fact with a slot the scene may not read
    for f in view["facts"]:
        if f["predicate"] in (CAST_PREDICATES_V21 if v21 else CAST_PREDICATES) and shown(f):
            mine.setdefault(scene.key(r, f["subject"]), []).append(f)
        elif v21 and f["predicate"] == "addresses" and f.get("object"):
            unshown_pairs.add((scene.key(r, f["subject"]), scene.key(r, f["object"])))
        elif v21 and slot_key(f) is not None and condition_slot(f) != ("default",):
            unshown_slots.add(slot_key(f))  # only a row that holds in a condition (extract-v21) counts
    others = {k for k in cast if k != persona and str(k) not in left_out}
    # packet-v21: each item's current container (extract-v21 `contained_in`), for the <Cast> line of who carries it
    containers: dict[str, dict[str, Any]] = {}
    if v21:
        for f in sorted((f for f in view["facts"] if f["predicate"] == "contained_in" and f.get("polarity") != "negative"
                         and shown(f)), key=lambda f: f["position"]):
            containers[norm(f["subject"])] = f
    groups: list[tuple[str, list[Line]]] = []
    used: set[Any] = set()

    def lines_of(k: str) -> list[Line]:
        own = mine.get(k, [])
        if k not in order:  # a group only a pin brings: never from rows carried from another chat (PHASE-60 S8)
            own = [f for f in own if not f.get("carried")]
        to_persona = lambda f: scene.key(r, f["object"]) == persona  # noqa: E731
        more: list[dict[str, Any]] = []
        if v21:
            pick, more = cast_facts_v21(own, to_persona, lambda f: scene.key(r, f["object"]) in others - {k},
                                        containers, priority_target=priority_target)
            # a pair's slots show together or not at all: with one of them private here (or withheld), the pair's
            # forms of address stay in lead and <Private>, as packet-v20 has them
            more = [f for f in more if f["predicate"] != "addresses"
                    or (k, scene.key(r, f["object"])) not in unshown_pairs]
            # likewise a conditioned fact: one of its slots private here keeps all of them where packet-v20 has them
            pick = [f for f in pick if slot_key(f) not in unshown_slots or slot_key(f) is None]
            more = [f for f in more if slot_key(f) not in unshown_slots or slot_key(f) is None]
        else:
            pick = cast_facts(own, to_persona)
        named = any(n in said for n in scene.names({k: cast[k]}, r, aliases))
        goals = [t for t in view["threads"] if named and t.get("kind") == "goal" and t["status"] == "open"
                 and scene.key(r, t["by"]) == k and shown(t)]
        goals.sort(key=lambda t: (similarity(query, t.get("text")) if query else 0.0, t["position"]), reverse=True)
        return [entry_v21(f, False, before, cause, options.history_marks, shown_v21, happened=happened)
                for f in pick] + [thread_entry(t, happened=happened) for t in goals[:CAST_GOALS]] + [
            _extra(entry_v21(f, False, before, cause, options.history_marks, shown_v21, happened=happened),
                   f"addresses:{norm(f['object'])}" if f["predicate"] == "addresses"
                   else (f"slot:{slot_key(f)}" if len(slot_siblings(f, more)) > 1 else True))
            for f in more]

    extra = 0
    for k in [*order, *(k for k in pins if k not in order)]:
        if k not in order and (extra >= PIN_EXTRA or k not in cast or k == persona or str(k) in left_out):
            continue
        lines = lines_of(k)
        if lines:
            groups.append((cast[k], lines))
            used |= {line.ref.get("assertion") for line in lines if not line.marks.get(CAST_EXTRA)}
            extra += k not in order
    if v21 and persona in cast:  # packet-v21: the persona's own group, after the others
        own = [f for f in mine.get(persona, []) if not f.get("carried")]
        lines = [_extra(entry_v21(f, False, before, cause, options.history_marks, shown_v21, happened=happened))
                 for f in persona_cast_facts(own)]
        if v22:  # packet-v22: persona's own forms of address toward scene characters (query-named first)
            p_addrs = [
                f for f in persona_address_facts(
                    own,
                    lambda f: scene.key(r, f["object"]) in others,
                    priority_target=priority_target,
                )
                if (persona, scene.key(r, f["object"])) not in unshown_pairs
            ]
            lines += [
                _extra(entry_v21(f, False, before, cause, options.history_marks, shown_v21, happened=happened),
                       f"addresses:{norm(f['object'])}")
                for f in p_addrs
            ]
        if lines:
            groups.append((cast[persona], lines))
            used |= {line.ref.get("assertion") for line in lines if not line.marks.get(CAST_EXTRA)}
    return groups, used


def _gone_status(f: dict[str, Any], v21: bool = False) -> bool:
    """Whether a current fact says its character is gone (PHASE-60 S3, ADR 0082 item 2): a narrated, positive,
    undisputed `has_status` the word rule calls gone, or a `located_in` whose whole place name is no place. Canon is
    left out: it is how things stood before the story, which the story may have changed without saying so, and a
    character the setting calls dead or missing can be one the story is about (a missed pin is today's behaviour, a
    wrong pin silences a living character). A row carried from another chat is never one either.

    `v21` (packet-v21): `gone.py`'s packet-v21 word lists (`v21=True`), and a row carried by a `continue` link counts:
    a character dead in the chat this one continues stays dead here until this chat's story brings them back."""
    if (f.get("canon") or (f.get("carried") and not v21) or f.get("polarity") != "positive" or f.get("disputed_by")
            or f.get("subject_type") != "character" or f.get("turn") is None):
        return False
    if f["predicate"] == "vital_status":  # extract-v21 (PHASE-66): whether they live, its own slot
        return v21 and is_gone_vital(f.get("value"))
    if f["predicate"] == "has_status":
        return is_gone_status(f.get("value"), v21=True) if v21 else is_gone_status(f.get("value"))
    return f["predicate"] == "located_in" and (is_gone_place(f.get("object"), v21=True) if v21
                                               else is_gone_place(f.get("object")))


# packet-v21: what shows a character is there: narrated, actual, said of them as the subject, of their body or of what
# they do (never a claim, a dream, a feeling toward them, nor a flashback the story dates with `when_happened`)
PRESENCE_PREDICATES = frozenset({"located_in", "event", "has_status", "possesses", "destroyed", "vital_status"})


def says_gone(x: dict[str, Any]) -> bool:
    """packet-v21: a row that says its character is (still) dead or gone, never a return: a gone status or place
    (`_gone_status`), a destruction, or a vital status the word rule calls gone (`gone.is_gone_vital`)."""
    if x.get("predicate") == "destroyed":
        return True
    if x.get("predicate") == "vital_status":
        return is_gone_vital(x.get("value"))
    return _gone_status(x, True)


def presence_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """packet-v21: the rows that show their subject present (PRESENCE_PREDICATES), narrated and actual, of this chat."""
    return [x for x in rows if x.get("predicate") in PRESENCE_PREDICATES and x.get("source") == "narration"
            and (x.get("modality") or "actual") == "actual" and x.get("subject_type") == "character"
            and (x.get("polarity") or "positive") == "positive"
            and not x.get("when_happened") and not x.get("canon") and not x.get("carried")
            and x.get("turn") is not None and x.get("subject")]


def gone_rows(view: dict[str, Any], r: Any, now: int | None, *, v21: bool = False) -> list[dict[str, Any]]:
    """The characters who are gone (PHASE-60 S3), each by their newest gone fact, newest first, at most GONE_MAX.

    From the view's current narrated facts only (a later status replaced an earlier one there; a claim is what someone
    said). Not the persona, nor a character the owner left out (PHASE-47). Not a character the story brought back: one
    who is a subject, object or typed participant of a row (fact, claim or other) of a turn after the gone fact's, in
    the scene window `scene.cast` reads (CAST_TURNS turns before `now`). Their own gone rows, canon rows and carried
    rows bring no one back.

    `v21` (packet-v21): `_gone_status(v21=True)`, and only a row that shows the character present (`presence_rows`: a
    mourner's feeling toward them, a dream, a rumour or a flashback does not) brings them back, at any turn after the
    gone fact's up to the one before `now`: a resurrection told more than CAST_TURNS turns ago still holds. A current
    `vital_status` (extract-v21) is the first-class source: a character it says lives is never gone by a `has_status`
    or a place, and one it says is gone stays gone whatever a later `has_status` says (asleep, disguised); a later
    `vital_status` (it replaces the gone one in the view) or a narrated presence that is not a status brings them
    back, as for any gone character."""
    if r is None:
        return []
    persona = scene.key(r, scene.PERSONA)
    left_out = frozenset(view.get("excluded") or ())
    vital: dict[str, dict[str, Any]] = {}  # packet-v21: each character's current vital_status
    if v21:
        for f in view["facts"]:
            if (f["predicate"] == "vital_status" and f.get("polarity") == "positive" and not f.get("canon")
                    and f.get("subject_type") == "character" and f.get("turn") is not None):
                k = scene.key(r, f["subject"])
                if k not in vital or (f["turn"], f["position"]) > (vital[k]["turn"], vital[k]["position"]):
                    vital[k] = f
    newest: dict[str, dict[str, Any]] = {}
    gone_ids: set[int] = set()
    for f in view["facts"]:
        if not (_gone_status(f, True) if v21 else _gone_status(f)):
            continue
        gone_ids.add(id(f))
        k = scene.key(r, f["subject"])
        if scene.is_persona(r, f["subject"]) or k == persona or str(k) in left_out:
            continue
        if k in vital and f["predicate"] != "vital_status":
            continue  # packet-v21: whether they live is vital_status's to say
        if k not in newest or (f["turn"], f["position"]) > (newest[k]["turn"], newest[k]["position"]):
            newest[k] = f
    if not newest:
        return []
    rows = view["facts"] + view["claims"] + view["other"]
    until = now - 1 if now is not None else max((x["turn"] for x in rows if x.get("turn") is not None), default=-1)
    if v21:
        back: set[str] = set()
        source = view.get("assertions")
        gone_keys = {(f["id"], f["turn"]) for f in newest.values()}
        for x in presence_rows(source if source is not None else rows):
            if id(x) in gone_ids or (x.get("id"), x["turn"]) in gone_keys or x["turn"] > until:
                continue
            k = scene.key(r, x["subject"])
            if (k in newest and x["turn"] > newest[k]["turn"] and not says_gone(x)
                    and not (newest[k]["predicate"] == "vital_status" and x["predicate"] == "has_status")):
                back.add(k)  # a later has_status (asleep, disguised) never brings back one vital_status calls gone
        kept = [f for k, f in newest.items() if k not in back]
        kept.sort(key=lambda f: (f["turn"], f["position"]), reverse=True)
        return kept[:GONE_MAX]
    since = until - scene.CAST_TURNS + 1
    last_seen: dict[str, int] = {}  # each character's latest turn in the window, by the rows `scene.cast` reads
    for x in rows:
        if (id(x) in gone_ids or x.get("canon") or x.get("carried") or x.get("turn") is None
                or not since <= x["turn"] <= until):
            continue
        names = [x["subject"]] if x.get("subject_type") == "character" else []
        if x.get("object_type") == "character":
            names.append(x.get("object"))
        names += [p["name"] for p in x.get("participants") or () if p.get("type") == "character"]
        for name in names:
            if name:
                k = scene.key(r, name)
                last_seen[k] = max(last_seen.get(k, x["turn"]), x["turn"])
    kept = [f for k, f in newest.items() if last_seen.get(k, f["turn"]) <= f["turn"]]
    kept.sort(key=lambda f: (f["turn"], f["position"]), reverse=True)
    return kept[:GONE_MAX]


def gone_lines(view: dict[str, Any], r: Any, cast: dict[str, str], now: int | None,
               options: RecallOptions, aliases: dict[str, frozenset[str]] | None = None) -> list[Line]:
    """packet-v20 (PHASE-60 S3): each gone character's status line, marked gone="true", newest first, private as any
    fact line is in this scene (ADR 0034). Every other policy: none."""
    if options.policy not in GONE_POLICIES:
        return []
    before, cause = options.policy in BEFORE_POLICIES, options.policy in CAUSE_POLICIES
    v21 = options.policy in V21_POLICIES
    if v21:  # packet-v21: a public gone line drops a clause that would say a secret (`entry_v21`)
        shown = Shown(view.get("secrets") or [], scene.names(cast, r, aliases), v22=options.policy in V22_POLICIES)
        return [entry_v21(f, _private(f, cast, r, True), before, cause, options.history_marks, shown, gone=True,
                          happened=options.policy in HAPPENED_POLICIES) for f in gone_rows(view, r, now, v21=True)]
    return [fact_entry(f, scene.private(f, cast, r), before, cause, options.history_marks, gone=True,
                       happened=options.policy in HAPPENED_POLICIES) for f in gone_rows(view, r, now)]


def pin_gone(g: Gathered, view: dict[str, Any], r: Any, now: int | None, options: RecallOptions,
             aliases: dict[str, frozenset[str]] | None = None) -> list[dict[str, Any]]:
    """Put each gone character's status line where it goes (PHASE-60 S3, ADR 0082 item 3), once: first in the
    character's <Cast> group when `cast_groups` gave it the line (it judged privacy, the narrator and D3 there),
    else in `g.gone` (first in <Facts>, or <Private>) through this chat's memory mode (`_moded`). The same assertion
    leaves the lead and facts. A gone fact the memory mode already withheld as a fact stays as the mode left it (a
    strict <Secret> where the fact was), so nothing is withheld twice. Returns the rows pinned."""
    if options.policy not in GONE_POLICIES:
        return []
    withheld = {line.ref.get("assertion") for line in g.withheld_lines}
    lines = {line.ref.get("assertion"): line for line in gone_lines(view, r, g.cast, now, options, aliases)
             if line.ref.get("assertion") not in withheld}
    if not lines:
        return []
    in_cast: set[Any] = set()
    groups: list[tuple[str, list[Line]]] = []
    for name, group in g.cast_lines:
        own = [line.ref.get("assertion") for line in group if line.ref.get("assertion") in lines]
        if own:
            in_cast.update(own)
            group = [lines[a] for a in own] + [line for line in group if line.ref.get("assertion") not in lines]
        groups.append((name, group))
    g.cast_lines = groups
    g.lead = [line for line in g.lead if line.ref.get("assertion") not in lines]
    g.facts = [line for line in g.facts if line.ref.get("assertion") not in lines]
    rows = [f for f in view["facts"] if f["id"] in lines]
    rows.sort(key=lambda f: (f["turn"], f["position"]), reverse=True)
    g.gone = _moded([lines[f["id"]] for f in rows if f["id"] not in in_cast], rows, g, r, options)
    return rows


def appearances(view: dict[str, Any], r: Any, *, v21: bool = False) -> dict[str, list[int]]:
    """Each character's turns, by entity key, from every assertion the view read: superseded versions too (a place the
    story replaced was still an appearance), as subject, object or typed participant (PHASE-60 S4). Canon rows are
    before the story, and rows carried from another chat are not this chat's story: neither is an appearance.

    `v21` (packet-v21): only a row that shows the character present as its subject (`presence_rows`): a rumour about
    them, someone's feeling toward them or a dream of them is no appearance, so it never starts a run."""
    rows = view.get("assertions")
    if rows is None:
        rows = view["facts"] + view["claims"] + view["other"]
    if v21:
        found: dict[str, set[int]] = {}
        for x in presence_rows(rows):
            found.setdefault(scene.key(r, x["subject"]), set()).add(x["turn"])
        return {k: sorted(v) for k, v in found.items()}
    out: dict[str, set[int]] = {}
    for x in rows:
        if x.get("canon") or x.get("carried") or x.get("turn") is None:
            continue
        names = [x["subject"]] if x.get("subject_type") == "character" else []
        if x.get("object_type") == "character":
            names.append(x.get("object"))
        names += [p["name"] for p in x.get("participants") or () if p.get("type") == "character"]
        for name in names:
            if name:
                out.setdefault(scene.key(r, name), set()).add(x["turn"])
    return {k: sorted(v) for k, v in out.items()}


def return_marks(view: dict[str, Any], r: Any, cast: dict[str, str], cast_lines: list[tuple[str, list[Line]]],
                 now: int, served: Callable[[int], bool] | Collection[int], policy: str = "packet-v20") -> dict[str, str]:
    """packet-v20 (PHASE-60 S4, ADR 0082 item 4): {<Cast> name: back_after value} for each character with a <Cast>
    group, not the persona, whose current run began at most RUN_START_MAX turns ago after at least GAP_MIN served turns
    away (`absence.return_gap`). `served` is asked only when a gap is possible even if every turn were served. Every
    other policy: none."""
    if policy not in RETURN_GAP_POLICIES or r is None or not cast_lines:
        return {}
    persona = scene.key(r, scene.PERSONA)
    key_of = {name: k for k, name in cast.items()}
    seen = appearances(view, r, v21=True) if policy in V21_POLICIES else appearances(view, r)
    out: dict[str, str] = {}
    for name, _ in cast_lines:
        k = key_of.get(name)
        if k is None or k == persona or scene.is_persona(r, name):
            continue
        turns = seen.get(k, [])
        if absence.return_gap(turns, lambda _t: True, now) is None:  # no gap even if every turn were served
            continue
        if (gap := absence.return_gap(turns, served, now)) is not None:
            out[name] = absence.back_after_label(gap)
    return out


def settled_lines(g: Gathered, view: dict[str, Any], r: Any, query: str, now: int | None,
                  rest: frozenset[tuple[str, str]], options: RecallOptions,
                  aliases: dict[str, frozenset[str]] | None = None) -> list[Line]:
    """packet-v20 (PHASE-60 S4, ADR 0082 item 5): the lines of threads closed within SETTLED_TURNS of `now` whose maker
    or recipient (not the persona) is in the scene or named in the user's message, under any name they go by
    (`aliases`): bad endings first, then newest, at most SETTLED_MAX (`absence.settled`). Supportive: a tired one rests
    as an open thread does and holds no place (`_rested`, the same key as its open line). A thread carried from another
    chat has none. Private as any thread is in this scene, through this chat's memory mode (`_moded`). Every other
    policy: none."""
    if options.policy not in SETTLED_POLICIES or r is None or now is None:
        return []
    persona = scene.key(r, scene.PERSONA)
    present = set(g.cast) - {persona}
    said = norm(query)
    v21 = options.policy in V21_POLICIES

    def involved(t: dict[str, Any]) -> bool:
        if v21 and t.get("by") and scene.is_persona(r, t["by"]):
            return True  # packet-v21: the persona's own aim, question or promise, settled lately
        for name in (t.get("by"), t.get("to")):
            if not name or scene.is_persona(r, name):
                continue
            k = scene.key(r, name)
            if k == persona:
                continue
            if k in present or any(n in said for n in scene.names({k: name}, r, aliases)):
                return True
        return False

    own = [t for t in view["threads"] if not t.get("carried")]
    picked = absence.settled(own, now, lambda t: involved(t) and bool(
        _rested([t], "thread", rest, g, v21=True, settled=True) if v21 else _rested([t], "thread", rest, g)))
    if v21:  # packet-v21: a thread ended in secret is as private as its ending
        picked = [closing_marks(t) for t in picked]
        return _moded([_scoped(settled_entry(t, _private(t, g.cast, r, True), options.policy in HAPPENED_POLICIES), t, True)
                       for t in picked], picked, g, r, options)
    return _moded([settled_entry(t, scene.private(t, g.cast, r), options.policy in HAPPENED_POLICIES) for t in picked],
                  view["threads"], g, r, options)


def closing_marks(t: dict[str, Any]) -> dict[str, Any]:
    """packet-v21: a settled thread under its closing's knowledge marks when they say less people know: a promise made
    openly and broken in secret is known to be broken only by those who saw it. The thread as it is otherwise."""
    closed = t.get("closed_by")
    if not isinstance(closed, Mapping) or closed.get("knowledge") != "limited":
        return t
    hidden_now, known_now = list(t.get("hidden_from") or ()), list(t.get("known_by") or ())
    hidden, known = list(closed.get("hidden_from") or ()), list(closed.get("known_by") or ())
    more_hidden = [n for n in hidden if n not in hidden_now]
    fewer_know = bool(known) and (t.get("knowledge") != "limited" or not known_now
                                  or (set(known) < set(known_now)))
    if t.get("knowledge") == "limited" and not more_hidden and not fewer_know:
        return t
    return {**t, "knowledge": "limited", "known_by": known or known_now or None,
            "hidden_from": (hidden_now + more_hidden) or None}


def told_lines(g: Gathered, view: dict[str, Any], r: Any, query: str, previous_ai: str, in_context: set[str],
               options: RecallOptions, aliases: dict[str, frozenset[str]] | None = None,
               rest: frozenset[tuple[str, str]] = frozenset()) -> list[Line]:
    """packet-v20 (PHASE-60 S8, ADR 0086): at most TOLD_MAX lines of who told whom (`view["told"]`, read only under
    TOLD_POLICIES), as <Fact kind="told">.

    A told row is a candidate when its teller or hearer (not the persona, who is in every scene) is in the scene or
    named in the user's message, under any name they go by (`aliases`), as for a settled thread. The candidates are
    ranked as facts are (`relevant_facts`: what the message names or its words point at first); one only the scene
    brings follows, newest first. Neither is said again while its message is in the prompt (D3), and a tired one rests
    (`_rested`). A line whose value or quote says a secret still kept from someone (`summaries.leaks`, stricter with
    such a someone in the scene) is left out as a keyword-only excerpt is (D62), recorded as a hidden ledger entry
    (`secret_gate`); the next candidate may take its place. The rest is any fact line's: private as such in this scene,
    through this chat's memory mode (`_moded`: strict, narrator). Every other policy: none."""
    if options.policy not in TOLD_POLICIES or r is None or not view.get("told"):
        return []
    persona = scene.key(r, scene.PERSONA)
    present = set(g.cast) - {persona}
    said = norm(query)
    v21 = options.policy in V21_POLICIES

    def involved(t: dict[str, Any]) -> bool:
        about = [p.get("name") for p in t.get("participants") or () if v21 and p.get("type") in (None, "character")]
        for name in (t.get("subject"), t.get("object"), *about):
            if not name or scene.is_persona(r, name):
                continue
            k = scene.key(r, name)
            if k != persona and (k in present or any(n in said for n in scene.names({k: name}, r, aliases))):
                return True
        return False

    candidates = [t for t in view["told"] if not t.get("carried") and involved(t)]
    if not candidates:
        return []
    names = scene.names(g.cast, r, aliases)
    ranked = relevant_facts(candidates, query, previous_ai, in_context, len(candidates), persona=r.persona_names,
                            present=names, aliases=aliases, named=g.named,
                            named_by_words=options.policy in NAMED_POLICIES, **({"ontology": True} if v21 else {}))
    chosen = {id(t) for t in ranked}
    ranked += sorted((t for t in candidates if id(t) not in chosen and t["host_logical_id"] not in in_context),
                     key=lambda t: t["position"], reverse=True)
    picked: list[dict[str, Any]] = []
    for t in _rested(ranked, "fact", rest, g):
        if len(picked) >= TOLD_MAX:
            break
        # packet-v21: only a secret kept from someone in the scene withholds it: two holders telling each other alone
        # say nothing anyone present must not hear
        leaked = (present_leaks if v21 else summaries.leaks)
        if any(leaked(form, view["secrets"], names) for form in (t.get("value"), t.get("evidence")) if form):
            if options.policy in LABEL_POLICIES:
                g.hidden_entries.append(hidden_entry("fact", {"assertion": t["id"]}, t.get("turn"), "secret_gate"))
            continue
        picked.append(t)
    happened = options.policy in HAPPENED_POLICIES
    return _moded([_scoped(told_entry(t, _private(t, g.cast, r, v21), happened), t, v21) for t in picked], picked, g, r,
                  options)
