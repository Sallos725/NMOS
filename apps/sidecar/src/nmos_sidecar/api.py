"""HTTP API. Handlers translate requests; ledger/reconcile/retrieval own the logic."""

from __future__ import annotations

import base64
import binascii
from collections import OrderedDict
from collections.abc import Mapping
import hashlib
import hmac
import logging
import os
import tempfile
import threading
import time
import dataclasses
import ipaddress
import re
from urllib.parse import quote
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from . import (__version__, archive, audit, branch, canon, canonfacts, carry, dropped, endings, extraction, generations, inspector, ledger,
               memorymap, normtext, notes, overuse, views,
               plugin, preview, readmodel, retention, repairs, reveals, runtime, scene, statewatch, summaries, uploads,
               vectors)
from . import calls as model_calls  # `calls` is a local name in the notes route
from . import usage as model_usage
from .config import Settings, extra_body_error, secret_path
from .db import make_pool
from .entities import norm
from .extraction import enqueue_after_apply, job_counts, recent_errors, worker_status
from .facts import STANDING, excluded_ids, links_of as facts_links_of, memory_view, told_chain, version_key
from .ids import uuid7
from .models import (
    ArchiveUploadChunk,
    ArchiveUploadCreate,
    BatchDeleteRequest,
    BatchRepairRequest,
    BodiesRequest,
    BodiesResponse,
    CanonSyncRequest, CanonSyncResponse,
    CarryRequest,
    EntityLinkRequest, ExpectRequest, MemoryModeRequest, OrphanPreviewRequest, ReextractRequest, RepairRequest, RepliesOnlyRequest,
    OutputRequest,
    Packet,
    ReconcileRequest,
    ReconcileResponse,
    RetrieveRequest,
    RetrieveResponse,
    RevisionRef,
)
from .canonical import manifest_hash, manifest_hashes, normalize_text, storable
from .reconcile import Entry, plan, plan_append
from .llm import Embedder
from .packet import DEFAULT_POLICY, POLICIES, SEM_QUERY_POLICIES
from .retrieval import RecallOptions, SEM_QUERY_MAX_CHARS, prefetched, query_prefix, retrieve, sem_query
from .state import current_state, rebuild_state, reparse_conversation, sync_rules, write_state
from . import statusshape
from .parsers import _clean as clean_value, needs_card, parse as parse_rules, watched
from .state import CARD_SQL, card_before_sync, card_of, history as state_history, resolve_card

log = logging.getLogger("nmos.sidecar")


def _entries_from(messages: list[Any], start: int = 0) -> list[Entry]:
    return [
        Entry(
            host_logical_id=m.host_logical_id,
            revision_hash=m.revision_hash,
            role=m.role,
            disabled=m.disabled,
            is_comment=m.is_comment,
            swipe_id=m.swipe_id,
            swipe_count=m.swipe_count,
            generation_id=m.generation_id,
            special_comments=tuple(m.special_comments),
        )
        for m in messages[start:]
    ]


def _entries(request: ReconcileRequest, start: int = 0) -> list[Entry]:
    return _entries_from(request.messages or [], start)


def _compact_observation(body: ReconcileRequest, result, base_hash: str | None, base_len: int,
                         items: list[Any] | None = None) -> dict:
    """Host manifest as observed: every entry when a commit is created, only the appended tail otherwise."""
    appended = result.commit_reason is None
    if items is not None:
        source = items
    else:
        msgs = body.messages if body.messages is not None else (body.delta_messages or [])
        source = msgs[base_len if (appended and body.messages is not None) else 0:]
    rows = [[m.host_logical_id, m.revision_hash, m.role, m.disabled, m.is_comment, m.swipe_id, m.swipe_count,
             m.generation_id, list(m.special_comments) or None] for m in source]
    columns = ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count",
               "generation_id", "special_comments"]
    # PHASE-67: an output sync says so; a request sync's observation stays as it was (compaction keeps the key)
    trigger = {"trigger": body.trigger} if body.trigger != "request" else {}
    if appended:
        return {"chat_id": body.chat_id, "columns": columns, "base_manifest_hash": base_hash, "appended": rows,
                **trigger}
    return {"chat_id": body.chat_id, "columns": columns, "entries": rows, **trigger}


_TOKEN_QUERY = re.compile(r"([?&]token=)[^&#]*")


class RedactToken(logging.Filter):
    """Masks `token=` in uvicorn's access log (audit A-11): a standalone inspector link carries it."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            record.args = (*args[:2], _TOKEN_QUERY.sub(r"\1***", args[2]), *args[3:])
        return True


_HOST_CHARS = re.compile(r"^[a-z0-9._-]+$")
_MAX_REFUSED_HOSTS = 1000
_MAX_HELD_SEEN = 1000
# TODO(security): standalone browser pages (/views/*, /inspector/*) currently emit static inline
# <style> and <script> literals (no user input); Phase 77 will migrate to per-request CSP nonces.
_HTML_CSP = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)
_API_CSP = "default-src 'none'; frame-ancestors 'none'"


def _valid_port(port: str) -> bool:
    return port.isascii() and port.isdigit() and 1 <= int(port) <= 65535


def host_allowed(header: str, allowed: tuple[str, ...]) -> bool:
    """Whether a tokenless sidecar answers a request for this Host (ADR 0030). A DNS-rebinding page can
    only send its own domain name, so addresses, `localhost` and single-label names are safe."""
    host = header.strip().lower()
    if not host or any(c.isspace() for c in host):
        return False
    if host.startswith("["):  # IPv6 literal, with or without a numeric port
        end = host.find("]")
        if end <= 1:
            return False
        literal = host[1:end]
        if "%" in literal:
            return False
        rest = host[end + 1:]
        if rest and (not rest.startswith(":") or not _valid_port(rest[1:])):
            return False
        try:
            ipaddress.IPv6Address(literal)
        except ValueError:
            return False
        return True
    if host.count(":") == 1:
        host, port = host.rsplit(":", 1)
        if not _valid_port(port):
            return False
    elif ":" in host:
        return False
    if not host or not _HOST_CHARS.match(host):
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if host == "localhost" or "." not in host or "*" in allowed:
        return True
    return any(host == a or (a.startswith("*.") and host.endswith(a[1:])) for a in allowed)


@dataclasses.dataclass(frozen=True)
class RuntimeSnapshot:
    """Immutable snapshot of runtime-editable configuration published atomically on save/startup."""

    settings: Settings
    rules: Any
    overrides: dict[str, Any]
    extractor: Any
    projection: Any
    summarizer: Any
    canon: Any
    reveal: Any
    recall: RecallOptions
    active_extractor: str | None = None
    active_summarizer: str | None = None
    active_canon: str | None = None
    config_rev: str = ""

    def __getitem__(self, key: str) -> Any:
        try:
            return getattr(self, key)
        except AttributeError as exc:
            raise KeyError(key) from exc

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


class _RuntimeProxy:
    """Read-only proxy over the latest published RuntimeSnapshot."""

    def __init__(self, get_snap) -> None:
        self._get = get_snap

    def __getitem__(self, key: str) -> Any:
        return self._get()[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self._get().get(key, default)


def create_app(settings: Settings | None = None, pool: ConnectionPool | None = None,
               embedder: Embedder | None = None) -> FastAPI:
    settings = settings or Settings()
    normtext.use(settings.normalizer)  # before any generation key is made (PHASE-66 part 3)

    # Runtime-editable part (plugin settings UI): immutable snapshot swapped atomically on commit.
    _snap_box: list[RuntimeSnapshot] = []
    config_lock = threading.RLock()
    held_lock = threading.Lock()
    held_seen: OrderedDict[tuple[UUID, str | None], frozenset[str]] = OrderedDict()  # canon keys a prompt held

    def _snap() -> RuntimeSnapshot:
        return _snap_box[0]

    def _make_snapshot(data: Mapping[str, Any], prev: RuntimeSnapshot | None = None) -> RuntimeSnapshot:
        active_ex = data["active_extractor"] if "active_extractor" in data else (prev.active_extractor if prev else None)
        active_sm = data["active_summarizer"] if "active_summarizer" in data else (prev.active_summarizer if prev else None)
        active_cg = data["active_canon"] if "active_canon" in data else (prev.active_canon if prev else None)
        recall = data["recall"]
        rules = data["rules"]
        proj = data["projection"]
        rev_parts = (
            str(active_ex or ""),
            str(active_sm or ""),
            str(active_cg or ""),
            str(proj.key if proj else ""),
            str(rules.version if rules else ""),
            str(recall.policy),
            str(recall.top_k),
            str(recall.threshold),
            str(recall.facts_limit),
            str(recall.events_limit),
            str(recall.threads_limit),
            str(recall.rest_after),
            str(recall.vector_min_sim),
            "1" if recall.pin_at_mentions else "0",
            repr(sorted((k, tuple(v)) for k, v in (
                recall.pins_by_card.items() if isinstance(recall.pins_by_card, Mapping) else (recall.pins_by_card or ())
            ))),
            "1" if recall.reranker is not None else "0",
            str(normtext.active()),
        )
        cfg_rev = hashlib.sha256("\x1f".join(rev_parts).encode("utf-8")).hexdigest()[:24]
        return RuntimeSnapshot(
            settings=data["settings"],
            rules=rules,
            overrides=dict(data["overrides"]),
            extractor=data["extractor"],
            projection=proj,
            summarizer=data["summarizer"],
            canon=data["canon"],
            reveal=data["reveal"],
            recall=recall,
            active_extractor=active_ex,
            active_summarizer=active_sm,
            active_canon=active_cg,
            config_rev=cfg_rev,
        )

    def _publish(data: Mapping[str, Any] | RuntimeSnapshot) -> RuntimeSnapshot:
        prev = _snap_box[0] if _snap_box else None
        snap = data if isinstance(data, RuntimeSnapshot) else _make_snapshot(data, prev)
        if _snap_box:
            _snap_box[0] = snap
        else:
            _snap_box.append(snap)
        if prev is not None and prev.active_canon != snap.active_canon:
            with held_lock:
                held_seen.clear()
        return snap

    rt = _RuntimeProxy(_snap)

    def configuration(overrides: dict[str, Any], base: RuntimeSnapshot | None = None) -> dict[str, Any]:
        prev = base if base is not None else (_snap_box[0] if _snap_box else None)
        cur = runtime.effective(settings, overrides)
        rules = runtime.ruleset(settings, overrides)
        emb = embedder or (Embedder(cur.embed_url, cur.embed_model, cur.embed_api_key)
                           if cur.embed_url and cur.embed_model else None)
        pj = vectors.projection(cur)
        sm = summaries.summarizer(cur)
        active_ex = prev.active_extractor if prev else None
        active_sm = prev.active_summarizer if prev else None
        active_cg = prev.active_canon if prev else None
        return dict(settings=cur, rules=rules, overrides=dict(overrides), extractor=extraction.extractor(cur), projection=pj,
                  summarizer=sm, canon=canonfacts.generation(cur), reveal=reveals.generation(cur),
                  active_extractor=active_ex, active_summarizer=active_sm, active_canon=active_cg,
                  recall=RecallOptions(
            top_k=cur.recall_top_k, threshold=cur.recall_threshold, rules_version=rules.version,
            facts_limit=cur.facts_limit, events_limit=cur.events_limit,
            threads_limit=cur.threads_limit, embedder=emb if pj else None, embed_projection=pj.key if pj else "",
            extractor_key=active_ex, embed_timeout_ms=cur.embed_timeout_ms,
            lexical_timeout_ms=cur.lexical_timeout_ms, rest_after=cur.rest_after,
            vector_min_sim=cur.vector_min_sim, query_prefix=query_prefix(cur.embed_model, cur.embed_query_instruction),
            policy=cur.packet_policy if cur.packet_policy in POLICIES else DEFAULT_POLICY,
            summarize_key=sm.key if sm else None, canon_key=active_cg if cur.canon_facts else None,
            pins_by_card=runtime.pins_by_card(overrides), pin_at_mentions=cur.pin_at_mentions,
            reranker=runtime.reranker(cur),
        ))

    def activate(conn, before_extractor: str | None, before_projection: str | None,
                 before_summarizer: str | None = None, before_canon: str | None = None,
                 choice: dict[str, Any] | None = None, cfg: dict[str, Any] | None = None,
                 counts: dict[str, int] | None = None, changes: dict[str, str] | None = None) -> int:
        """Make the configured generations active and queue what they are missing (D20, #8).

        Runs at startup (idempotent: only missing work is queued) and whenever a setting changed a
        generation key. An API-key-only change keeps the keys, so nothing is re-derived. A provider
        that is off gets no further jobs started, in the same transaction as the settings save (#18).

        What the extraction model's generations queue follows what their activation is, next to the generation the
        database records as active (PHASE-57 A3, `generations.classify`): unchanged or new, only what no generation
        serves; a model change, the owner's `choice` (carry on unless it says `recent`; canon read again only with
        `canon`); a release's new version or prompt, the latest `extract_backfill` turns and their summary windows,
        and canon again (Q5). `cfg` is the prepared configuration dict to activate (never mutates the live snapshot
        until the caller publishes after commit), `counts` and `changes` collect what each kind queued and what its
        activation was.
        """
        assert cfg is not None
        t = cfg
        cur = t["settings"]
        choice = choice or {}
        counts = {} if counts is None else counts
        changes = {} if changes is None else changes

        def change_of(gen) -> str:
            changes[gen.kind] = generations.classify(conn, generations.activate(conn, gen), gen)
            return changes[gen.kind]

        def redo(change: str, asked: bool) -> bool:
            return change == "version" or (change == "model" and asked)

        def note(kind: str, n: int) -> int:
            counts[kind] = counts.get(kind, 0) + n
            return n

        queued = 0
        ex, pj = t["extractor"], t["projection"]
        if ex is None:
            if retired := extraction.retire(conn, "extract"):
                log.info("LLM extraction is off: %d queued extract jobs made obsolete", retired)
        elif ex.key != before_extractor:
            full = redo(change_of(ex), choice.get("mode") == "recent")
            queued += note("extract", extraction.schedule_generation(conn, ex.key, cur.extract_backfill,
                                                                     uncovered=not full))
        if pj is None:
            if retired := extraction.retire(conn, "embed"):
                log.info("embeddings are off: %d queued embed jobs made obsolete", retired)
        elif pj.key != before_projection:
            # Vectors from before projections existed (migration 0008: 'legacy:<model>') recorded no
            # endpoint, so their space is unknown: they stay for audit and are never searched. The
            # revisions they covered are re-embedded at background priority (#17).
            generations.activate(conn, pj)
            queued += note("embed", vectors.schedule_projection(conn, pj.key, cur.embed_backfill))
        sm = t["summarizer"]
        if sm is None:
            if retired := extraction.retire(conn, "summarize"):
                log.info("summaries are off: %d queued summarize jobs made obsolete", retired)
        elif sm.key != before_summarizer:
            full = redo(change_of(sm), choice.get("mode") == "recent")
            # every chat's due windows no summarizer wrote, newest chat first (PHASE-12 Q7); the latest turns' too
            queued += note("summarize", summaries.schedule_all(conn, sm.key,
                                                               redo=cur.extract_backfill if full else None))
        cg = t["canon"]
        if cg is None:
            if retired := extraction.retire(conn, "canon"):
                log.info("canon facts are off: %d queued canon jobs made obsolete", retired)
        elif cg.key != before_canon:
            full = redo(change_of(cg), bool(choice.get("canon")))
            # every chat's canon in force (ADR 0047), or what no canon generation has read whole
            queued += note("canon", canonfacts.schedule(conn, cg.key, any_generation=not full))
        rv = t["reveal"]
        if rv is None:
            if retired := extraction.retire(conn, "reveal"):
                log.info("LLM extraction is off: %d queued reveal checks made obsolete", retired)
        else:  # its checks are queued by "extract all history" only (ADR 0057); another generation's never run
            generations.activate(conn, rv)
            conn.execute("UPDATE job SET status = 'obsolete', updated_at = now() WHERE kind = 'reveal'"
                         " AND status = 'queued' AND payload->>'generation' IS DISTINCT FROM %s", (rv.key,))
        t["active_extractor"] = generations.active(conn, "extract")
        t["active_summarizer"] = generations.active(conn, "summarize")
        # Off means none read or made (the panel's switch), as for summaries.
        t["active_canon"] = generations.active(conn, "canon") if cg is not None else None
        t["recall"] = dataclasses.replace(t["recall"], extractor_key=t["active_extractor"],
                                          canon_key=t["active_canon"])
        return queued

    _publish(configuration({}))

    def schedule_held(conv_id: UUID, manifest_id: str | None, held: frozenset[str]) -> None:
        """After a request's answer (off its path): read the lorebook entries its prompt held for the first time (Q3)."""
        cg = _snap().canon
        if cg is None:
            return
        try:
            with app.state.pool.connection() as conn:
                queued = canonfacts.schedule(conn, cg.key, conv_id, any_generation=True)  # PHASE-57 A3
        except psycopg.Error as exc:
            log.warning("canon jobs not queued conversation=%s: %s", conv_id, exc)
            return
        key = (conv_id, manifest_id)
        with held_lock:
            held_seen[key] = held_seen.get(key, frozenset()) | held
            held_seen.move_to_end(key)
            while len(held_seen) > _MAX_HELD_SEEN:
                held_seen.popitem(last=False)
        if queued:
            log.info("canon jobs queued conversation=%s jobs=%d", conv_id, queued)

    def startup_steps() -> int:
        """What every start does, idempotent: the stored settings, the derived text, turn data and state the ledger is
        missing, and each generation's missing jobs. A restore while NMOS runs (PHASE-38 Q4) runs it again for the rows
        it added. Each step commits on its own, the batched backfills batch by batch, so a restart during a long
        backfill resumes it instead of starting over (audit A-08)."""
        with psycopg.connect(settings.database_url, row_factory=dict_row, autocommit=True) as conn:
            normalized = normtext.backfill(conn)
            if normalized:
                log.info("normalized text written for %d revisions (%s)", normalized, normtext.active())
            if pruned := retention.prune_text(conn):
                log.info("normalized text of older normalizers pruned: %d rows (ADR 0015)", pruned)
            if turned := ledger.refresh_turns(conn, settings.extract_turns):
                log.info("turn data written for %d head members (K=%d)", turned, settings.extract_turns)
            with conn.transaction():  # drop other rule versions and backfill as one: a partial backfill looks done
                runtime.lock_config(conn)
                sync_rules_set = runtime.ruleset(settings, runtime.stored(conn))
                backfilled = sync_rules(conn, sync_rules_set)
            with config_lock:
                with conn.transaction():  # a generation becomes active together with the jobs it is missing
                    runtime.lock_config(conn)
                    prepared = configuration(runtime.stored(conn))
                    queued = activate(conn, None, None, None, None, cfg=prepared)
                snap = _publish(prepared)
            log.info("generations: extract=%s embed=%s summarize=%s; queued %d missing jobs",
                     snap.active_extractor, snap.projection.key if snap.projection else None,
                     snap.summarizer.key if snap.summarizer else None, queued)
        if backfilled:
            log.info("state backfilled: %d observations for rules %s", backfilled, sync_rules_set.version)
        return queued

    # --- restore from the panel (PHASE-38; ADR 0050 amendment 2) ------------------------------------------------------
    spool = uploads.Uploads(settings.restore_max_mb * 1024 * 1024, make_dir=lambda: uploads.spool_dir())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        startup_steps()
        app.state.pool = pool or make_pool(settings.database_url)
        try:
            yield
        finally:
            spool.close()  # uploads do not outlive the sidecar (PHASE-38)
            if pool is None:
                app.state.pool.close()

    app = FastAPI(title="NMOS sidecar", version=__version__, lifespan=lifespan)
    plugins = plugin.Seen()  # plugin builds that synced lately (ADR 0037)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            # PUT: settings panel saves /v1/config directly; DELETE: the panel unlinks a carried chat with
            # DELETE /v1/conversations/{id}/carry (PHASE-60 S6)
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
            max_age=600,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # As FastAPI's default, but an echoed lone surrogate would make the 422 itself a 500 (ADR 0029).
        return JSONResponse(status_code=422, content={"detail": storable(jsonable_encoder(exc.errors()))})

    if not settings.auth_token:
        refused: set[str] = set()

        @app.middleware("http")
        async def check_host(request: Request, call_next):
            host = request.headers.get("host", "")
            if host_allowed(host, settings.allowed_hosts):
                return await call_next(request)
            if host not in refused:
                if len(refused) < _MAX_REFUSED_HOSTS:
                    refused.add(host)
                    log.warning("refused a request for host %r: add it to NMOS_ALLOWED_HOSTS or set NMOS_AUTH_TOKEN", host)
            return JSONResponse(status_code=400, content={
                "detail": f"host {host!r} not allowed without a token: add it to NMOS_ALLOWED_HOSTS or set NMOS_AUTH_TOKEN"})

    def auth(request: Request, authorization: str | None = Header(default=None)) -> None:
        if not settings.auth_token:
            return  # optional (default): the sidecar binds to loopback unless configured otherwise
        expected = f"Bearer {settings.auth_token}"
        if authorization is not None:
            given = authorization
        elif request.method in ("GET", "HEAD"):
            q_token = request.query_params.get("token")
            given = f"Bearer {q_token}" if q_token else ""
        else:
            given = ""
        if not hmac.compare_digest(given.encode(), expected.encode()):
            raise HTTPException(status_code=401, detail="unauthorized")

    def delay() -> None:
        if settings.debug_delay_ms > 0:
            time.sleep(settings.debug_delay_ms / 1000)

    @app.middleware("http")
    async def trace_ids(request: Request, call_next):
        trace_id = request.headers.get("x-nmos-trace") or str(uuid7())
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["x-nmos-trace"] = trace_id
        response.headers.setdefault("x-content-type-options", "nosniff")
        response.headers.setdefault("x-frame-options", "DENY")
        response.headers.setdefault("referrer-policy", "no-referrer")
        ctype = response.headers.get("content-type", "")
        response.headers.setdefault(
            "content-security-policy",
            _HTML_CSP if ctype.lower().startswith("text/html") else _API_CSP,
        )
        log.info("trace_id=%s %s %s %s %.1fms", trace_id, request.method, request.url.path,
                 response.status_code, (time.perf_counter() - started) * 1000)
        return response


    from .routes import AppContext, register_all

    ctx = AppContext(
        app=app,
        settings=settings,
        config_lock=config_lock,
        held_lock=held_lock,
        held_seen=held_seen,
        plugins=plugins,
        spool=spool,
        rt=rt,
        snap=_snap,
        publish=_publish,
        configuration=configuration,
        activate=activate,
        startup_steps=startup_steps,
        schedule_held=schedule_held,
        auth=auth,
        delay=delay,
    )
    register_all(app, ctx)
    return app


def app_factory() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("uvicorn.access").addFilter(RedactToken())
    return create_app()
