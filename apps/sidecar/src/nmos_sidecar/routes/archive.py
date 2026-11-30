"""Archive export and chunked panel upload/check/restore routes."""

from __future__ import annotations

from uuid import UUID
import base64
import binascii
import dataclasses
import os
import tempfile

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from ..models import ArchiveUploadChunk, ArchiveUploadCreate
from .. import archive, uploads

from .. import api
from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    auth = ctx.auth
    rt = ctx.rt
    settings = ctx.settings
    spool = ctx.spool
    startup_steps = ctx.startup_steps
    log = api.log

    @r.get("/v1/archive", dependencies=[Depends(auth)])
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

    def upload_error(error: uploads.UploadError) -> HTTPException:
        return HTTPException(status_code=error.status, detail=error.detail)

    @r.post("/v1/archive/uploads", dependencies=[Depends(auth)])
    def upload_create(body: ArchiveUploadCreate):
        """Start an upload of `bytes` bytes, sent in chunks of `chunk_bytes`; it replaces any other upload (Q2)."""
        try:
            return spool.snapshot(spool.create(body.bytes))
        except uploads.UploadError as e:
            raise upload_error(e) from None

    @r.put("/v1/archive/uploads/{upload_id}/chunks/{index}", dependencies=[Depends(auth)])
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

    @r.get("/v1/archive/uploads/{upload_id}", dependencies=[Depends(auth)])
    def upload_status(upload_id: str):
        try:
            return spool.view(upload_id)
        except uploads.UploadError as e:
            raise upload_error(e) from None

    @r.delete("/v1/archive/uploads/{upload_id}", dependencies=[Depends(auth)])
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

    @r.post("/v1/archive/uploads/{upload_id}/check", status_code=202, dependencies=[Depends(auth)])
    def upload_check(upload_id: str):
        """Check the whole archive (every file's size, rows and hash; its schema) and summarize what it would bring
        (Q2); in the background: poll the upload."""
        try:
            return spool.snapshot(spool.run(upload_id, "received", "checking", check_upload))
        except uploads.UploadError as e:
            raise upload_error(e) from None

    @r.post("/v1/archive/uploads/{upload_id}/restore", status_code=202, dependencies=[Depends(auth)])
    def upload_restore(upload_id: str):
        """Restore a checked archive while NMOS runs (Q4): writes that draw a shared id wait; reads go on."""
        try:
            return spool.snapshot(spool.run(upload_id, "checked", "restoring", restore_upload))
        except uploads.UploadError as e:
            raise upload_error(e) from None

    return r
