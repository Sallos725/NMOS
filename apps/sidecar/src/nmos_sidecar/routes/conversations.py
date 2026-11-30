"""Conversation read, mode, coverage, cut-turns, actions, notes, orphan & delete routes."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..models import BatchDeleteRequest, MemoryModeRequest, OrphanPreviewRequest, RepliesOnlyRequest
from ..state import current_state
from .. import (
    branch,
    canon,
    canonfacts,
    dropped,
    extraction,
    ledger,
    notes,
    readmodel,
    reveals,
    runtime,
    summaries,
    vectors,
)

from .. import api
from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    _snap = ctx.snap
    auth = ctx.auth
    coverage_view = ctx.coverage_view
    cut_view = ctx.cut_view
    head_turn = ctx.head_turn
    retryable = ctx.retryable
    rt = ctx.rt
    view_of = ctx.view_of
    RuntimeSnapshot = api.RuntimeSnapshot
    log = api.log

    @r.get("/v1/conversations", dependencies=[Depends(auth)])
    def conversations(request: Request, host_chat_ref: str | None = None, host: str | None = None):
        with request.app.state.pool.connection() as conn:
            return readmodel.list_conversations(conn, host_chat_ref=host_chat_ref, host=host)

    @r.get("/v1/conversations/{conv_id}/state", dependencies=[Depends(auth)])
    def conversation_state(conv_id: UUID, request: Request):
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return current_state(conn, conv["head_commit_id"], rt["rules"].version) if conv["head_commit_id"] else []

    @r.get("/v1/conversations/{conv_id}/traces", dependencies=[Depends(auth)])
    def conversation_traces(conv_id: UUID, request: Request, limit: int = 30):
        with request.app.state.pool.connection() as conn:
            return readmodel.traces(conn, conv_id, min(limit, 200))

    @r.get("/v1/conversations/{conv_id}/messages", dependencies=[Depends(auth)])
    def conversation_messages(
        conv_id: UUID,
        request: Request,
        limit: int = Query(50, ge=1, le=100),
        turn: int | None = Query(default=None, ge=0),
    ):
        """Recent head messages of a conversation (newest first, short preview), or all eligible messages of one `turn`."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            if conv["head_commit_id"] is None:
                return []
            if turn is not None:
                rows = conn.execute(
                    """
                    SELECT so.host_logical_id, am.turn, am.position,
                           sr.metadata->>'role' AS role, sr.metadata->>'name' AS name,
                           left(sr.content, 120) AS preview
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
                    LIMIT %s
                    """,
                    (conv["head_commit_id"], turn, conv["head_commit_id"], limit),
                ).fetchall()
            else:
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

    @r.get("/v1/conversations/{conv_id}/facts", dependencies=[Depends(auth)])
    def conversation_facts(conv_id: UUID, request: Request, history: bool = False):
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            # PHASE-60 S6: a read-only list, with the facts a link in force carries (each marked `carried`)
            facts = view_of(conn, conv["head_commit_id"], carried=True)["facts"] if conv["head_commit_id"] else []
        return [{k: v for k, v in f.items() if history or k != "history"} for f in facts]

    @r.get("/v1/conversations/{conv_id}/entities", dependencies=[Depends(auth)])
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

    @r.get("/v1/conversations/{conv_id}/memory-mode", dependencies=[Depends(auth)])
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

    @r.get("/v1/conversations/{conv_id}/replies-only", dependencies=[Depends(auth)])
    def get_replies_only(conv_id: UUID, request: Request):
        """Whether this chat remembers the AI's replies only (PHASE-48 D2, step 2: recall)."""
        with request.app.state.pool.connection() as conn:
            row = conn.execute("SELECT replies_only FROM conversation WHERE id = %s", (conv_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return {"on": row["replies_only"]}

    @r.put("/v1/conversations/{conv_id}/replies-only", dependencies=[Depends(auth)])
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

    @r.put("/v1/conversations/{conv_id}/memory-mode", dependencies=[Depends(auth)])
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

    def items_of(conv_id: UUID, request: Request, key: str) -> list[dict[str, Any]]:
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            if conv["head_commit_id"] is None:
                return []
            # PHASE-60 S6: the read-only thread and secret lists, with what a link in force carries
            return view_of(conn, conv["head_commit_id"], carried=True)[key]

    @r.get("/v1/conversations/{conv_id}/threads", dependencies=[Depends(auth)])
    def conversation_threads(conv_id: UUID, request: Request):
        """This chat's threads, newest first (ADR 0019, 0039), with the `id` a repair names (ADR 0044)."""
        return [{k: t.get(k) for k in ("id", "kind", "by", "to", "text", "turn", "status", "closed_by", "restated",
                                       "repair")} for t in items_of(conv_id, request, "threads")]

    @r.get("/v1/conversations/{conv_id}/secrets", dependencies=[Depends(auth)])
    def conversation_secrets(conv_id: UUID, request: Request):
        """This chat's secrets, newest first (ADR 0033): who keeps each from whom, who found it out, and the `id` a
        repair names (ADR 0044)."""
        return [{k: s.get(k) for k in ("id", "text", "turn", "holders", "kept_from", "open", "ended", "repair")}
                for s in items_of(conv_id, request, "secrets")]

    @r.get("/v1/conversations/{conv_id}/dropped", dependencies=[Depends(auth)])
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

    @r.get("/v1/conversations/{conv_id}/memory-rev", dependencies=[Depends(auth)])
    def conversation_memory_rev(conv_id: UUID, request: Request):
        """Lightweight read-only memory revision probe for K59 plugin cache revalidation (Phase 75)."""
        s = _snap()
        with request.app.state.pool.connection() as conn:
            rev = ledger.memory_rev(conn, conv_id, s.config_rev)
            if rev is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return {"conversation_id": str(conv_id), "memory_rev": rev}

    @r.get("/v1/conversations/{conv_id}/coverage", dependencies=[Depends(auth)])
    def conversation_coverage(conv_id: UUID, request: Request, usage: bool = False):
        """How completely the active generations cover this chat's head (#8, #13); with `usage`, what its model
        calls used (ADR 0051), which the HUD's frequent polls leave out."""
        s = _snap()
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            out = coverage_view(conn, conv_id, usage, snap=s)
            out["memory_rev"] = ledger.memory_rev(conn, conv_id, s.config_rev)
            return out

    @r.get("/v1/conversations/{conv_id}/cut-turns", dependencies=[Depends(auth)])
    def cut_turns_preview(conv_id: UUID, request: Request):
        """What "read the cut turns again" would read (PHASE-62 S3): nothing is queued."""
        with request.app.state.pool.connection() as conn:
            if readmodel.conversation(conn, conv_id) is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return cut_view(conn, conv_id)

    @r.post("/v1/conversations/{conv_id}/read-cut", dependencies=[Depends(auth)])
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
    @r.post("/v1/conversations/{conv_id}/extract-history", dependencies=[Depends(auth)])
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

    @r.post("/v1/conversations/{conv_id}/retry-failed", dependencies=[Depends(auth)])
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

    @r.post("/v1/conversations/{conv_id}/notes", dependencies=[Depends(auth)])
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

    @r.get("/v1/notes/prompt", dependencies=[Depends(auth)])
    def get_note_prompt(request: Request):
        """The custom part's prompt (PHASE-56 C2, amendment 1): one for every chat, empty until the owner saves one."""
        with request.app.state.pool.connection() as conn:
            row = conn.execute("SELECT value FROM app_config WHERE key = %s", (notes.PROMPT_KEY,)).fetchone()
        value = row["value"] if row else ""
        return {"prompt": value if isinstance(value, str) else ""}

    @r.put("/v1/notes/prompt", dependencies=[Depends(auth)])
    def put_note_prompt(body: dict[str, Any], request: Request):
        """Save the custom part's prompt; an empty one deletes it. Nothing else of the configuration is touched."""
        prompt = body.get("prompt")
        if not isinstance(prompt, str) or len(prompt.strip()) > notes.PROMPT_MAX:
            raise HTTPException(status_code=422, detail=f"prompt must be text of at most {notes.PROMPT_MAX} characters")
        prompt = prompt.strip()
        with request.app.state.pool.connection() as conn:
            runtime.save(conn, {notes.PROMPT_KEY: prompt or None})
        return {"prompt": prompt}

    @r.post("/v1/conversations/{conv_id}/rebuild", dependencies=[Depends(auth)])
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

    @r.post("/v1/conversations/{conv_id}/branch-inherit", dependencies=[Depends(auth)])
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

    @r.post("/v1/conversations/orphans/preview", dependencies=[Depends(auth)])
    def preview_orphan_conversations(body: OrphanPreviewRequest, request: Request):
        """Read-only preview of conversations recorded for `body.host` whose `host_chat_ref` is missing from
        `body.active_chat_refs` (PHASE-68, H22). Flags active `conversation_carry` targets."""
        with request.app.state.pool.connection() as conn:
            return readmodel.orphan_conversations(conn, body.host, body.active_chat_refs)

    @r.post("/v1/conversations/delete-batch", dependencies=[Depends(auth)])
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

    @r.post("/v1/conversations/{conv_id}/delete", dependencies=[Depends(auth)])
    def delete_conversation(conv_id: UUID, request: Request):
        """Delete this chat from NMOS with everything recorded for it, raw messages included (ADR 0009).
        Irreversible. If the host chat still exists, the next generation in it syncs it as a new chat."""
        with request.app.state.pool.connection() as conn:
            deleted = ledger.delete_conversation(conn, conv_id)
        if deleted is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        log.info("deleted conversation=%s rows=%s", conv_id, deleted)
        return {"deleted": deleted}

    return r
