"""Entity-link and owner-repair preview, apply, batch, and undo routes."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
import psycopg

from ..entities import norm
from ..facts import STANDING, excluded_ids, links_of as facts_links_of, version_key
from ..ids import uuid7
from ..models import BatchRepairRequest, EntityLinkRequest, ExpectRequest, ReextractRequest, RepairRequest
from ..reconcile import plan
from .. import carry, dropped, endings, extraction, inspector, preview, readmodel, repairs, statewatch, summaries

from .. import api
from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    _snap = ctx.snap
    attention_held = ctx.attention_held
    auth = ctx.auth
    carried_of = ctx.carried_of
    coverage_view = ctx.coverage_view
    head_turn = ctx.head_turn
    repair_rows = ctx.repair_rows
    rt = ctx.rt
    state_flags = ctx.state_flags
    view_of = ctx.view_of
    log = api.log

    def head_of(conn, conv_id: UUID) -> UUID:
        conv = readmodel.conversation(conn, conv_id)
        if conv is None or conv["head_commit_id"] is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return conv["head_commit_id"]

    def held_alias_of(conn, conv_id: UUID, head: UUID, view: dict[str, Any], held: int, entity_type: str, name: str,
                      same_as: str) -> None:
        """The held alias a link from "Needs attention" names (PHASE-29 Q5): listed now, of a character, the same two
        names (either way round); 422 otherwise."""
        listed = endings.held_aliases(conn, head, rt["active_extractor"], view, facts_links_of(conn, conv_id))
        pair = {norm(name), norm(same_as)}
        if entity_type != "character" or not any(
                a["id"] == held and {norm(a["subject"]), norm(a["value"])} == pair for a in listed):
            raise HTTPException(status_code=422, detail="not a held alias of these two names")

    def check_join(r, entity_type: str, name: str, same_as: str, held: bool = False) -> None:
        if r is None or (not held and any(r.status(entity_type, n) == "unresolved" for n in (name, same_as))):
            raise HTTPException(status_code=422, detail="both names must be mentioned in this chat")
        if r.node(entity_type, name) == r.node(entity_type, same_as):
            raise HTTPException(status_code=422, detail="the two names are the same")

    def in_force(conn, table: str, conv_id: UUID, row_id: UUID) -> dict[str, Any] | None:
        cols = "id, entity_type, name, same_as, created_at" if table == "entity_link" else "id, kind, target"
        return conn.execute(f"SELECT {cols} FROM {table} WHERE id = %s AND conversation_id = %s AND removed_at IS NULL",
                            (row_id, conv_id)).fetchone()

    def preview_of(conn, conv_id: UUID, head: UUID, action: str, **a: Any) -> dict[str, Any]:
        """What a join, a split or the undo of either would change (PHASE-20 Q1–Q4): the chat's memory now and as it
        would be, both read as every request reads them, and the difference; nothing is written. With a carry link in
        force both sides read it (ADR 0085), so its rows are never a change of their own."""
        carrying = carried_of(conn, head)
        now = api.memory_view(conn, head, rt["active_extractor"], canon_key=rt.get("active_canon"), carried=carrying)
        # now(), as the link the join would insert is stamped (DEFAULT now()): the database's clock, the same moment
        at = conn.execute("SELECT now() AS t").fetchone()["t"]
        exclude: set[str] = set()
        if action == "join":
            if a.get("held_alias") is not None:
                held_alias_of(conn, conv_id, head, now, a["held_alias"], a["entity_type"], a["name"], a["same_as"])
            check_join(now["resolution"], a["entity_type"], a["name"], a["same_as"], a.get("held_alias") is not None)
            names = [(a["entity_type"], a["name"]), (a["entity_type"], a["same_as"])]
            what_if = {"add_links": [{"id": "preview", "entity_type": a["entity_type"], "name": a["name"].strip(),
                                      "same_as": a["same_as"].strip(), "created_at": at}]}
        elif action == "split":
            try:
                target, value = repairs.plan("name_split", a["name"], now, head_turn(conn, head), None, None, None,
                                             None, None, a["other"], a["entity_type"], version_key)
            except repairs.RepairError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e
            names = [(target["entity_type"], target["name"]), (target["entity_type"], target["other"])]
            what_if = {"add_repairs": [{"id": "preview", "kind": "name_split", "target": target, "value": value,
                                        "note": None, "created_at": at}]}
            exclude = {"preview"}
        elif action == "exclude":  # PHASE-47 S4: what leaving the name out would change, under both scopes
            return exclusion_preview(conn, conv_id, head, now, at, a["entity_type"], a["name"], a.get("scope") or "cast",
                                     carrying=carrying)
        elif action == "unexclude":
            rep = in_force(conn, "owner_repair", conv_id, a["row"])
            if rep is None:
                raise HTTPException(status_code=404, detail="repair not found")
            return exclusion_preview(conn, conv_id, head, now, at, rep["target"]["entity_type"], rep["target"]["name"],
                                     rep["target"].get("scope") or "cast", undo=rep, carrying=carrying)
        elif action == "unlink":
            link = in_force(conn, "entity_link", conv_id, a["row"])
            if link is None:
                raise HTTPException(status_code=404, detail="link not found")
            names = [(link["entity_type"], link["name"]), (link["entity_type"], link["same_as"])]
            what_if = {"drop_links": {str(link["id"])}}
        else:  # "unsplit"
            rep = in_force(conn, "owner_repair", conv_id, a["row"])
            if rep is None:
                raise HTTPException(status_code=404, detail="repair not found")
            if rep["kind"] != "name_split":
                raise HTTPException(status_code=422, detail="only a join or a split has a preview")
            t = rep["target"]
            names = [(t["entity_type"], t["name"]), (t["entity_type"], t["other"])]
            what_if = {"drop_repairs": {str(rep["id"])}}
            exclude = {str(rep["id"])}
        then = api.memory_view(conn, head, rt["active_extractor"], canon_key=rt.get("active_canon"), what_if=what_if,
                           carried=carrying)
        out = preview.diff(now, then, names, exclude)
        if action == "unlink":  # the turns an undo leaves as the join had them extracted (Q7)
            ra = then["resolution"]
            one = ra.entity(link["entity_type"], link["name"]), ra.entity(link["entity_type"], link["same_as"])
            apart = not (one[0] is not None and one[1] is not None and one[0]["id"] == one[1]["id"])
            found = extraction.joined_turns(conn, conv_id, link, rt["active_extractor"]) if apart else []
            turns = [t["turn"] for t in found]
            out["reextract"] = {"turns": len(turns), "list": turns}  # none while the names stay one entity anyway
        state = {"head": head, "links": sorted(str(x["id"]) for x in facts_links_of(conn, conv_id)),
                 "repairs": sorted(str(x["id"]) for x in now["repairs"]), "extractor": rt["active_extractor"],
                 "canon": rt.get("active_canon"), "canon_manifest": now.get("canon_names"),
                 **({"carry": carrying.link} if carrying is not None else {})}
        return {"action": action, **out, "fingerprint": preview.fingerprint(out, state)}

    def host_character(conn, conv_id: UUID, view: dict[str, Any], entity_type: str, name: str) -> None:
        """422 for the character the host names for the chat (PHASE-47 S3): it is always a character."""
        host = (readmodel.conversation(conn, conv_id) or {}).get("host_character_name")
        r = view.get("resolution")
        if host and r is not None and entity_type == "character":
            a, b = r.entity("character", name), r.entity("character", host)
            if norm(name) == norm(host) or (a is not None and b is not None and a["id"] == b["id"]):
                raise HTTPException(status_code=422, detail="the chat's own character is always a character")

    def exclusion_preview(conn, conv_id: UUID, head: UUID, now: dict[str, Any], at: Any, entity_type: str, name: str,
                          scope: str, undo: dict[str, Any] | None = None,
                          carrying: carry.Carried | None = None) -> dict[str, Any]:
        """What leaving an entity out would change (PHASE-47 S4), or taking that back (`undo`): for each scope, the
        relationship pairs and the facts that leave, and the difference for the one asked; nothing is written. The
        panel offers "memory" with its counts beside the default "cast" (Q1 a)."""
        if undo is None:
            host_character(conn, conv_id, now, entity_type, name)
            try:
                repairs.plan("entity_exclude", name, now, None, entity_type=entity_type, scope=scope)
            except repairs.RepairError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e
        standing = lambda v: [f for f in v["facts"] if f["predicate"] in STANDING]  # noqa: E731
        pairs_now = len(inspector.pairs(standing(now), excluded_ids(now)))
        scopes, chosen = {}, None
        for s in (("cast", "memory") if undo is None else (scope,)):
            what_if = ({"drop_repairs": {str(undo["id"])}} if undo is not None else {"add_repairs": [{
                "id": "preview", "kind": "entity_exclude", "note": None, "created_at": at, "value": {},
                "target": {"entity_type": entity_type, "name": name.strip(), "scope": s}}]})
            then = api.memory_view(conn, head, rt["active_extractor"], canon_key=rt.get("active_canon"), what_if=what_if,
                               carried=carrying)
            gone = (now if undo is not None else then).get("excluded") or {}
            hidden = sum(x.get("hidden", 0) for i, x in gone.items() if undo is None or str(x["repair"]) == str(undo["id"]))
            scopes[s] = {"pairs": abs(pairs_now - len(inspector.pairs(standing(then), excluded_ids(then)))),
                         "facts": hidden}
            if s == scope:
                chosen = preview.diff(now, then, [(entity_type, name)], {"preview"} | ({str(undo["id"])} if undo else set()))
        out = {**chosen, "changes": True, "scope": scope, "scopes": scopes}
        state = {"head": head, "links": sorted(str(x["id"]) for x in facts_links_of(conn, conv_id)),
                 "repairs": sorted(str(x["id"]) for x in now["repairs"]), "extractor": rt["active_extractor"],
                 "canon": rt.get("active_canon"), "canon_manifest": now.get("canon_names"), "scope": scope,
                 **({"carry": carrying.link} if carrying is not None else {})}
        return {"action": "unexclude" if undo else "exclude", **out,
                "fingerprint": preview.fingerprint({**out, "lines": [*out["lines"], scopes]}, state)}

    def expect_same(conn, conv_id: UUID, expect: str | None, action: str, **a: Any) -> None:
        """An action made from a preview (Q4): 409 with a fresh preview when memory changed since. Called inside the
        action's transaction: the chat's row is locked first and its head read under the lock, so a sync, a join or a
        repair of the same chat waits until the action is written (ADR 0055)."""
        if expect is None:
            return
        head = conn.execute("SELECT head_commit_id FROM conversation WHERE id = %s FOR UPDATE", (conv_id,)).fetchone()
        if head is None or head["head_commit_id"] is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        fresh = preview_of(conn, conv_id, head["head_commit_id"], action, **a)
        if fresh["fingerprint"] != expect:
            raise HTTPException(status_code=409, detail={"message": "memory changed since the preview",
                                                         "preview": jsonable_encoder(fresh)})

    @r.post("/v1/conversations/{conv_id}/entity-links/preview", dependencies=[Depends(auth)])
    def preview_entity_link(conv_id: UUID, body: EntityLinkRequest, request: Request):
        """What joining two names would change in this chat's memory (PHASE-20), before the owner joins them."""
        with request.app.state.pool.connection() as conn:
            return preview_of(conn, conv_id, head_of(conn, conv_id), "join", entity_type=body.entity_type,
                              name=body.name, same_as=body.same_as, held_alias=body.held_alias)

    @r.post("/v1/conversations/{conv_id}/entity-links", dependencies=[Depends(auth)])
    def add_entity_link(conv_id: UUID, body: EntityLinkRequest, request: Request):
        """The owner says two names of this chat are one entity (ADR 0025). Both must be mentioned on the
        head now, with that type. The link joins them on every read until the owner removes it. With `expect`, the
        fingerprint of the preview the owner saw: 409 when memory changed since (PHASE-20 Q4)."""
        with request.app.state.pool.connection() as conn:
            head = head_of(conn, conv_id)
            now = view_of(conn, head, carried=True)  # a carried name may be joined (Tier 1)
            if body.held_alias is not None:  # PHASE-29 Q5: linked from "Needs attention"
                held_alias_of(conn, conv_id, head, now, body.held_alias, body.entity_type, body.name, body.same_as)
            check_join(now["resolution"], body.entity_type, body.name, body.same_as, body.held_alias is not None)
            with conn.transaction():
                expect_same(conn, conv_id, body.expect, "join", entity_type=body.entity_type, name=body.name,
                            same_as=body.same_as, held_alias=body.held_alias)
                link = conn.execute(
                    "INSERT INTO entity_link (id, conversation_id, entity_type, name, same_as) VALUES (%s, %s, %s, %s, %s)"
                    " RETURNING id, entity_type, name, same_as, created_at",
                    (uuid7(), conv_id, body.entity_type, body.name.strip(), body.same_as.strip())).fetchone()
            log.info("entity link conversation=%s link=%s", conv_id, link["id"])
            entity = view_of(conn, head, carried=True)["resolution"].entity(body.entity_type, body.name)
            return {"link": link, "entity": entity}

    @r.post("/v1/conversations/{conv_id}/entity-links/{link_id}/remove/preview", dependencies=[Depends(auth)])
    def preview_remove_entity_link(conv_id: UUID, link_id: UUID, request: Request):
        """What taking a join back would change (PHASE-20 Q2)."""
        with request.app.state.pool.connection() as conn:
            return preview_of(conn, conv_id, head_of(conn, conv_id), "unlink", row=link_id)

    @r.post("/v1/conversations/{conv_id}/entity-links/{link_id}/remove", dependencies=[Depends(auth)])
    def remove_entity_link(conv_id: UUID, link_id: UUID, request: Request, body: ExpectRequest | None = None):
        """The owner takes a link back (ADR 0025): the next read resolves the names as the story alone
        does. The row stays with `removed_at` for audit. With `expect`, as a join (PHASE-20 Q4)."""
        with request.app.state.pool.connection() as conn:
            with conn.transaction():
                expect_same(conn, conv_id, body.expect if body else None, "unlink", row=link_id)
                n = conn.execute("UPDATE entity_link SET removed_at = now() WHERE id = %s AND conversation_id = %s"
                                 " AND removed_at IS NULL", (link_id, conv_id)).rowcount
        if not n:
            raise HTTPException(status_code=404, detail="link not found")
        log.info("entity link removed conversation=%s link=%s", conv_id, link_id)
        return {"removed": str(link_id)}

    @r.post("/v1/conversations/{conv_id}/entity-links/{link_id}/reextract", dependencies=[Depends(auth)])
    def reextract_joined(conv_id: UUID, link_id: UUID, request: Request, body: ReextractRequest | None = None):
        """After the owner takes a join back (PHASE-20 Q7): extract again, with the names apart, the turns extracted
        while the join held. Their extractions of every generation are discarded (kept for audit) and just those
        turns queued; model calls at the owner's provider. A new call, not the old result brought back. With `turns`
        (the undo's preview listed them), only those of them still found: never more calls than the owner saw."""
        ex, cur = rt["extractor"], rt["settings"]
        with request.app.state.pool.connection() as conn:
            head = head_of(conn, conv_id)
            link = conn.execute("SELECT id, entity_type, name, same_as, created_at, removed_at FROM entity_link"
                                " WHERE id = %s AND conversation_id = %s", (link_id, conv_id)).fetchone()
            if link is None:
                raise HTTPException(status_code=404, detail="link not found")
            if link["removed_at"] is None:
                raise HTTPException(status_code=422, detail="take the join back first")
            if ex is None:
                raise HTTPException(status_code=409, detail="fact extraction is off")
            r = view_of(conn, head)["resolution"]
            a, b = r.entity(link["entity_type"], link["name"]), r.entity(link["entity_type"], link["same_as"])
            if a is not None and b is not None and a["id"] == b["id"]:
                raise HTTPException(status_code=422, detail="the two names are one entity now")
            turns = extraction.joined_turns(conn, conv_id, link, ex.key)
            if body is not None and body.turns is not None:
                turns = [t for t in turns if t["turn"] in set(body.turns)]
            with conn.transaction():
                discarded = extraction.discard_turns(conn, turns)
                # the discarded turns (nothing serves them) and nothing else: no turn an earlier generation still serves
                queued = extraction.schedule_generation(conn, ex.key, cur.extract_backfill, conv_id, uncovered=True)
            log.info("reextract joined turns conversation=%s link=%s turns=%d discarded=%d queued=%d", conv_id,
                     link_id, len(turns), discarded, queued)
            return {"turns": [t["turn"] for t in turns], "discarded": discarded, "queued": queued,
                    "coverage": coverage_view(conn, conv_id)}

    @r.get("/v1/conversations/{conv_id}/repairs", dependencies=[Depends(auth)])
    def list_repairs(conv_id: UUID, request: Request):
        """The owner's repairs of this chat (ADR 0044), newest first: each in force with the item it applies to now
        (None when it matches nothing), and those taken back, with `removed_at`."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            view = view_of(conn, conv["head_commit_id"], carried=True)  # a repair of a carried row applies (Tier 1)
            dismissed = attention_held(conn, conv, conv["head_commit_id"], view)[2] if any(
                x["kind"] == "attention_dismiss" for x in view["repairs"]) else {}
            return {"repairs": repair_rows(conn, conv_id, view["repairs"], None, dismissed)}

    @r.post("/v1/conversations/{conv_id}/repairs/preview", dependencies=[Depends(auth)])
    def preview_repair(conv_id: UUID, body: RepairRequest, request: Request):
        """What splitting two names (PHASE-20 Q2), or leaving a name out (PHASE-47 S4), would change in this chat's
        memory; other repairs have no preview."""
        if body.kind == "entity_exclude":
            with request.app.state.pool.connection() as conn:
                return preview_of(conn, conv_id, head_of(conn, conv_id), "exclude", entity_type=body.entity_type,
                                  name=body.item, scope=body.scope)
        if body.kind != "name_split":
            raise HTTPException(status_code=422, detail="only a join, a split or an exclusion has a preview")
        with request.app.state.pool.connection() as conn:
            return preview_of(conn, conv_id, head_of(conn, conv_id), "split", entity_type=body.entity_type,
                              name=body.item, other=body.other)

    def resolve_turn_anchor(conn, head: UUID, turn: int) -> str | None:
        """Last eligible head message at `turn` for `fact_add` when anchored by turn instead of message id (PHASE-77)."""
        row = conn.execute(
            """
            SELECT so.host_logical_id
            FROM active_membership am
            JOIN source_revision sr ON sr.id = am.source_revision_id
            JOIN source_object so ON so.id = sr.source_object_id
            WHERE am.commit_id = %s AND am.turn = %s
              AND am.position > (
                  SELECT coalesce(max(am2.position), -1)
                  FROM active_membership am2
                  JOIN source_revision sr2 ON sr2.id = am2.source_revision_id
                  WHERE am2.commit_id = %s AND sr2.metadata->>'disabled' = 'allBefore'
              )
              AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
              AND coalesce(sr.metadata->>'isComment', '') <> 'true'
            ORDER BY am.position DESC
            LIMIT 1
            """,
            (head, turn, head),
        ).fetchone()
        return str(row["host_logical_id"]) if row is not None else None

    @r.post("/v1/conversations/{conv_id}/repairs", dependencies=[Depends(auth)])
    def add_repair(conv_id: UUID, body: RepairRequest, request: Request):
        """The owner repairs one item of this chat's memory (ADR 0044): `item` is the id the Inspector shows for a
        thread or a secret. The repair stores what the item says, not the id, so it survives rebuilds and new
        extractor generations; it applies on every read until the owner takes it back. A pin (`entity_pin`, PHASE-60
        S8) names a character as an exclusion names its entity, and needs no preview."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            if body.lock and body.kind != "fact_correct":
                raise HTTPException(status_code=422, detail="only a correction is locked with it")
            if body.kind == "fact_add" and not body.item and body.turn is not None:
                anchor_msg = resolve_turn_anchor(conn, head, body.turn)
                if anchor_msg is None:
                    raise HTTPException(status_code=422, detail=f"no message at turn {body.turn} in this chat now")
                body = body.model_copy(update={"item": anchor_msg})
            view = repair_view(conn, conv, head, {body.kind}, [body.item] if body.kind == "fact_add" else [])
            if body.kind == "entity_exclude":
                host_character(conn, conv_id, view, body.entity_type, body.item)
            if (body.kind == "fact_correct" and not body.lock
                    and not any(str(f["id"]) == body.item for f in [*view["facts"], *(view.get("beliefs") or ()), *(view.get("forgotten") or ())])):
                # a canon statement the story replaced: corrected alone it would be replaced at once (PHASE-57 B2)
                raise HTTPException(status_code=422, detail="a statement the story replaced is corrected with its lock")
            target, value = plan_repair(conn, head, view, body)
            with conn.transaction():
                if body.kind == "name_split":
                    expect_same(conn, conv_id, body.expect, "split", entity_type=body.entity_type, name=body.item,
                                other=body.other)
                if body.kind == "entity_exclude":
                    expect_same(conn, conv_id, body.expect, "exclude", entity_type=body.entity_type, name=body.item,
                                scope=body.scope)
                if body.kind == "entity_note":
                    conn.execute("SELECT 1 FROM conversation WHERE id = %s FOR UPDATE", (conv_id,))
                    r = view.get("resolution")
                    r_ent = r.entity(target["entity_type"], target["name"]) if r else None
                    if r_ent is not None:
                        active_notes = conn.execute(
                            "SELECT id, target FROM owner_repair WHERE conversation_id = %s"
                            " AND kind = 'entity_note' AND removed_at IS NULL",
                            (conv_id,),
                        ).fetchall()
                        old_ids = [
                            rep["id"] for rep in active_notes
                            if (matched := r.entity((rep.get("target") or {}).get("entity_type") or "character",
                                                    (rep.get("target") or {}).get("name"))) is not None
                            and str(matched["id"]) == str(r_ent["id"])
                        ]
                        if old_ids:
                            conn.execute("UPDATE owner_repair SET removed_at = now() WHERE conversation_id = %s"
                                         " AND id = ANY(%s) AND removed_at IS NULL", (conv_id, old_ids))
                stored_note = None if body.kind == "entity_note" and not (body.new_value or "").strip() else body.note
                row = insert_repair(conn, conv_id, body.kind, target, value, stored_note, head=head)
                if body.lock:  # the corrected canon is kept against the story (PHASE-57 B2)
                    later = view_of(conn, head, carried=True)
                    # the owner's version, current or held off by the story's later statement
                    mine = next((a for a in later["assertions"] if a.get("owner") and a.get("repair") == str(row["id"])),
                                None)
                    if mine is None:
                        raise HTTPException(status_code=422, detail="the correction is not a current fact to lock")
                    try:
                        lt, lv = repairs.plan("fact_lock", str(mine["id"]), later, head_turn(conn, head),
                                              version_key=version_key)
                    except repairs.RepairError as e:
                        raise HTTPException(status_code=422, detail=str(e)) from e
                    insert_repair(conn, conv_id, "fact_lock", lt, lv, None)
            after = view_of(conn, head, carried=True)
            applied = target["id"] if body.kind == "state_dismiss" else (
                attention_held(conn, conv, head, after)[2].get(str(row["id"])) if body.kind == "attention_dismiss"
                else next((x["applied"] for x in after["repairs"] if x["id"] == row["id"]), None))
            restale(conn, conv_id, {body.kind})
        log.info("owner repair conversation=%s repair=%s kind=%s applied=%s", conv_id, row["id"], body.kind,
                 applied is not None)
        return {"repair": row, "applied": applied}

    # A repair that needs its preview first is made one at a time (PHASE-20 Q4, PHASE-47 S4), never in a batch.
    PREVIEWED = frozenset({"name_split", "entity_exclude"})

    def repair_view(conn, conv: dict[str, Any], head: UUID, kinds: set[str],
                    messages: list[str] | None = None) -> dict[str, Any]:
        """The chat's memory as a repair of these kinds is planned against: with the dropped facts and held endings a
        restore names, and the status flags a dismissal names. With a carry link in force its rows are there to repair
        (Tier 1); what a re-extraction dropped is still found against the chat's own memory. PHASE-67 part 4: with who
        told whom for a told row taken back, the turn and hash of each message a statement the owner adds names
        (`messages`), and what needs a look for a dismissal."""
        view = view_of(conn, head, told="told_retract" in kinds, carried=True)
        if "fact_add" in kinds:
            members = repairs.members_of(conn, head, list(dict.fromkeys(messages or ())), [])
            view["messages"] = {m: (members.turn_of(m), members.hashes.get(members.turn_of(m)))
                                for m in messages or () if members.turn_of(m) is not None}
        if "attention_dismiss" in kinds:
            held, aliases, _ = attention_held(conn, conv, head, view)
            view["attention"] = {"role_held": held, "alias_held": aliases}
        if "fact_restore" in kinds:  # a fact a re-extraction dropped, or a held role ending (PHASE-28 Q7)
            own = view if "carried" not in view else view_of(conn, head)
            view["dropped"] = (dropped.find(conn, head, rt["active_extractor"], own)
                               + endings.held(conn, head, rt["active_extractor"], own))
        if "state_dismiss" in kinds:  # a status flag not yet dismissed (PHASE-39 Q4)
            off = statewatch.dismissed(repair_rows(conn, conv["id"], []))
            view["state_flags"] = [f for f in state_flags(conn, conv) if f["id"] not in off]
        return view

    # PHASE-67 part 4: a name kept from someone, or taken back, and a statement added may make or end a secret
    SECRET_REPAIRS = frozenset({"secret_keep", "secret_found_out", "fact_hidden", "fact_add"})

    def restale(conn, conv_id: UUID, kinds: set[str]) -> None:
        """After a repair that keeps a secret or ends one is made or taken back: the summaries written without it, and
        the story, queued again with it listed (`summaries.schedule_stale`), as after an extraction that states one,
        so a held <Story> is written again instead of staying held. Nothing while summaries are off."""
        sm = _snap().summarizer
        if sm is not None and kinds & SECRET_REPAIRS:
            try:  # the repair is written already: a failed queueing must not report it as failed
                with conn.transaction():
                    summaries.schedule_stale(conn, conv_id, sm.key)
            except psycopg.Error:
                log.warning("summaries not queued again after a secret repair conversation=%s", conv_id,
                            exc_info=True)

    def plan_repair(conn, head: UUID, view: dict[str, Any], body: RepairRequest) -> tuple[dict, dict]:
        try:
            return repairs.plan(body.kind, body.item, view, head_turn(conn, head), body.outcome, body.character,
                                body.turn, body.new_object, body.new_value, body.other, body.entity_type,
                                version_key, body.scope, body.new_because,
                                body.fact.model_dump() if body.fact else None, body.hidden, body.attention,
                                body.new_subject, body.note)
        except repairs.RepairError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e

    def insert_repair(conn, conv_id: UUID, kind: str, target: dict, value: dict, note: str | None,
                      batch: UUID | None = None, head: UUID | None = None) -> dict[str, Any]:
        """One repair, anchored to the messages of the head it is made on (PHASE-67 part 4, `repairs.anchor_now`)."""
        anchor = repairs.anchor_now(conn, head, kind, target, value) if head is not None else None
        return conn.execute(
            "INSERT INTO owner_repair (id, conversation_id, kind, target, value, note, batch_id, anchor, anchored_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END)"
            " RETURNING id, kind, target, value, note, created_at, batch_id, anchor",
            (uuid7(), conv_id, kind, Jsonb(target), Jsonb(value), (note or "").strip() or None, batch,
             Jsonb(anchor) if anchor else None, anchor is not None)).fetchone()

    @r.post("/v1/conversations/{conv_id}/repairs/batch", dependencies=[Depends(auth)])
    def add_repairs(conv_id: UUID, body: BatchRepairRequest, request: Request):
        """Several repairs at once (PHASE-57 B1, ADR 0080): each item planned as `POST .../repairs` plans it, against one
        read of the chat's memory, and `undo` taken back, in one transaction: all, or with any item refused, none (422
        with each item's error). The repairs written share a batch id. With `preview`, the plan only."""
        if not body.items and not body.undo:
            raise HTTPException(status_code=422, detail="nothing to do")
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            resolved_items: list[tuple[RepairRequest, str | None]] = []
            for i in body.items:
                if i.kind == "fact_add" and not i.item and i.turn is not None:
                    anchor_msg = resolve_turn_anchor(conn, head, i.turn)
                    if anchor_msg is None:
                        resolved_items.append((i, f"no message at turn {i.turn} in this chat now"))
                    else:
                        resolved_items.append((i.model_copy(update={"item": anchor_msg}), None))
                else:
                    resolved_items.append((i, None))
            view = repair_view(conn, conv, head, {i.kind for i, _ in resolved_items},
                               [i.item for i, err in resolved_items if i.kind == "fact_add" and err is None])
            plan: list[dict[str, Any]] = []
            planned: list[tuple[RepairRequest, dict, dict]] = []
            seen: set[tuple] = set()
            seen_notes: set[str] = set()
            for n, (item, resolve_err) in enumerate(resolved_items):
                entry: dict[str, Any] = {"index": n, "kind": item.kind, "item": item.item}
                key = (item.kind, item.item, item.outcome, item.character, item.new_subject, item.new_object, item.new_value,
                       item.turn, item.new_because, item.hidden, item.attention,
                       item.fact.model_dump_json() if item.fact else None,
                       item.note if item.kind == "entity_note" else None)
                if resolve_err is not None:
                    entry["error"] = resolve_err
                elif item.kind in PREVIEWED or item.lock:
                    entry["error"] = "this repair is made one at a time, from its preview"
                elif key in seen:
                    entry["error"] = "the same repair twice"
                else:
                    seen.add(key)
                    try:
                        target, value = repairs.plan(item.kind, item.item, view, head_turn(conn, head), item.outcome,
                                                     item.character, item.turn, item.new_object, item.new_value,
                                                     item.other, item.entity_type, version_key, item.scope,
                                                     item.new_because, item.fact.model_dump() if item.fact else None,
                                                     item.hidden, item.attention, item.new_subject, item.note)
                        if item.kind == "entity_note":
                            r = view.get("resolution")
                            r_ent = r.entity(target["entity_type"], target["name"]) if r else None
                            eid = str(r_ent["id"]) if r_ent is not None else None
                            if eid is not None and eid in seen_notes:
                                entry["error"] = "only one note per entity in a batch"
                            else:
                                if eid is not None:
                                    seen_notes.add(eid)
                                planned.append((item, target, value))
                        else:
                            planned.append((item, target, value))
                    except repairs.RepairError as e:
                        entry["error"] = str(e)
                plan.append(entry)
            undo = conn.execute(
                "SELECT id, kind, removed_at FROM owner_repair WHERE conversation_id = %s AND id = ANY(%s)",
                (conv_id, list(dict.fromkeys(body.undo)))).fetchall()
            found = {r["id"]: r for r in undo}
            undone = []
            for n, rid in enumerate(dict.fromkeys(body.undo)):
                r = found.get(rid)
                error = ("no such repair in this chat" if r is None else "taken back already" if r["removed_at"]
                         else "this repair is taken back one at a time, from its preview" if r["kind"] in PREVIEWED
                         else None)
                plan.append({"undo": str(rid), **({"error": error} if error else {"kind": r["kind"]})})
                if error is None:
                    undone.append(rid)
            counts: dict[str, int] = {}
            for item, _, _ in planned:
                counts[item.kind] = counts.get(item.kind, 0) + 1
            if undone:
                counts["undo"] = len(undone)
            errors = sum(1 for p in plan if "error" in p)
            out = {"plan": plan, "counts": counts, "errors": errors}
            if errors:
                if body.preview:
                    return out
                raise HTTPException(status_code=422, detail=out)
            if body.preview:
                return out
            batch = uuid7()
            with conn.transaction():
                if any(item.kind == "entity_note" for item, _, _ in planned):
                    conn.execute("SELECT 1 FROM conversation WHERE id = %s FOR UPDATE", (conv_id,))
                for item, target, value in planned:
                    if item.kind == "entity_note":
                        r = view.get("resolution")
                        r_ent = r.entity(target["entity_type"], target["name"]) if r else None
                        if r_ent is not None:
                            active_notes = conn.execute(
                                "SELECT id, target FROM owner_repair WHERE conversation_id = %s"
                                " AND kind = 'entity_note' AND removed_at IS NULL",
                                (conv_id,),
                            ).fetchall()
                            old_ids = [
                                rep["id"] for rep in active_notes
                                if (matched := r.entity((rep.get("target") or {}).get("entity_type") or "character",
                                                        (rep.get("target") or {}).get("name"))) is not None
                                and str(matched["id"]) == str(r_ent["id"])
                            ]
                            if old_ids:
                                conn.execute("UPDATE owner_repair SET removed_at = now() WHERE conversation_id = %s"
                                             " AND id = ANY(%s) AND removed_at IS NULL", (conv_id, old_ids))
                    stored_note = None if item.kind == "entity_note" and not (item.new_value or "").strip() else item.note
                    insert_repair(conn, conv_id, item.kind, target, value, stored_note, batch, head)
                if undone:
                    conn.execute("UPDATE owner_repair SET removed_at = now() WHERE conversation_id = %s"
                                 " AND id = ANY(%s) AND removed_at IS NULL", (conv_id, undone))
            restale(conn, conv_id, {item.kind for item, _, _ in planned} | {found[rid]["kind"] for rid in undone})
        log.info("owner repairs conversation=%s batch=%s counts=%s", conv_id, batch, counts)
        return {**out, "batch": str(batch)}

    @r.post("/v1/conversations/{conv_id}/repairs/batch/{batch_id}/remove", dependencies=[Depends(auth)])
    def remove_repairs(conv_id: UUID, batch_id: UUID, request: Request):
        """The owner takes a batch back (PHASE-57 B1): every repair of it still in force, together."""
        with request.app.state.pool.connection() as conn:
            gone = conn.execute("UPDATE owner_repair SET removed_at = now() WHERE conversation_id = %s AND batch_id = %s"
                                " AND removed_at IS NULL RETURNING kind", (conv_id, batch_id)).fetchall()
            n = len(gone)
            if n:
                restale(conn, conv_id, {x["kind"] for x in gone})
        if not n:
            raise HTTPException(status_code=404, detail="no repair of that batch in force")
        log.info("owner repairs removed conversation=%s batch=%s repairs=%d", conv_id, batch_id, n)
        return {"removed": n}

    @r.post("/v1/conversations/{conv_id}/repairs/{repair_id}/remove/preview", dependencies=[Depends(auth)])
    def preview_remove_repair(conv_id: UUID, repair_id: UUID, request: Request):
        """What taking a split back (PHASE-20 Q2), or an exclusion (PHASE-47 S4), would change."""
        with request.app.state.pool.connection() as conn:
            rep = conn.execute("SELECT kind FROM owner_repair WHERE id = %s AND conversation_id = %s",
                               (repair_id, conv_id)).fetchone()
            action = "unexclude" if rep is not None and rep["kind"] == "entity_exclude" else "unsplit"
            return preview_of(conn, conv_id, head_of(conn, conv_id), action, row=repair_id)

    @r.post("/v1/conversations/{conv_id}/repairs/{repair_id}/remove", dependencies=[Depends(auth)])
    def remove_repair(conv_id: UUID, repair_id: UUID, request: Request, body: ExpectRequest | None = None):
        """The owner takes a repair back (ADR 0044): the next read is as the story alone says. The row stays with
        `removed_at` for audit. With `expect`, a split's undo made from its preview (PHASE-20 Q4)."""
        with request.app.state.pool.connection() as conn:
            with conn.transaction():
                rep = conn.execute("SELECT kind FROM owner_repair WHERE id = %s AND conversation_id = %s",
                                   (repair_id, conv_id)).fetchone()
                action = "unexclude" if rep is not None and rep["kind"] == "entity_exclude" else "unsplit"
                expect_same(conn, conv_id, body.expect if body else None, action, row=repair_id)
                n = conn.execute("UPDATE owner_repair SET removed_at = now() WHERE id = %s AND conversation_id = %s"
                                 " AND removed_at IS NULL", (repair_id, conv_id)).rowcount
            if n and rep is not None:
                restale(conn, conv_id, {rep["kind"]})
        if not n:
            raise HTTPException(status_code=404, detail="repair not found")
        log.info("owner repair removed conversation=%s repair=%s", conv_id, repair_id)
        return {"removed": str(repair_id)}

    return r
