"""HTTP API. Handlers translate requests; ledger/reconcile/retrieval own the logic."""

from __future__ import annotations

import base64
import binascii
from collections import OrderedDict
from collections.abc import Mapping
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


def _entries(request: ReconcileRequest, start: int = 0) -> list[Entry]:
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
        for m in request.messages[start:]
    ]


def _compact_observation(body: ReconcileRequest, result, base_hash: str | None, base_len: int) -> dict:
    """Host manifest as observed: every entry when a commit is created, only the appended tail otherwise."""
    appended = result.commit_reason is None
    rows = [[m.host_logical_id, m.revision_hash, m.role, m.disabled, m.is_comment, m.swipe_id, m.swipe_count,
             m.generation_id, m.special_comments or None] for m in body.messages[base_len if appended else 0:]]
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
        return RuntimeSnapshot(
            settings=data["settings"],
            rules=data["rules"],
            overrides=dict(data["overrides"]),
            extractor=data["extractor"],
            projection=data["projection"],
            summarizer=data["summarizer"],
            canon=data["canon"],
            reveal=data["reveal"],
            recall=data["recall"],
            active_extractor=active_ex,
            active_summarizer=active_sm,
            active_canon=active_cg,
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

    def view_of(conn, head: UUID, told: bool = False, carried: bool = False, open_turn: bool = False,
                snap: RuntimeSnapshot | None = None) -> dict[str, Any]:
        """The chat's memory now (ADR 0013), with its canon facts while they are on (ADR 0047). `told`: with who told
        whom (`view["told"]`, PHASE-60 S8), for the pages that draw chains. `carried`: with the chat's carry link in
        force (ADR 0085): the read-only lists and screens that show carried memory, and (Tier 1, owner-agreed) the
        join, split and exclusion previews, repairs and the author's note, so a carried row can be repaired, pinned,
        left out, joined and noted as the chat's requests read it. Every other reader keeps the chat's own memory
        (PHASE-60 S6)."""
        s = _snap() if snap is None else snap
        link = carried_of(conn, head) if carried else None
        if link is None:
            return memory_view(conn, head, s.active_extractor, canon_key=s.active_canon, told=told,
                               include_open_turn=open_turn)
        return memory_view(conn, head, s.active_extractor, canon_key=s.active_canon, told=told,
                           carried=link, include_open_turn=open_turn)

    def with_told(out: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        """A page's data with `told` (PHASE-60 S8) only when there is some: a chat without told rows keeps its data as
        it was. The pages are the owner's view: no memory mode filters them, for facts and told rows alike (ADR 0035)."""
        if rows:
            out["told"] = rows
        return out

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

    def enqueue(conn, conv_id, old_head, old_lifecycle, manifest, new_lifecycle, ids, trigger: str = "request",
                inherited: bool = False, snap: RuntimeSnapshot | None = None) -> None:
        s = _snap() if snap is None else snap
        cur = s.settings
        if s.extractor or s.projection:
            enqueue_after_apply(conn, conv_id, old_head, old_lifecycle, manifest, new_lifecycle, ids,
                                settings.extract_turns, cur.extract_backfill,
                                extractor_key=s.extractor.key if s.extractor else None,
                                embed_key=s.projection.key if s.projection else None,
                                embed_backfill=cur.embed_backfill)
        if cur.extract_on_output and (s.extractor or s.projection):
            early(conn, conv_id, old_head, old_lifecycle, manifest, new_lifecycle, ids, trigger, snap=s)
        if inherited and (s.extractor or s.projection):
            covered(conn, conv_id)

    def covered(conn, conv_id) -> None:
        """PHASE-67 part 2: a branch that inherited its origin's memory (`inherited`: its marker, read with its lock)
        queues no job for what a copy holds; any other chat runs nothing here. Fail-open: an error is logged and the
        jobs stay (they finish without a call)."""
        try:
            with conn.transaction():
                branch.drop_covered(conn, conv_id)
        except Exception as e:  # noqa: BLE001
            log.warning("inherited jobs not settled conversation=%s (%s)", conv_id, type(e).__name__)

    def early(conn, conv_id, old_head, old_lifecycle, manifest, lifecycle, ids, trigger,
              snap: RuntimeSnapshot | None = None) -> None:
        """PHASE-67: an output sync queues the open turn now; an applied sync that changed the previous open turn
        withdraws early jobs that no longer stand for theirs (checked without I/O first: an append skips the scan).
        Fail-open, as the sync must be: an error is logged and the sync goes on (a savepoint)."""
        s = _snap() if snap is None else snap
        try:
            with conn.transaction():
                if trigger == "output":
                    extraction.enqueue_open_turn(conn, conv_id, old_head is None, manifest, lifecycle, ids,
                                                 settings.extract_turns,
                                                 extractor_key=s.extractor.key if s.extractor else None,
                                                 embed_key=s.projection.key if s.projection else None)
                if not extraction.open_turn_kept(old_head, old_lifecycle, manifest):
                    extraction.withdraw_early(conn, conv_id)
        except Exception as e:  # noqa: BLE001 — the turn is still queued once the user continues (ADR 0008)
            log.warning("early extraction not scheduled conversation=%s (%s)", conv_id, type(e).__name__)

    def summarize_after(conn, conv_id, head, since: int | None, snap: RuntimeSnapshot | None = None) -> None:
        """Queue the windows this sync made due (an append from position `since`), or every window missing a summary
        (any other commit)."""
        s = _snap() if snap is None else snap
        if s.summarizer:
            summaries.schedule(conn, conv_id, head, s.summarizer.key, full=since is None, since=since)

    def append_reconcile(conn, conv, body: ReconcileRequest, snap: RuntimeSnapshot | None = None) -> ReconcileResponse | None:
        """Verified append fast path (Track A, A1): None means "not provably an append", and the caller
        runs the full path. Every check here only decides between the two paths; results are equal."""
        s = _snap() if snap is None else snap
        length = ledger.head_length(conn, conv.head_commit_id)
        messages = body.messages
        if length == 0 or len(messages) < length:
            return None
        keys = [(m.host_logical_id, m.revision_hash) for m in messages]
        if len(messages) == length:
            if manifest_hash(keys) != conv.head_manifest_hash:
                return None
            return ReconcileResponse(conversation_id=conv.id, status="noop", active_commit=conv.head_commit_id,
                                     manifest_hash=conv.head_manifest_hash)
        prefix_hash, full_hash = manifest_hashes(keys, length)
        if prefix_hash != conv.head_manifest_hash:
            return None
        suffix = keys[length:]
        ids = [k[0] for k in suffix]
        if len(set(ids)) != len(ids) or any(m.disabled == "allBefore" for m in messages[length:]):
            return None
        stored, in_head = ledger.revisions_of(conn, conv, ids)
        if in_head:
            return None
        needed = list(dict.fromkeys(k for k in suffix if k not in stored))
        if needed:
            return ReconcileResponse(
                conversation_id=conv.id, status="needs_bodies", active_commit=None, manifest_hash=full_hash,
                needed_bodies=[RevisionRef(host_logical_id=k[0], revision_hash=k[1]) for k in needed],
            )
        tail = ledger.load_tail(conn, conv, length, settings.extract_turns)
        if tail is None:
            return None
        entries = _entries(body, tail.start)
        lifecycle = {**tail.lifecycle, **{k: stored[k][0] for k in suffix}}
        revision_ids = {**tail.revision_ids, **{k: stored[k][1] for k in suffix}}
        result = plan_append(tail.start, tail.entries, entries, full_hash, lifecycle)
        observation = ledger.record_observation(
            conn, conv.id, "manifest", full_hash, _compact_observation(body, result, conv.head_manifest_hash, length),
            f"{conv.id}:{full_hash}:manifest",
        )
        head = ledger.apply_append(conn, conv, tail, result, observation, entries, revision_ids,
                                   settings.extract_turns)
        # From the tail's first turn on is enough: lifecycle and turn hashes change only there.
        offset = tail.turn_start - tail.start
        enqueue(conn, conv.id, tail.entries[offset:], lifecycle, entries[offset:], {**lifecycle, **result.lifecycle},
                revision_ids, body.trigger, conv.inherited, snap=s)
        summarize_after(conn, conv.id, head, since=length, snap=s)
        return ReconcileResponse(conversation_id=conv.id, status="applied", active_commit=head,
                                 manifest_hash=full_hash, changes_summary=result.summary, commit_reason=None)

    def do_reconcile(conn, body: ReconcileRequest, snap: RuntimeSnapshot | None = None) -> ReconcileResponse:
        s = _snap() if snap is None else snap
        plugins.saw(body.plugin_build)
        card = card_before_sync(conn, body.host, body.chat_id, body.character_ref, body.character_name)
        conv = ledger.lock_conversation(conn, body.host, body.chat_id, body.character_ref, body.character_name,
                                        body.chat_name, body.persona_name)
        if needs_card(s.rules) and card_of(conn, conv.id) != card:  # G7.2: its card changed, not just its name
            reparse_conversation(conn, s.rules, conv.id)
        if settings.append_fast_path and conv.head_commit_id is not None:
            fast = append_reconcile(conn, conv, body, snap=s)
            if fast is not None:
                return fast
        state = ledger.load_state(conn, conv)
        manifest = _entries(body)
        result = plan(state.head, conv.head_manifest_hash, manifest, state.known, state.lifecycle,
                      settings.large_divergence_ratio)
        if result.kind == "noop":
            return ReconcileResponse(conversation_id=conv.id, status="noop", active_commit=conv.head_commit_id,
                                     manifest_hash=result.manifest_hash)
        if result.kind == "needs_bodies":
            return ReconcileResponse(
                conversation_id=conv.id, status="needs_bodies", active_commit=None, manifest_hash=result.manifest_hash,
                needed_bodies=[RevisionRef(host_logical_id=k[0], revision_hash=k[1]) for k in result.needed],
            )
        observation = ledger.record_observation(
            conn, conv.id, "manifest", result.manifest_hash,
            _compact_observation(body, result, conv.head_manifest_hash, len(state.head or [])),
            f"{conv.id}:{result.manifest_hash}:manifest",
        )
        head = ledger.apply_plan(conn, conv, state, result, observation, manifest, settings.extract_turns)
        inherited = conv.inherited
        if state.head is None and result.branch:  # PHASE-67 part 2: before the jobs, so none is queued for the prefix
            inherited = (branch.on_first_sync(conn, conv.id) or {}).get("status") == "done"
        enqueue(conn, conv.id, state.head, state.lifecycle, manifest, {**state.lifecycle, **result.lifecycle},
                state.revision_ids, body.trigger, inherited, snap=s)
        summarize_after(conn, conv.id, head, since=len(state.head or []) if result.commit_reason is None else None, snap=s)
        return ReconcileResponse(conversation_id=conv.id, status="applied", active_commit=head,
                                 manifest_hash=result.manifest_hash, changes_summary=result.summary,
                                 commit_reason=result.commit_reason)

    @app.get("/v1/health", dependencies=[Depends(auth)])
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
                             "map_graph": True},  # and its drawing as data, for the panel (step 6)
                "generations": {"extract": s.active_extractor,
                                "embed": s.projection.key if s.projection else None},
                "rerank": {"configured": s.recall.reranker is not None},  # PHASE-60 S5: never its URL or key
                "plugin": {"expected": plugin.expected(), "seen": plugins.recent()},
                "install": settings.install or None}

    @app.get("/v1/worker/status", dependencies=[Depends(auth)])
    def worker_status_route(request: Request):
        """What the worker is doing (PHASE-61 S5): counts of the job table for the Status tab. Read-only, and never
        on the request path: `/v1/retrieve` does not call it. With the summary of the last hour's model calls (S6),
        added here rather than in `extraction.worker_status` so that `extraction` does not import `calls`."""
        with request.app.state.pool.connection() as conn:
            status = worker_status(conn)
            try:
                with conn.transaction():  # a savepoint: a failed statement does not poison the connection
                    status["calls"] = model_calls.summary(conn, minutes=60)
            except Exception as e:  # noqa: BLE001 — the counts still answer; the card leaves the line out
                log.warning("worker status: the call log could not be read (%s)", type(e).__name__)
                status["calls"] = None
            return status

    @app.get(f"/v1/plugin/{plugin.FILENAME}", dependencies=[Depends(auth)])
    def plugin_download():
        """The plugin file of this sidecar's build (ADR 0037), to install when the one in use differs."""
        path = plugin.plugin_file()
        if path is None:
            raise HTTPException(status_code=404, detail="this sidecar ships no plugin file")
        return FileResponse(path, media_type="application/javascript", filename=plugin.FILENAME)

    def _stored_content(conn: psycopg.Connection, host: str, chat_id: str,
                        host_logical_id: str, revision_hash: str) -> str | None:
        with conn.transaction():
            row = conn.execute(
                "SELECT sr.content FROM conversation c"
                " JOIN source_object so ON so.conversation_id = c.id AND so.host_logical_id = %s"
                " JOIN source_revision sr ON sr.source_object_id = so.id AND sr.revision_hash = %s"
                " WHERE c.host = %s AND c.host_chat_ref = %s",
                (host_logical_id, revision_hash, host, chat_id),
            ).fetchone()
        return row["content"] if row is not None else None

    def _prefetch_previous_reply(conn: psycopg.Connection, host: str, chat_id: str,
                                 messages: list[Any], bodies: list[Any] = ()) -> str:
        """Normalized text of the active `char` message before the synced user message (PHASE-60 S5, ADR 0084).

        Reads from `bodies` first, else one indexed lookup of that stored revision. Fails open to "" on any
        error so the prefetch falls back to the message alone; a mismatch with `/v1/retrieve` only misses
        `prefetched.take` and costs the usual bounded wait (`embed_timeout_ms` after recall's reads, D70)."""
        prev = None
        for m in reversed(messages[:-1]):
            if m.disabled == "allBefore":
                break
            if m.role == "char" and not m.disabled and not m.is_comment:
                prev = m
                break
        if prev is None:
            return ""
        raw = next((b.content for b in bodies if b.host_logical_id == prev.host_logical_id
                    and b.revision_hash == prev.revision_hash), None)
        if raw is None:
            raw = _stored_content(conn, host, chat_id, prev.host_logical_id, prev.revision_hash)
        return normtext.clean(normalize_text(raw)) if raw else ""  # as the retrieve's query is (PHASE-66 part 5)

    def _start_prefetch(conn: psycopg.Connection, host: str, chat_id: str, messages: list[Any],
                        content: str, recall: RecallOptions, bodies: list[Any] = ()) -> None:
        text = normtext.clean(normalize_text(content))  # the active normalizer, as the retrieve cleans its query
        if not text.strip():
            return
        embed_text = text
        if recall.policy in SEM_QUERY_POLICIES and len(text.strip()) < SEM_QUERY_MAX_CHARS:
            try:
                sem = sem_query(text, _prefetch_previous_reply(conn, host, chat_id, messages, bodies))
                if sem is not None:
                    embed_text = sem
            except Exception:  # noqa: BLE001 — fail open to today's text; a mismatch costs only the bounded wait
                pass
        prefetched.start(recall.embedder, recall.embed_projection, recall.query_prefix + embed_text,
                         recall.embed_timeout_ms)

    def prefetch_reconcile(body: ReconcileRequest, conn: psycopg.Connection, recall: RecallOptions) -> None:
        """Start the newest user message's embedding on reconcile-only request syncs (reroll/noop/edit)."""
        if recall.embedder is None or body.trigger != "request" or not body.messages:
            return
        last = body.messages[-1]
        if last.role != "user" or last.disabled or last.is_comment:
            return
        try:
            content = _stored_content(conn, body.host, body.chat_id, last.host_logical_id, last.revision_hash)
            if content is None:
                return
            _start_prefetch(conn, body.host, body.chat_id, body.messages, content, recall)
        except Exception:  # noqa: BLE001 — fail open; retrieve embeds on demand if prefetch misses
            pass

    @app.post("/v1/sync/reconcile", response_model=ReconcileResponse, dependencies=[Depends(auth)])
    def reconcile(body: ReconcileRequest, request: Request):
        delay()
        s = _snap()
        with request.app.state.pool.connection() as conn:
            res = do_reconcile(conn, body, snap=s)
            if res.status != "needs_bodies":
                prefetch_reconcile(body, conn, s.recall)
            return res

    def prefetch_query(body: BodiesRequest, conn: psycopg.Connection, recall: RecallOptions | None = None) -> None:
        """The newest user message's embedding is asked for as soon as its text arrives (ADR 0061 item 7): the
        retrieve that follows this sync sends the same text as its query (the plugin's `queryTexts`) and takes it from
        `retrieval.prefetched`. Under `SEM_QUERY_POLICIES` (ADR 0084 item 2), a short message is combined with the
        previous reply using `retrieval.sem_query`; any lookup error falls back to the message alone, and a mismatch
        with `/v1/retrieve` costs only the usual bounded wait (D70). Nothing is stored; a text no retrieve asks for
        is dropped after a minute."""
        recall = _snap().recall if recall is None else recall
        if recall.embedder is None or body.then_reconcile is None or not body.then_reconcile.messages:
            return
        last = body.then_reconcile.messages[-1]
        if last.role != "user" or last.disabled or last.is_comment:
            return
        content = next((b.content for b in body.bodies if b.host_logical_id == last.host_logical_id
                        and b.revision_hash == last.revision_hash), None)
        if content is None:
            return
        _start_prefetch(conn, body.host, body.chat_id, body.then_reconcile.messages, content, recall, body.bodies)

    @app.post("/v1/sync/bodies", response_model=BodiesResponse, dependencies=[Depends(auth)])
    def bodies(body: BodiesRequest, request: Request):
        s = _snap()
        with request.app.state.pool.connection() as conn:
            prefetch_query(body, conn, s.recall)  # before the sync's lock and writes: the embedder gets that time too
            req_persona = body.then_reconcile.persona_name if body.then_reconcile is not None else None
            conv = ledger.lock_conversation(conn, body.host, body.chat_id, None, persona_name=req_persona)
            rules = s.rules
            card = card_of(conn, conv.id) if (body.bodies and rules.rules and needs_card(rules)) else None

            def derive(rid: UUID, content: str, meta: dict[str, Any]) -> None:
                normtext.write(conn, rid, content)
                write_state(conn, rules, conv.id, rid, content, meta, card=card)

            stored, rejected = ledger.store_bodies(conn, conv.id, [b.model_dump() for b in body.bodies],
                                                   on_insert=derive, persona_name=conv.persona_name)
            result = None
            if body.then_reconcile is not None and not rejected:
                if body.then_reconcile.chat_id != body.chat_id:
                    raise HTTPException(status_code=422, detail="then_reconcile.chat_id mismatch")
                result = do_reconcile(conn, body.then_reconcile, snap=s)
        return BodiesResponse(ok=not rejected, stored=stored,
                              rejected=[RevisionRef(host_logical_id=k[0], revision_hash=k[1]) for k in rejected],
                              reconcile=result)

    @app.post("/v1/sync/canon", response_model=CanonSyncResponse, dependencies=[Depends(auth)])
    def sync_canon(body: CanonSyncRequest, request: Request):
        """The chat's canon as the host shows it (ADR 0045): the manifest of keys and hashes, and the texts the sidecar
        asked for. Answers the hashes it still needs; the canon in force changes only once it has them all."""
        s = _snap()
        with request.app.state.pool.connection() as conn, conn.transaction():
            conv = ledger.find_conversation(conn, body.host, body.chat_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            conn.execute("SELECT 1 FROM conversation WHERE id = %s FOR UPDATE", (conv.id,))
            observed = (datetime.fromtimestamp(body.observed_at / 1000, tz=timezone.utc)
                        if body.observed_at is not None else None)
            try:
                out = canon.sync(conn, conv.id, [e.model_dump() for e in body.entries], dict(body.contents), observed)
            except canon.CanonError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e
        log.info("canon sync conversation=%s entries=%d needed=%d stored=%d applied=%s stale=%s", conv.id,
                 len(body.entries), len(out["needed"]), out["stored"], out["applied"], out.get("stale"))
        if out["applied"] and s.canon is not None:  # the canon in force changed: read what it has not (ADR 0047)
            with request.app.state.pool.connection() as conn:
                if queued := canonfacts.schedule(conn, s.canon.key, conv.id, any_generation=True):
                    log.info("canon jobs queued conversation=%s jobs=%d", conv.id, queued)
        return out

    @app.post("/v1/retrieve", response_model=RetrieveResponse, dependencies=[Depends(auth)])
    def retrieve_route(body: RetrieveRequest, request: Request, background: BackgroundTasks):
        delay()
        s = _snap()
        with request.app.state.pool.connection() as conn:
            out = retrieve(conn, body, s.recall)
        lore = frozenset(k for k in body.canon_held if k.startswith("lore:"))
        conv_id = out.get("conversation_id")
        if lore and conv_id is not None and s.canon is not None:
            key = (conv_id, body.canon_manifest_id)
            with held_lock:
                seen = held_seen.get(key, frozenset())
                need_schedule = not (lore <= seen)
                if not need_schedule and key in held_seen:
                    held_seen.move_to_end(key)
            if need_schedule:
                background.add_task(schedule_held, conv_id, body.canon_manifest_id, lore)
        return RetrieveResponse(
            trace_id=out["trace_id"] or uuid7(),
            freshness=out["freshness"],
            packet=Packet(text=out["text"], token_estimate=out["tokens"], excerpt_count=out["count"]),
            memory=out.get("memory"),
            vectors=out.get("vectors"),
            coverage=out.get("coverage"),
            trim=out.get("trim"),
        )

    @app.post("/v1/output", status_code=202, dependencies=[Depends(auth)])
    def output(body: OutputRequest, request: Request):
        # Provisional hint only (H7): the next request snapshot is authoritative.
        with request.app.state.pool.connection() as conn:
            conv = ledger.lock_conversation(conn, body.host, body.chat_id, None)
            key = f"{conv.id}:{body.host_logical_id}:{body.generation_id}:{body.revision_hash}:output"
            ledger.record_observation(conn, conv.id, "output", None, body.model_dump(mode="json"), key)
        return JSONResponse(status_code=202, content={"accepted": True})

    @app.get("/v1/trace/{trace_id}", dependencies=[Depends(auth)])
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

    @app.get("/v1/trace/{trace_id}/audit", dependencies=[Depends(auth)])
    def trace_audit(trace_id: UUID, request: Request):
        """The packet ledger of a request with each line's echo in the reply that followed (ADR 0027)."""
        with request.app.state.pool.connection() as conn:
            out = audit.audit(conn, trace_id)
        if out is None:
            raise HTTPException(status_code=404, detail="trace not found")
        return out

    @app.get("/v1/trace/{trace_id}/replay", dependencies=[Depends(auth)])
    def trace_replay(trace_id: UUID, request: Request, policy: str | None = None):
        """The request compiled again as of its time, by its own or another packet policy. Read-only."""
        if policy is not None and policy not in POLICIES:
            raise HTTPException(status_code=422, detail=f"policy must be one of {', '.join(POLICIES)}")
        with request.app.state.pool.connection() as conn:
            out = audit.replay(conn, trace_id, dataclasses.replace(rt["recall"], reranker=None), policy)
        if out is None:
            raise HTTPException(status_code=404, detail="trace not found")
        return out

    @app.get("/v1/conversations", dependencies=[Depends(auth)])
    def conversations(request: Request, host_chat_ref: str | None = None, host: str | None = None):
        with request.app.state.pool.connection() as conn:
            return readmodel.list_conversations(conn, host_chat_ref=host_chat_ref, host=host)

    @app.get("/v1/conversations/{conv_id}/state", dependencies=[Depends(auth)])
    def conversation_state(conv_id: UUID, request: Request):
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return current_state(conn, conv["head_commit_id"], rt["rules"].version) if conv["head_commit_id"] else []

    @app.get("/v1/conversations/{conv_id}/traces", dependencies=[Depends(auth)])
    def conversation_traces(conv_id: UUID, request: Request, limit: int = 30):
        with request.app.state.pool.connection() as conn:
            return readmodel.traces(conn, conv_id, min(limit, 200))

    @app.get("/v1/conversations/{conv_id}/messages", dependencies=[Depends(auth)])
    def conversation_messages(conv_id: UUID, request: Request, limit: int = Query(50, ge=1, le=100)):
        """Recent head messages of a conversation (newest first, short preview) for the panel's `fact_add` picker."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            if conv["head_commit_id"] is None:
                return []
            rows = conn.execute(
                """
                SELECT so.host_logical_id, am.turn, am.position,
                       sr.metadata->>'role' AS role, sr.metadata->>'name' AS name,
                       left(sr.content, 120) AS preview
                FROM active_membership am
                JOIN source_revision sr ON sr.id = am.source_revision_id
                JOIN source_object so ON so.id = sr.source_object_id
                WHERE am.commit_id = %s AND am.turn IS NOT NULL AND am.turn >= 0
                  AND am.position > (
                      SELECT coalesce(max(am2.position), -1)
                      FROM active_membership am2
                      JOIN source_revision sr2 ON sr2.id = am2.source_revision_id
                      WHERE am2.commit_id = %s AND sr2.metadata->>'disabled' = 'allBefore'
                  )
                  AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
                  AND coalesce(sr.metadata->>'isComment', '') <> 'true'
                ORDER BY am.position DESC
                LIMIT %s
                """,
                (conv["head_commit_id"], conv["head_commit_id"], limit),
            ).fetchall()
        return [
            {
                "host_logical_id": row["host_logical_id"],
                "turn": row["turn"],
                "position": row["position"],
                "role": row["role"],
                "name": row["name"],
                "preview": " ".join((row["preview"] or "").split())[:100],
            }
            for row in rows
        ]

    @app.get("/v1/conversations/{conv_id}/facts", dependencies=[Depends(auth)])
    def conversation_facts(conv_id: UUID, request: Request, history: bool = False):
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            # PHASE-60 S6: a read-only list, with the facts a link in force carries (each marked `carried`)
            facts = view_of(conn, conv["head_commit_id"], carried=True)["facts"] if conv["head_commit_id"] else []
        return [{k: v for k, v in f.items() if history or k != "history"} for f in facts]

    @app.get("/v1/conversations/{conv_id}/entities", dependencies=[Depends(auth)])
    def conversation_entities(conv_id: UUID, request: Request):
        """Read-time entities of this chat's head (ADR 0012): names, mentions, where aliases were stated."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            # PHASE-60 S6: a read-only list the panel links a person from, a carried person among them
            view = (view_of(conn, conv["head_commit_id"], carried=True)
                    if conv["head_commit_id"] else {"entities": []})
        pinned = {str(p["entity_id"]): str(p["repair"]) for p in view.get("pins") or ()}  # PHASE-60 S8: the pin's id
        noted = {str(n["entity_id"]): {"id": str(n["repair"]), "text": n["text"]}
                 for n in view.get("entity_notes") or ()}  # PHASE-70 (ADR 0096)
        return [{**e, **({"pinned": pinned[eid]} if eid in pinned else {}),
                 **({"note": noted[eid]} if eid in noted else {})}
                for e in view["entities"] for eid in (str(e["id"]),)]

    @app.get("/v1/conversations/{conv_id}/memory-mode", dependencies=[Depends(auth)])
    def get_memory_mode(conv_id: UUID, request: Request):
        """This chat's memory mode (ADR 0035), and the characters a narrator can be chosen from."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            names: list[str] = []
            if conv["head_commit_id"] is not None:
                names = [e["name"] for e in view_of(conn, conv["head_commit_id"])["entities"]
                         if e["type"] == "character" and not e.get("persona") and not e.get("excluded")]  # PHASE-47
            return {"strict": conv["memory_strict"], "narrator": conv["memory_narrator"], "characters": names}

    @app.get("/v1/conversations/{conv_id}/replies-only", dependencies=[Depends(auth)])
    def get_replies_only(conv_id: UUID, request: Request):
        """Whether this chat remembers the AI's replies only (PHASE-48 D2, step 2: recall)."""
        with request.app.state.pool.connection() as conn:
            row = conn.execute("SELECT replies_only FROM conversation WHERE id = %s", (conv_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return {"on": row["replies_only"]}

    @app.put("/v1/conversations/{conv_id}/replies-only", dependencies=[Depends(auth)])
    def put_replies_only(conv_id: UUID, body: RepliesOnlyRequest, request: Request):
        """Set it (PHASE-48 S1): owner input, read by every request of the chat from then on and recorded with each
        trace. It queues nothing: recall leaves the user's messages out at once, and embeddings stay as they are."""
        with request.app.state.pool.connection() as conn, conn.transaction():
            row = conn.execute("UPDATE conversation SET replies_only = %s WHERE id = %s RETURNING replies_only",
                               (body.on, conv_id)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        log.info("replies only conversation=%s on=%s", conv_id, row["replies_only"])
        return {"on": row["replies_only"]}

    @app.put("/v1/conversations/{conv_id}/memory-mode", dependencies=[Depends(auth)])
    def put_memory_mode(conv_id: UUID, body: MemoryModeRequest, request: Request):
        """Set this chat's memory mode (ADR 0035): owner input, read by every request of the chat from then on
        and recorded with each trace."""
        narrator = (body.narrator or "").strip() or None
        with request.app.state.pool.connection() as conn, conn.transaction():
            row = conn.execute("UPDATE conversation SET memory_strict = %s, memory_narrator = %s WHERE id = %s"
                               " RETURNING memory_strict, memory_narrator", (body.strict, narrator, conv_id)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="conversation not found")
        log.info("memory mode conversation=%s strict=%s narrator=%s", conv_id, row["memory_strict"],
                 "set" if row["memory_narrator"] else "none")
        return {"strict": row["memory_strict"], "narrator": row["memory_narrator"]}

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
        now = memory_view(conn, head, rt["active_extractor"], canon_key=rt.get("active_canon"), carried=carrying)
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
        then = memory_view(conn, head, rt["active_extractor"], canon_key=rt.get("active_canon"), what_if=what_if,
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
            then = memory_view(conn, head, rt["active_extractor"], canon_key=rt.get("active_canon"), what_if=what_if,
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

    @app.post("/v1/conversations/{conv_id}/entity-links/preview", dependencies=[Depends(auth)])
    def preview_entity_link(conv_id: UUID, body: EntityLinkRequest, request: Request):
        """What joining two names would change in this chat's memory (PHASE-20), before the owner joins them."""
        with request.app.state.pool.connection() as conn:
            return preview_of(conn, conv_id, head_of(conn, conv_id), "join", entity_type=body.entity_type,
                              name=body.name, same_as=body.same_as, held_alias=body.held_alias)

    @app.post("/v1/conversations/{conv_id}/entity-links", dependencies=[Depends(auth)])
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

    @app.post("/v1/conversations/{conv_id}/entity-links/{link_id}/remove/preview", dependencies=[Depends(auth)])
    def preview_remove_entity_link(conv_id: UUID, link_id: UUID, request: Request):
        """What taking a join back would change (PHASE-20 Q2)."""
        with request.app.state.pool.connection() as conn:
            return preview_of(conn, conv_id, head_of(conn, conv_id), "unlink", row=link_id)

    @app.post("/v1/conversations/{conv_id}/entity-links/{link_id}/remove", dependencies=[Depends(auth)])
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

    @app.post("/v1/conversations/{conv_id}/entity-links/{link_id}/reextract", dependencies=[Depends(auth)])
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

    # --- a chat that carries another chat's memory (PHASE-60 S6, ADR 0085) --------------------------------------
    def carried_of(conn, head: UUID) -> carry.Carried | None:
        """What the chat at `head` carries from its link in force now, or None."""
        row = conn.execute("SELECT conversation_id FROM worldline_commit WHERE id = %s", (head,)).fetchone()
        link = carry.in_force(conn, row["conversation_id"]) if row is not None else None
        return carry.target_rows(link) if link is not None else None

    def carry_keys() -> carry.Keys:
        """The readers a request uses now: a link's frozen reading is taken with them."""
        s = _snap()
        return carry.Keys(extractor=s.active_extractor,
                          summarize=s.summarizer.key if s.summarizer else None,
                          canon=s.active_canon)

    def carry_refused(error: carry.CarryError) -> HTTPException:
        if isinstance(error, carry.NoSuchChat):
            return HTTPException(status_code=404, detail=str(error))
        if isinstance(error, carry.CarryChanged):
            return HTTPException(status_code=409, detail={"message": "the source changed since its preview",
                                                          "preview": jsonable_encoder(error.preview)})
        if isinstance(error, carry.TooManyRows):
            return HTTPException(status_code=422,
                                 detail=f"too_many_rows: rows={error.rows} max={error.max} ({error})")
        return HTTPException(status_code=422, detail=str(error))

    def carry_labelled(conn, link: dict[str, Any] | None) -> dict[str, Any] | None:
        if link is None:
            return None
        source = readmodel.conversation(conn, link["source_conversation_id"])
        return {**link, "source": {"id": link["source_conversation_id"], "character": source["host_character_name"],
                                   "chat": source["host_chat_name"]}}

    def carry_data(conn, conv_id: UUID, view: dict[str, Any], entity_id: str | None = None) -> dict[str, Any] | None:
        """What the panel's memory screen or a person's sheet shows of the chat's link in force (ADR 0085), from the
        view the screen reads; None when the view carries nothing (no SQL then) or its link is gone since."""
        carried = view.get("carried")
        if carried is None:
            return None
        link = carry_labelled(conn, carry.in_force(conn, conv_id, snapshot=False))
        if link is None or str(link["id"]) != str(carried["link"]):
            return None
        return {"source": jsonable_encoder(link["source"]), "mode": carried["mode"],
                "names": [str(n) for n in link.get("entity_names") or ()],
                "created_at": jsonable_encoder(link["created_at"]),
                "lines": carry.panel_lines(view, entity_id)}

    @app.get("/v1/conversations/{conv_id}/carry", dependencies=[Depends(auth)])
    def get_carry(conv_id: UUID, request: Request, snapshot: bool = False):
        """The link this chat carries another chat's memory by, and the links it carried before, newest first."""
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            links = carry.history(conn, conv_id, snapshot=snapshot)
            return {"in_force": carry_labelled(conn, links["in_force"]),
                    "removed": [carry_labelled(conn, x) for x in links["removed"]]}

    @app.post("/v1/conversations/{conv_id}/carry/preview", dependencies=[Depends(auth)])
    def preview_carry(conv_id: UUID, body: CarryRequest, request: Request):
        """What this chat would carry of the source, read now (`expect` is ignored). Writes nothing."""
        with request.app.state.pool.connection() as conn:
            try:
                return carry.preview(conn, conv_id, body.source_conversation_id, body.mode, body.entity_names,
                                     carry_keys(), cutoff_turn=body.cutoff_turn)
            except carry.CarryError as error:
                raise carry_refused(error) from None

    @app.post("/v1/conversations/{conv_id}/carry", dependencies=[Depends(auth)])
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

    @app.delete("/v1/conversations/{conv_id}/carry", dependencies=[Depends(auth)])
    def remove_carry(conv_id: UUID, request: Request):
        """The owner takes the link in force back: the row stays with `removed_at` for the record."""
        with request.app.state.pool.connection() as conn:
            removed = carry.unlink(conn, conv_id)
        if removed is None:
            raise HTTPException(status_code=404, detail="no link in force")
        log.info("carry link removed conversation=%s link=%s", conv_id, removed["id"])
        return {"removed": removed}

    def repair_rows(conn, conv_id: UUID, live: list[dict[str, Any]],
                    flags: list[dict[str, Any]] | None = None,
                    dismissed: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Every repair of a chat, newest first, with the item each in force applies to now (ADR 0044); a status
        flag's dismissal, the flag while the chat still raises it (`flags`, PHASE-39 Q4); a dismissal of what needs a
        look, the held row it hides (`dismissed`, PHASE-67 part 4)."""
        applied = {str(x["id"]): x["applied"] for x in live} | (dismissed or {})
        hidden = {str(x["id"]): x["hidden"] for x in live if "hidden" in x}  # an exclusion's (PHASE-47)
        raised = {f["id"] for f in flags or ()}
        # PHASE-67 part 4: why an anchored repair applies to nothing (its message gone, its turn edited)
        detached = {str(x["id"]): x["detached"] for x in live if x.get("detached")}
        rows = conn.execute("SELECT id, kind, target, value, note, created_at, removed_at, batch_id, anchor, anchored_at"
                            " FROM owner_repair WHERE conversation_id = %s ORDER BY created_at DESC, id DESC",
                            (conv_id,)).fetchall()
        return [{**row, "applied": ((row["target"] or {}).get("id") if (row["target"] or {}).get("id") in raised else None)
                 if row["kind"] == "state_dismiss" else applied.get(str(row["id"])),
                 **({"detached": detached[str(row["id"])]} if str(row["id"]) in detached else {}),
                 **({"hidden": hidden.get(str(row["id"]), 0)} if row["kind"] == "entity_exclude" else {})} for row in rows]

    def state_flags(conn, conv: dict[str, Any], snap: RuntimeSnapshot | None = None) -> list[dict[str, Any]]:
        """A chat's status flags (PHASE-39 Q4), every one, dismissed or not; none without a watched key."""
        rules = (_snap() if snap is None else snap).rules
        if not watched(rules) or conv["head_commit_id"] is None:
            return []
        return statewatch.flags_of(conn, conv["head_commit_id"], rules, card_of(conn, conv["id"]))

    def head_turn(conn, head: UUID) -> int | None:
        return conn.execute("SELECT max(turn) AS t FROM active_membership WHERE commit_id = %s", (head,)).fetchone()["t"]

    def items_of(conv_id: UUID, request: Request, key: str) -> list[dict[str, Any]]:
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            if conv["head_commit_id"] is None:
                return []
            # PHASE-60 S6: the read-only thread and secret lists, with what a link in force carries
            return view_of(conn, conv["head_commit_id"], carried=True)[key]

    @app.get("/v1/conversations/{conv_id}/threads", dependencies=[Depends(auth)])
    def conversation_threads(conv_id: UUID, request: Request):
        """This chat's threads, newest first (ADR 0019, 0039), with the `id` a repair names (ADR 0044)."""
        return [{k: t.get(k) for k in ("id", "kind", "by", "to", "text", "turn", "status", "closed_by", "restated",
                                       "repair")} for t in items_of(conv_id, request, "threads")]

    @app.get("/v1/conversations/{conv_id}/secrets", dependencies=[Depends(auth)])
    def conversation_secrets(conv_id: UUID, request: Request):
        """This chat's secrets, newest first (ADR 0033): who keeps each from whom, who found it out, and the `id` a
        repair names (ADR 0044)."""
        return [{k: s.get(k) for k in ("id", "text", "turn", "holders", "kept_from", "open", "ended", "repair")}
                for s in items_of(conv_id, request, "secrets")]

    @app.get("/v1/conversations/{conv_id}/dropped", dependencies=[Depends(auth)])
    def conversation_dropped(conv_id: UUID, request: Request):
        """Narrated facts a re-extraction of this chat dropped and its memory no longer holds (PHASE-22 Q5), oldest turn
        first, with the `id` a restore names (Q7)."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            if head is None:
                return []
            return [{k: f.get(k) for k in ("id", "turn", "predicate", "subject", "object", "value", "text", "evidence")}
                    for f in dropped.find(conn, head, rt["active_extractor"], view_of(conn, head))]

    @app.get("/v1/conversations/{conv_id}/repairs", dependencies=[Depends(auth)])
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

    @app.post("/v1/conversations/{conv_id}/repairs/preview", dependencies=[Depends(auth)])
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

    @app.post("/v1/conversations/{conv_id}/repairs", dependencies=[Depends(auth)])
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

    @app.post("/v1/conversations/{conv_id}/repairs/batch", dependencies=[Depends(auth)])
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
            view = repair_view(conn, conv, head, {i.kind for i in body.items},
                               [i.item for i in body.items if i.kind == "fact_add"])
            plan: list[dict[str, Any]] = []
            planned: list[tuple[RepairRequest, dict, dict]] = []
            seen: set[tuple] = set()
            seen_notes: set[str] = set()
            for n, item in enumerate(body.items):
                entry: dict[str, Any] = {"index": n, "kind": item.kind, "item": item.item}
                key = (item.kind, item.item, item.outcome, item.character, item.new_subject, item.new_object, item.new_value,
                       item.turn, item.new_because, item.hidden, item.attention,
                       item.fact.model_dump_json() if item.fact else None,
                       item.note if item.kind == "entity_note" else None)
                if item.kind in PREVIEWED or item.lock:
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

    @app.post("/v1/conversations/{conv_id}/repairs/batch/{batch_id}/remove", dependencies=[Depends(auth)])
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

    @app.post("/v1/conversations/{conv_id}/repairs/{repair_id}/remove/preview", dependencies=[Depends(auth)])
    def preview_remove_repair(conv_id: UUID, repair_id: UUID, request: Request):
        """What taking a split back (PHASE-20 Q2), or an exclusion (PHASE-47 S4), would change."""
        with request.app.state.pool.connection() as conn:
            rep = conn.execute("SELECT kind FROM owner_repair WHERE id = %s AND conversation_id = %s",
                               (repair_id, conv_id)).fetchone()
            action = "unexclude" if rep is not None and rep["kind"] == "entity_exclude" else "unsplit"
            return preview_of(conn, conv_id, head_of(conn, conv_id), action, row=repair_id)

    @app.post("/v1/conversations/{conv_id}/repairs/{repair_id}/remove", dependencies=[Depends(auth)])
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

    @app.get("/v1/conversations/{conv_id}/coverage", dependencies=[Depends(auth)])
    def conversation_coverage(conv_id: UUID, request: Request, usage: bool = False):
        """How completely the active generations cover this chat's head (#8, #13); with `usage`, what its model
        calls used (ADR 0051), which the HUD's frequent polls leave out."""
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return coverage_view(conn, conv_id, usage)

    def retryable(snap: RuntimeSnapshot | None = None) -> dict[str, Any]:
        """The generation each job kind runs now (None when off): only their failed jobs can run again."""
        s = _snap() if snap is None else snap
        return {"extract": s.extractor, "embed": s.projection, "canon": s.canon,
                "summarize": s.summarizer, "reveal": s.reveal}

    def coverage_view(conn, conv_id: UUID, usage: bool = False, lost: int | None = None,
                      snap: RuntimeSnapshot | None = None) -> dict[str, Any]:
        """With `usage` (the panel's chat card and the Inspector, not the HUD's polls): the model usage, and how many facts
        a re-extraction dropped (PHASE-22 Q6; `lost`: counted already)."""
        s = _snap() if snap is None else snap
        ex_key = s.active_extractor
        pj_key = s.projection.key if s.projection else None
        rv_key = s.reveal.key if s.reveal else None
        spent = {"usage": model_usage.totals(conn, conv_id, {ex_key, pj_key, s.active_summarizer,
                                                              s.active_canon, rv_key} - {None})} if usage else {}
        if usage:
            if lost is None:
                head = conn.execute("SELECT head_commit_id FROM conversation WHERE id = %s", (conv_id,)).fetchone()
                lost = len(dropped.find(conn, head["head_commit_id"], ex_key, view_of(conn, head["head_commit_id"], snap=s))) \
                    if head and head["head_commit_id"] else 0
            spent["dropped"] = lost
            # what to show beside a failed count: the errors of the jobs "retry failed" would run again
            spent["failed_errors"] = extraction.failed_errors(conn, conv_id, [g.key for g in retryable(s).values() if g])
        compiled = extraction.coverage(conn, ex_key, conv_id).get(conv_id)
        if usage:  # PHASE-62 S3: what "read the cut turns again" would read; its `has-cut` shows the panel's button
            spent["cut"] = cut_view(conn, conv_id, snap=s)
        return {
            "extraction": {"generation": generations.describe(conn, ex_key), **(compiled or {}),
                           **({"reveal_checks": reveals.coverage(conn, rv_key, conv_id)} if compiled else {})},
            "embeddings": {"generation": generations.describe(conn, pj_key),
                           **vectors.coverage(conn, pj_key, conv_id).get(conv_id, {})},
            "canon": {"generation": generations.describe(conn, s.active_canon),
                      **canonfacts.coverage(conn, s.active_canon, conv_id)},
            **model_usage.work(conn, conv_id, ex_key, s.active_summarizer),
            **spent,
        }

    def cut_view(conn, conv_id: UUID, snap: RuntimeSnapshot | None = None) -> dict[str, Any]:
        """What "read the cut turns again" would queue for this chat, counts and a token range only (PHASE-62 S3): the
        turns the active extractor would read whole, and apart from them the scene summaries the active summarizer
        would write again. Empty at the default cap. Read by the live generations: the action queues for them."""
        s = _snap() if snap is None else snap
        ex, sm = s.extractor, s.summarizer
        head = (readmodel.conversation(conn, conv_id) or {}).get("head_commit_id")
        out: dict[str, Any] = {"cap": s.settings.extract_target_chars}
        if ex is not None and ex.key == s.active_extractor:
            found = extraction.cut_turns(conn, conv_id, ex)
            out["extract"] = {k: found[k] for k in ("turns", "pending", "failed", "characters", "input_tokens")}
        if sm is not None and sm.key == s.active_summarizer and head is not None:
            found = summaries.cut_windows(conn, conv_id, head, sm)
            out["summarize"] = {"windows": found["windows"], "pending": found["pending"],
                                "characters": found["characters"],
                                "input_tokens": [round(found["shown"] * r) for r in extraction.TOKENS_PER_CHAR]}
        return out

    @app.get("/v1/conversations/{conv_id}/cut-turns", dependencies=[Depends(auth)])
    def cut_turns_preview(conv_id: UUID, request: Request):
        """What "read the cut turns again" would read (PHASE-62 S3): nothing is queued."""
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return cut_view(conn, conv_id)

    @app.post("/v1/conversations/{conv_id}/read-cut", dependencies=[Depends(auth)])
    def read_cut(conv_id: UUID, request: Request, body: dict[str, Any] | None = None):
        """Read again, whole, the turns of this chat that an earlier cap cut (PHASE-62 S3, ADR 0090): one extraction
        call each for the active generation, at background priority; nothing else is queued, unlike "extract all
        history". With `{"summaries": true}` the scene summaries an earlier cap cut are written again too."""
        s = _snap()
        ex, sm = s.extractor, s.summarizer
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            if ex is None:
                raise HTTPException(status_code=409, detail="fact extraction is off")
            queued = {"extract": extraction.schedule_cut(conn, conv_id, ex)}
            if (body or {}).get("summaries") is True and sm is not None and conv["head_commit_id"] is not None:
                with conn.transaction():
                    queued["summarize"] = summaries.schedule_cut(conn, conv_id, conv["head_commit_id"], sm)
            log.info("read cut turns conversation=%s queued=%s", conv_id, queued)
            return {"queued": queued, "coverage": coverage_view(conn, conv_id, snap=s)}

    # Per-chat actions (D22, ADR 0008). Only for chats NMOS has seen: NMOS never ingests a chat itself.
    @app.post("/v1/conversations/{conv_id}/extract-history", dependencies=[Depends(auth)])
    def extract_history(conv_id: UUID, request: Request):
        """Queue every turn / message of this chat's head that the active generations have not
        processed, beyond the first-sight backfill, at background priority; failed ones are retried, and
        turns extracted before an earlier turn's secret get a reveal check (K29, PHASE-22 Q1): their extractions stay."""
        s = _snap()
        ex, pj, cur = s.extractor, s.projection, s.settings
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            if ex is None and pj is None:
                raise HTTPException(status_code=409, detail="fact extraction and embeddings are both off")
            for kind, gen in (("extract", ex), ("embed", pj), ("canon", s.canon), ("summarize", s.summarizer)):
                if gen:
                    extraction.retry_failed(conn, kind, gen.key, conv_id)
            queued = {
                "extract": extraction.schedule_generation(conn, ex.key, cur.extract_backfill, conv_id, history=True)
                if ex else 0,
                "embed": vectors.schedule_projection(conn, pj.key, cur.embed_backfill, conv_id, history=True)
                if pj else 0,
                "canon": canonfacts.schedule(conn, s.canon.key, conv_id) if s.canon else 0,
                # after the extract jobs: a turn queued again is extracted with what is open by then, not checked
                "reveal": reveals.schedule(conn, s.reveal.key, ex.key, conv_id) if ex and s.reveal else 0,
            }
            head = readmodel.conversation(conn, conv_id)["head_commit_id"]
            if s.summarizer and head is not None:  # the windows an earlier model summarized (PHASE-57 A3)
                sm_key = s.summarizer.key
                sm_n = summaries.schedule_redo(conn, conv_id, head, sm_key, None)
                if sm_n == 0:
                    sm_n = summaries.schedule_stale(conn, conv_id, sm_key, priority=summaries.BACKFILL_PRIORITY)
                if sm_n == 0:
                    sm_n = summaries.schedule_story(conn, conv_id, head, sm_key, priority=summaries.BACKFILL_PRIORITY)
                queued["summarize"] = sm_n
            log.info("extract history conversation=%s queued=%s", conv_id, queued)
            return {"queued": queued, "coverage": coverage_view(conn, conv_id, snap=s)}

    @app.post("/v1/conversations/{conv_id}/retry-failed", dependencies=[Depends(auth)])
    def retry_failed_jobs(conv_id: UUID, request: Request):
        """Run this chat's failed jobs again, and only those (owner, 2026-10-14): unlike "extract all history" it
        queues no turn that never failed, so it calls the model only for what failed (D22)."""
        s = _snap()
        gens = retryable(s)
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            if gens["extract"] is None and gens["embed"] is None:
                raise HTTPException(status_code=409, detail="fact extraction and embeddings are both off")
            with conn.transaction():
                retried = {kind: extraction.revive_failed(conn, kind, gen.key, conv_id) if gen else 0
                           for kind, gen in gens.items()}
            log.info("retry failed conversation=%s retried=%s", conv_id, retried)
            return {"retried": retried, "coverage": coverage_view(conn, conv_id, snap=s)}

    def leak_check(ask: notes.Ask, model: Any, snap: RuntimeSnapshot | None = None) -> notes.LeakCheck | None:
        """The cross-language secret check of an author's note (Tier 2 B8): only when a model writes a part in English
        (`language="en"`) with secrets kept out, the one case where a secret can be told in another script than the
        chat's. By meaning with the configured embedder (local, no model call), else by one call of the note's model."""
        if model is None or ask.secrets or ask.language != "en":
            return None
        embedder = (_snap() if snap is None else snap).recall.embedder
        return notes.embedding_leak_checker(embedder) if embedder is not None else notes.model_leak_checker(model)

    @app.post("/v1/conversations/{conv_id}/notes", dependencies=[Depends(auth)])
    def author_notes(conv_id: UUID, body: dict[str, Any], request: Request):
        """Sections for the chat's author's note (PHASE-50), made on request for the owner to paste: nothing is
        stored and no packet reads them. Only the chronicle and what diverged from the setting (PHASE-53) call a model,
        after the database connection is back."""
        try:
            ask = notes.Ask.of(body)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            # carried facts and threads in the note too (Tier 1); and the open turn's finished early extraction (PHASE-67,
            # owner decision 2026-11-25: the note and carry read the finale, a request never does)
            view = view_of(conn, head, carried=True, open_turn=True, snap=s)
            last = head_turn(conn, head)
            key = s.active_summarizer
            # the parts that read summaries and call a model
            calls = {"chronicle", "diverged", "custom"} & set(ask.sections)
            told = summaries.current(conn, conv_id, head, key) if key and calls else None
            setting = "diverged" in ask.sections or ("custom" in ask.sections and ask.custom_setting)
            manifest = canon.manifest(conn, conv_id) if setting else None
            held = set(canon.held(conn, conv_id)) if "diverged" in ask.sections else None
        # PHASE-61 S6: each call logged as a `note` of this chat, outside the request's connection
        model = (notes.model_for(s.settings, log_to=s.settings.database_url, conversation_id=conv_id)
                 if ask.model and calls else None)
        out = notes.make(ask, view, told, last, model, date.today().isoformat(), canon=manifest,
                         semantic_leaks=leak_check(ask, model, snap=s), held_keys=held or None)
        log.info("author notes conversation=%s sections=%s made=%s", conv_id, ",".join(ask.sections),
                 ",".join(s["made"] for s in out["sections"]))
        return out

    @app.get("/v1/notes/prompt", dependencies=[Depends(auth)])
    def get_note_prompt(request: Request):
        """The custom part's prompt (PHASE-56 C2, amendment 1): one for every chat, empty until the owner saves one."""
        with request.app.state.pool.connection() as conn:
            row = conn.execute("SELECT value FROM app_config WHERE key = %s", (notes.PROMPT_KEY,)).fetchone()
        value = row["value"] if row else ""
        return {"prompt": value if isinstance(value, str) else ""}

    @app.put("/v1/notes/prompt", dependencies=[Depends(auth)])
    def put_note_prompt(body: dict[str, Any], request: Request):
        """Save the custom part's prompt; an empty one deletes it. Nothing else of the configuration is touched."""
        prompt = body.get("prompt")
        if not isinstance(prompt, str) or len(prompt.strip()) > notes.PROMPT_MAX:
            raise HTTPException(status_code=422, detail=f"prompt must be text of at most {notes.PROMPT_MAX} characters")
        prompt = prompt.strip()
        with request.app.state.pool.connection() as conn:
            runtime.save(conn, {notes.PROMPT_KEY: prompt or None})
        return {"prompt": prompt}

    @app.post("/v1/conversations/{conv_id}/rebuild", dependencies=[Depends(auth)])
    def rebuild_memory(conv_id: UUID, request: Request):
        """Redo this chat's facts: discard its extractions of every generation (kept for audit, ADR
        0014) and re-extract every turn, recent ones first. Raw evidence, state and embeddings stay."""
        s = _snap()
        ex, cur = s.extractor, s.settings
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            if ex is None:
                raise HTTPException(status_code=409, detail="fact extraction is off")
            with conn.transaction():
                discarded = extraction.discard(conn, conv_id)  # the canon's extractions too (ADR 0047)
                queued = extraction.schedule_generation(conn, ex.key, cur.extract_backfill, conv_id, history=True)
                canonfacts.requeue(conn, conv_id)
            read = canonfacts.schedule(conn, s.canon.key, conv_id, fresh=True) if s.canon else 0
            log.info("rebuild conversation=%s discarded=%d queued=%d canon=%d", conv_id, discarded, queued, read)
            return {"discarded": discarded, "queued": {"extract": queued, "canon": read},
                    "coverage": coverage_view(conn, conv_id, snap=s)}

    @app.post("/v1/conversations/{conv_id}/branch-inherit", dependencies=[Depends(auth)])
    def branch_inherit(conv_id: UUID, request: Request, body: dict[str, Any] | None = None):
        """PHASE-67 part 2, item 5: a branch synced before inheritance existed (or whose first copy failed) takes its
        origin's memory for the common prefix on request: what the branch has of its own wins, zero model and embedding
        calls. `{"dry_run": true}` (the default) answers what it would copy and writes nothing."""
        dry_run = (body or {}).get("dry_run", True)
        if not isinstance(dry_run, bool):
            raise HTTPException(status_code=422, detail="dry_run must be a boolean")
        with request.app.state.pool.connection() as conn:
            if conn.execute("SELECT 1 FROM conversation WHERE id = %s FOR UPDATE", (conv_id,)).fetchone() is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            result = branch.backfill(conn, conv_id, dry_run=dry_run)
        log.info("branch inherit conversation=%s dry_run=%s result=%s", conv_id, dry_run, result)
        return result

    @app.post("/v1/conversations/orphans/preview", dependencies=[Depends(auth)])
    def preview_orphan_conversations(body: OrphanPreviewRequest, request: Request):
        """Read-only preview of conversations recorded for `body.host` whose `host_chat_ref` is missing from
        `body.active_chat_refs` (PHASE-68, H22). Flags active `conversation_carry` targets."""
        with request.app.state.pool.connection() as conn:
            return readmodel.orphan_conversations(conn, body.host, body.active_chat_refs)

    @app.post("/v1/conversations/delete-batch", dependencies=[Depends(auth)])
    def delete_conversations_batch_route(body: BatchDeleteRequest, request: Request):
        """Delete multiple owner-selected conversations via ADR 0009's per-conversation transaction (PHASE-68).
        Irreversible. Preserves migration 0012's single-conversation DB guard."""
        with request.app.state.pool.connection() as conn:
            result = ledger.delete_conversations_batch(conn, body.ids)
        for item in result["deleted"]:
            log.info("deleted conversation=%s rows=%s", item["id"], item["counts"])
        log.info("deleted_batch requested=%d deleted=%d not_found=%d",
                 len(body.ids), len(result["deleted"]), len(result["not_found"]))
        return result

    @app.post("/v1/conversations/{conv_id}/delete", dependencies=[Depends(auth)])
    def delete_conversation(conv_id: UUID, request: Request):
        """Delete this chat from NMOS with everything recorded for it, raw messages included (ADR 0009).
        Irreversible. If the host chat still exists, the next generation in it syncs it as a new chat."""
        with request.app.state.pool.connection() as conn:
            deleted = ledger.delete_conversation(conn, conv_id)
        if deleted is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        log.info("deleted conversation=%s rows=%s", conv_id, deleted)
        return {"deleted": deleted}

    @app.get("/v1/archive", dependencies=[Depends(auth)])
    def archive_export(request: Request, background: BackgroundTasks,
                       conversation: list[UUID] | None = Query(None), projections: bool = True,
                       embeddings: bool = False):
        """An NMOS Archive (ADR 0050): the whole install with its settings, or the chosen conversations. One
        read-only snapshot; the file holds chat text, never a key or the token."""
        tmp = tempfile.NamedTemporaryFile(prefix="nmos-archive-", suffix=archive.SUFFIX, delete=False)
        try:
            with tmp, request.app.state.pool.connection() as conn:
                result = archive.write_archive(conn, tmp, [str(c) for c in conversation] if conversation else None,
                                               projections=projections, embeddings=embeddings,
                                               settings=[settings, rt["settings"]])
        except archive.ArchiveError as error:
            os.unlink(tmp.name)
            missing = isinstance(error, archive.NoSuchConversation)
            raise HTTPException(status_code=404 if missing else 409, detail=str(error)) from None
        except BaseException:
            os.unlink(tmp.name)
            raise
        background.add_task(os.unlink, tmp.name)
        log.info("archive scope=%s conversations=%d bytes=%d", result.manifest["scope"],
                 len(result.manifest["conversations"]), os.path.getsize(tmp.name))
        chosen = None if result.manifest["scope"] == "install" else len(result.manifest["conversations"])
        return FileResponse(tmp.name, media_type="application/zip", filename=archive.default_name(chosen))

    # --- restore from the panel (PHASE-38; ADR 0050 amendment 2) ------------------------------------------------------
    spool = uploads.Uploads(settings.restore_max_mb * 1024 * 1024, make_dir=lambda: uploads.spool_dir())

    def upload_error(error: uploads.UploadError) -> HTTPException:
        return HTTPException(status_code=error.status, detail=error.detail)

    @app.post("/v1/archive/uploads", dependencies=[Depends(auth)])
    def upload_create(body: ArchiveUploadCreate):
        """Start an upload of `bytes` bytes, sent in chunks of `chunk_bytes`; it replaces any other upload (Q2)."""
        try:
            return spool.snapshot(spool.create(body.bytes))
        except uploads.UploadError as e:
            raise upload_error(e) from None

    @app.put("/v1/archive/uploads/{upload_id}/chunks/{index}", dependencies=[Depends(auth)])
    def upload_chunk(upload_id: str, index: int, body: ArchiveUploadChunk):
        try:
            data = base64.b64decode(body.data, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=422, detail=f"chunk {index} is not base64") from None
        try:
            snap = spool.snapshot(spool.chunk(upload_id, index, data, body.sha256))
        except uploads.UploadError as e:
            raise upload_error(e) from None
        return {"state": snap["state"], "received": snap["received"], "bytes": snap["bytes"]}

    @app.get("/v1/archive/uploads/{upload_id}", dependencies=[Depends(auth)])
    def upload_status(upload_id: str):
        try:
            return spool.view(upload_id)
        except uploads.UploadError as e:
            raise upload_error(e) from None

    @app.delete("/v1/archive/uploads/{upload_id}", dependencies=[Depends(auth)])
    def upload_discard(upload_id: str):
        try:
            spool.discard(upload_id)
        except uploads.UploadError as e:
            raise upload_error(e) from None
        return {"discarded": True}

    def check_upload(up: uploads.Upload) -> None:
        try:
            checked = archive.check_archive(str(up.path))
            summary = archive.summary(settings.database_url, checked)
            with spool.lock:
                up.checked = checked
                up.summary = summary
                up.detail = ""
                up.state = "checked"
                state, detail = up.state, up.detail
        except archive.ArchiveError as e:
            with spool.lock:
                up.detail = str(e)
                up.state = "refused"
                state, detail = up.state, up.detail
        except Exception as e:  # noqa: BLE001 — the panel shows it; the log has the trace
            log.exception("archive check failed upload=%s", up.id)
            with spool.lock:
                up.detail = f"the archive could not be checked: {e}"
                up.state = "refused"
                state, detail = up.state, up.detail
        log.info("archive upload=%s %s %s", up.id, state, detail)

    def restore_upload(up: uploads.Upload) -> None:
        with spool.lock:
            checked = up.checked
        try:
            done = archive.restore_archive(settings.database_url, checked)
        except archive.ArchiveError as e:
            with spool.lock:
                up.detail = str(e)
                up.state = "failed"
            log.info("archive restore upload=%s refused: %s", up.id, e)
            return
        except Exception as e:  # noqa: BLE001
            log.exception("archive restore failed upload=%s", up.id)
            with spool.lock:
                up.detail = f"the archive could not be restored; none of it was written: {e}"
                up.state = "failed"
            return
        result = dataclasses.asdict(done)
        detail = ""
        try:  # the rows it added get what a start would write for them (Q4)
            result["queued_jobs"] = startup_steps()
        except Exception as e:  # noqa: BLE001 — the restore is committed; the next start writes them
            log.exception("after the restore of upload=%s", up.id)
            detail = f"restored; the derived rows will be written at the next start ({e})"
        with spool.lock:
            up.result = result
            up.detail = detail
            up.state = "restored"
        log.info("archive restored upload=%s conversations=%d rows=%s", up.id, len(done.conversations), done.rows)

    @app.post("/v1/archive/uploads/{upload_id}/check", status_code=202, dependencies=[Depends(auth)])
    def upload_check(upload_id: str):
        """Check the whole archive (every file's size, rows and hash; its schema) and summarize what it would bring
        (Q2); in the background: poll the upload."""
        try:
            return spool.snapshot(spool.run(upload_id, "received", "checking", check_upload))
        except uploads.UploadError as e:
            raise upload_error(e) from None

    @app.post("/v1/archive/uploads/{upload_id}/restore", status_code=202, dependencies=[Depends(auth)])
    def upload_restore(upload_id: str):
        """Restore a checked archive while NMOS runs (Q4): writes that draw a shared id wait; reads go on."""
        try:
            return spool.snapshot(spool.run(upload_id, "checked", "restoring", restore_upload))
        except uploads.UploadError as e:
            raise upload_error(e) from None

    @app.get("/v1/config", dependencies=[Depends(auth)])
    def get_config():
        s = _snap()
        return runtime.public_view(s.settings, s.overrides, s.rules)

    def card_target(conn, body: dict[str, Any], card: str) -> str:
        """The card a write from the panel or Settings lands on (G7.2). With the optional `conversation_id`, the card
        that chat is read under (its card ref's binding); otherwise the name sent, as `state.resolve_card` reads it (a
        renamed card's chats are still read under the name it was bound under)."""
        if body.get("conversation_id") is None:
            return resolve_card(conn, card)
        try:
            found = card_of(conn, UUID(str(body["conversation_id"])))
        except ValueError:
            found = None
        if not found:
            raise HTTPException(status_code=422, detail="conversation_id: unknown chat, or one without a card yet")
        return found

    @app.put("/v1/parsers/card", dependencies=[Depends(auth)])
    def put_parser_card(body: dict[str, Any], request: Request):
        card = body.get("card")
        errors = runtime.template_errors(body.get("rules"))
        if not isinstance(card, str) or not card.strip() or len(card) > 200:
            errors.append("card must be a character name of 1 to 200 characters")
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        with config_lock:
            before = _snap()
            with request.app.state.pool.connection() as conn:
                runtime.lock_config(conn)
                overrides = runtime.stored(conn)
                card = card_target(conn, body, card)
                try:
                    spec = runtime.bind_card(runtime.parser_spec(settings, overrides, strict=True), card, body["rules"])
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from None
                overrides[runtime.PARSERS_KEY] = spec
                prepared = configuration(overrides, base=before)
                runtime.save(conn, {runtime.PARSERS_KEY: spec})
                rebuild_state(conn, prepared["rules"])
            # Publish only after the database transaction commits; failed writes leave the live rules alone.
            snap = _publish(prepared)
            return runtime.public_view(snap.settings, snap.overrides, snap.rules)

    # --- PHASE-43 S2: status windows found by their shape --------------------------------------------------------
    CANDIDATE_REPLIES = 30  # the head's last replies a chat's status windows are looked for in
    _BOUND_ID = re.compile(r"^(?:card-[0-9a-f]{16}:\d+:)+")

    def apply_card_rules(request: Request, card: str, change, body: dict[str, Any]) -> dict[str, Any]:
        """Rewrite one card's bound rules with `change(rules) -> rules` (template form, ids without their binding prefix),
        as the card Apply does: saved, state rebuilt, published after the commit."""
        with config_lock:
            before = _snap()
            with request.app.state.pool.connection() as conn:
                runtime.lock_config(conn)
                overrides = runtime.stored(conn)
                card = card_target(conn, body, card)
                try:
                    spec = runtime.parser_spec(settings, overrides, strict=True)
                    if not isinstance(spec, dict) or not isinstance(spec.get("rules"), list):
                        raise ValueError("existing parser document is malformed; repair it before applying a card")
                    current = [{k: v for k, v in r.items() if k != "card"} | {"id": _BOUND_ID.sub("", str(r.get("id", "")))}
                               for r in spec["rules"] if isinstance(r, dict) and r.get("card") == card]
                    rules = change(current)
                    errors = runtime.template_errors(rules)
                    if errors:
                        raise HTTPException(status_code=422, detail=errors)
                    spec = runtime.bind_card(spec, card, rules)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from None
                overrides[runtime.PARSERS_KEY] = spec
                prepared = configuration(overrides, base=before)
                runtime.save(conn, {runtime.PARSERS_KEY: spec})
                rebuild_state(conn, prepared["rules"])
            snap = _publish(prepared)
            return runtime.public_view(snap.settings, snap.overrides, snap.rules)

    @app.get("/v1/conversations/{conversation_id}/status/candidates", dependencies=[Depends(auth)])
    def status_candidates(conversation_id: UUID, request: Request):
        """The status windows found by their shape in the chat's last replies, at least twice with the same keys
        (PHASE-43 S1/S2). Read only: nothing is tracked until the owner confirms one (Q1)."""
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = conn.execute(f"SELECT head_commit_id, host_character_name, {CARD_SQL} AS card FROM conversation c"
                                " WHERE id = %s", (conversation_id,)).fetchone()
            if conv is None:
                raise HTTPException(status_code=404, detail="unknown conversation")
            rows = conn.execute(
                "SELECT sr.content FROM active_membership am JOIN source_revision sr ON sr.id = am.source_revision_id"
                " WHERE am.commit_id = %s AND sr.lifecycle = 'accepted' AND sr.metadata->>'role' = 'char'"
                " ORDER BY am.position DESC LIMIT %s", (conv["head_commit_id"], CANDIDATE_REPLIES)).fetchall()
        card = conv["card"]  # G7.2: the card its rules and pins are under (its ref's binding), sent back on a write
        groups: dict[frozenset[str], dict[str, Any]] = {}
        for r in reversed(rows):  # oldest first: the last example and values win
            for block in statusshape.blocks(r["content"] or ""):
                g = groups.setdefault(block.keys, {"keys": [k for k, _ in block.fields], "count": 0})
                g["count"] += 1
                g["values"] = {k: clean_value(v)[:200] for k, v in block.fields}
                g["example"] = r["content"] or ""
        rules = s.rules
        out = []
        for keys, g in groups.items():
            if g["count"] < 2:
                continue
            read = {k for _, k, _ in parse_rules(rules, g["example"], "char", None, card)} if card else set()
            shape = next((r.id for r in rules.rules if r.kind == "shape" and r.card == card
                          and statusshape.covers(frozenset(r.keys), keys)), None)
            out.append({"keys": g["keys"], "count": g["count"], "values": g["values"],
                        "tracked": statusshape.covers(frozenset(read), keys), "rule_id": shape})
        out.sort(key=lambda c: -c["count"])
        pins = dict(runtime.pins_by_card(s.overrides)).get(card or "", ())
        return {"card": card, "card_name": conv["host_character_name"], "candidates": out, "pins": list(pins)}

    @app.post("/v1/parsers/card/track", dependencies=[Depends(auth)])
    def track_status(body: dict[str, Any], request: Request):
        """Track a detected status window on its card (Q1: the owner's confirmation; Q2: the card and its key set). The
        card's other rules stay (Q5). Tracking the same key set again changes nothing."""
        card, keys = body.get("card"), body.get("keys")
        if not isinstance(card, str) or not card.strip() or len(card) > 200:
            raise HTTPException(status_code=422, detail="card must be a character name of 1 to 200 characters")

        def add(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
            if any(r.get("kind") == "shape" and set(r.get("keys") or []) == set(keys or []) for r in rules):
                return rules
            return rules + [{"id": "status", "kind": "shape", "role": "char", "keys": keys}]
        return apply_card_rules(request, card, add, body)

    @app.post("/v1/parsers/card/untrack", dependencies=[Depends(auth)])
    def untrack_status(body: dict[str, Any], request: Request):
        """Stop tracking one detected status window of a card; its other rules stay."""
        card, rule_id = body.get("card"), body.get("rule_id")
        if not isinstance(card, str) or not card.strip() or not isinstance(rule_id, str):
            raise HTTPException(status_code=422, detail="card and rule_id are required")
        short = _BOUND_ID.sub("", rule_id)
        return apply_card_rules(request, card, lambda rules: [
            r for r in rules if not (r.get("kind") == "shape" and r.get("id") == short)], body)

    @app.put("/v1/parsers/card/pins", dependencies=[Depends(auth)])
    def put_status_pins(body: dict[str, Any], request: Request):
        """A card's pinned status keys, told every time (PHASE-43 Q3). Reading is unchanged: nothing is rebuilt."""
        card, keys = body.get("card"), body.get("keys")
        errors = runtime.pins_errors(card, keys)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        with config_lock:
            before = _snap()
            with request.app.state.pool.connection() as conn:
                runtime.lock_config(conn)
                overrides = runtime.stored(conn)
                card = card_target(conn, body, card)
                pins = dict(overrides.get(runtime.STATUS_PINS_KEY) or {})
                if keys:
                    pins[card] = list(dict.fromkeys(k.strip() for k in keys))
                else:
                    pins.pop(card, None)
                overrides[runtime.STATUS_PINS_KEY] = pins
                runtime.save(conn, {runtime.STATUS_PINS_KEY: pins or None})
                prepared = configuration(overrides, base=before)
            _publish(prepared)
            return {"card": card, "pins": pins.get(card, [])}

    MODEL_CHANGE_KEY = "on_model_change"

    def model_choice(update: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """The settings and, apart, what a model change in them should queue (PHASE-57 A3): used for this save only,
        never stored. None (an older plugin, a script) is carry on without the canon."""
        update = dict(update)
        choice = update.pop(MODEL_CHANGE_KEY, None)
        if choice is None:
            return update, None
        if (not isinstance(choice, dict) or set(choice) - {"mode", "canon"}
                or choice.get("mode", "continue") not in ("continue", "recent")
                or not isinstance(choice.get("canon", False), bool)):
            raise HTTPException(status_code=422, detail=[f"{MODEL_CHANGE_KEY}: "
                                                         '{"mode": "continue" | "recent", "canon": bool}'])
        return update, choice

    BODY_KEY = "llm_extra_body"

    def body_secret_errors(conn: psycopg.Connection, clean: dict[str, Any]) -> list[str]:
        """After a save, in its transaction: the body in force holding one of this install's credentials, as the
        archive's scan lists them (review F2). Such a body would sit in every generation spec, show in `/v1/config` and
        refuse every later archive. A new body is refused; a key saved while the body holds it is refused too. Checked
        only when the save touches the body or a key and the body in force is not empty."""
        touched = set(clean) & ({BODY_KEY} | runtime.SECRET)
        if not touched:
            return []
        current = runtime.effective(settings, runtime.stored(conn))
        if not current.llm_extra_body:
            return []
        where = secret_path(current.llm_extra_body, archive._secrets(conn, [settings, current]))
        if where is None:
            return []
        if clean.get(BODY_KEY) is not None:
            return [f"{BODY_KEY}: {held_secret(where)}"]
        return [f"{key}: the extra request body holds this key (at {where}); remove it from the body first"
                for key in sorted(touched & runtime.SECRET)]

    def held_secret(where: str) -> str:
        return (f"{where} holds one of this install's credentials: a key belongs in the key field, which is never shown"
                " or archived")

    def previous_keys(snap: RuntimeSnapshot | None = None) -> tuple[str | None, ...]:
        s = _snap() if snap is None else snap
        return tuple(s[k].key if s[k] else None for k in ("extractor", "projection", "summarizer", "canon"))

    @app.post("/v1/config/preview", dependencies=[Depends(auth)])
    def preview_config(update: dict[str, Any], request: Request):
        """What saving these settings would queue, for each choice a model change offers (PHASE-57 A3): carry on, the
        latest `extract_backfill` turns again, and carry on with the canon read again. Nothing is saved or queued: each
        is worked out in a transaction that is rolled back. `model_change` says whether the save changes the model."""
        update, _ = model_choice(update)
        clean, errors = runtime.validate_update(update)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        choices = {"continue": {"mode": "continue"}, "recent": {"mode": "recent"},
                   "canon": {"mode": "continue", "canon": True}}
        out: dict[str, dict[str, int]] = {}
        changes: dict[str, str] = {}
        with config_lock, request.app.state.pool.connection() as conn:
            before_snap = _snap()
            before = previous_keys(before_snap)
            for name, choice in choices.items():
                counts: dict[str, int] = {}
                with conn.transaction(force_rollback=True):
                    runtime.lock_config(conn)
                    saving = runtime.keys_follow_hosts(settings, runtime.stored(conn), clean)
                    runtime.save(conn, saving)
                    if errors := body_secret_errors(conn, saving):
                        raise HTTPException(status_code=422, detail=errors)
                    prepared = configuration(runtime.stored(conn), base=before_snap)
                    activate(conn, *before, choice=choice, cfg=prepared, counts=counts, changes=changes)
                out[name] = counts
        return {"model_change": "model" in changes.values(), "changes": changes, "queued": out}

    @app.put("/v1/config", dependencies=[Depends(auth)])
    def put_config(update: dict[str, Any], request: Request):
        update, choice = model_choice(update)
        clean, errors = runtime.validate_update(update)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        with config_lock:
            before = _snap()
            before_ex, before_pj, before_sm, before_cg = before.extractor, before.projection, before.summarizer, before.canon
            before_backfill = before.settings.extract_backfill
            queued = 0
            presets_only = False
            prepared: dict[str, Any] | None = None
            overrides: dict[str, Any] = {}
            with request.app.state.pool.connection() as conn:
                runtime.lock_config(conn)
                latest = runtime.stored(conn)
                clean = runtime.keys_follow_hosts(settings, latest, clean)
                runtime.save(conn, clean)
                if errors := body_secret_errors(conn, clean):  # raised in the transaction: nothing is saved
                    raise HTTPException(status_code=422, detail=errors)
                overrides = runtime.stored(conn)
                presets_only = set(clean) <= {runtime.PRESETS_KEY}
                prepared = None if presets_only else configuration(overrides, base=before)
                if runtime.PARSERS_KEY in clean:
                    assert prepared is not None
                    rebuild_state(conn, prepared["rules"])
                # Saving inactive templates (or active parser rules) never schedules extraction work.
                if set(clean) - {runtime.PARSERS_KEY, runtime.PRESETS_KEY}:
                    assert prepared is not None
                    queued = activate(conn, before_ex.key if before_ex else None, before_pj.key if before_pj else None,
                                      before_sm.key if before_sm else None, before_cg.key if before_cg else None,
                                      choice=choice, cfg=prepared)
                    ex = prepared["extractor"]
                    if ex and before_ex and ex.key == before_ex.key and prepared["settings"].extract_backfill != before_backfill:
                        # what nothing serves, a turn an earlier generation serves left to it (PHASE-66 part 5)
                        queued += extraction.schedule_generation(conn, ex.key, prepared["settings"].extract_backfill,
                                                                 uncovered=True)
                    if before.settings.extract_on_output and not prepared["settings"].extract_on_output:
                        extraction.withdraw_early(conn)  # PHASE-67: off means no early call starts from now on
            # Publish atomically only after the DB transaction commits; failures leave the live snapshot untouched.
            if presets_only:
                snap = _publish(dataclasses.replace(before, overrides=dict(overrides)))
            else:
                assert prepared is not None
                snap = _publish(prepared)
            return {**runtime.public_view(snap.settings, snap.overrides, snap.rules), "queued_jobs": queued}

    def key_for(body: dict[str, Any], kind: str, snap: RuntimeSnapshot | None = None) -> tuple[str, str]:
        """The key a test or model list sends, and a note when the saved one was kept from another host."""
        cur = (_snap() if snap is None else snap).settings
        saved_url, saved_key = (cur.embed_url, cur.embed_api_key) if kind == "embeddings" else (cur.llm_url, cur.llm_api_key)
        if body.get("api_key"):
            return body["api_key"], ""
        key = runtime.saved_key_for(body.get("url") or "", saved_url, saved_key)
        return key, runtime.withheld_note(saved_url) if saved_key and not key else ""

    def noted(result: dict[str, Any], note: str) -> dict[str, Any]:
        return {**result, "error": result["error"] + note} if note and not result.get("ok") and "error" in result else result

    @app.post("/v1/config/test", dependencies=[Depends(auth)])
    def test_config(body: dict[str, Any], request: Request):
        s = _snap()
        cur = s.settings
        kind = body.get("kind")
        if kind == "llm":
            # PHASE-61 S3: the body and the switch under test, checked as a save checks them; absent, the saved ones
            extra_body = body.get("extra_body") if "extra_body" in body else cur.llm_extra_body
            no_temperature = body.get("no_temperature") if "no_temperature" in body else cur.llm_no_temperature
            errors = [f"extra_body: {reason}"] if (reason := extra_body_error(extra_body)) is not None else []
            if not errors and extra_body:  # review F2: never send one of this install's credentials as a value
                with request.app.state.pool.connection() as conn:
                    where = secret_path(extra_body, archive._secrets(conn, [settings, cur]))
                if where is not None:
                    errors.append(f"extra_body: {held_secret(where)}")
            if not isinstance(no_temperature, bool):
                errors.append("no_temperature: expected a JSON boolean")
            if errors:
                raise HTTPException(status_code=422, detail=errors)
            key, note = key_for(body, kind, snap=s)
            return noted(runtime.test_llm(body.get("url") or cur.llm_url, body.get("model") or cur.llm_model, key,
                                          bool(body.get("json_mode", cur.llm_json_mode)), extra_body=extra_body,
                                          no_temperature=no_temperature,
                                          observer=model_calls.observer(cur.database_url, "test")), note)
        if kind == "embeddings":
            key, note = key_for(body, kind, snap=s)
            return noted(runtime.test_embeddings(body.get("url") or cur.embed_url, body.get("model") or cur.embed_model,
                                                 key, observer=model_calls.observer(cur.database_url, "test")), note)
        raise HTTPException(status_code=422, detail="kind must be 'llm' or 'embeddings'")

    @app.post("/v1/config/models", dependencies=[Depends(auth)])
    def config_models(body: dict[str, Any]):
        kind = body.get("kind", "llm")
        key, note = key_for(body, kind)
        return noted(runtime.list_models(body.get("url") or "", key, kind), note)

    def inspector_index_html(request: Request, token: str | None, lang: str | None, embed: bool = False) -> str:
        s = _snap()
        with request.app.state.pool.connection() as conn:
            ex_key = s.active_extractor
            pj_key = s.projection.key if s.projection else None
            return inspector.index(readmodel.list_conversations(conn), token, job_counts(conn),
                                   {"extraction": generations.describe(conn, ex_key),
                                    "embeddings": generations.describe(conn, pj_key),
                                    "summaries": generations.describe(conn, s.active_summarizer)},
                                   # no generation ever active: "—", not a 0 % that reads as unfinished work
                                   extraction.coverage(conn, ex_key) if ex_key else {},
                                   vectors.coverage(conn, pj_key) if pj_key else {},
                                   lang=inspector.lang_of(lang), embed=embed,
                                   plugin={"expected": plugin.expected(), "seen": plugins.recent()},
                                   version=__version__, errors=recent_errors(conn))

    def inspector_detail_html(conv_id: UUID, request: Request, token: str | None, lang: str | None,
                              embed: bool = False, span: str | None = None, lazy: bool = False,
                              status_lazy: bool = False) -> str:
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            ex_key = s.active_extractor
            pj_key = s.projection.key if s.projection else None
            view = inspector.with_participants(view_of(conn, head, snap=s))
            lost, role_ends, flags, fixed = attention_inputs(conn, conv, head, view, snap=s)
            traces = readmodel.traces(conn, conv_id)
            cov = coverage_view(conn, conv_id, usage=True, lost=len(lost), snap=s)
            off = statewatch.dismissed(fixed)
            with inspector.turn_links(conv_id, token, inspector.lang_of(lang)):  # turn cells lead to their turns
                html = inspector.detail(conv, current_state(conn, head, s.rules.version),
                                        readmodel.membership(conn, head, ex_key, pj_key),
                                        readmodel.commits(conn, conv_id), traces,
                                        view["facts"][:300], token, cov,
                                        lang=inspector.lang_of(lang), embed=embed, claims=view["claims"],
                                        other=view["other"], entities=view["entities"], ambiguous=view["ambiguous"],
                                        conflicts=view["conflicts"], items=view["items"], threads=view["threads"],
                                        unmatched=view["unmatched"], secrets=view["secrets"],
                                        unrevealed=view["unrevealed"],
                                        standing=[f for f in view["facts"] if f["predicate"] in STANDING],
                                        packet=audit.audit(conn, traces[0]["id"]) if traces else None,
                                        summaries=summary_view(conn, conv_id, head, view["secrets"], snap=s),
                                        repairs=fixed, last_turn=head_turn(conn, head),
                                        canon_rows=canon.manifest(conn, conv_id), canon_history=canon.history(conn, conv_id),
                                        canon_held=canon.held(conn, conv_id), canon_read=cov["canon"].get("keys"),
                                        canon_facts=view.get("canon_facts", 0), dropped=lost,
                                        beliefs=view.get("beliefs"), forgotten=view.get("forgotten"),  # PHASE-66
                                        endings=role_ends, span=inspector.span_of(span),
                                        cast=None if embed else cast_of(view, traces), lazy=lazy,
                                        overuse=overuse.placement(readmodel.ledgers(conn, conv_id)),
                                        status=state_history(conn, head, s.rules.version)
                                        if s.rules.rules and not embed else None,
                                        # the panel's closed section needs only to know there is something to draw
                                        status_lazy=status_lazy and s.rules.rules != () and conn.execute(
                                            "SELECT 1 FROM state_observation WHERE conversation_id = %s"
                                            " AND rules_version = %s LIMIT 1",
                                            (conv_id, s.rules.version)).fetchone() is not None, state_flags=[f for f in flags if f["id"] not in off])
            return html

    def attention_inputs(conn, conv: dict[str, Any], head: UUID, view: dict[str, Any],
                         snap: RuntimeSnapshot | None = None) -> tuple[Any, ...]:
        """What "needs a look" is made of besides the view (the Inspector's chat page and the panel's hub, PHASE-52):
        dropped facts (PHASE-22 Q6), role endings (PHASE-28 Q7, PHASE-29 Q5), status flags (PHASE-39 Q4) and the
        owner's repairs with the flags'."""
        s = _snap() if snap is None else snap
        ex_key = s.active_extractor
        lost = dropped.find(conn, head, ex_key, view)
        held, aliases, dismissed = attention_held(conn, conv, head, view, snap=s)
        role_ends = {"automatic": endings.automatic(conn, view, head_turn(conn, head)), "held": held,
                     "aliases_held": aliases}
        flags = state_flags(conn, conv, snap=s)
        return lost, role_ends, flags, repair_rows(conn, conv["id"], view["repairs"], flags, dismissed)

    def attention_held(conn, conv: dict[str, Any], head: UUID, view: dict[str, Any],
                       snap: RuntimeSnapshot | None = None) -> tuple[list, list, dict]:
        """The held role endings and aliases "Needs attention" lists (PHASE-28 Q7, PHASE-29 Q5), without those the
        owner dismissed (`attention_dismiss`, PHASE-67 part 4), and {dismissal id: the row it hides}."""
        s = _snap() if snap is None else snap
        ex_key, r = s.active_extractor, view.get("resolution")
        held, hits = repairs.undismissed(endings.held(conn, head, ex_key, view), view["repairs"], "role_held", r)
        aliases, more = repairs.undismissed(endings.held_aliases(conn, head, ex_key, view,
                                                                 facts_links_of(conn, conv["id"])),
                                            view["repairs"], "alias_held", r)
        return held, aliases, hits | more

    def hub_data(conn, conv: dict[str, Any] | None, off: bool, all_off: bool, compact: bool = False) -> dict[str, Any]:
        """What the panel's hub says (PHASE-52 D1, PHASE-69 S4), from what the Inspector's chat page reads."""
        chats = conn.execute("SELECT count(*) AS n FROM conversation").fetchone()["n"]
        if conv is None or conv["head_commit_id"] is None:
            return {"conv": None, "working": {"state": "off" if off or all_off else "idle", "all_off": all_off},
                    "chats": chats}
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head))
        last = head_turn(conn, head)
        lost, role_ends, flags, fixed = attention_inputs(conn, conv, head, view)
        off_keys = statewatch.dismissed(fixed)
        queue = inspector._attention({"threads": view["threads"], "unmatched": view["unmatched"],
                                      "conflicts": view["conflicts"], "ambiguous": view["ambiguous"],
                                      "dropped": lost, "endings": role_ends,
                                      "state_flags": [f for f in flags if f["id"] not in off_keys]}, fixed, last, "ko")
        cov = coverage_view(conn, cid, usage=True, lost=len(lost))
        parts = [cov.get(k) or {} for k in ("extraction", "embeddings", "canon", "summaries")]
        trace = conn.execute("SELECT id, latency_ms, token_estimate FROM retrieval_trace WHERE conversation_id = %s"
                             " ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        lat = (trace or {}).get("latency_ms") or {}
        placed = lat.get("placed")
        reply = None if trace is None else {
            "placed": sum(int(v or 0) for v in placed.values()) if isinstance(placed, dict) else int(placed or 0),
            "ms": lat.get("sidecar_total")}
        if compact and trace is not None and reply is not None:
            reply["tokens"] = trace.get("token_estimate") or 0
            a = audit.audit(conn, trace["id"]) or {}
            reply["lines"] = [{"kind": x.get("kind"), "text": x.get("text"), "echoed": bool(x.get("echoed"))}
                              for x in a.get("lines") or [] if x.get("placed") and x.get("label") != "hidden"][:10]
        cur = rt["settings"]
        state = "off" if off or all_off else "ok"  # without a model NMOS still recalls excerpts: not an error
        cast = [str(n) for n in lat.get("scene_cast") or []]
        threads = [th for th in view["threads"] if th["status"] == "open"]
        people = scene_now(view, cast)
        active_threads = [th for th in threads if not inspector.stale(th, last)]
        ex = cov.get("extraction") or {}
        em = cov.get("embeddings") or {}
        sm = cov.get("summaries") or {}
        return {"conv": {"id": str(cid), "name": conv.get("host_chat_name"), "character": conv.get("host_character_name"),
                         "turns": last},
                "working": {"state": state, "all_off": all_off, "reply": reply,
                            "no_extraction": not (cur.llm_url and cur.llm_model),
                            "failed": sum(int(p.get("failed") or 0) for p in parts),
                            "pending": sum(int(p.get("pending") or 0) for p in parts)},
                "memory": {"cast": len(people), "open": len(active_threads),
                           "stale": len(threads) - len(active_threads),
                           "changed": len(notes.changed_lines(view["facts"], secrets=True)),
                           "now": [" · ".join([x["name"], *x["said"]]) for x in people if x["said"]],
                           "threads": [{"kind": th.get("kind"), "text": th.get("text"), "by": th.get("by"),
                                        "to": th.get("to"), "turn": th.get("turn")}
                                       for th in active_threads[:3 if compact else 2]]},
                "work": {"extraction": {"done": int(ex.get("compiled") or 0), "due": int(ex.get("eligible") or 0)},
                         "embeddings": {"done": int(em.get("embedded") or 0), "due": int(em.get("eligible") or 0)},
                         "summaries": int((cov.get("produced") or {}).get("summaries") or 0),
                         "pending": int(sm.get("pending") or 0)},
                "attention": len(queue),
                "usage": {"calls": int((((cov.get("usage") or {}).get("total") or {}).get("calls")) or 0)},
                "chats": chats}

    def hub_html(request: Request, chat: str | None, conversation: UUID | None, lang: str | None, off: bool,
                 all_off: bool, map_: bool = False, compact: bool = False) -> tuple[str, str | None, dict[str, Any]]:
        with request.app.state.pool.connection() as conn:
            conv = None
            if conversation is not None:
                conv = readmodel.conversation(conn, conversation)
            elif chat:
                found = readmodel.list_conversations(conn, host_chat_ref=chat)
                conv = readmodel.conversation(conn, found[0]["id"]) if found else None
            data = hub_data(conn, conv, off, all_off, compact=compact)
        meta = {"conv": data.get("conv"), "working": data.get("working"),
                "attention": data.get("attention", 0), "chats": data.get("chats", 0), "usage": data.get("usage")}
        return views.hub(data, inspector.lang_of(lang), map_, compact=compact), (data["conv"] or {}).get("id"), meta

    def memory_data(conn, conv: dict[str, Any]) -> dict[str, Any]:
        """What the panel's memory screen holds (PHASE-52 D2), from what the Inspector's chat page reads."""
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head, carried=True))  # PHASE-60 S6: shows carried memory
        # what needs a look is the chat's own memory (PHASE-60 S6): a link in force reads it once more without
        # the carried rows, so its dropped facts, role endings, repairs and threads are counted as before linking
        own = view if "carried" not in view else view_of(conn, head)
        last = head_turn(conn, head)
        lost, role_ends, flags, fixed = attention_inputs(conn, conv, head, own)
        off_keys = statewatch.dismissed(fixed)
        queue = inspector._attention({"threads": own["threads"], "unmatched": own["unmatched"],
                                      "conflicts": own["conflicts"], "ambiguous": own["ambiguous"],
                                      "dropped": lost, "endings": role_ends,
                                      "state_flags": [f for f in flags if f["id"] not in off_keys]}, fixed, last, "ko")
        trace = conn.execute("SELECT latency_ms FROM retrieval_trace WHERE conversation_id = %s"
                             " ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        cast = [str(n) for n in ((trace or {}).get("latency_ms") or {}).get("scene_cast") or []]
        entities = character_ids(view)
        if not cast:  # no request yet: the characters most mentioned
            cast = [e["name"] for e in view["entities"] if e.get("type") == "character" and not e.get("excluded")][:6]
        now = [x for x in scene_now(view, cast) if x["said"]]
        threads = [th for th in view["threads"] if th["status"] == "open"]
        key = rt.get("active_summarizer")
        told = summaries.current(conn, cid, head, key) if key else {"scenes": [], "story": None}
        scenes = [x["summary"] for x in told["scenes"] if x.get("summary")]
        d = {"conv": {"id": str(cid), "name": conv.get("host_chat_name"), "character": conv.get("host_character_name"),
                      "turns": last},
             "now": now,
             "threads": [th for th in threads if not inspector.stale(th, last)],
             "stale": sum(1 for th in threads if inspector.stale(th, last)),
             "pairs": inspector.pairs([f for f in view["facts"] if f["predicate"] in STANDING], excluded_ids(view)),
             "story": told.get("story"), "scenes": list(reversed(scenes)),
             "secrets": view["secrets"], "changes": notes.changes(view["facts"], secrets=True),
             "facts": len(view["facts"]), "attention": len(queue), "entities": entities}
        for key in ("beliefs", "forgotten"):  # PHASE-66 part 5: extract-v21 only; absent, the screen is as before
            if view.get(key):
                d[key] = view[key]
        if (carried := carry_data(conn, cid, view)) is not None:  # PHASE-60 S6: only a chat with a link in force
            d["carry"] = carried
        if rt["summarizer"] is not None:
            d["next_summary"] = summaries.next_scene(summaries.replied_turns(conn, head))
        return d

    def map_data(conn, conv: dict[str, Any]) -> dict[str, Any]:
        """The memory map (PHASE-55), from the read every request makes, and the newest request's scene."""
        cid, head = conv["id"], conv["head_commit_id"]
        # Tier 2 (C/15, owner-agreed): the map draws what a carry link in force carries, as the memory screen does
        view = inspector.with_participants(view_of(conn, head, told=True, carried=True))
        trace = conn.execute("SELECT latency_ms FROM retrieval_trace WHERE conversation_id = %s"
                             " ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        cast = [str(n) for n in ((trace or {}).get("latency_ms") or {}).get("scene_cast") or []]
        last = head_turn(conn, head)
        return with_told({"conv": {"id": str(cid), "name": conv.get("host_chat_name"),
                                   "character": conv.get("host_character_name"), "turns": last},
                          "map": memorymap.build(view, last, cast), "entities": character_ids(view)},
                         told_chain(view["told"]))  # PHASE-60 S8: every chain of the chat

    def scene_now(view: dict[str, Any], cast: list[str]) -> list[dict[str, Any]]:
        """Each character of the scene once, with where and how they are now (PHASE-52): the scene's cast may name
        one person twice, a short and a full name, so it is read by entity, with all of their names."""
        ids = character_ids(view)
        by_id = {str(e["id"]): e for e in view["entities"] if e.get("type") == "character"}
        out, seen = [], set()
        for name in cast:
            eid = ids.get(name.casefold())
            if eid is not None and (eid in seen or eid in excluded_ids(view)):  # one line each; none left out (PHASE-47)
                continue
            seen.add(eid)
            e = by_id.get(eid) if eid else None
            names = [str(n) for n in [e.get("name"), *(e.get("names") or [])] if n] if e else [name]
            out.append({"name": e.get("name") if e else name, "said": views.now_said(view["facts"], names)})
        return out

    def _said_differs(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return (a.get("value"), a.get("object"), a.get("polarity")) != (b.get("value"), b.get("object"), b.get("polarity"))

    def character_ids(view: dict[str, Any]) -> dict[str, str]:
        """Each character's names (casefolded) to their entity id: the links of the panel's screens (PHASE-52)."""
        out: dict[str, str] = {}
        for e in view["entities"]:
            if e.get("type") == "character":
                for n in [e.get("name"), *(e.get("names") or [])]:
                    out.setdefault(str(n or "").casefold(), str(e["id"]))
        return out

    def person_data(conn, conv: dict[str, Any], entity_id: UUID, rich: bool = False) -> dict[str, Any]:
        """A person's sheet (PHASE-52 D3, D4; PHASE-69 S3), from the view the Inspector's character page reads."""
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head, told=True, carried=True))  # PHASE-60 S6: shows carried
        e = next((x for x in view["entities"] if str(x["id"]) == str(entity_id)), None)
        if e is None:
            raise HTTPException(status_code=404, detail="person not found")
        last = head_turn(conn, head) or 0
        names = {norm(n) for n in [e.get("name"), *(e.get("names") or [])] if n}
        eid = str(e["id"])
        marks, seen = [], set()
        for f in view["facts"]:
            if str((f.get("subject_entity") or {}).get("id")) != eid:
                continue
            event_major = f["predicate"] == "event" and f.get("salience") == "major"
            history = f.get("history") or [f]
            for i, h in enumerate(history):
                turn = h.get("turn")
                # canon and a carried version (ADR 0085) are before this chat's story: listed, never a mark
                if (h.get("canon") or h.get("carried") or not isinstance(turn, int)
                        or norm(h.get("subject")) not in names):
                    continue
                # a ring: a major event, or a relationship or role that replaced an earlier one (not its first word)
                changed = f["predicate"] in ("relationship", "role_toward") and i > 0 \
                    and _said_differs(history[i - 1], h)
                text = " → ".join(str(x) for x in (h.get("object"), h.get("value")) if x)
                if text and f["predicate"] != "addresses" and (label := inspector.cond_label(h)):
                    text = f"{text} [{label}]"
                if text and (turn, f["predicate"], text) not in seen:
                    seen.add((turn, f["predicate"], text))
                    mark = (turn, event_major or changed, text, f["predicate"])
                    # PHASE-60 S7: when it happened rides as a fifth element, only when the row has one
                    marks.append((*mark, when) if (when := h.get("when_happened")) else mark)
        open_ = [th for th in view["threads"] if th["status"] == "open" and not inspector.stale(th, last)
                 and (norm(th.get("by")) in names or norm(th.get("to")) in names)]
        data = {"conv": {"id": str(cid), "name": conv.get("host_chat_name"), "character": conv.get("host_character_name"),
                         "turns": last},
                "entity": {"id": eid, "name": e.get("name"), "names": list(e.get("names") or []),
                           "persona": bool(e.get("persona")), "excluded": e.get("excluded"),
                           "pinned": next((str(p["repair"]) for p in view.get("pins") or ()  # PHASE-60 S8
                                           if str(p["entity_id"]) == eid), None)},
                "now": views.now_said(view["facts"], str(e.get("name") or "")),
                "pairs": [p for p in inspector.pairs([f for f in view["facts"] if f["predicate"] in STANDING],
                                                     excluded_ids(view)) if eid in {str(i) for i in p["ids"]}],
                "threads": open_,
                "knows": [s for s in view["secrets"] if s.get("open") and names & {norm(n) for n in s.get("holders") or []}],
                "kept": [s for s in view["secrets"] if names & {norm(n) for n in s.get("open") or []}],
                "marks": marks, "first": 0, "last": last, "entities": character_ids(view)}
        if rich:  # PHASE-69 S3: self-sufficient Person Sheet (editable facts, held items, disguises, character switcher)
            def _me(ref: dict[str, Any] | None) -> bool:
                return str((ref or {}).get("id") or "") == eid

            mine = [f for f in view["facts"]
                    if _me(f.get("subject_entity")) or _me(f.get("object_entity"))
                    or any(_me(p.get("entity")) for p in f.get("participant_entities") or [])]
            held = [f for f in mine if f["predicate"] == "possesses" and f.get("polarity") == "positive"
                    and _me(f.get("subject_entity"))]
            held_ids = {id(f) for f in held}
            data["facts"] = [f for f in mine if id(f) not in held_ids]
            data["held"] = held
            if ent_note := next((n for n in view.get("entity_notes") or () if str(n["entity_id"]) == eid), None):
                data["entity"]["note"] = {"id": str(ent_note["repair"]), "text": ent_note["text"]}
            if worn := [dg for dg in view.get("disguises") or () if _me(dg.get("subject_entity"))]:
                data["disguises"] = worn
            data["characters"] = [{"id": str(c["id"]), "name": c.get("name") or ""}
                                  for c in view["entities"] if c.get("type") == "character"]
        for key in ("beliefs", "forgotten"):  # PHASE-66 part 5: this person's, extract-v21 only
            if own := [b for b in view.get(key) or () if str((b.get("subject_entity") or {}).get("id")) == eid]:
                data[key] = own
        if (carried := carry_data(conn, cid, view, eid)) is not None:  # PHASE-60 S6: only a chat with a link in force
            data["carry"] = carried
        return with_told(data, told_chain(view["told"], eid))  # PHASE-60 S8: the chains this person tells or hears

    def explore_data(conn, conv: dict[str, Any]) -> dict[str, Any]:
        """PHASE-69 S1: Everything the card-based Memory Explorer displays for a chat."""
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head, told=True, carried=True))
        last = head_turn(conn, head)
        cov = coverage_view(conn, cid, usage=False)
        return {
            "conv": {"id": str(cid), "name": conv.get("host_chat_name"),
                     "character": conv.get("host_character_name"), "turns": last},
            "facts": view["facts"],
            "pairs": inspector.pairs([f for f in view["facts"] if f["predicate"] in STANDING], excluded_ids(view)),
            "threads": view["threads"],
            "secrets": view["secrets"],
            "beliefs": view.get("beliefs") or [],
            "forgotten": view.get("forgotten") or [],
            "disguises": view.get("disguises") or [],
            "told": told_chain(view.get("told") or []),
            "items": view["items"],
            "entities": view["entities"],
            "entities_map": character_ids(view),
            "pins": view.get("pins") or [],
            "entity_notes": view.get("entity_notes") or [],
            "excluded": view.get("excluded") or {},
            "canon_rows": canon.manifest(conn, cid),
            "canon_history": canon.history(conn, cid),
            "canon_held": canon.held(conn, cid),
            "canon_read": (cov.get("canon") or {}).get("keys"),
        }

    def attention_data(conn, conv: dict[str, Any], lang: str) -> dict[str, Any]:
        """PHASE-69 S2: Dedicated Attention & Repairs triage data (chat's own memory, matching hub_data)."""
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head))
        last = head_turn(conn, head)
        lost, role_ends, flags, fixed = attention_inputs(conn, conv, head, view)
        off_keys = statewatch.dismissed(fixed)
        queue = inspector._attention({"threads": view["threads"], "unmatched": view["unmatched"],
                                      "conflicts": view["conflicts"], "ambiguous": view["ambiguous"],
                                      "dropped": lost, "endings": role_ends,
                                      "state_flags": [f for f in flags if f["id"] not in off_keys]}, fixed, last, lang)
        owned_facts = {f["id"]: f["repair"] for f in view["facts"] if f.get("owner")}
        return {
            "conv": {"id": str(cid), "name": conv.get("host_chat_name"),
                     "character": conv.get("host_character_name"), "turns": last},
            "queue": queue,
            "conflicts": view["conflicts"],
            "repairs": fixed,
            "owned_facts": owned_facts,
        }

    def working_data(conn, conv: dict[str, Any]) -> dict[str, Any]:
        """The panel's working screen (PHASE-52 D5): the newest request's ledger, processing and usage."""
        cid = conv["id"]
        cov = coverage_view(conn, cid, usage=True)
        trace = conn.execute("SELECT id, created_at, latency_ms, token_estimate FROM retrieval_trace"
                             " WHERE conversation_id = %s ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        reply = None
        if trace is not None:
            a = audit.audit(conn, trace["id"]) or {}
            reply = {"at": trace["created_at"].isoformat(), "ms": (trace["latency_ms"] or {}).get("sidecar_total"),
                     "tokens": trace["token_estimate"],
                     "lines": [{"kind": x.get("kind"), "text": x.get("text"), "placed": bool(x.get("placed")),
                                "echoed": bool(x.get("echoed"))} for x in a.get("lines") or [] if x.get("label") != "hidden"]}
        total = (cov.get("usage") or {}).get("total") or {}
        summaries_ = {**(cov.get("summaries") or {}), "produced": (cov.get("produced") or {}).get("summaries", 0)}
        return {"conv": {"id": str(cid), "name": conv.get("host_chat_name")}, "reply": reply,
                "work": {"extraction": cov.get("extraction") or {}, "embeddings": cov.get("embeddings") or {},
                         "summaries": summaries_, "canon": cov.get("canon") or {}},
                "errors": [str(e.get("error") if isinstance(e, dict) else e) for e in cov.get("failed_errors") or []],
                "usage": {"calls": int(total.get("calls") or 0), "input": int(total.get("input") or 0),
                          "output": int(total.get("output") or 0)}}

    def chats_html(request: Request, lang: str | None, current: str | None = None) -> str:
        """The chats NMOS knows with their failed jobs of the active generations (PHASE-52 D7)."""
        with request.app.state.pool.connection() as conn:
            rows = readmodel.list_conversations(conn)
            keys = [g.key for g in retryable().values() if g]
            failed = {r["conversation_id"]: r["n"] for r in conn.execute(
                "SELECT conversation_id, count(*) AS n FROM job WHERE status = 'dead' AND payload->>'generation' = ANY(%s)"
                " GROUP BY conversation_id", (keys,)).fetchall()} if keys else {}
        return views.chats([{**r, "failed": failed.get(r["id"], 0)} for r in rows], inspector.lang_of(lang), current)

    @app.get("/v1/views/chats", dependencies=[Depends(auth)])
    def views_chats(request: Request, lang: str | None = None, current: str | None = None):
        return {"html": chats_html(request, lang, current)}

    @app.get("/views/chats", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_chats_page(request: Request, lang: str | None = None, token: str | None = None):
        return views.full_page("NMOS", chats_html(request, lang), inspector.lang_of(lang), active="chats", token=token)

    @app.get("/v1/views/c/{conv_id}/working", dependencies=[Depends(auth)])
    def views_working(conv_id: UUID, request: Request, lang: str | None = None):
        return {"html": view_page(request, conv_id, lambda conn, conv, lg: views.working(working_data(conn, conv), lg), lang)}

    @app.get("/views/c/{conv_id}/working", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_working_page(conv_id: UUID, request: Request, lang: str | None = None, token: str | None = None):
        return views.full_page("NMOS", view_page(
            request, conv_id, lambda conn, conv, lg: views.working(working_data(conn, conv), lg), lang),
            inspector.lang_of(lang), token=token)

    @app.get("/v1/views/c/{conv_id}/person/{entity_id}", dependencies=[Depends(auth)])
    def views_person(conv_id: UUID, entity_id: UUID, request: Request, lang: str | None = None, rich: bool = False):
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, None, lg):
                return views.person(person_data(conn, conv, entity_id, rich=rich), lg, rich=rich)
        return {"html": view_page(request, conv_id, _build, lang)}

    @app.get("/views/c/{conv_id}/person/{entity_id}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_person_page(conv_id: UUID, entity_id: UUID, request: Request, lang: str | None = None,
                          token: str | None = None):
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, token, lg):
                return views.person(person_data(conn, conv, entity_id, rich=True), lg, rich=True, embed=False)
        return views.full_page("NMOS", view_page(request, conv_id, _build, lang), inspector.lang_of(lang), token=token)

    def view_page(request: Request, conv_id: UUID, build: Any, lang: str | None) -> str:
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return build(conn, conv, inspector.lang_of(lang))

    @app.get("/v1/views/c/{conv_id}/memory", dependencies=[Depends(auth)])
    def views_memory(conv_id: UUID, request: Request, lang: str | None = None, map: bool = False,  # noqa: A002
                     rich: bool = False):
        # `map`: the plugin can open the memory map (PHASE-55); `rich`: PHASE-69 footer links; without them, as before
        return {"html": view_page(request, conv_id,
                                  lambda conn, conv, lg: views.memory(memory_data(conn, conv), lg, map, rich=rich), lang)}

    @app.get("/views/c/{conv_id}/memory", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_memory_page(conv_id: UUID, request: Request, lang: str | None = None, token: str | None = None):
        return views.full_page("NMOS", view_page(
            request, conv_id, lambda conn, conv, lg: views.memory(memory_data(conn, conv), lg, True, rich=True), lang),
            inspector.lang_of(lang), token=token)

    @app.get("/v1/views/c/{conv_id}/explore", dependencies=[Depends(auth)])
    def views_explore(conv_id: UUID, request: Request, lang: str | None = None):
        """PHASE-69 S1: card-based Memory Explorer fragment for the panel."""
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, None, lg):
                return views.explore(explore_data(conn, conv), lg)
        return {"html": view_page(request, conv_id, _build, lang)}

    @app.get("/views/c/{conv_id}/explore", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_explore_page(conv_id: UUID, request: Request, lang: str | None = None, token: str | None = None):
        """PHASE-69 S1: card-based Memory Explorer standalone browser page."""
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, token, lg):
                return views.explore(explore_data(conn, conv), lg, embed=False)
        return views.full_page("NMOS", view_page(request, conv_id, _build, lang), inspector.lang_of(lang), token=token)

    @app.get("/v1/views/c/{conv_id}/attention", dependencies=[Depends(auth)])
    def views_attention(conv_id: UUID, request: Request, lang: str | None = None):
        """PHASE-69 S2: dedicated Attention & Repairs fragment for the panel."""
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, None, lg):
                return views.attention(attention_data(conn, conv, lg), lg)
        return {"html": view_page(request, conv_id, _build, lang)}

    @app.get("/views/c/{conv_id}/attention", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_attention_page(conv_id: UUID, request: Request, lang: str | None = None, token: str | None = None):
        """PHASE-69 S2: dedicated Attention & Repairs standalone browser page."""
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, token, lg):
                return views.attention(attention_data(conn, conv, lg), lg, embed=False)
        return views.full_page("NMOS", view_page(request, conv_id, _build, lang), inspector.lang_of(lang), token=token)

    @app.get("/v1/views/c/{conv_id}/map", dependencies=[Depends(auth)])
    def views_map(conv_id: UUID, request: Request, lang: str | None = None, focus: UUID | None = None):
        """The memory map for the panel (PHASE-55): lines only (Q3), `focus` one person and their ties (Q6)."""
        return {"html": view_page(request, conv_id, lambda conn, conv, lg: views.memory_map(
            map_data(conn, conv), lg, str(focus) if focus else None), lang)}

    @app.get("/v1/views/c/{conv_id}/map/graph", dependencies=[Depends(auth)])
    def views_map_graph(conv_id: UUID, request: Request, lang: str | None = None, focus: UUID | None = None,
                        all: bool = False):  # noqa: A002
        """The memory map's drawing as data, for the panel to draw and move itself (PHASE-55 step 6)."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return views.map_graph(map_data(conn, conv), inspector.lang_of(lang), str(focus) if focus else None, all)

    @app.get("/views/c/{conv_id}/map", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_map_page(conv_id: UUID, request: Request, lang: str | None = None, focus: UUID | None = None,
                       all: bool = False, token: str | None = None):  # noqa: A002
        """The memory map in a browser, with its drawing (Q2); `all` draws past the caps (Q7)."""
        return views.full_page("NMOS", view_page(request, conv_id, lambda conn, conv, lg: views.memory_map(
            map_data(conn, conv), lg, str(focus) if focus else None, all, page=True), lang),
            inspector.lang_of(lang), token=token)

    @app.get("/v1/views/style", dependencies=[Depends(auth)])
    def views_style():
        """The stylesheet of the panel's new screens (PHASE-52), injected by the panel once: every rule under `.nmos`."""
        return {"css": views.STYLE}

    @app.get("/v1/views/hub", dependencies=[Depends(auth)])
    def views_hub(request: Request, chat: str | None = None, conversation: UUID | None = None, lang: str | None = None,
                  off: bool = False, all_off: bool = False, map: bool = False, compact: bool = False):  # noqa: A002
        # `map`: the plugin can open the memory map (PHASE-55); `compact`: Dashboard Home without duplicate nav tiles (PHASE-69)
        html, cid, meta = hub_html(request, chat, conversation, lang, off, all_off, map, compact=compact)
        return {"html": html, "conversation": cid, "meta": meta}

    @app.get("/views/hub", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_hub_page(request: Request, chat: str | None = None, conversation: UUID | None = None,
                       lang: str | None = None, token: str | None = None):
        return views.full_page("NMOS", hub_html(request, chat, conversation, lang, False, False, True)[0],
                               inspector.lang_of(lang), token=token)

    def inspector_status_html(conv_id: UUID, request: Request, lang: str | None, span: str | None) -> str:
        """The status window's lanes alone for the panel (PHASE-39 Q3a), asked for when their section opens."""
        rules = _snap().rules
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            hist = state_history(conn, head, rules.version) if rules.rules else {}
            return inspector.conversation_status(hist, head_turn(conn, head), inspector.lang_of(lang),
                                                 inspector.span_of(span))

    def inspector_cast_html(conv_id: UUID, request: Request, lang: str | None, span: str | None) -> str:
        """The conversation's cast lines alone for the panel (PHASE-32 step 3), asked for when their section opens."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            view = inspector.with_participants(view_of(conn, conv["head_commit_id"]))
            return inspector.conversation_cast(conv, cast_of(view, readmodel.traces(conn, conv_id)),
                                               head_turn(conn, conv["head_commit_id"]), inspector.lang_of(lang),
                                               inspector.span_of(span))

    def cast_of(view: dict[str, Any], traces: list[dict[str, Any]]) -> dict[str, Any]:
        """What the conversation page's cast lines draw (PHASE-32): every fact and entity, and the characters of the
        newest request's scene (its trace records their names), first."""
        r = view.get("resolution")
        names = ((traces[0].get("latency_ms") or {}).get("scene_cast") or []) if traces else []
        return {"facts": view["facts"], "entities": view["entities"],
                "scene": [scene.key(r, n) for n in names] if r is not None else []}

    def summary_view(conn, conv_id: UUID, head: UUID, secrets: list[dict[str, Any]],
                     snap: RuntimeSnapshot | None = None) -> dict[str, Any] | None:
        """The Inspector's summaries of a chat (PHASE-12 step 6), with the generation and whether packets use them."""
        s = _snap() if snap is None else snap
        key = s.active_summarizer
        if key is None:
            return None
        view = summaries.inspect(conn, conv_id, head, key, secrets)
        view.update(generation=generations.describe(conn, key), on=s.summarizer is not None)
        return view

    def inspector_character_html(conv_id: UUID, entity_id: UUID, request: Request, token: str | None,
                                 lang: str | None, embed: bool = False, span: str | None = None, lazy: bool = False,
                                 part: bool = False) -> str:
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            view = inspector.with_participants(view_of(conn, conv["head_commit_id"], told=True, snap=s))
            # PHASE-60 S8: the chains this entity tells or hears, in the page's data only when there are some
            told = told_chain(view.pop("told"), str(entity_id))
            with_told(view, told)
            with inspector.turn_links(conv_id, token, inspector.lang_of(lang)):
                if part:  # the timeline alone, for the panel (PHASE-32 step 3)
                    return inspector.character_timeline(conv, str(entity_id), view, inspector.lang_of(lang),
                                                        head_turn(conn, conv["head_commit_id"]), inspector.span_of(span))
                return inspector.character(conv, str(entity_id), view, token, active=s.active_extractor,
                                           lang=inspector.lang_of(lang), embed=embed,
                                           now=None if embed else head_turn(conn, conv["head_commit_id"]),
                                           span=inspector.span_of(span), lazy=lazy)

    def inspector_turn_html(conv_id: UUID, turn: int, request: Request, token: str | None, lang: str | None,
                            embed: bool = False) -> str:
        """The source-turn page (PHASE-33 Q7): read-only, the same token handling as the other pages."""
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            messages = readmodel.turn_messages(conn, head, turn)
            revisions = {str(m["revision_id"]) for m in messages}
            view = view_of(conn, head, snap=s)
            made = [a for a in view.get("assertions") or [] if a.get("turn") == turn]
            return inspector.source_turn(
                conv, turn, messages, made, readmodel.turn_generations(conn, [m["revision_id"] for m in messages]),
                readmodel.turn_uses(conn, conv_id, revisions, {str(a["id"]) for a in made}),
                readmodel.turn_bounds(conn, head), token, lang=inspector.lang_of(lang), embed=embed,
                active=s.active_extractor)

    @app.get("/inspector", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_index(request: Request, token: str | None = None, lang: str | None = None):
        return inspector_index_html(request, token, lang)

    # PHASE-61 S6 (ADR 0089): the log of model calls, newest first, with a summary of the last hour
    @app.get("/v1/worker/calls", dependencies=[Depends(auth)])
    def worker_calls(request: Request, limit: int = 200, conversation_id: UUID | None = None):
        with request.app.state.pool.connection() as conn:
            return {"calls": model_calls.recent(conn, limit, conversation_id), "summary": model_calls.summary(conn)}

    def model_calls_html(request: Request, token: str | None, lang: str | None, embed: bool = False) -> str:
        with request.app.state.pool.connection() as conn:
            rows, summary = model_calls.recent(conn, 200), model_calls.summary(conn)
        return inspector.model_calls(rows, summary, token, inspector.lang_of(lang), embed=embed)

    @app.get("/inspector/calls", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_calls(request: Request, token: str | None = None, lang: str | None = None):
        return model_calls_html(request, token, lang)

    @app.get("/v1/inspector/calls", dependencies=[Depends(auth)])
    def inspector_calls_embed(request: Request, lang: str | None = None):
        return {"html": model_calls_html(request, None, lang, embed=True)}

    # The Docker-free bundles' tray and menu bar open this (PHASE-23 Q8): the Inspector's first page, which holds
    # the version, the plugin build, the generations in use, the background jobs and their recent errors.
    @app.get("/dashboard", dependencies=[Depends(auth)])
    def dashboard(token: str | None = None, lang: str | None = None):
        q = "&".join(f"{k}={quote(v)}" for k, v in (("token", token), ("lang", lang)) if v)
        return RedirectResponse("/inspector" + (f"?{q}" if q else ""), status_code=307)

    @app.get("/inspector/c/{conv_id}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_detail(conv_id: UUID, request: Request, token: str | None = None, lang: str | None = None,
                         span: str | None = None):
        return inspector_detail_html(conv_id, request, token, lang, span=span)

    @app.get("/inspector/c/{conv_id}/e/{entity_id}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_character(conv_id: UUID, entity_id: UUID, request: Request, token: str | None = None,
                            lang: str | None = None, span: str | None = None):
        return inspector_character_html(conv_id, entity_id, request, token, lang, span=span)

    @app.get("/inspector/c/{conv_id}/t/{turn}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_turn(conv_id: UUID, turn: int, request: Request, token: str | None = None, lang: str | None = None):
        return inspector_turn_html(conv_id, turn, request, token, lang)

    # The same pages as body fragments for the plugin panel, which cannot open a browser tab (H15).
    @app.get("/v1/inspector", dependencies=[Depends(auth)])
    def inspector_index_embed(request: Request, lang: str | None = None):
        return {"html": inspector_index_html(request, None, lang, embed=True)}

    # PHASE-32 step 3: a plugin that can show the timeline asks with `timeline=lazy` (a closed section to fill), then
    # for the timeline alone with `part=timeline` when that section opens. Without them the answer is as before.
    @app.get("/v1/inspector/c/{conv_id}", dependencies=[Depends(auth)])
    def inspector_detail_embed(conv_id: UUID, request: Request, lang: str | None = None, timeline: str | None = None,
                               part: str | None = None, span: str | None = None, status: str | None = None):
        if part == "timeline":
            return {"html": inspector_cast_html(conv_id, request, lang, span)}
        if part == "status":  # PHASE-39 Q3a
            return {"html": inspector_status_html(conv_id, request, lang, span)}
        # PHASE-39: a plugin that asks with `status=lazy` gets the status window's section to fill as `part=status`
        return {"html": inspector_detail_html(conv_id, request, None, lang, embed=True, lazy=timeline == "lazy",
                                              status_lazy=status == "lazy")}

    @app.get("/v1/inspector/c/{conv_id}/e/{entity_id}", dependencies=[Depends(auth)])
    def inspector_character_embed(conv_id: UUID, entity_id: UUID, request: Request, lang: str | None = None,
                                  timeline: str | None = None, part: str | None = None, span: str | None = None):
        return {"html": inspector_character_html(conv_id, entity_id, request, None, lang, embed=True, span=span,
                                                 lazy=timeline == "lazy", part=part == "timeline")}

    @app.get("/v1/inspector/c/{conv_id}/t/{turn}", dependencies=[Depends(auth)])
    def inspector_turn_embed(conv_id: UUID, turn: int, request: Request, lang: str | None = None):
        return {"html": inspector_turn_html(conv_id, turn, request, None, lang, embed=True)}

    return app


def app_factory() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("uvicorn.access").addFilter(RedactToken())
    return create_app()
