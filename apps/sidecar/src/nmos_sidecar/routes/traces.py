"""Retrieval trace, audit, and as-of replay routes."""

from __future__ import annotations

from uuid import UUID
import dataclasses

from fastapi import APIRouter, Depends, HTTPException, Request

from ..packet import POLICIES
from .. import audit

from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    auth = ctx.auth
    rt = ctx.rt

    @r.get("/v1/trace/{trace_id}", dependencies=[Depends(auth)])
    def trace(trace_id: UUID, request: Request):
        with request.app.state.pool.connection() as conn:
            row = conn.execute(
                "SELECT t.*, c.host_chat_ref FROM retrieval_trace t JOIN conversation c ON c.id = t.conversation_id"
                " WHERE t.id = %s",
                (trace_id,),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="trace not found")
        return row

    @r.get("/v1/trace/{trace_id}/audit", dependencies=[Depends(auth)])
    def trace_audit(trace_id: UUID, request: Request):
        """The packet ledger of a request with each line's echo in the reply that followed (ADR 0027)."""
        with request.app.state.pool.connection() as conn:
            out = audit.audit(conn, trace_id)
        if out is None:
            raise HTTPException(status_code=404, detail="trace not found")
        return out

    @r.get("/v1/trace/{trace_id}/replay", dependencies=[Depends(auth)])
    def trace_replay(trace_id: UUID, request: Request, policy: str | None = None):
        """The request compiled again as of its time, by its own or another packet policy. Read-only."""
        if policy is not None and policy not in POLICIES:
            raise HTTPException(status_code=422, detail=f"policy must be one of {', '.join(POLICIES)}")
        with request.app.state.pool.connection() as conn:
            out = audit.replay(conn, trace_id, dataclasses.replace(rt["recall"], reranker=None), policy)
        if out is None:
            raise HTTPException(status_code=404, detail="trace not found")
        return out

    return r
