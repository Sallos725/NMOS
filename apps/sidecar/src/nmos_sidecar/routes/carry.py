"""Conversation carry-memory link preview, create, read, and delete routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
import psycopg

from ..models import CarryRequest
from .. import carry, readmodel

from .. import api
from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    auth = ctx.auth
    carry_keys = ctx.carry_keys
    carry_labelled = ctx.carry_labelled
    carry_refused = ctx.carry_refused
    log = api.log

    @r.get("/v1/conversations/{conv_id}/carry", dependencies=[Depends(auth)])
    def get_carry(conv_id: UUID, request: Request, snapshot: bool = False):
        """The link this chat carries another chat's memory by, and the links it carried before, newest first."""
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            links = carry.history(conn, conv_id, snapshot=snapshot)
            return {"in_force": carry_labelled(conn, links["in_force"]),
                    "removed": [carry_labelled(conn, x) for x in links["removed"]]}

    @r.post("/v1/conversations/{conv_id}/carry/preview", dependencies=[Depends(auth)])
    def preview_carry(conv_id: UUID, body: CarryRequest, request: Request):
        """What this chat would carry of the source, read now (`expect` is ignored). Writes nothing."""
        with request.app.state.pool.connection() as conn:
            try:
                return carry.preview(conn, conv_id, body.source_conversation_id, body.mode, body.entity_names,
                                     carry_keys(), cutoff_turn=body.cutoff_turn)
            except carry.CarryError as error:
                raise carry_refused(error) from None

    @r.post("/v1/conversations/{conv_id}/carry", dependencies=[Depends(auth)])
    def add_carry(conv_id: UUID, body: CarryRequest, request: Request):
        """The owner links this chat to carry the source's memory (ADR 0085): the source is read once now and the
        reading is stored with the link; a link in force before is replaced. With `expect`, the preview's
        fingerprint: 409 with a fresh preview when the source's reading changed since. 409 "try again" when another
        writer of the two chats (a delete of a branched chat) held a lock the link needed: nothing was written."""
        with request.app.state.pool.connection() as conn:
            try:
                made = carry.link(conn, conv_id, body.source_conversation_id, body.mode, body.entity_names,
                                  carry_keys(), cutoff_turn=body.cutoff_turn, expect=body.expect)
            except carry.CarryError as error:
                raise carry_refused(error) from None
            except (psycopg.errors.DeadlockDetected, psycopg.errors.LockNotAvailable):
                # The link's transaction rolled back (review F4); the locking itself is as it was.
                raise HTTPException(status_code=409,
                                    detail="the chats were busy: nothing was linked, try again") from None
        log.info("carry link conversation=%s link=%s source=%s mode=%s", conv_id, made["link"]["id"],
                 body.source_conversation_id, body.mode)
        return made

    @r.delete("/v1/conversations/{conv_id}/carry", dependencies=[Depends(auth)])
    def remove_carry(conv_id: UUID, request: Request):
        """The owner takes the link in force back: the row stays with `removed_at` for the record."""
        with request.app.state.pool.connection() as conn:
            removed = carry.unlink(conn, conv_id)
        if removed is None:
            raise HTTPException(status_code=404, detail="no link in force")
        log.info("carry link removed conversation=%s link=%s", conv_id, removed["id"])
        return {"removed": removed}

    return r
