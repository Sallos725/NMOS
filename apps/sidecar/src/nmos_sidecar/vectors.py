"""Phase 3 vector recall: revision chunk embeddings in pgvector, searched only within head membership.

Vectors belong to an embedding projection (D20): endpoint, model, normalizer, chunker and document
profile. Query vectors are only compared with corpus vectors of the same projection.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from . import generations, normtext
from .config import Settings
from .extraction import ELIGIBLE, REQUEUE
from .generations import Generation
from .llm import Embedder, embedded

CHUNK_CHARS = 700
# The default cap on chunks per message (`Settings.embed_max_chunks`, ADR 0062): 8 × 700 = 5,600 normalized characters,
# as since #13 (K13). Each projection carries its cap in its key (`max_chunks`), so a changed cap is a new projection
# and re-embeds; the default is unchanged, so an upgrade does not.
MAX_CHUNKS = 8
CHUNKER_VERSION = "chunk-v1"  # bump when chunks() can cut differently
# The overlap between consecutive chunks (`chunks(..., overlap=CHUNK_OVERLAP)`) of a projection under `clean-v4`
# (PHASE-66 part 3). Its cut is `chunk-v2` with `chunk_overlap` in the key, so the key says what cut the chunks and
# `process_embed` cuts as the key says; a `chunk-v1` projection (every one under `clean-v3`) cuts with none, as always.
CHUNK_OVERLAP = 100
CHUNKER_OVERLAP_VERSION = "chunk-v2"  # chunk-v1's cut with `chunk_overlap`; bump when `_overlap_start` can cut differently
OVERLAP_NORMALIZERS = frozenset({"clean-v4"})  # the normalizers whose projections cut with CHUNK_OVERLAP
DOCUMENT_PROFILE = "plain"  # documents are embedded without an instruction prefix
RECENT_PRIORITY, HISTORY_PRIORITY = 200, 950


def projection(settings: Settings) -> Generation | None:
    """The corpus embedding projection the settings describe (credentials excluded), or None when off."""
    if not (settings.embed_url and settings.embed_model):
        return None
    normalizer = normtext.active()
    cut: dict[str, Any] = ({"chunker": CHUNKER_OVERLAP_VERSION, "chunk_overlap": CHUNK_OVERLAP}
                           if normalizer in OVERLAP_NORMALIZERS else {"chunker": CHUNKER_VERSION})
    return generations.make(
        "embed", settings.embed_url, settings.embed_model, normalizer=normalizer,
        **cut, chunk_chars=CHUNK_CHARS, max_chunks=settings.embed_max_chunks,
        document_profile=DOCUMENT_PROFILE,
    )


def _overlap_start(text: str, prev_start: int, prev_end: int, overlap: int) -> int:
    """Where the chunk after [prev_start, prev_end) starts with `overlap`: `overlap` characters before `prev_end`,
    moved forward to the nearest sentence, line or word start within that stretch, and always after `prev_start`."""
    floor = prev_start + 1  # forward progress: never at or before the previous chunk's start
    back = max(floor, prev_end - overlap)
    if back >= prev_end:
        return prev_end
    window = text[back:prev_end]
    for pattern in (r"[.!?。！？…]\s+|\n", r"\s+"):  # a sentence or line start first, else a word start
        m = re.search(pattern, window)
        if m and back + m.end() < prev_end:
            return back + m.end()
    return back


def chunks(text: str, size: int = CHUNK_CHARS, limit: int = MAX_CHUNKS, overlap: int = 0) -> list[tuple[int, int]]:
    """(start, end) spans of at most `size` chars, cut at paragraph/sentence boundaries when possible; at most `limit`
    of them, from the text's start (the rest of a longer message is not embedded: K13).

    With `overlap` (opt-in, e.g. CHUNK_OVERLAP; 0 cuts exactly as `chunk-v1` always has), each chunk after the first
    starts up to `overlap` characters before the previous one ended, at a sentence or word start when one is in that
    stretch, so a fact that straddles a cut is whole in one chunk. Spans index the text given; every chunk starts and
    ends after the one before it, and the last one ends at the text's end or at the cap."""
    spans: list[tuple[int, int]] = []
    start, n = 0, len(text)
    overlap = max(0, min(int(overlap), size // 2))  # at least half of each chunk is new text
    while start < n and len(spans) < limit:
        end = min(n, start + size)
        if end < n:
            window = text[start:end]
            cut = max(window.rfind("\n"), max((m.end() for m in re.finditer(r"[.!?。！？…]\s", window)), default=-1))
            if cut > size // 3 and not (spans and start + cut <= spans[-1][1]):  # an overlapped chunk ends further
                end = start + cut
        if text[start:end].strip():
            spans.append((start, end))
        if end >= n:
            break
        start = _overlap_start(text, start, end, overlap) if overlap and spans else end
    return spans


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{v:.6g}" for v in values) + "]"


def process_embed(conn: psycopg.Connection, job: dict[str, Any], embedder: Embedder, gen: Generation) -> str:
    if job["payload"].get("generation") != gen.key:
        # claim() never hands a handler another projection's job; refuse rather than mix spaces.
        raise ValueError(f"job generation {job['payload'].get('generation')} is not handler generation {gen.key}")
    revision_id = UUID(job["payload"]["revision_id"])
    with conn.transaction():
        # the text of the projection's own normalizer (its key holds it): spans index the text they were cut from
        own = gen.spec.get("normalizer")
        row = normtext.get(conn, revision_id, own if own in normtext.CLEANERS else None)
        done = conn.execute("SELECT 1 FROM revision_embedding WHERE source_revision_id = %s AND projection = %s LIMIT 1",
                            (revision_id, gen.key)).fetchone()
    if row is None:
        return "obsolete"
    if done:
        return "done"
    text = row["clean_content"]  # spans index into the normalized text (retrieval slices the same way)
    # The projection's own cut (its key holds it, D20); a projection from before the cap was in the key cut at 8.
    # With the overlap a `chunk-v2` projection's key names (PHASE-66 part 3); none for `chunk-v1`.
    spans = chunks(text, gen.spec.get("chunk_chars", CHUNK_CHARS), gen.spec.get("max_chunks", 8),
                   overlap=int(gen.spec.get("chunk_overlap") or 0))
    if not spans:
        return "done"
    # One chunk per request: Ollama serves embeddings in order, and a large batch here would delay the
    # request-path query embedding past its timeout (measured: 582 ms behind an 8-chunk batch vs ~25 ms).
    calls = [embedded(embedder, text[s:e]) for s, e in spans]
    with conn.transaction():
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO revision_embedding (source_revision_id, projection, model, chunk, dim, text_start, text_end,"
                " embedding, usage) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector, %s) ON CONFLICT DO NOTHING",
                [(revision_id, gen.key, gen.model, i, len(v), s, e, vector_literal(v),
                  Jsonb(usage) if usage is not None else None)
                 for i, ((s, e), (v, usage)) in enumerate(zip(spans, calls))],
            )
    return "done"


def vector_candidates(conn: psycopg.Connection, head: UUID, query_vec: list[float], projection_key: str, cut: int,
                      limit: int = 50, upto: int | None = None, known_at: Any = None,
                      replies: bool = False) -> list[dict[str, Any]]:
    """Best chunk per eligible head revision by cosine similarity, most similar first. With `upto` and
    `known_at`, as of an earlier request (ADR 0027): vectors written after it are not searched (rows from
    before migration 0020 have no time and count as known).

    A chunk's span indexes the text of its projection's normalizer, and the candidate carries the active normalizer's
    text (`clean`, as lexical candidates do): a projection of another normalizer (a replay of a request served under
    it, or one naming a projection embedded since) finds nothing, so no excerpt is cut with another text's offsets
    (PHASE-66 part 3)."""
    if not same_normalizer(conn, projection_key):
        return []
    # Phase 75 W1-3: 2-stage late join — narrow 40-byte fixed-width rows through DISTINCT ON and LIMIT before
    # joining source_object, revision_text (TOASTed clean_content), and source_revision metadata for <= limit winners.
    return conn.execute(
        """
        WITH elig AS (
            SELECT am.source_revision_id AS id, am.position, am.turn
            FROM active_membership am
            JOIN source_revision sr ON sr.id = am.source_revision_id
            WHERE am.commit_id = %(head)s
              AND am.position > %(cut)s
              AND am.position <= %(upto)s
              AND sr.lifecycle = 'accepted'
              AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
              AND coalesce(sr.metadata->>'isComment', 'false') <> 'true'
              AND NOT (%(replies)s AND coalesce(sr.metadata->>'role', '') = 'user')  -- PHASE-48 D3
              AND EXISTS (SELECT 1 FROM revision_text rt
                          WHERE rt.source_revision_id = sr.id AND rt.normalizer = %(norm)s)
        ),
        best AS (
            SELECT DISTINCT ON (e.id)
                   e.id, e.position, e.turn,
                   1 - (re.embedding <=> %(q)s::vector) AS sim,
                   re.text_start, re.text_end
            FROM elig e
            JOIN revision_embedding re
              ON re.source_revision_id = e.id
             AND re.projection = %(projection)s
             AND re.dim = %(dim)s
            WHERE (%(known_at)s::timestamptz IS NULL OR re.created_at IS NULL OR re.created_at <= %(known_at)s)
            ORDER BY e.id, re.embedding <=> %(q)s::vector, re.chunk
        ),
        top AS MATERIALIZED (
            SELECT id, position, turn, sim, text_start, text_end
            FROM best
            ORDER BY sim DESC, id
            LIMIT %(limit)s
        )
        SELECT top.id, top.position, top.turn, so.host_logical_id, rt.clean_content AS clean,
               sr.metadata->>'role' AS role, sr.metadata->>'name' AS name,
               top.sim, top.text_start, top.text_end
        FROM top
        JOIN source_revision sr ON sr.id = top.id
        JOIN source_object so ON so.id = sr.source_object_id
        JOIN revision_text rt ON rt.source_revision_id = top.id AND rt.normalizer = %(norm)s
        ORDER BY top.sim DESC, top.id
        """,
        {"q": vector_literal(query_vec), "projection": projection_key, "dim": len(query_vec), "head": head, "cut": cut,
         "limit": limit, "norm": normtext.active(), "upto": 2**31 - 1 if upto is None else upto,
         "known_at": known_at, "replies": replies},
    ).fetchall()


_projection_normalizers: dict[str, str | None] = {}  # a generation's spec never changes (its key is its identity)


def same_normalizer(conn: psycopg.Connection, projection_key: str) -> bool:
    """Whether the projection's chunks were cut from the active normalizer's text. A key with no generation row, or one
    whose spec names no normalizer, says nothing against it."""
    if projection_key not in _projection_normalizers:
        row = conn.execute("SELECT spec->>'normalizer' AS n FROM projection_generation WHERE key = %s",
                           (projection_key,)).fetchone()
        if row is None:
            return True  # not cached: a row written later is read then
        _projection_normalizers[projection_key] = row["n"]
    own = _projection_normalizers[projection_key]
    return own is None or own == normtext.active()


def schedule_projection(conn: psycopg.Connection, key: str, backfill: int, conv: UUID | None = None,
                        history: bool = False) -> int:
    """Queue what the active projection is missing: the latest `backfill` eligible revisions of each chat,
    then (background priority) every older revision an earlier projection had embedded, or with
    `history` every older revision (per-chat "extract all history", D22). Idempotent."""
    with conn.transaction():
        conn.execute("UPDATE job SET status = 'obsolete', updated_at = now() WHERE kind = 'embed'"
                     " AND status = 'queued' AND payload->>'generation' IS DISTINCT FROM %s", (key,))
        return conn.execute(
            "WITH" + ELIGIBLE + """,
            revs AS (SELECT DISTINCT ON (e.conv, e.rid) e.conv, e.rid, e.position >= e.n - %(n)s AS recent
                     FROM elig e JOIN revision_text t ON t.source_revision_id = e.rid AND t.normalizer = %(norm)s
                     WHERE t.clean_chars > 0  -- nothing to embed
                     ORDER BY e.conv, e.rid, e.position DESC)
            INSERT INTO job (kind, dedupe_key, conversation_id, payload, priority)
            SELECT 'embed', 'embed:' || r.rid || ':' || %(key)s, r.conv,
                   jsonb_build_object('revision_id', r.rid::text, 'generation', %(key)s),
                   CASE WHEN r.recent THEN %(recent)s ELSE %(history)s END
            FROM revs r
            WHERE NOT EXISTS (SELECT 1 FROM revision_embedding x WHERE x.source_revision_id = r.rid
                                AND x.projection = %(key)s)
              AND (r.recent OR %(all)s OR EXISTS (SELECT 1 FROM revision_embedding x WHERE x.source_revision_id = r.rid
                                         AND x.projection <> %(key)s))
            """ + REQUEUE,
            {"conv": conv, "key": key, "n": backfill, "all": history, "recent": RECENT_PRIORITY,
             "history": HISTORY_PRIORITY, "norm": normtext.active()},
        ).rowcount


def coverage(conn: psycopg.Connection, key: str | None, conv: UUID | None = None) -> dict[UUID, dict[str, Any]]:
    """Per conversation: eligible head revisions embedded by the active projection, and how many of
    those only cover part of their normalized text (MAX_CHUNKS × CHUNK_CHARS, #13)."""
    rows = conn.execute(
        "WITH" + ELIGIBLE + """,
        revs AS (SELECT DISTINCT e.conv, e.rid FROM elig e
                 JOIN revision_text t ON t.source_revision_id = e.rid AND t.normalizer = %(norm)s
                 WHERE t.clean_chars > 0),
        emb AS (SELECT re.source_revision_id AS rid, max(re.text_end) AS covered FROM revision_embedding re
                WHERE re.projection = %(key)s AND re.source_revision_id IN (SELECT rid FROM revs)
                GROUP BY re.source_revision_id)
        SELECT r.conv,
               count(*) AS eligible,
               count(*) FILTER (WHERE emb.rid IS NOT NULL) AS embedded,
               count(*) FILTER (WHERE emb.rid IS NULL AND j.status IN ('queued', 'running')) AS pending,
               count(*) FILTER (WHERE emb.rid IS NULL AND j.status = 'dead') AS failed,
               count(*) FILTER (WHERE emb.covered < rt.clean_chars) AS partial
        FROM revs r
        LEFT JOIN emb ON emb.rid = r.rid
        LEFT JOIN revision_text rt ON rt.source_revision_id = r.rid AND rt.normalizer = %(norm)s
        LEFT JOIN job j ON j.dedupe_key = 'embed:' || r.rid || ':' || %(key)s
        GROUP BY r.conv
        """,
        {"conv": conv, "key": key or "", "norm": normtext.active()},
    ).fetchall()
    out = {}
    for r in rows:
        stats = {k: r[k] for k in ("eligible", "embedded", "pending", "failed", "partial")}
        stats["percent"] = round(100 * r["embedded"] / r["eligible"], 1) if r["eligible"] else 100.0
        stats["complete"] = r["embedded"] == r["eligible"] and r["partial"] == 0
        out[r["conv"]] = stats
    return out
