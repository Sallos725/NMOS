"""Scene aliases, title aliases, persona helpers, pinned characters, and owner entity notes."""

from __future__ import annotations

from typing import Any
from xml.sax.saxutils import escape as xml_escape, quoteattr

from collections.abc import Collection, Mapping

from ..entities import USER_NAMES, norm
from ..facts import FIRST_PERSON, FIRST_PERSON_V22, excluded_ids
from ..packet import Line, PIN_POLICIES, V21_POLICIES, V22_POLICIES
from ..predicates import mentioned
from ..threads import similarity
from .. import mentions, scene, variants

from .options import Gathered, RecallOptions, _QUOTED
def _side(f: dict[str, Any], role: str) -> str:
    e = f.get(f"{role}_entity") or {}
    return e.get("id") or " ".join(str(f.get(role) or "").casefold().split())


def _side_names(f: dict[str, Any], role: str, r: Any, aliases: dict[str, frozenset[str]] | None) -> set[str]:
    name = f.get(role)
    e = r.entity(f.get(f"{role}_type"), name) if r is not None and name else None
    out = {" ".join(n.casefold().split()) for n in (e["names"] if e else [name] if name else [])}
    return {n for n in out | {v for n in out for v in (aliases or {}).get(n, ())} if len(n) >= 2}


def subject_names(f: dict[str, Any], r: Any, aliases: dict[str, frozenset[str]] | None) -> set[str]:
    """packet-v21: the normalized names a fact's subject goes by (every name of its entity and its variants; the
    persona's names for the persona), for telling whether an excerpt is about it: a short old value such as 감기 or
    경계 is said of many characters, and an excerpt about someone else does not restate this one's."""
    names = _side_names(f, "subject", r, aliases)
    if r is not None and f.get("subject") and scene.is_persona(r, f["subject"]):
        names |= {" ".join(n.casefold().split()) for n in r.persona_names if len(n) >= 2}
    return names


PERSONA_THREAD_KINDS = ("goal", "question", "threat")


def persona_threads(threads: list[dict[str, Any]], r: Any, query: str, in_context: set[str],
                    picked: list[dict[str, Any]], claimed: Collection[Any], *, v22: bool = False) -> list[dict[str, Any]]:
    """packet-v21: on a first-person message ("내 목표가 뭐였지?", FIRST_PERSON), the persona's own open aims, questions
    and threats, after the threads the message brought (the persona's names are never a mention, ADR 0023, so
    `relevant_threads` never brings them): the most similar to the message first, then the newest."""
    if r is None or not (FIRST_PERSON_V22 if v22 else FIRST_PERSON).search(query):
        return []
    taken = {id(t) for t in picked}
    own = [t for t in threads if t.get("status") == "open" and t.get("kind") in PERSONA_THREAD_KINDS
           and t.get("by") and scene.is_persona(r, t["by"]) and id(t) not in taken and t["id"] not in claimed
           and t.get("host_logical_id") not in in_context]
    own.sort(key=lambda t: (similarity(query, t.get("text") or ""), t["position"]), reverse=True)
    return own


def persona_question_names(r: Any) -> frozenset[str]:
    """Resolved persona spellings, plus an unshared Korean given name, for PHASE-40 questions only."""
    if r is None:
        return frozenset()
    entity = r.entity("character", "{{user}}")
    if not entity:
        return frozenset()
    others = [e for e in r.entities() if e["id"] != entity["id"]]
    held = {norm(n) for e in others for n in e["names"]}
    derived = {g for e in others if e["type"] == "character" for n in e["names"]
               if (g := variants.given(norm(n)))}
    names = {norm(n) for n in r.persona_names if r.status("character", n) == "resolved"} - held
    return frozenset(names | {g for n in names if (g := variants.given(n)) and g not in held | derived})


def _aliases(r: Any, query: str, previous_ai: str, options: RecallOptions, view: dict[str, Any],
             cache: dict[int, Any]) -> dict[str, frozenset[str]] | None:
    """The other names the characters go by in this request (`name_variants`, ADR 0058), or None when the option is
    off; computed once per view (`cache`). The names in knowledge marks include an open thread's: a thread keeps the
    marks of the assertion that opened it (`threads.fold`)."""
    if not options.name_variants or r is None:
        return None
    if id(view) not in cache:
        marked = {n for row in view["facts"] + view["claims"] + view["other"] + view["threads"]
                  for n in (*(row.get("known_by") or ()), *(row.get("hidden_from") or ()))}
        found = variants.aliases(r.entities(), r.persona_names, f"{query} {previous_ai}", marked)
        if options.policy in V21_POLICIES:
            found = _with_titles(found, view, r, v22=options.policy in V22_POLICIES)
        cache[id(view)] = found
    return cache[id(view)]


TITLE_MAX_CHARS = 8  # packet-v21: a title longer than this is a description, not a form of address


def title_aliases(view: dict[str, Any], r: Any) -> dict[str, str]:
    """packet-v21: {normalized title: the character's display name} for each title that points from the persona to
    exactly one character: a quoted form the persona calls them by (`addresses`, persona → them: "반말, '선배'라고
    부름") or the role they hold toward the persona (`role_toward`, them → persona, the value before its colon:
    "선배: …"). A user writes "선배, 아까 그 일 어떻게 됐어?" with no name at all (Korean drops it). Not a title that is
    any entity's name or the persona's, not one two characters share, not of a negated, carried or left-out row."""
    if r is None:
        return {}
    held = {norm(n) for e in r.entities() for n in e["names"]} | {norm(n) for n in r.persona_names}
    left_out = excluded_ids(view)
    targets: dict[str, set[str]] = {}
    names: dict[str, str] = {}
    for f in view.get("facts") or ():
        if f.get("polarity") == "negative" or f.get("carried") or not f.get("object"):
            continue
        if f["predicate"] == "addresses" and scene.is_persona(r, f["subject"]) and not scene.is_persona(r, f["object"]):
            who, forms = f["object"], [q.strip() for q in _QUOTED.findall(f.get("value") or "")]
        elif f["predicate"] == "role_toward" and scene.is_persona(r, f["object"]) and not scene.is_persona(r, f["subject"]):
            who, forms = f["subject"], [(f.get("value") or "").split(":", 1)[0].strip()]
        else:
            continue
        e = r.entity("character", who)
        if e is None or str(e["id"]) in left_out:
            continue
        for form in forms:
            t = norm(form)
            if 2 <= len(t) <= TITLE_MAX_CHARS and t not in held:
                targets.setdefault(t, set()).add(str(e["id"]))
                names[str(e["id"])] = e["name"]
    return {t: names[next(iter(ids))] for t, ids in targets.items() if len(ids) == 1}


TITLE_STOP_WORDS_V22 = frozenset({
    "사람", "친구", "동료", "남자", "여자", "아이", "어른", "인간", "손님", "주민", "학생", "직원",
    "지인", "연인", "부하", "상사", "주인", "이웃", "손녀", "손자", "동급생",
    "friend", "person", "member", "partner", "stranger", "guest", "human", "enemy", "rival", "ally",
    "leader", "student", "worker", "boss", "owner",
})
_HONORIFIC_SUFFIXES_V22 = ("님", "씨", "경", "군", "양")


def _title_head(raw: str) -> str:
    head = raw.split(":", 1)[0].split("(", 1)[0].split(",", 1)[0].strip()
    return head


def _is_hangul(text: str) -> bool:
    return bool(text) and all("\uac00" <= ch <= "\ud7a3" for ch in text)


def title_aliases_v22(view: dict[str, Any], r: Any) -> dict[str, str]:
    """packet-v22 (PHASE-76): expanded `{normalized title: display name}` beyond `addresses` and `role_toward` to also
    include unique `relationship` (kinship/role toward persona), unique `holds_rank`/`identity` titles, `carried`
    fallbacks when unclaimed locally, and unique Hangul honorific stems (`단장님` <-> `단장`)."""
    if r is None:
        return {}
    held = {norm(n) for e in r.entities() for n in e["names"]} | {norm(n) for n in r.persona_names}
    blocked = held | TITLE_STOP_WORDS_V22
    left_out = excluded_ids(view)
    local_targets: dict[str, set[str]] = {}
    carried_targets: dict[str, set[str]] = {}
    names: dict[str, str] = {}

    def record(bucket: dict[str, set[str]], form: str, eid: str, display: str) -> None:
        t = norm(form)
        if 2 <= len(t) <= TITLE_MAX_CHARS and t not in blocked:
            bucket.setdefault(t, set()).add(eid)
            names[eid] = display

    for f in view.get("facts") or ():
        if (f.get("polarity") == "negative" or f.get("disputed_by") or f.get("toward_guise")
                or f.get("knowledge") == "limited" or f.get("hidden_from") or f.get("known_by")
                or f.get("knowledge_scope") not in (None, "", "public", "shared")):
            continue
        pred = f.get("predicate")
        val = f.get("value") or ""
        subj = f.get("subject")
        obj = f.get("object")
        who: str | None = None
        forms: list[str] = []
        if pred == "addresses" and obj and scene.is_persona(r, subj) and not scene.is_persona(r, obj):
            who, forms = obj, [q.strip() for q in _QUOTED.findall(val)]
        elif pred == "role_toward" and obj and scene.is_persona(r, obj) and not scene.is_persona(r, subj):
            who, forms = subj, [_title_head(val)]
        elif pred == "relationship" and obj:
            if scene.is_persona(r, obj) and not scene.is_persona(r, subj):
                who, forms = subj, [_title_head(val)]
            elif scene.is_persona(r, subj) and not scene.is_persona(r, obj):
                who, forms = obj, [_title_head(val)]
        elif pred in ("holds_rank", "identity") and subj and not scene.is_persona(r, subj):
            who, forms = subj, [_title_head(val)]
        if not who or not forms:
            continue
        e = r.entity("character", who)
        if e is None or str(e["id"]) in left_out:
            continue
        bucket = carried_targets if f.get("carried") else local_targets
        for form in forms:
            record(bucket, form, str(e["id"]), e["name"])

    merged: dict[str, set[str]] = {t: set(ids) for t, ids in local_targets.items()}
    for t, ids in carried_targets.items():
        if t not in merged:
            merged[t] = set(ids)

    base = {t: next(iter(ids)) for t, ids in merged.items() if len(ids) == 1}
    derived: dict[str, set[str]] = {}
    for t, eid in base.items():
        if _is_hangul(t):
            for suf in _HONORIFIC_SUFFIXES_V22:
                if t.endswith(suf) and len(t) - len(suf) >= 2:
                    stem = t[:-len(suf)]
                    if stem not in blocked and stem not in merged:
                        derived.setdefault(stem, set()).add(eid)
                    break
            else:
                if len(t) + 1 <= TITLE_MAX_CHARS:
                    hon = t + "님"
                    if hon not in blocked and hon not in merged:
                        derived.setdefault(hon, set()).add(eid)

    out = {t: names[eid] for t, eid in base.items()}
    for t, ids in derived.items():
        if len(ids) == 1:
            out[t] = names[next(iter(ids))]
    return out


def _with_titles(found: dict[str, frozenset[str]], view: dict[str, Any], r: Any, *,
                 v22: bool = False) -> dict[str, frozenset[str]]:
    """`found` (`variants.aliases`) with each unique title (`title_aliases` / `title_aliases_v22`) as one more name of
    its character, under every name that character goes by, so the scene, the facts, the pins and PHASE-46's
    small-talk test all read it."""
    titles = title_aliases_v22(view, r) if v22 else title_aliases(view, r)
    if not titles:
        return found
    out = dict(found)
    taken = {v for vs in found.values() for v in vs}
    for title, who in titles.items():
        if title in taken:  # already another name's variant: not this character's alone
            continue
        e = r.entity("character", who)
        for n in (e["names"] if e else [who]):
            k = norm(n)
            out[k] = out.get(k, frozenset()) | {title}
    return out


CAST_TURNS_V21 = 4  # packet-v21: the turns before the current one whose rows put a character in the scene


def _scene_cast(view: dict[str, Any], r: Any, query: str, previous_ai: str, now: int | None,
                aliases: dict[str, frozenset[str]] | None, options: RecallOptions) -> dict[str, str]:
    """The scene's cast (`scene.cast`), never with an entity the owner marked not a character (`excluded_ids`), so no
    line is private for one. packet-v21 reads CAST_TURNS_V21 turns instead of `scene.CAST_TURNS`."""
    rows = view["facts"] + view["claims"] + view["other"]
    # every policy: an entity the owner marked not a character is never in the cast (PHASE-47 S2; a bug fix, PHASE-65:
    # the cast was the one reader that still counted one, so a line could be private for it)
    if options.policy in V21_POLICIES:
        return scene.cast(rows, r, query, previous_ai, now, turns=CAST_TURNS_V21, aliases=aliases,
                          marks=_thread_marks(view, aliases), excluded=excluded_ids(view),
                          v22=options.policy in V22_POLICIES)
    return scene.cast(rows, r, query, previous_ai, now, aliases=aliases, marks=_thread_marks(view, aliases),
                      excluded=excluded_ids(view))


def _thread_marks(view: dict[str, Any], aliases: dict[str, frozenset[str]] | None) -> list[str]:
    """With `name_variants`, the names in open threads' knowledge marks, for the scene's cast: someone a thread is kept
    from may be named only there (ADR 0058). Without it, none, as recorded requests had it."""
    if aliases is None:
        return []
    return [n for t in view["threads"] for n in (*(t.get("known_by") or ()), *(t.get("hidden_from") or ()))]


def pinned_characters(view: dict[str, Any] | None, r: Any, query: str, options: RecallOptions,
                      recorded: list[dict[str, Any]] | None = None,
                      aliases: dict[str, frozenset[str]] | None = None) -> list[dict[str, Any]]:
    """packet-v20 (PHASE-60 S8, ADR 0087): the characters pinned for this request, in pin order, one entry each
    ({"key": entity key, "name": display name, "source": "at" or "owner"}): first those an `@name` in the message
    names (only with `pin_at_mentions`; `mentions.at_mentions` over every character's normalized names, a name two
    characters share naming neither), then the owner's pins, newest first (`view["pins"]`). Never the persona, never
    a character the owner left out (`entity_exclude` wins, item 5). `recorded`: a replay's `recall_options.pins`,
    resolved by name in its own view; the message and the view's pins are then not read (item 4). Every other policy:
    none."""
    if options.policy not in PIN_POLICIES or r is None or view is None:
        return []
    persona = scene.key(r, scene.PERSONA)
    left_out = excluded_ids(view)
    by_id = {str(e["id"]): e for e in r.entities()}
    out: dict[str, dict[str, Any]] = {}

    def add(e: dict[str, Any] | None, source: str) -> None:
        if (e is None or e.get("type") != "character" or e.get("persona") or e["id"] == persona
                or str(e["id"]) in left_out or str(e["id"]) in out):
            return
        out[str(e["id"])] = {"key": e["id"], "name": e["name"], "source": source}

    if recorded is not None:
        for p in recorded:
            if isinstance(p, dict) and p.get("name"):
                add(r.entity("character", p["name"]), "at" if p.get("source") == "at" else "owner")
        return list(out.values())
    if options.pin_at_mentions and query:
        names: dict[str, str] = {}
        shared: set[str] = set()
        for e in r.entities():
            if e.get("type") != "character":
                continue
            spelled = e["names"]
            if options.policy in V21_POLICIES and aliases:  # packet-v21: `@이안` pins 백이안 (ADR 0058's variants)
                spelled = [*spelled, *(v for n in e["names"] for v in aliases.get(norm(n), ()))]
            for n in spelled:
                k = norm(n)
                if k and names.setdefault(k, str(e["id"])) != str(e["id"]):
                    shared.add(k)
        for k in shared:
            del names[k]
        for i in mentions.at_mentions(query, names, {str(persona), *left_out}):
            add(by_id.get(i), "at")
    for p in view.get("pins") or ():
        add(by_id.get(str(p.get("entity_id"))), "owner")
    return list(out.values())


def _join_pins(g: Gathered, view: dict[str, Any], r: Any, query: str, options: RecallOptions,
               recorded: list[dict[str, Any]] | None, aliases: dict[str, frozenset[str]] | None = None) -> None:
    """The request's pins (`pinned_characters`) join the scene's cast after everyone already in it, so knowledge marks,
    Private, strict and narrator lines treat them as present (ADR 0087 item 2). Every other policy: nothing."""
    g.pins = (pinned_characters(view, r, query, options, recorded, aliases) if options.policy in V21_POLICIES
              else pinned_characters(view, r, query, options, recorded))
    for p in g.pins:
        if p["key"] not in g.cast:
            g.cast[p["key"]] = p["name"]
            g.pin_only.add(p["key"])


def recorded_pins(pins: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What a request records of its pins (`recall_options.pins`, ADR 0087 item 4): each name it resolved to."""
    return [{"name": p["name"], "entity_type": "character", "source": p["source"]} for p in pins]


ENTITY_NOTES_MAX = 5  # PHASE-70 (ADR 0096): max owner entity notes injected into one packet


def entity_note_lines(g: Gathered, view: Mapping[str, Any], r: Any, query: str, previous_ai: str,
                      aliases: Mapping[str, frozenset[str]] | None = None, *,
                      v22: bool = False) -> tuple[list[Line], list[Line]]:
    """PHASE-70 (ADR 0096): owner reference notes for entities mentioned in the turn or active in the scene.

    Returns `(lead_lines, background_lines)`.
    - Tier 1 (3.0, required -> `lead_lines`): entity name/alias appears in `query` (or `FIRST_PERSON` for persona).
    - Tier 2 (2.0, required -> `lead_lines`): entity name/alias appears in `previous_ai`.
    - Tier 3 (1.0, supportive -> `background_lines`): character explicitly pinned (`g.pins`), or item currently held
      (`possesses`, positive) by a character explicitly named in `query` or `previous_ai`.
    Unrelated turns mentioning no noted entity (and no holder of a noted item) emit zero lines (0 tokens).
    At most `ENTITY_NOTES_MAX` notes per packet. Rendered as `<Fact kind="entity_note" source="owner" locked="true"
    type="...">` so both `clean-v3` and `clean-v4` strip echoed lines and existing `locked="true"` note guidance applies.
    """
    notes = view.get("entity_notes") or ()
    if not notes:
        return [], []
    q = norm(query)
    ai = norm(previous_ai)
    first_person = bool((FIRST_PERSON_V22 if v22 else FIRST_PERSON).search(query))
    persona_ent = r.entity("character", "{{user}}")
    persona_id = str(persona_ent["id"]) if persona_ent else None
    pinned_ids = {str(p["key"]) for p in g.pins}

    def matches(names: set[str], text: str) -> bool:
        if not text:
            return False
        for k in names:
            if len(k) >= 2 and k in text:
                return True
            if len(k) == 1 and mentioned(k, text):
                return True
        return False

    def names_of_entity(raw_list: list[Any], is_persona: bool) -> set[str]:
        ns = {norm(x) for x in raw_list if x}
        if aliases:
            ns |= {v for nm in list(ns) for v in aliases.get(nm, ())}
        if is_persona:
            ns -= USER_NAMES
        return ns

    mentioned_holders: set[str] = set()
    for ent in view.get("entities") or ():
        if ent.get("type") != "character":
            continue
        eid = str(ent["id"])
        ns = names_of_entity(ent.get("names") or [ent.get("name")], persona_id is not None and eid == persona_id)
        if matches(ns, q) or matches(ns, ai):
            mentioned_holders.add(eid)

    held_items: set[str] = set()
    if mentioned_holders:
        for f in view.get("facts") or ():
            if f.get("predicate") == "possesses" and f.get("polarity") != "negative":
                sid = str((f.get("subject_entity") or {}).get("id") or "")
                oid = str((f.get("object_entity") or {}).get("id") or "")
                if sid in mentioned_holders and oid:
                    held_items.add(oid)

    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, n in enumerate(notes):
        eid = str(n["entity_id"])
        etype = str(n.get("entity_type") or "character")
        is_persona = etype == "character" and persona_id is not None and eid == persona_id
        raw_names = names_of_entity(n.get("names") or [n.get("name")], is_persona)
        tier = 0.0
        if matches(raw_names, q) or (is_persona and first_person):
            tier = 3.0
        elif matches(raw_names, ai):
            tier = 2.0
        elif etype == "character" and eid in pinned_ids:
            tier = 1.0
        elif etype == "item" and eid in held_items:
            tier = 1.0
        if tier > 0:
            scored.append((tier, idx, n))
    if not scored:
        return [], []
    scored.sort(key=lambda x: (-x[0], x[1]))
    lead_out: list[Line] = []
    bg_out: list[Line] = []
    for tier, _, n in scored[:ENTITY_NOTES_MAX]:
        name = str(n["name"])
        etype = str(n.get("entity_type") or "character")
        body = str(n["text"])
        rid = str(n["repair"])
        xml = (f'    <Fact kind="entity_note" source="owner" locked="true" type={quoteattr(etype)}>'
               f"{xml_escape(f'{name}: {body}')}</Fact>")
        ref = {"repair": rid, "entity": str(n["entity_id"])}
        line = Line("fact", xml, ref, None, f"{name} [{etype}]: {body}", body)
        if tier >= 2.0:
            g.named.add(rid)
            lead_out.append(line)
        else:
            bg_out.append(line)
    return lead_out, bg_out
