"""Health, worker status, model-call log, and plugin bundle download routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from ..extraction import worker_status
from .. import __version__, calls as model_calls, normtext, plugin

from .. import api
from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    _snap = ctx.snap
    auth = ctx.auth
    plugins = ctx.plugins
    settings = ctx.settings
    log = api.log

    @r.get("/v1/health", dependencies=[Depends(auth)])
    def health(request: Request):
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conn.execute("SELECT 1")
        return {"ok": True, "service": "nmos-sidecar", "version": __version__,
                "features": {"state": bool(s.rules.rules),
                             "extraction": bool(s.settings.llm_url and s.settings.llm_model),
                             "vectors": s.recall.embedder is not None,
                             "views": True,  # PHASE-52: the panel's new screens
                             "map": True,  # PHASE-55: the memory map
                             "map_graph": True,  # and its drawing as data, for the panel (step 6)
                             "delta_sync": True},  # PHASE-75: backward-compatible Suffix-Delta sync & memory_rev
                "generations": {"extract": s.active_extractor,
                                "embed": s.projection.key if s.projection else None},
                "worker": {"llm_concurrency": max(1, s.settings.worker_concurrency),
                           "embed_concurrency": max(1, s.settings.worker_embed_concurrency)},
                "rerank": {"configured": s.recall.reranker is not None},  # PHASE-60 S5: never its URL or key
                "policy": s.recall.policy,
                "normalizer": normtext.active(),
                "plugin": {"expected": plugin.expected(), "seen": plugins.recent()},
                "install": settings.install or None}

    @r.get("/v1/worker/status", dependencies=[Depends(auth)])
    def worker_status_route(request: Request, lanes: bool = False):
        """What the worker is doing (PHASE-61 S5): counts of the job table for the Status tab. Read-only, and never
        on the request path: `/v1/retrieve` does not call it. With the summary of the last hour's model calls (S6),
        added here rather than in `extraction.worker_status` so that `extraction` does not import `calls`."""
        with request.app.state.pool.connection() as conn:
            status = worker_status(conn, include_lanes=lanes)
            try:
                with conn.transaction():  # a savepoint: a failed statement does not poison the connection
                    status["calls"] = model_calls.summary(conn, minutes=60)
            except Exception as e:  # noqa: BLE001 — the counts still answer; the card leaves the line out
                log.warning("worker status: the call log could not be read (%s)", type(e).__name__)
                status["calls"] = None
            return status

    @r.get(f"/v1/plugin/{plugin.FILENAME}", dependencies=[Depends(auth)])
    def plugin_download():
        """The plugin file of this sidecar's build (ADR 0037), to install when the one in use differs."""
        path = plugin.plugin_file()
        if path is None:
            raise HTTPException(status_code=404, detail="this sidecar ships no plugin file")
        return FileResponse(path, media_type="application/javascript", filename=plugin.FILENAME)

    # PHASE-61 S6 (ADR 0089): the log of model calls, newest first, with a summary of the last hour
    @r.get("/v1/worker/calls", dependencies=[Depends(auth)])
    def worker_calls(request: Request, limit: int = 200, conversation_id: UUID | None = None):
        with request.app.state.pool.connection() as conn:
            return {"calls": model_calls.recent(conn, limit, conversation_id), "summary": model_calls.summary(conn)}

    return r
