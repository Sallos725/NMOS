"""Domain FastAPI routers for the NMOS sidecar HTTP API (Phase 74 W2-5)."""

from __future__ import annotations

from fastapi import FastAPI

from ._ctx import AppContext
from . import health
from . import sync
from . import traces
from . import conversations
from . import carry
from . import repairs
from . import archive
from . import config
from . import views
from . import inspector

ROUTERS = (health, sync, traces, conversations, carry, repairs, archive, config, views, inspector)


def register_all(app: FastAPI, ctx: AppContext) -> None:
    """Mount all domain routers in deterministic registration order."""
    for mod in ROUTERS:
        app.include_router(mod.router(ctx))
