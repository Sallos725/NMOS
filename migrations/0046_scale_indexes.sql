-- NMOS Phase 75 (W1-3 / W2-1): additive scale indexes for hot request-path,
-- dual-lane worker claim, memory_rev watermark, coverage and summary queries.
-- No schema changes; no CONCURRENTLY (migrations run inside a transaction in migrate.py).

CREATE INDEX IF NOT EXISTS retrieval_trace_conversation_created
    ON retrieval_trace (conversation_id, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS job_active_lookup
    ON job (status, kind, conversation_id, id)
    WHERE status IN ('queued', 'running', 'dead');

CREATE INDEX IF NOT EXISTS job_ready_by_kind
    ON job (kind, priority, id)
    WHERE status = 'queued';

CREATE INDEX IF NOT EXISTS job_conversation_finished
    ON job (conversation_id, updated_at DESC, id DESC)
    WHERE status IN ('done', 'obsolete');

CREATE INDEX IF NOT EXISTS summary_conversation_level_window
    ON summary (conversation_id, level, window_key, created_at DESC);

CREATE INDEX IF NOT EXISTS revision_embedding_projection_rev
    ON revision_embedding (projection, source_revision_id, chunk)
    INCLUDE (dim, text_end, created_at);
