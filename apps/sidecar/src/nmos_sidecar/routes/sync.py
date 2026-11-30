"""Sync reconcile, bodies, canon, retrieve, and post-reply output routes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
import psycopg

from ..canonical import (
    extend_manifest_hash,
    get_manifest_midstate,
    manifest_hash,
    manifest_hashes,
    normalize_text,
    open_manifest_midstate,
    seed_manifest_midstate,
)
from ..extraction import enqueue_after_apply
from ..ids import uuid7
from ..models import (
    BodiesRequest,
    BodiesResponse,
    CanonSyncRequest,
    CanonSyncResponse,
    OutputRequest,
    Packet,
    ReconcileRequest,
    ReconcileResponse,
    RetrieveRequest,
    RetrieveResponse,
    RevisionRef,
)
from ..packet import SEM_QUERY_POLICIES
from ..parsers import needs_card
from ..reconcile import plan, plan_append
from ..retrieval import RecallOptions, SEM_QUERY_MAX_CHARS, prefetched, sem_query
from ..state import card_before_sync, write_state
from .. import branch, canon, canonfacts, extraction, ledger, normtext, summaries

from .. import api
from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    _snap = ctx.snap
    auth = ctx.auth
    delay = ctx.delay
    held_lock = ctx.held_lock
    held_seen = ctx.held_seen
    plugins = ctx.plugins
    schedule_held = ctx.schedule_held
    settings = ctx.settings
    RuntimeSnapshot = api.RuntimeSnapshot
    _compact_observation = api._compact_observation
    _entries = api._entries
    log = api.log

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
            return ReconcileResponse(
                conversation_id=conv.id, status="noop", active_commit=conv.head_commit_id,
                manifest_hash=conv.head_manifest_hash, head_length=length,
                memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
            )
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
                head_length=length, memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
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
        return ReconcileResponse(
            conversation_id=conv.id, status="applied", active_commit=head,
            manifest_hash=full_hash, changes_summary=result.summary, commit_reason=None,
            head_length=len(messages), memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
        )

    def _apply_full_plan(conn, conv, body: ReconcileRequest, state, manifest, s: RuntimeSnapshot) -> ReconcileResponse:
        head_len = len(state.head or [])
        result = plan(state.head, conv.head_manifest_hash, manifest, state.known, state.lifecycle,
                      settings.large_divergence_ratio)
        if result.kind == "noop":
            return ReconcileResponse(
                conversation_id=conv.id, status="noop", active_commit=conv.head_commit_id,
                manifest_hash=result.manifest_hash, head_length=head_len,
                memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
            )
        if result.kind == "needs_bodies":
            return ReconcileResponse(
                conversation_id=conv.id, status="needs_bodies", active_commit=None, manifest_hash=result.manifest_hash,
                needed_bodies=[RevisionRef(host_logical_id=k[0], revision_hash=k[1]) for k in result.needed],
                head_length=head_len, memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
            )
        obs_items = manifest[head_len:] if result.commit_reason is None else manifest
        observation = ledger.record_observation(
            conn, conv.id, "manifest", result.manifest_hash,
            _compact_observation(body, result, conv.head_manifest_hash, head_len, items=obs_items),
            f"{conv.id}:{result.manifest_hash}:manifest",
        )
        head = ledger.apply_plan(conn, conv, state, result, observation, manifest, settings.extract_turns)
        inherited = conv.inherited
        if state.head is None and result.branch:  # PHASE-67 part 2: before the jobs, so none is queued for the prefix
            inherited = (branch.on_first_sync(conn, conv.id) or {}).get("status") == "done"
        enqueue(conn, conv.id, state.head, state.lifecycle, manifest, {**state.lifecycle, **result.lifecycle},
                state.revision_ids, body.trigger, inherited, snap=s)
        summarize_after(conn, conv.id, head, since=head_len if result.commit_reason is None else None, snap=s)
        return ReconcileResponse(
            conversation_id=conv.id, status="applied", active_commit=head,
            manifest_hash=result.manifest_hash, changes_summary=result.summary,
            commit_reason=result.commit_reason, head_length=len(manifest),
            memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
        )

    def delta_reconcile(conn, conv, body: ReconcileRequest, s: RuntimeSnapshot) -> ReconcileResponse:
        """Suffix-Delta reconcile (Phase 75 W2-1): verifies base head, handles noop/append/divergence without full upload."""
        head_len = ledger.head_length(conn, conv.head_commit_id) if conv.head_commit_id is not None else 0
        if (conv.head_commit_id is None
                or conv.head_manifest_hash != body.base_manifest_hash
                or (body.base_commit_id is not None and conv.head_commit_id != body.base_commit_id)
                or head_len != body.base_length):
            return ReconcileResponse(
                conversation_id=conv.id, status="need_full_manifest", active_commit=conv.head_commit_id,
                manifest_hash=conv.head_manifest_hash or "", head_length=head_len,
                memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
            )
        delta_msgs = body.delta_messages or []
        delta_start = body.delta_start if body.delta_start is not None else head_len
        # Path A: Delta Noop
        if delta_start == head_len and not delta_msgs:
            return ReconcileResponse(
                conversation_id=conv.id, status="noop", active_commit=conv.head_commit_id,
                manifest_hash=conv.head_manifest_hash, head_length=head_len,
                memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
            )
        # Path B: Delta Pure Append using open-prefix SHA-256 midstate LRU + plan_append
        if settings.append_fast_path and delta_start == head_len and delta_msgs and head_len > 0:
            suffix = [(m.host_logical_id, m.revision_hash) for m in delta_msgs]
            ids = [k[0] for k in suffix]
            if len(set(ids)) == len(ids) and not any(m.disabled == "allBefore" for m in delta_msgs):
                stored, in_head = ledger.revisions_of(conn, conv, ids)
                if not in_head:
                    open_h = get_manifest_midstate(conv.head_manifest_hash, head_len)
                    if open_h is None:
                        hk = ledger.head_keys(conn, conv.head_commit_id)
                        if len(hk) == head_len:
                            h_hex, open_h = open_manifest_midstate(hk)
                            if h_hex == conv.head_manifest_hash:
                                seed_manifest_midstate(h_hex, head_len, open_h)
                            else:
                                open_h = None
                    if open_h is not None:
                        full_hash, next_open = extend_manifest_hash(open_h, head_len, suffix)
                        needed = list(dict.fromkeys(k for k in suffix if k not in stored))
                        if needed:
                            return ReconcileResponse(
                                conversation_id=conv.id, status="needs_bodies", active_commit=None,
                                manifest_hash=full_hash,
                                needed_bodies=[RevisionRef(host_logical_id=k[0], revision_hash=k[1]) for k in needed],
                                head_length=head_len, memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
                            )
                        tail = ledger.load_tail(conn, conv, head_len, settings.extract_turns)
                        if tail is not None:
                            entries = tail.entries + api._entries_from(delta_msgs)
                            lifecycle = {**tail.lifecycle, **{k: stored[k][0] for k in suffix}}
                            revision_ids = {**tail.revision_ids, **{k: stored[k][1] for k in suffix}}
                            result = plan_append(tail.start, tail.entries, entries, full_hash, lifecycle)
                            observation = ledger.record_observation(
                                conn, conv.id, "manifest", full_hash,
                                _compact_observation(body, result, conv.head_manifest_hash, head_len, items=delta_msgs),
                                f"{conv.id}:{full_hash}:manifest",
                            )
                            head = ledger.apply_append(conn, conv, tail, result, observation, entries, revision_ids,
                                                       settings.extract_turns)
                            offset = tail.turn_start - tail.start
                            enqueue(conn, conv.id, tail.entries[offset:], lifecycle, entries[offset:],
                                    {**lifecycle, **result.lifecycle}, revision_ids, body.trigger, conv.inherited, snap=s)
                            summarize_after(conn, conv.id, head, since=head_len, snap=s)
                            new_len = head_len + len(delta_msgs)
                            seed_manifest_midstate(full_hash, new_len, next_open)
                            return ReconcileResponse(
                                conversation_id=conv.id, status="applied", active_commit=head,
                                manifest_hash=full_hash, changes_summary=result.summary, commit_reason=None,
                                head_length=new_len, memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
                            )
        # Path C: Delta Divergence (reroll, H14 tail truncation, swipe, tail edit, allBefore)
        if delta_msgs:
            suffix = [(m.host_logical_id, m.revision_hash) for m in delta_msgs]
            stored, _ = ledger.revisions_of(conn, conv, list(dict.fromkeys(k[0] for k in suffix)))
            needed = list(dict.fromkeys(k for k in suffix if k not in stored))
            if needed:
                hk = ledger.head_keys(conn, conv.head_commit_id)
                full_hash = manifest_hash(hk[:delta_start] + suffix)
                return ReconcileResponse(
                    conversation_id=conv.id, status="needs_bodies", active_commit=None, manifest_hash=full_hash,
                    needed_bodies=[RevisionRef(host_logical_id=k[0], revision_hash=k[1]) for k in needed],
                    head_length=head_len, memory_rev=ledger.memory_rev(conn, conv.id, s.config_rev),
                )
        state = ledger.load_state(conn, conv)
        manifest = (state.head or [])[:delta_start] + api._entries_from(delta_msgs)
        return _apply_full_plan(conn, conv, body, state, manifest, s)

    def do_reconcile(conn, body: ReconcileRequest, snap: RuntimeSnapshot | None = None) -> ReconcileResponse:
        s = _snap() if snap is None else snap
        plugins.saw(body.plugin_build)
        card = card_before_sync(conn, body.host, body.chat_id, body.character_ref, body.character_name)
        conv = ledger.lock_conversation(conn, body.host, body.chat_id, body.character_ref, body.character_name,
                                        body.chat_name, body.persona_name)
        if needs_card(s.rules) and api.card_of(conn, conv.id) != card:  # G7.2: its card changed, not just its name
            api.reparse_conversation(conn, s.rules, conv.id)
        if body.delta_messages is not None:
            return delta_reconcile(conn, conv, body, s)
        if settings.append_fast_path and conv.head_commit_id is not None:
            fast = append_reconcile(conn, conv, body, snap=s)
            if fast is not None:
                return fast
        state = ledger.load_state(conn, conv)
        manifest = _entries(body)
        return _apply_full_plan(conn, conv, body, state, manifest, s)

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

    def _latest_char_before(conn: psycopg.Connection, host: str, chat_id: str, before_pos: int) -> str | None:
        """Latest active `char` content before `before_pos` on the head (fallback for delta prefetch)."""
        with conn.transaction():
            rows = conn.execute(
                "SELECT sr.content, sr.metadata FROM conversation c"
                " JOIN active_membership am ON am.commit_id = c.head_commit_id"
                " JOIN source_revision sr ON sr.id = am.source_revision_id"
                " WHERE c.host = %s AND c.host_chat_ref = %s AND am.position < %s"
                " ORDER BY am.position DESC LIMIT 16",
                (host, chat_id, before_pos),
            ).fetchall()
        for r in rows:
            meta = r["metadata"] or {}
            if meta.get("disabled") == "allBefore":
                return None
            if meta.get("role") == "char" and not meta.get("disabled") and not meta.get("isComment"):
                return r["content"]
        return None

    def _prefetch_previous_reply(conn: psycopg.Connection, host: str, chat_id: str,
                                 messages: list[Any], bodies: list[Any] = (),
                                 before_pos: int | None = None) -> str:
        """Normalized text of the active `char` message before the synced user message (PHASE-60 S5, ADR 0084).

        Reads from `bodies` first, else one indexed lookup of that stored revision. Fails open to "" on any
        error so the prefetch falls back to the message alone; a mismatch with `/v1/retrieve` only misses
        `prefetched.take` and costs the usual bounded wait (`embed_timeout_ms` after recall's reads, D70)."""
        prev = None
        hit_cut = False
        for m in reversed(messages[:-1]):
            if m.disabled == "allBefore":
                hit_cut = True
                break
            if m.role == "char" and not m.disabled and not m.is_comment:
                prev = m
                break
        if prev is None:
            if before_pos is not None and not hit_cut:
                raw = _latest_char_before(conn, host, chat_id, before_pos)
                return normtext.clean(normalize_text(raw)) if raw else ""
            return ""
        raw = next((b.content for b in bodies if b.host_logical_id == prev.host_logical_id
                    and b.revision_hash == prev.revision_hash), None)
        if raw is None:
            raw = _stored_content(conn, host, chat_id, prev.host_logical_id, prev.revision_hash)
        return normtext.clean(normalize_text(raw)) if raw else ""  # as the retrieve's query is (PHASE-66 part 5)

    def _start_prefetch(conn: psycopg.Connection, host: str, chat_id: str, messages: list[Any],
                        content: str, recall: RecallOptions, bodies: list[Any] = (),
                        before_pos: int | None = None) -> None:
        text = normtext.clean(normalize_text(content))  # the active normalizer, as the retrieve cleans its query
        if not text.strip():
            return
        embed_text = text
        if recall.policy in SEM_QUERY_POLICIES and len(text.strip()) < SEM_QUERY_MAX_CHARS:
            try:
                sem = sem_query(text, _prefetch_previous_reply(conn, host, chat_id, messages, bodies,
                                                               before_pos=before_pos))
                if sem is not None:
                    embed_text = sem
            except Exception:  # noqa: BLE001 — fail open to today's text; a mismatch costs only the bounded wait
                pass
        prefetched.start(recall.embedder, recall.embed_projection, recall.query_prefix + embed_text,
                         recall.embed_timeout_ms)

    def prefetch_reconcile(body: ReconcileRequest, conn: psycopg.Connection, recall: RecallOptions) -> None:
        """Start the newest user message's embedding on reconcile-only request syncs (reroll/noop/edit)."""
        if recall.embedder is None or body.trigger != "request":
            return
        msgs = body.messages if body.messages is not None else (body.delta_messages or [])
        before_pos = body.delta_start if body.messages is None else None
        try:
            if msgs:
                last = msgs[-1]
                if last.role != "user" or last.disabled or last.is_comment:
                    return
                content = _stored_content(conn, body.host, body.chat_id, last.host_logical_id, last.revision_hash)
                if content is None:
                    return
                _start_prefetch(conn, body.host, body.chat_id, msgs, content, recall, before_pos=before_pos)
            elif body.delta_messages is not None:
                # Delta noop / tail truncation: fetch the current head's tail revision directly.
                with conn.transaction():
                    row = conn.execute(
                        "SELECT am.position, sr.content, sr.metadata FROM conversation c"
                        " JOIN active_membership am ON am.commit_id = c.head_commit_id"
                        " JOIN source_revision sr ON sr.id = am.source_revision_id"
                        " WHERE c.host = %s AND c.host_chat_ref = %s"
                        " ORDER BY am.position DESC LIMIT 1",
                        (body.host, body.chat_id),
                    ).fetchone()
                if row is None:
                    return
                meta = row["metadata"] or {}
                if meta.get("role") != "user" or meta.get("disabled") or meta.get("isComment"):
                    return
                _start_prefetch(conn, body.host, body.chat_id, [], row["content"], recall,
                                before_pos=row["position"])
        except Exception:  # noqa: BLE001 — fail open; retrieve embeds on demand if prefetch misses
            pass

    @r.post("/v1/sync/reconcile", response_model=ReconcileResponse, dependencies=[Depends(auth)])
    def reconcile(body: ReconcileRequest, request: Request):
        delay()
        s = _snap()
        with request.app.state.pool.connection() as conn:
            res = do_reconcile(conn, body, snap=s)
            if res.status not in ("needs_bodies", "need_full_manifest"):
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
        if recall.embedder is None or body.then_reconcile is None:
            return
        tr = body.then_reconcile
        msgs = tr.messages if tr.messages is not None else (tr.delta_messages or [])
        if not msgs:
            return
        last = msgs[-1]
        if last.role != "user" or last.disabled or last.is_comment:
            return
        content = next((b.content for b in body.bodies if b.host_logical_id == last.host_logical_id
                        and b.revision_hash == last.revision_hash), None)
        if content is None:
            return
        before_pos = tr.delta_start if tr.messages is None else None
        _start_prefetch(conn, body.host, body.chat_id, msgs, content, recall, body.bodies, before_pos=before_pos)

    @r.post("/v1/sync/bodies", response_model=BodiesResponse, dependencies=[Depends(auth)])
    def bodies(body: BodiesRequest, request: Request):
        s = _snap()
        with request.app.state.pool.connection() as conn:
            prefetch_query(body, conn, s.recall)  # before the sync's lock and writes: the embedder gets that time too
            req_persona = body.then_reconcile.persona_name if body.then_reconcile is not None else None
            conv = ledger.lock_conversation(conn, body.host, body.chat_id, None, persona_name=req_persona)
            rules = s.rules
            card = api.card_of(conn, conv.id) if (body.bodies and rules.rules and needs_card(rules)) else None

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

    @r.post("/v1/sync/canon", response_model=CanonSyncResponse, dependencies=[Depends(auth)])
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

    @r.post("/v1/retrieve", response_model=RetrieveResponse, dependencies=[Depends(auth)])
    def retrieve_route(body: RetrieveRequest, request: Request, background: BackgroundTasks):
        delay()
        s = _snap()
        with request.app.state.pool.connection() as conn:
            # Phase 75 K59: capture memory_rev BEFORE retrieve so any worker commit during retrieve invalidates next hit.
            rev = ledger.memory_rev_for_chat(conn, body.host, body.chat_id, s.config_rev)
            out = api.retrieve(conn, body, s.recall)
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
            memory_rev=rev if out["freshness"] == "fresh" else None,
        )

    @r.post("/v1/output", status_code=202, dependencies=[Depends(auth)])
    def output(body: OutputRequest, request: Request):
        # Provisional hint only (H7): the next request snapshot is authoritative.
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = ledger.lock_conversation(conn, body.host, body.chat_id, None)
            key = f"{conv.id}:{body.host_logical_id}:{body.generation_id}:{body.revision_hash}:output"
            ledger.record_observation(conn, conv.id, "output", None, body.model_dump(mode="json"), key)
            rev = ledger.memory_rev(conn, conv.id, s.config_rev)
        return JSONResponse(status_code=202, content={"accepted": True, "memory_rev": rev})

    return r
