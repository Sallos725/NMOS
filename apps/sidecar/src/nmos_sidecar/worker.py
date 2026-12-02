"""nmos-worker: processes queued jobs (extraction, reveal checks, embedding, summaries, canon facts). Several workers may run
concurrently."""

from __future__ import annotations

import logging
import signal
import threading
import time
from collections.abc import Callable
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

from . import calls, canonfacts, generations, migrate, normtext, retention, reveals, summaries
from .config import Settings
from .extraction import (
    RETRY_AFTER_STATUSES,
    claim,
    extractor,
    fail,
    finish,
    is_permanent_http_status,
    process_extract,
)
from .llm import ChatModel, Embedder, LLMError, Observer
from .runtime import effective, stored
from .vectors import process_embed, projection

# kind -> (generation key the handler implements, handler)
Handlers = dict[str, tuple[str, Callable[[psycopg.Connection, dict[str, Any]], str]]]
Lane = Literal["all", "llm", "embed"]
EMBED_KINDS = frozenset({"embed"})
LLM_KINDS = frozenset({"extract", "reveal", "summarize", "canon"})

log = logging.getLogger("nmos.worker")


def job_observer(log_to: str | None, kind: str, job: dict[str, Any], key: str) -> Observer | None:
    """The observer of one job's model calls (PHASE-61 S6): a `model_call` row per call with the job's kind,
    conversation, id and generation, written to `log_to`; None (no log) without one."""
    if log_to is None:
        return None
    return calls.observer(log_to, kind, conversation_id=job.get("conversation_id"), job_id=job.get("id"),
                          generation=(job.get("payload") or {}).get("generation") or key)


def handlers(settings: Settings, log_to: str | None = None) -> Handlers:
    """The job handlers the settings configure. With `log_to` (a database URL; the worker's maintenance passes its own)
    every model call a job makes is logged there (PHASE-61 S6); without it nothing is."""
    out: Handlers = {}
    ex = extractor(settings)
    sm = summaries.summarizer(settings)
    if ex is not None:
        model = ChatModel(settings.llm_url, settings.llm_model, settings.llm_api_key, settings.llm_timeout_s,
                          settings.llm_json_mode, extra_body=settings.llm_extra_body,
                          no_temperature=settings.llm_no_temperature)

        def extract(conn: psycopg.Connection, job: dict[str, Any]) -> str:
            observed = model.observed(job_observer(log_to, "extract", job, ex.key))
            status = process_extract(conn, job, observed.complete_metered, ex, settings.extract_turns)
            if status == "done" and sm is not None:  # a secret it stated may be one a summary was not told about
                with conn.transaction():
                    if not summaries.has_pending_extract(conn, job["conversation_id"], ex.key,
                                                         exclude_job_id=job["id"]):
                        summaries.schedule_stale(conn, job["conversation_id"], sm.key, priority=job["priority"])
            return status

        out["extract"] = (ex.key, extract)
        rv = reveals.generation(settings)
        if rv is not None:
            checker = ChatModel(settings.llm_url, settings.llm_model, settings.llm_api_key, settings.llm_timeout_s,
                                settings.llm_json_mode, extra_body=settings.llm_extra_body,
                                no_temperature=settings.llm_no_temperature)

            def check(conn: psycopg.Connection, job: dict[str, Any]) -> str:
                observed = checker.observed(job_observer(log_to, "reveal", job, rv.key))
                status = reveals.process(conn, job, observed.complete_metered, rv, settings.extract_turns)
                if status == "done" and sm is not None:  # a secret found out changes what a summary may say
                    with conn.transaction():
                        if not summaries.has_pending_extract(conn, job["conversation_id"], ex.key):
                            summaries.schedule_stale(conn, job["conversation_id"], sm.key, priority=job["priority"])
                return status

            out["reveal"] = (rv.key, check)
    if sm is not None:
        writer = ChatModel(settings.llm_url, settings.llm_model, settings.llm_api_key, settings.llm_timeout_s,
                           settings.llm_json_mode, extra_body=settings.llm_extra_body,
                           no_temperature=settings.llm_no_temperature)
        out["summarize"] = (sm.key, lambda conn, job: summaries.process(
            conn, job, writer.observed(job_observer(log_to, "summarize", job, sm.key)).complete_metered, sm))
    cg = canonfacts.generation(settings)
    if cg is not None:
        reader = ChatModel(settings.llm_url, settings.llm_model, settings.llm_api_key, settings.llm_timeout_s,
                           settings.llm_json_mode, extra_body=settings.llm_extra_body,
                           no_temperature=settings.llm_no_temperature)
        out["canon"] = (cg.key, lambda conn, job: canonfacts.process(
            conn, job, reader.observed(job_observer(log_to, "canon", job, cg.key)).complete_metered, cg))
    pj = projection(settings)
    if pj is not None:
        embedder = Embedder(settings.embed_url, settings.embed_model, settings.embed_api_key)
        out["embed"] = (pj.key, lambda conn, job: process_embed(
            conn, job, embedder.observed(job_observer(log_to, "embed", job, pj.key)), pj))
    return out


def lane_handlers(jobs: Handlers, lane: Lane = "all") -> Handlers:
    """Filter a unified `Handlers` dict down to one worker lane (`llm`, `embed`, or `all`)."""
    if lane == "embed":
        return {k: v for k, v in jobs.items() if k in EMBED_KINDS}
    if lane == "llm":
        return {k: v for k, v in jobs.items() if k not in EMBED_KINDS}
    return jobs


def run_once(conn: psycopg.Connection, jobs: Handlers) -> bool:
    """Process one job of a generation some handler implements. Returns False when none was ready.

    A job queued for another generation (e.g. right after the model was changed in the settings UI,
    before this worker reloaded) is never claimed by this handler; it waits for a matching one.
    """
    if not jobs:
        return False
    job = claim(conn, {kind: key for kind, (key, _) in jobs.items()})
    if job is None:
        return False
    try:
        status = jobs[job["kind"]][1](conn, job)
        finish(conn, job["id"], status, job.get("locked_at"))
    except Exception as exc:  # any job error fails that job only; it must not end the worker thread
        if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            conn.rollback()
        expected = isinstance(exc, (LLMError, psycopg.Error, ValueError, KeyError))
        status_code = exc.status if isinstance(exc, LLMError) else None
        permanent = is_permanent_http_status(status_code)
        retry_after = (
            exc.retry_after_s
            if isinstance(exc, LLMError) and status_code in RETRY_AFTER_STATUSES
            else None
        )
        if permanent:
            log.warning("job %s (%s) permanent HTTP %s -> dead: %s", job["id"], job["kind"], status_code, exc)
        elif retry_after is not None:
            log.warning("job %s (%s) HTTP %s retry_after=%.1fs (attempt %s): %s",
                        job["id"], job["kind"], status_code, retry_after, job["attempts"], exc)
        else:
            log.warning("job %s (%s) failed attempt %s: %s", job["id"], job["kind"], job["attempts"], exc,
                        exc_info=not expected)
        fail(
            conn,
            job,
            str(exc) if expected else f"{type(exc).__name__}: {exc}",
            permanent=permanent,
            retry_after_s=retry_after,
        )
    return True


def prune(conn: psycopg.Connection, trace_days: int) -> None:
    """Derived data only: finished jobs after 7 days, retrieval traces and the log of model calls (PHASE-61 S6) after
    `trace_days`, and superseded embeddings the active projection replaced (O5, ADR 0015); full-manifest host
    observations are compacted losslessly (O5, ADR 0018)."""
    conn.execute("DELETE FROM job WHERE status IN ('done', 'obsolete') AND updated_at < now() - interval '7 days'")
    conn.execute("DELETE FROM retrieval_trace WHERE created_at < now() - make_interval(days => %s)", (trace_days,))
    conn.execute("DELETE FROM model_call WHERE at < now() - make_interval(days => %s)", (trace_days,))
    if pruned := retention.prune_embeddings(conn):
        log.info("superseded embeddings pruned: %d rows", pruned)
    if compacted := retention.compact_observations(conn):
        log.info("host observations compacted: %d", compacted)


def unserved(conn: psycopg.Connection, jobs: Handlers) -> dict[str, int]:
    """Queued jobs of each kind's active generation that none of `jobs` implements, by `kind|key`.

    The sidecar activates generations from its settings, the worker builds handlers from its own. When
    their environments differ in a setting that is part of the key (audit A-03), these jobs wait forever."""
    rows = conn.execute(
        """
        SELECT j.kind, j.payload->>'generation' AS key, count(*) AS n FROM job j
        WHERE j.status = 'queued' AND j.payload->>'generation' = (
            SELECT g.key FROM projection_generation g WHERE g.kind = j.kind ORDER BY g.activated_at DESC, g.key LIMIT 1)
        GROUP BY 1, 2
        """
    ).fetchall()
    handled = {f"{kind}|{key}" for kind, (key, _) in jobs.items()}
    return {f"{r['kind']}|{r['key']}": r["n"] for r in rows if f"{r['kind']}|{r['key']}" not in handled}


def maintenance(settings: Settings, stop: threading.Event, holder: dict[str, Any]) -> None:
    """Reload settings saved from the plugin UI every 30 s; prune derived data every 10 min."""
    last_prune = 0.0
    signature = None
    seen: dict[str, int] = {}  # unserved jobs at the previous check
    warned: set[str] = set()
    while not stop.is_set():
        try:
            with psycopg.connect(settings.database_url, row_factory=dict_row, autocommit=True) as conn:
                current = effective(settings, stored(conn))
                jobs = handlers(current, log_to=current.database_url)  # every job's model calls logged (S6)
                new_signature = (tuple(sorted((k, key) for k, (key, _) in jobs.items())), current.llm_api_key,
                                 current.embed_api_key, current.llm_timeout_s)
                if new_signature != signature:
                    for gen in (extractor(current), projection(current), summaries.summarizer(current),
                                canonfacts.generation(current), reveals.generation(current)):
                        if gen is not None:
                            generations.ensure(conn, gen)  # rows reference their generation
                    holder["jobs"] = jobs
                    signature = new_signature
                    log.info("job generations now: %s", {k: key[:20] for k, (key, _) in jobs.items()}
                             or "none (no LLM/embedding configured)")
                # Twice in a row, so a settings change the worker has not reloaded yet is not reported.
                waiting = unserved(conn, jobs)
                for gen in waiting.keys() & seen.keys() - warned:
                    log.warning("%d queued %s jobs of the active generation %s match no handler of this worker:"
                                " sidecar and worker settings differ (same environment for both?)",
                                waiting[gen], *gen.split("|", 1))
                warned &= waiting.keys()
                warned |= waiting.keys() & seen.keys()
                seen = waiting
                if time.monotonic() - last_prune > 600:
                    prune(conn, settings.trace_retention_days)
                    last_prune = time.monotonic()
        except psycopg.Error as exc:
            log.warning("maintenance skipped: %s", exc)
        stop.wait(30)


def loop(settings: Settings, stop: threading.Event, holder: dict[str, Any], lane: Lane = "all") -> None:
    while not stop.is_set():
        try:
            with psycopg.connect(settings.database_url, row_factory=dict_row, autocommit=True) as conn:
                while not stop.is_set():
                    jobs = lane_handlers(holder["jobs"], lane)
                    if not jobs or not run_once(conn, jobs):
                        stop.wait(1.0)
        except psycopg.OperationalError as exc:
            log.warning("database unavailable (%s); retrying", exc)
            stop.wait(5.0)
        except Exception:  # e.g. failing to record a job failure: reconnect rather than lose this thread
            log.exception("worker loop error; reconnecting")
            stop.wait(5.0)


def wait_for_schema(database_url: str, stop: threading.Event, poll_s: float = 2.0) -> None:
    """Return once every migration this image ships is applied (or on stop). The sidecar applies them when it
    starts, and compose starts the worker next to it: jobs claimed against an older schema would fail."""
    said: list[str] | None = None
    while not stop.is_set():
        try:
            missing = migrate.pending(database_url)
        except psycopg.OperationalError as exc:  # the database is not up yet
            missing = [f"(database unavailable: {str(exc).strip()[:120]})"]
        if not missing:
            return
        if missing != said:
            log.info("waiting for the sidecar to apply migrations: %s", ", ".join(missing))
            said = missing
        stop.wait(poll_s)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    normtext.use(settings.normalizer)  # the sidecar's: their generation keys must agree (PHASE-66 part 3)
    holder: dict[str, Any] = {"jobs": {}}
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    wait_for_schema(settings.database_url, stop)
    llm_n = max(1, settings.worker_concurrency)
    embed_n = max(1, settings.worker_embed_concurrency)
    threads = [threading.Thread(target=maintenance, args=(settings, stop, holder), name="nmos-worker-maint", daemon=True)]
    threads += [threading.Thread(target=loop, args=(settings, stop, holder, "llm"),
                                 name=f"nmos-worker-llm-{i}", daemon=True) for i in range(llm_n)]
    threads += [threading.Thread(target=loop, args=(settings, stop, holder, "embed"),
                                 name=f"nmos-worker-embed-{i}", daemon=True) for i in range(embed_n)]
    for t in threads:
        t.start()
    log.info("worker started: llm_concurrency=%d embed_concurrency=%d", llm_n, embed_n)
    while not stop.is_set():
        time.sleep(0.5)
    deadline = time.monotonic() + 10.0
    for t in threads:
        t.join(timeout=max(0.0, deadline - time.monotonic()))


if __name__ == "__main__":
    main()
