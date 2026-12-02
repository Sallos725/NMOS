"""Who is in the scene, and which facts only some of them know (PHASE-10 step 4, ADR 0034). Pure.

The scene cast is read from what the request already has: the characters the last CAST_TURNS turns before
the current one are about (subjects, objects and typed participants of their assertions, Phase 8), every
character named in the user's message or the previous reply (extraction lags one turn behind), a known entity
or a name in knowledge marks, under any name it goes by in this request (`aliases`, ADR 0058), and the persona.
Characters compare by entity (ADR 0012), and every name the persona goes by is the persona, so aliases are one person.

A limited fact is private in this scene when someone in the cast is not among the characters shown to know
it (`known_by`); with nobody in the cast, nothing is. Public, unknown and unmarked facts are never private.

extract-v21 (PHASE-66): a fact everyone knows but those `hidden_from` names (`knowledge_scope = public_except`) is
private only when one of them is in the cast; a character the story says is dead or gone (`vital_status`) is in the cast
only when the story shows them there again, never because someone named them.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from .entities import USER_NAMES, Resolution, names_persona, norm
from .gone import is_gone_vital
from .variants import widened

CAST_TURNS = 2
PERSONA = "{{user}}"
LATIN = re.compile(r"[a-z0-9]+")


def _words(text: str) -> str:
    """A normalized text as its Latin words, space-padded: a whole-word match is a substring of it."""
    return f" {' '.join(LATIN.findall(text))} "


def _said(name: str, said: str, words: str) -> bool:
    """A normalized name in the normalized message (`words` = `_words(said)`): a Latin name as whole words ("ren" is
    not in "current"), as `divergence._named_in`; any other as written, since a Korean particle joins its name."""
    if len(name) < 2:
        return False
    if not name.isascii():
        return name in said
    w = _words(name)
    return w != "  " and w in words


def is_persona(r: Resolution, name: str) -> bool:
    """Every name the persona goes by in `r` (ADR 0023, resolve-v6): what the resolution says (`names_persona`), so a
    name it reads as ambiguous or as another character's is never the persona here, and a mark-only name is the
    persona's when the persona goes by it or it is a full name ending with one."""
    return r.names_persona(name)


def key(r: Resolution, name: str) -> str:
    """A character's key; the persona under any of its names is one key."""
    return r.key("character", PERSONA if is_persona(r, name) else name)


def names(scene: dict[str, str], r: Resolution | None,
          aliases: Mapping[str, frozenset[str]] | None = None) -> frozenset[str]:
    """Every normalized name the scene's characters go by, for matching knowledge marks and the message."""
    out = {norm(n) for n in scene.values()}
    if r is not None:
        for e in r.entities():
            if e["id"] in scene:
                out |= {norm(n) for n in e["names"]}
    return frozenset(n for n in widened(out, aliases) if len(n) >= 2)


def cast(rows: list[dict[str, Any]], r: Resolution | None, query: str = "", previous_ai: str = "",
         now: int | None = None, turns: int = CAST_TURNS,
         aliases: Mapping[str, frozenset[str]] | None = None, marks: Iterable[str] = (),
         excluded: Collection[str] = (), *, v22: bool = False) -> dict[str, str]:
    """{entity key: display name} of the characters in the scene. `now` is the current turn (the user's
    message); without it, the last turn any row comes from counts as the last one before it. `marks`: more names in
    knowledge marks (an open thread's, ADR 0058). `excluded`: ids of the entities the owner marked not a character
    (PHASE-47, `memory_view`'s `excluded`), never in the cast, so no fact is private for them."""
    if r is None:
        return {}
    out: dict[str, str] = {}

    def add(name: str | None) -> None:
        if name:
            e = r.entity("character", name)
            out.setdefault(key(r, name), e["name"] if e else name)

    if now is not None:
        until = now - 1
    else:
        until = max((row["turn"] for row in rows if row.get("turn") is not None), default=-1)
    since = until - turns + 1
    marked: set[str] = set(marks)  # names in knowledge marks: someone a secret is kept from may be named only there
    for row in rows:
        if row.get("known_by") or row.get("hidden_from"):
            marked.update(row.get("known_by") or ())
            marked.update(row.get("hidden_from") or ())
        if row.get("turn") is None or row.get("canon") or row.get("carried") or not since <= row["turn"] <= until:
            continue  # canon and a carried row (ADR 0085) are before the story: never the scene (ADR 0047)
        if row.get("subject_type") == "character":
            add(row["subject"])
        if row.get("object_type") == "character":
            add(row.get("object"))
        for p in row.get("participants") or ():
            if p.get("type") == "character":
                add(p["name"])
    said = norm(f"{query} {previous_ai}")
    words = _words(said)
    known: dict[str, dict[str, Any]] = {}  # every name a character goes by in this request -> that character
    for e in r.entities():
        if e["type"] != "character" or e.get("persona"):
            continue
        names_of = widened(e["names"], aliases) - USER_NAMES
        for n in names_of:
            known.setdefault(n, e)
        if any(_said(n, said, words) for n in names_of):
            out.setdefault(e["id"], e["name"])
    for name in marked:
        if not is_persona(r, name) and any(_said(n, said, words) for n in widened([name], aliases)):
            e = r.entity("character", name) or known.get(norm(name))
            if e is not None:  # a mark's given name ("이안") is the character it is a variant of ("백이안")
                out.setdefault(e["id"], e["name"])
            else:
                add(name)
    if gone := _gone(rows, r, until):
        out = {k: v for k, v in out.items() if k not in gone}
    add(PERSONA)
    if excluded:
        out = {k: v for k, v in out.items() if str(k) not in excluded}
    if v22 and out:
        # packet-v22: collapse an unresolved bare given-name key ("text:도겸") when exactly one resolved
        # character already in the scene carries it as a surname+given-name suffix ("한도겸") or whole word
        # ("Elena" in "Elena Park"). Leaves ambiguous multi-entity scenes untouched for secret safety.
        resolved = [(k, v) for k, v in out.items() if not str(k).startswith("text:")]
        if resolved:
            by_id = {str(e["id"]): e for e in r.entities() if e.get("type") == "character"}
            drop: set[str] = set()
            for k, raw in out.items():
                if not str(k).startswith("text:"):
                    continue
                rn = norm(raw)
                if len(rn) < 2:
                    continue
                matches: list[str] = []
                for rk, rdisplay in resolved:
                    ent = by_id.get(str(rk))
                    cands = [rdisplay, *(ent["names"] if ent else ())]
                    hit = False
                    for c in cands:
                        cn = norm(c)
                        if not cn or cn == rn:
                            continue
                        if not rn.isascii():
                            if len(cn) > len(rn) and cn.endswith(rn):
                                hit = True
                                break
                        else:
                            if f" {rn} " in _words(cn):
                                hit = True
                                break
                    if hit:
                        matches.append(rk)
                if len(matches) == 1:
                    drop.add(k)
            if drop:
                out = {k: v for k, v in out.items() if k not in drop}
    return out


# packet-v21's presence rule (`retrieval.PRESENCE_PREDICATES`, `presence_rows`): what shows a character there
PRESENCE = frozenset({"located_in", "event", "has_status", "possesses", "destroyed", "vital_status"})


def _narrated(row: Mapping[str, Any]) -> bool:
    return (row.get("source") == "narration" and (row.get("modality") or "actual") == "actual"
            and row.get("subject_type") == "character" and (row.get("polarity") or "positive") == "positive"
            and not row.get("canon") and row.get("turn") is not None and bool(row.get("subject")))


def _gone(rows: list[dict[str, Any]], r: Resolution, until: int) -> set[str]:
    """Keys of the characters the story says are dead or gone (extract-v21's `vital_status`, PHASE-66) by the turn
    before the current one, read as the gone logic reads one (`retrieval.says_gone`, `gone.is_gone_vital`): narrated,
    actual and positive, of the story (a row carried from the chat this one continues counts; canon does not), the
    newest per character; not when a later one of theirs says otherwise, nor when a row that shows them present
    (`retrieval.presence_rows`: never a claim, a dream, a feeling toward them nor a dated flashback) comes after it.
    Only extract-v21 stores `vital_status`, so no earlier chat has one."""
    vital: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["predicate"] == "vital_status" and _narrated(row) and row["turn"] <= until:
            vital[key(r, row["subject"])] = row
    out = set()
    for k, row in vital.items():
        if not is_gone_vital(row.get("value")):
            continue
        if not any(x["predicate"] in PRESENCE and _narrated(x) and not x.get("carried") and not x.get("when_happened")
                   and row["turn"] < x["turn"] <= until and key(r, x["subject"]) == k
                   and not (x["predicate"] == "vital_status" and is_gone_vital(x.get("value"))) for x in rows):
            out.add(k)
    return out - {key(r, PERSONA)}


def _except(f: dict[str, Any], r: Resolution | None) -> set[str] | None:
    """extract-v21 (PHASE-66): the keys of those a fact everyone else knows is kept from (`knowledge_scope =
    public_except`), or None to read it as limited: a fact of another scope, or one whose `hidden_from` names a group,
    whose members the fact does not give (the doubt keeps it private)."""
    if f.get("knowledge_scope") != "public_except" or f.get("knowledge") != "limited":
        return None
    names = list(f.get("hidden_from") or ())
    if r is not None and any(r.entity("group", n) is not None for n in names):
        return None
    return {key(r, n) for n in names} if r is not None else {norm(n) for n in names}


def private(f: dict[str, Any], scene: dict[str, str], r: Resolution | None) -> bool:
    """Whether a fact (or promise) only some of the scene's characters know."""
    if not scene or r is None or f.get("knowledge") != "limited":
        return False
    if (hidden := _except(f, r)) is not None:
        return bool(set(scene) & hidden)
    known = {key(r, n) for n in f.get("known_by") or ()}
    return bool(set(scene) - known)


def narrator_knows(f: dict[str, Any], narrator: str, r: Resolution | None) -> bool:
    """First person (ADR 0035): the narrator knows public and unmarked facts and limited ones that list them; a
    public-except one unless it is kept from them."""
    if f.get("knowledge") != "limited":
        return True
    if (hidden := _except(f, r)) is not None:
        return (key(r, narrator) if r is not None else norm(narrator)) not in hidden
    if r is None:
        return norm(narrator) in {norm(n) for n in f.get("known_by") or ()}
    return key(r, narrator) in {key(r, n) for n in f.get("known_by") or ()}


def display(r: Resolution, name: str) -> str:
    """A character's name as the story spells it: the persona under its host name rather than `{{user}}`."""
    e = r.entity("character", PERSONA if is_persona(r, name) else name)
    return e["name"] if e else name


def missing(f: dict[str, Any], scene: dict[str, str], r: Resolution) -> tuple[list[str], list[str]]:
    """(holders, characters in the scene not shown to know it), display names, for a withheld line. A public-except
    one's are the scene's characters it is not kept from, and those it is."""
    if (hidden := _except(f, r)) is not None:
        return ([name for k, name in scene.items() if k not in hidden], [name for k, name in scene.items() if k in hidden])
    known = {key(r, n) for n in f.get("known_by") or ()}
    holders = list(dict.fromkeys(scene.get(key(r, n)) or display(r, n) for n in f.get("known_by") or ()))
    return holders, [name for k, name in scene.items() if k not in known]
