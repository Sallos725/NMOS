"""Phase 75 Scale, Speed & Resilience Engine tests (W1-3 + W2-1 + W1-2 Perf, Migration 0046)."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
import time
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
import pytest

from conftest import make_client
from memeval import StubEmbedder
from nmos_sidecar import (
    api,
    canonical,
    config,
    extraction,
    facts,
    llm,
    normtext,
    retrieval,
    vectors,
    worker,
)
from nmos_sidecar.ids import uuid7
from simchat import SimChat
from test_prefetch import Counting
from test_sidecar_integration import recall, sync


# ---------------------------------------------------------------------------
# 1. Migration 0046 index existence & idempotency
# ---------------------------------------------------------------------------

EXPECTED_0046_INDEXES = {
    "retrieval_trace_conversation_created",
    "job_active_lookup",
    "job_ready_by_kind",
    "job_conversation_finished",
    "summary_conversation_level_window",
    "revision_embedding_projection_rev",
}


def test_migration_0046_indexes_present_and_idempotent(migrated):
    """All 6 Phase 75 scale indexes exist after migration and the SQL file is idempotent & transactional."""
    sql_path = Path(__file__).resolve().parents[3] / "migrations" / "0046_scale_indexes.sql"
    sql = sql_path.read_text(encoding="utf-8")
    non_comment = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    assert "CONCURRENTLY" not in non_comment.upper()

    with psycopg.connect(migrated, row_factory=dict_row) as conn:
        rows = conn.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' AND indexname = ANY(%s)",
            (sorted(EXPECTED_0046_INDEXES),),
        ).fetchall()
        found = {r["indexname"]: r["indexdef"] for r in rows}
        assert set(found) == EXPECTED_0046_INDEXES
        assert "INCLUDE" in found["revision_embedding_projection_rev"].upper()

        # Re-executing the migration file directly inside a transaction must succeed cleanly.
        with conn.transaction():
            conn.execute(sql)


# ---------------------------------------------------------------------------
# 2. vectors.py 2-stage late join parity
# ---------------------------------------------------------------------------

def _reference_vector_candidates(
    conn: psycopg.Connection,
    head: UUID,
    query: list[float],
    projection: str,
    cut: int,
    limit: int = 50,
    upto: int | None = None,
    known_at: datetime | None = None,
    replies: bool = False,
) -> list[dict[str, Any]]:
    """Pre-Phase-75 single-stage reference query for exact parity checking."""
    rows = conn.execute(
        """
        SELECT DISTINCT ON (am.source_revision_id)
               am.source_revision_id AS id, am.position, am.turn,
               so.host_logical_id, sr.revision_hash, sr.content, sr.metadata,
               rt.clean_content AS clean, re.chunk, re.text_start, re.text_end,
               1 - (re.embedding <=> %(q)s::vector) AS similarity
        FROM active_membership am
        JOIN source_revision sr ON sr.id = am.source_revision_id
        JOIN source_object so ON so.id = sr.source_object_id
        JOIN revision_text rt ON rt.source_revision_id = sr.id AND rt.normalizer = %(norm)s
        JOIN revision_embedding re ON re.source_revision_id = sr.id
        WHERE am.commit_id = %(head)s
          AND am.position > %(cut)s
          AND (%(upto)s::int IS NULL OR am.position <= %(upto)s)
          AND sr.lifecycle = 'accepted'
          AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
          AND coalesce(sr.metadata->>'isComment', 'false') <> 'true'
          AND (NOT %(replies)s OR coalesce(sr.metadata->>'role', '') = 'char')
          AND re.projection = %(proj)s
          AND (%(at)s::timestamptz IS NULL OR re.created_at IS NULL OR re.created_at <= %(at)s)
        ORDER BY am.source_revision_id, re.embedding <=> %(q)s::vector, re.chunk
        """,
        {
            "head": head,
            "norm": normtext.active(),
            "cut": cut,
            "upto": upto,
            "q": vectors.vector_literal(query),
            "proj": projection,
            "at": known_at,
            "replies": replies,
        },
    ).fetchall()
    ordered = sorted((dict(r) for r in rows), key=lambda r: (-r["similarity"], -r["position"]))
    return ordered[:limit]


def test_vectors_two_stage_late_join_exact_parity(migrated):
    """2-stage vector_candidates() matches reference query across all filter predicates and edge cases."""
    chat = SimChat("phase75-vec-parity")
    chat.user("Before cut old harbor message.")
    chat.reply("Before cut reply.")
    chat.disable(1, "allBefore")  # cuts position <= 1
    chat.user("Disabled turn.")
    chat.disable(2, True)
    chat.reply("Comment turn.")
    chat.messages[3]["isComment"] = True
    chat.user("Hana carried the brass compass into the cellar.")
    chat.reply("Mina lit the oil lantern beside the cellar door.")
    chat.user("Hana hid the silver key inside the lighthouse.")
    chat.reply("Mina watched the storm approach the lighthouse.")
    chat.user("Tail user message accepting previous turn.")

    with make_client(migrated) as client:
        sync(client, chat)

    proj = "stub:3:v1"
    now = datetime.now(timezone.utc)
    with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
        conv = conn.execute(
            "SELECT id, head_commit_id FROM conversation WHERE host_chat_ref = %s", (chat.id,)
        ).fetchone()
        head = conv["head_commit_id"]
        revs = conn.execute(
            "SELECT am.position, am.source_revision_id AS rid, sr.metadata"
            " FROM active_membership am JOIN source_revision sr ON sr.id = am.source_revision_id"
            " WHERE am.commit_id = %s ORDER BY am.position",
            (head,),
        ).fetchall()

        vec_map = {
            0: ([1.0, 0.0, 0.0], now - timedelta(minutes=10)),
            1: ([1.0, 0.0, 0.0], now - timedelta(minutes=10)),
            2: ([1.0, 0.0, 0.0], now - timedelta(minutes=10)),
            3: ([1.0, 0.0, 0.0], now - timedelta(minutes=10)),
            4: ([0.95, 0.31, 0.0], now - timedelta(minutes=5)),
            5: ([0.80, 0.60, 0.0], now - timedelta(minutes=4)),
            6: ([0.99, 0.14, 0.0], now - timedelta(minutes=1)),  # revision_text deleted below
            7: ([0.70, 0.71, 0.0], now - timedelta(minutes=2)),
            8: ([0.50, 0.86, 0.0], now - timedelta(minutes=1)),
        }
        with conn.transaction():
            conn.execute(
                "INSERT INTO projection_generation (key, kind, model, endpoint, spec)"
                " VALUES (%s, 'embed', 'stub', 'http://stub', %s::jsonb) ON CONFLICT (key) DO NOTHING",
                (proj, psycopg.types.json.Jsonb({"normalizer": normtext.active()})),
            )
            for r in revs:
                v, ts = vec_map[r["position"]]
                conn.execute(
                    "INSERT INTO revision_embedding (source_revision_id, model, projection, chunk, text_start, text_end, dim, embedding, created_at)"
                    " VALUES (%s, 'stub', %s, 0, 0, 20, 3, %s::vector, %s)",
                    (r["rid"], proj, vectors.vector_literal(v), ts),
                )
            # Multi-chunk tie on position 5: chunk 1 identical distance -> chunk 0 must win tie-break.
            conn.execute(
                "INSERT INTO revision_embedding (source_revision_id, model, projection, chunk, text_start, text_end, dim, embedding, created_at)"
                " VALUES (%s, 'stub', %s, 1, 20, 40, 3, %s::vector, %s)",
                (revs[5]["rid"], proj, vectors.vector_literal(vec_map[5][0]), vec_map[5][1]),
            )
            # Chunk 1 on position 7 is closer than chunk 0 -> chunk 1 must win.
            conn.execute(
                "INSERT INTO revision_embedding (source_revision_id, model, projection, chunk, text_start, text_end, dim, embedding, created_at)"
                " VALUES (%s, 'stub', %s, 1, 15, 35, 3, %s::vector, %s)",
                (revs[7]["rid"], proj, vectors.vector_literal([0.92, 0.39, 0.0]), vec_map[7][1]),
            )
            # Delete revision_text for position 6 so Stage 1 EXISTS excludes it BEFORE LIMIT.
            conn.execute(
                "DELETE FROM revision_text WHERE source_revision_id = %s AND normalizer = %s",
                (revs[6]["rid"], normtext.active()),
            )

        q = [1.0, 0.0, 0.0]
        cases = [
            {"limit": 2, "upto": 7, "known_at": None, "replies": False},
            {"limit": 10, "upto": 7, "known_at": None, "replies": False},
            {"limit": 10, "upto": 7, "known_at": None, "replies": True},
            {"limit": 10, "upto": 5, "known_at": None, "replies": False},
            {"limit": 10, "upto": 7, "known_at": now - timedelta(minutes=3), "replies": False},
        ]
        for kw in cases:
            got = vectors.vector_candidates(conn, head, q, proj, cut=1, **kw)
            exp = _reference_vector_candidates(conn, head, q, proj, cut=1, **kw)
            assert [r["id"] for r in got] == [r["id"] for r in exp], f"mismatch for {kw}"
            assert [(r["position"], r["text_start"], r["text_end"]) for r in got] == [
                (r["position"], r["text_start"], r["text_end"]) for r in exp
            ]
            assert all(r["position"] != 6 for r in got)
        # Specifically verify limit=2 fills both slots despite pos 6 having highest sim (0.99) without revision_text.
        got_lim2 = vectors.vector_candidates(conn, head, q, proj, cut=1, limit=2, upto=7)
        assert [r["position"] for r in got_lim2] == [4, 7]
        assert (got_lim2[1]["text_start"], got_lim2[1]["text_end"]) == (15, 35)


# ---------------------------------------------------------------------------
# 3. facts.memory_view watermark LRU cache & cause_links turn bucketing
# ---------------------------------------------------------------------------

def _seed_extraction(conn: psycopg.Connection, rev_id: UUID, turn_hash: str, gen_key: str,
                     assertions: list[dict[str, Any]]) -> UUID:
    ext_id = uuid7()
    conn.execute(
        "INSERT INTO projection_generation (key, kind, model, endpoint, spec)"
        " VALUES (%s, 'extract', 'stub', 'http://stub', '{}'::jsonb) ON CONFLICT (key) DO NOTHING",
        (gen_key,),
    )
    conn.execute(
        "INSERT INTO extraction (id, source_revision_id, window_hash, compiler_version, model, raw, extractor_key, members, coverage)"
        " VALUES (%s, %s, %s, 'extract-v20', 'stub', '{}'::jsonb, %s, ARRAY[%s::uuid], '{}'::jsonb)",
        (ext_id, rev_id, turn_hash, gen_key, rev_id),
    )
    for a in assertions:
        conn.execute(
            "INSERT INTO assertion (extraction_id, source_revision_id, subject, subject_type, predicate,"
            " object, object_type, value, epistemic, confidence, evidence, status, source, modality)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'stated', 1.0, %s, 'valid', %s, %s)",
            (
                ext_id, rev_id, a["subject"], a.get("subject_type", "character"), a["predicate"],
                a.get("object"), a.get("object_type"), a.get("value"),
                a.get("evidence", "Mina handed Hana the brass key."),
                a.get("source", "narration"), a.get("modality", "actual"),
            ),
        )
    return ext_id


def test_memory_view_cache_hit_isolation_mvcc_and_invalidation(migrated, monkeypatch):
    """memory_view() caches cleanly, isolates caller mutations, respects MVCC, and invalidates on all writes."""
    facts.clear_memory_view_cache()
    chat = SimChat("phase75-mv-cache")
    chat.user("Hana stepped onto the pier.")
    chat.reply("Mina handed Hana the brass key.")
    chat.user("Where is the key now?")
    chat.reply("Hana tucked the brass key into her coat.")

    gen_key = "extract-test-p75"
    with make_client(migrated) as client:
        sync(client, chat)
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            conv = conn.execute(
                "SELECT id, head_commit_id FROM conversation WHERE host_chat_ref = %s", (chat.id,)
            ).fetchone()
            conv_id, head = conv["id"], conv["head_commit_id"]
            mem = conn.execute(
                "SELECT source_revision_id, turn_hash FROM active_membership WHERE commit_id = %s AND turn = 0"
                " ORDER BY position DESC LIMIT 1",
                (head,),
            ).fetchone()
            with conn.transaction():
                ext_id = _seed_extraction(conn, mem["source_revision_id"], mem["turn_hash"], gen_key, [
                    {
                        "subject": "Hana",
                        "subject_type": "character",
                        "predicate": "possesses",
                        "object": "brass key",
                        "object_type": "item",
                        "value": "carrying the brass key",
                    },
                    {
                        "subject": "Hanako",
                        "subject_type": "character",
                        "predicate": "located_in",
                        "object": "pier",
                        "object_type": "place",
                        "value": "standing on the pier",
                    },
                ])

            builds = 0
            orig_served = facts.served_assertions

            def spy_served(*args, **kwargs):
                nonlocal builds
                builds += 1
                return orig_served(*args, **kwargs)

            monkeypatch.setattr(facts, "served_assertions", spy_served)

            # 1) Cold miss -> cache populate -> warm hit.
            v1 = facts.memory_view(conn, head, gen_key)
            assert builds == 1
            assert len(v1["facts"]) == 2
            v2 = facts.memory_view(conn, head, gen_key)
            assert builds == 1, "second identical call should hit cache"
            assert v2["facts"] == v1["facts"]

            # 2) Mutation isolation: callers mutating returned lists/dicts must not corrupt cached entry.
            v2["facts"][0]["value"] = "MUTATED_BY_CALLER"
            v2["facts"].append({"mutated": True})
            v2["entities"].clear()
            v3 = facts.memory_view(conn, head, gen_key)
            assert builds == 1
            assert len(v3["facts"]) == 2
            assert v3["facts"][0]["value"] == "carrying the brass key"

            # 3) what_if bypasses cache and never pollutes it.
            v_wif = facts.memory_view(conn, head, gen_key, what_if={"add_links": [], "drop_links": []})
            assert builds == 2
            assert v_wif["facts"][0]["value"] == "carrying the brass key"
            _ = facts.memory_view(conn, head, gen_key)
            assert builds == 2

            # 4) Uncommitted transaction bypass (`has_xid`) + rollback cleanliness.
            try:
                with conn.transaction():
                    conn.execute(
                        "INSERT INTO owner_repair (id, conversation_id, kind, target)"
                        " VALUES (%s, %s, 'entity_exclude', %s::jsonb)",
                        (uuid7(), conv_id, psycopg.types.json.Jsonb({"entity_type": "character", "name": "Hana", "scope": "memory"})),
                    )
                    v_uncommitted = facts.memory_view(conn, head, gen_key)
                    assert builds == 3
                    assert len(v_uncommitted["facts"]) == 1
                    raise RuntimeError("force rollback")
            except RuntimeError:
                pass
            v_after_rb = facts.memory_view(conn, head, gen_key)
            assert len(v_after_rb["facts"]) == 2
            assert v_after_rb["facts"][0]["value"] == "carrying the brass key"

            # 5) Committed owner_repair invalidates cache; undo invalidates again.
            rid = uuid7()
            with conn.transaction():
                conn.execute(
                    "INSERT INTO owner_repair (id, conversation_id, kind, target)"
                    " VALUES (%s, %s, 'entity_exclude', %s::jsonb)",
                    (rid, conv_id, psycopg.types.json.Jsonb({"entity_type": "character", "name": "Hana", "scope": "memory"})),
                )
            v_rep = facts.memory_view(conn, head, gen_key)
            assert len(v_rep["facts"]) == 1
            builds_after_rep = builds
            with conn.transaction():
                conn.execute("UPDATE owner_repair SET removed_at = now() WHERE id = %s", (rid,))
            v_undo = facts.memory_view(conn, head, gen_key)
            assert builds == builds_after_rep + 1
            assert len(v_undo["facts"]) == 2

            # 6) Committed entity_link invalidates cache.
            lid = uuid7()
            builds_before_link = builds
            with conn.transaction():
                conn.execute(
                    "INSERT INTO entity_link (id, conversation_id, entity_type, name, same_as)"
                    " VALUES (%s, %s, 'character', 'Hanako', 'Hana')",
                    (lid, conv_id),
                )
            v_link = facts.memory_view(conn, head, gen_key)
            assert builds == builds_before_link + 1
            assert v_link["resolution"].key("character", "Hana") == v_link["resolution"].key("character", "Hanako")
            with conn.transaction():
                conn.execute("UPDATE entity_link SET removed_at = now() WHERE id = %s", (lid,))

            # 7) Append fast-path updates worldline_append/head tail -> invalidates cache.
            _ = facts.memory_view(conn, head, gen_key)
            builds_before_append = builds
            chat.user("A new user line appended.")
            sync(client, chat)
            _ = facts.memory_view(conn, head, gen_key)
            assert builds == builds_before_append + 1

            # 8) extraction.discarded_at invalidates cache.
            builds_before_discard = builds
            with conn.transaction():
                conn.execute("UPDATE extraction SET discarded_at = now() WHERE id = %s", (ext_id,))
            v_disc = facts.memory_view(conn, head, gen_key)
            assert builds == builds_before_discard + 1
            assert len(v_disc["facts"]) == 0

            # 9) normtext.active() change invalidates cache.
            with conn.transaction():
                conn.execute("UPDATE extraction SET discarded_at = NULL WHERE id = %s", (ext_id,))
            _ = facts.memory_view(conn, head, gen_key)
            builds_before_norm = builds
            monkeypatch.setattr(normtext, "active", lambda: "clean-v4-test-override")
            _ = facts.memory_view(conn, head, gen_key)
            assert builds == builds_before_norm + 1

            # 10) clear_memory_view_cache() invalidates cache.
            builds_before_clear = builds
            facts.clear_memory_view_cache()
            _ = facts.memory_view(conn, head, gen_key)
            assert builds == builds_before_clear + 1


def _reference_cause_links(rows: list[dict[str, Any]], events: list[dict[str, Any]], r=None) -> None:
    """Pre-Phase-75 O(R * E) reference cause_links for exact equivalence checks."""
    for row in rows:
        because = row.get("because")
        if not because:
            continue
        who = {facts._subject(row, r)} | ({facts._object(row, r)} if row.get("object") else set())
        names = set(row.get("names") or [row["subject"], row.get("object") or ""])
        scored = []
        for e in events:
            if e["position"] > row["position"] or facts._unit(row) - facts._unit(e) > facts.CAUSE_TURNS:
                continue
            around = {facts._subject(e, r)} | {
                (r.key(p["type"], p["name"]) if r else facts._norm(p["name"]))
                for p in e.get("participants") or ()
            }
            if not (who & around):
                continue
            drop = names | set(e.get("names") or [e["subject"]])
            grams = facts._grams(facts._unnamed(because, drop))
            named = facts._grams(facts._unnamed(e.get("value") or "", drop))
            scored.append((len(grams & named) / max(1, min(len(grams), len(named))), e))
        scored.sort(key=lambda x: (-x[0], -x[1]["position"]))
        if scored and scored[0][0] >= facts.CAUSE_MIN and (
            len(scored) == 1 or scored[0][0] - scored[1][0] >= facts.CAUSE_MARGIN
        ):
            e = scored[0][1]
            row["cause_event"] = {"turn": e.get("turn"), "position": e["position"], "text": facts.fact_text(e)}


def test_cause_links_turn_bucketing_exact_parity():
    """Optimized cause_links() matches O(R*E) reference across monotonic, non-monotonic, and turn=None cases."""
    events = [
        {"subject": "Hana", "subject_type": "character", "predicate": "event", "position": 10, "turn": 5,
         "value": "the lighthouse bridge collapsed into the bay during the storm",
         "participants": [{"type": "character", "name": "Mina"}]},
        {"subject": "Hana", "subject_type": "character", "predicate": "event", "position": 2, "turn": 1,
         "value": "dropped the brass lantern down the stone cellar stairs"},
        # Non-monotonic position vs turn!
        {"subject": "Mina", "subject_type": "character", "predicate": "event", "position": 6, "turn": 2,
         "value": "locked the iron gate after hearing strange footsteps outside"},
        # turn=None event (negative unit = -1 - position)!
        {"subject": "Hana", "subject_type": "character", "predicate": "event", "position": 0, "turn": None,
         "value": "promised never to return to the abandoned harbor tower"},
        # Distant turn outside CAUSE_TURNS window.
        {"subject": "Hana", "subject_type": "character", "predicate": "event", "position": 1, "turn": 0,
         "value": "the lighthouse bridge collapsed into the bay during the storm"},
    ]
    base_rows = [
        {"subject": "Hana", "subject_type": "character", "predicate": "emotional_state", "position": 12, "turn": 6,
         "value": "anxious", "because": "the lighthouse bridge collapsed into the bay during the storm"},
        {"subject": "Mina", "subject_type": "character", "predicate": "emotional_state", "position": 11, "turn": 5,
         "value": "relieved", "because": "the lighthouse bridge collapsed into the bay during the storm"},
        {"subject": "Mina", "subject_type": "character", "predicate": "located_in", "position": 8, "turn": 3,
         "value": "inside", "because": "locked the iron gate after hearing strange footsteps outside"},
        {"subject": "Hana", "subject_type": "character", "predicate": "emotional_state", "position": 1, "turn": None,
         "value": "uneasy", "because": "promised never to return to the abandoned harbor tower"},
        {"subject": "Hana", "subject_type": "character", "predicate": "possesses", "position": 9, "turn": 4,
         "value": "key", "because": None},
    ]
    rows_opt = copy.deepcopy(base_rows)
    rows_ref = copy.deepcopy(base_rows)
    facts.cause_links(rows_opt, events)
    _reference_cause_links(rows_ref, events)
    assert rows_opt == rows_ref
    assert rows_opt[0].get("cause_event") is not None
    assert rows_opt[1].get("cause_event") is not None  # matched via participant Mina!
    assert rows_opt[2].get("cause_event") is not None
    assert rows_opt[3].get("cause_event") is not None  # turn=None matched!
    assert rows_opt[4].get("cause_event") is None


# ---------------------------------------------------------------------------
# 4. Worker LLM vs Embed lanes & Smart 4xx/429 Backoff
# ---------------------------------------------------------------------------

def test_parse_retry_after_and_permanent_status_classification():
    """RFC 9110 Retry-After parser and 4xx permanent vs transient classification."""
    now_dt = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)
    now_ts = now_dt.timestamp()
    # Delay-seconds & clamping [1.0, 600.0]
    assert llm.parse_retry_after({"Retry-After": "42"}, now=now_ts) == 42.0
    assert llm.parse_retry_after({"retry-after": "0"}, now=now_ts) == 1.0
    assert llm.parse_retry_after({"Retry-After": "9999"}, now=now_ts) == 600.0
    # retry-after-ms fallback
    assert llm.parse_retry_after({"retry-after-ms": "2500"}, now=now_ts) == 2.5
    assert llm.parse_retry_after({"retry-after-ms": "100"}, now=now_ts) == 1.0
    # RFC 9110 HTTP-date (future clamps to [1, 600]; past returns None -> exponential backoff)
    future = format_datetime(now_dt + timedelta(seconds=75), usegmt=True)
    assert llm.parse_retry_after({"Retry-After": future}, now=now_ts) == pytest.approx(75.0, abs=0.5)
    past = format_datetime(now_dt - timedelta(seconds=30), usegmt=True)
    assert llm.parse_retry_after({"Retry-After": past}, now=now_ts) is None
    # Malformed / missing
    assert llm.parse_retry_after({}, now=now_ts) is None
    assert llm.parse_retry_after({"Retry-After": "not-a-date"}, now=now_ts) is None

    # Permanent vs transient HTTP status classification
    for code in (400, 401, 403, 404, 422):
        assert extraction.is_permanent_http_status(code) is True
    for code in (408, 425, 429, 500, 502, 503, 504, None):
        assert extraction.is_permanent_http_status(code) is False

    # Backoff calculation honors clamped retry_after_s when passed, else exponential backoff
    assert extraction.backoff_seconds(1, retry_after_s=45.0) == 45.0
    assert extraction.backoff_seconds(1, retry_after_s=0.1) == 1.0
    assert extraction.backoff_seconds(1, retry_after_s=9999.0) == 600.0
    assert extraction.backoff_seconds(2, retry_after_s=None) == 60.0
    assert extraction.RETRY_AFTER_STATUSES == frozenset({429, 503})


def test_worker_lane_separation_and_4xx_429_transitions(migrated):
    """LLM and Embed lanes are disjoint, do not starve each other, and handle permanent 4xx / 429 Retry-After."""
    settings = config.Settings(database_url=migrated, llm_url="http://llm.local/v1", llm_model="fake-llm",
                               embed_url="http://embed.local/v1", embed_model="fake-embed")
    all_h = worker.handlers(settings)
    llm_h = worker.lane_handlers(all_h, "llm")
    emb_h = worker.lane_handlers(all_h, "embed")
    assert set(emb_h) == {"embed"}
    assert set(llm_h).isdisjoint(set(emb_h))
    assert set(llm_h) | set(emb_h) == set(all_h)

    chat = SimChat("phase75-lanes")
    chat.user("Hana stepped outside.")
    chat.reply("Mina followed her.")
    with make_client(migrated) as client:
        sync(client, chat)
        health = client.get("/v1/health").json()
        assert health["features"]["delta_sync"] is True
        assert health["worker"]["llm_concurrency"] == config.Settings().worker_concurrency
        assert health["worker"]["embed_concurrency"] == 1

        # Default /v1/worker/status keeps legacy shape; ?lanes=1 adds per-lane breakdown.
        ws_default = client.get("/v1/worker/status").json()
        assert "lanes" not in ws_default
        ws_lanes = client.get("/v1/worker/status?lanes=1").json()
        assert "lanes" in ws_lanes and "llm" in ws_lanes["lanes"] and "embed" in ws_lanes["lanes"]

    with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
        conv_id = conn.execute(
            "SELECT id FROM conversation WHERE host_chat_ref = %s", (chat.id,)
        ).fetchone()["id"]
        with conn.transaction():
            # Insert a stale running extract job (simulating slow LLM) and a queued embed job.
            ext_job = conn.execute(
                "INSERT INTO job (kind, conversation_id, payload, dedupe_key, status, locked_at, priority)"
                " VALUES ('extract', %s, %s::jsonb, 'p75:slow-extract', 'running', now() - interval '20 minutes', 1)"
                " RETURNING id",
                (conv_id, psycopg.types.json.Jsonb({"generation": "ext-gen"})),
            ).fetchone()["id"]
            emb_job = conn.execute(
                "INSERT INTO job (kind, conversation_id, payload, dedupe_key, status, priority)"
                " VALUES ('embed', %s, %s::jsonb, 'p75:fast-embed', 'queued', 5)"
                " RETURNING id",
                (conv_id, psycopg.types.json.Jsonb({"generation": "emb-gen"})),
            ).fetchone()["id"]

        # 1) Embed lane claims embed job immediately without reclaiming stale extract job or blocking on extract.
        ran_embed: list[int] = []
        assert worker.run_once(conn, {"embed": ("emb-gen", lambda _c, j: ran_embed.append(j["id"]) or "done")}) is True
        assert ran_embed == [emb_job]
        ext_state = conn.execute("SELECT status, locked_at FROM job WHERE id = %s", (ext_job,)).fetchone()
        assert ext_state["status"] == "running" and ext_state["locked_at"] is not None

        # 2) Permanent 4xx (401) fails immediately to 'dead' on attempt 1, revivable via retry_failed.
        with conn.transaction():
            j401 = conn.execute(
                "INSERT INTO job (kind, conversation_id, payload, dedupe_key, status, priority)"
                " VALUES ('extract', %s, %s::jsonb, 'p75:perm-401', 'queued', 1) RETURNING id",
                (conv_id, psycopg.types.json.Jsonb({"generation": "ext-gen"})),
            ).fetchone()["id"]
            conn.execute("UPDATE job SET status = 'done' WHERE id = %s", (ext_job,))

        def fail_401(_c, _j):
            raise llm.LLMError("unauthorized", status=401)

        assert worker.run_once(conn, {"extract": ("ext-gen", fail_401)}) is True
        r401 = conn.execute("SELECT status, attempts, last_error FROM job WHERE id = %s", (j401,)).fetchone()
        assert r401["status"] == "dead" and r401["attempts"] == 1
        assert "unauthorized" in (r401["last_error"] or "")

        # Revivable via revive_failed (panel's "retry failed")!
        revived = extraction.revive_failed(conn, "extract", "ext-gen", conv_id)
        assert revived == 1
        assert conn.execute("SELECT status FROM job WHERE id = %s", (j401,)).fetchone()["status"] == "queued"

        # 3) Transient 429 with Retry-After=120 stays 'queued' and schedules run_after ~120s out.
        def fail_429(_c, _j):
            raise llm.LLMError("rate limited", status=429, retry_after_s=120.0)

        assert worker.run_once(conn, {"extract": ("ext-gen", fail_429)}) is True
        r429 = conn.execute(
            "SELECT status, attempts, extract(epoch from (run_after - updated_at)) AS delay_s FROM job WHERE id = %s",
            (j401,),
        ).fetchone()
        assert r429["status"] == "queued" and r429["attempts"] == 1
        assert r429["delay_s"] == pytest.approx(120.0, abs=1.0)


# ---------------------------------------------------------------------------
# 5. Suffix-Delta Sync, Midstate LRU, Delta Prefetch & memory_rev (K59)
# ---------------------------------------------------------------------------

def test_canonical_manifest_midstate_bit_identical():
    """Incremental open-prefix SHA-256 midstate produces 100% bit-identical manifest_hash values."""
    keys = [
        ("m0", "h" * 64),
        ("m\"quoted\\id", "a" * 64),
        ("한글-id-2", "b" * 64),
        ("m3", "c" * 64),
        ("m4", "d" * 64),
    ]
    h0, st0 = canonical.open_manifest_midstate(keys[:2])
    assert h0 == canonical.manifest_hash(keys[:2])
    h1, st1 = canonical.extend_manifest_hash(st0, 2, keys[2:4])
    assert h1 == canonical.manifest_hash(keys[:4])
    h2, _st2 = canonical.extend_manifest_hash(st1, 4, keys[4:])
    assert h2 == canonical.manifest_hash(keys)
    # Empty prefix extension
    he, ste = canonical.open_manifest_midstate([])
    assert he == canonical.manifest_hash([])
    hf, _ = canonical.extend_manifest_hash(ste, 0, keys)
    assert hf == canonical.manifest_hash(keys)


def _delta_sync(client, chat: SimChat, base_hash: str, base_commit: str | None,
                base_length: int, delta_start: int, delta_messages: list[dict[str, Any]],
                trigger: str = "request") -> dict[str, Any]:
    req = {
        "host": "pocketrisu",
        "chat_id": chat.id,
        "hash_version": 1,
        "base_manifest_hash": base_hash,
        "base_commit_id": base_commit,
        "base_length": base_length,
        "delta_start": delta_start,
        "delta_messages": delta_messages,
        "trigger": trigger,
    }
    r = client.post("/v1/sync/reconcile", json=req)
    assert r.status_code == 200, r.text
    res = r.json()
    if res["status"] == "needs_bodies":
        bodies = chat.bodies(res["needed_bodies"])
        rb = client.post("/v1/sync/bodies", json={
            "host": "pocketrisu",
            "chat_id": chat.id,
            "bodies": bodies,
            "then_reconcile": req,
        })
        assert rb.status_code == 200, rb.text
        body_res = rb.json()
        assert body_res["ok"] is True
        return body_res["reconcile"]
    return res


def test_suffix_delta_sync_lifecycle_and_validation(migrated):
    """Suffix-Delta covers noop, warm/cold pure append, H14 tail truncate, K3 tail edit, mismatch, and 422."""
    chat = SimChat("phase75-delta")
    chat.user("Turn 0 user message.")
    chat.reply("Turn 0 assistant reply.")
    chat.user("Turn 1 user message.")
    chat.reply("Turn 1 assistant reply.")

    with make_client(migrated) as client:
        # 1) Initial full sync returns head_length and memory_rev.
        full0 = sync(client, chat)
        assert full0["status"] == "applied"
        assert full0["head_length"] == 4
        assert isinstance(full0["memory_rev"], str) and len(full0["memory_rev"]) == 32
        base_hash = full0["manifest_hash"]
        base_commit = full0["active_commit"]

        # 2) Delta Noop
        noop = _delta_sync(client, chat, base_hash, base_commit, 4, 4, [])
        assert noop["status"] == "noop"
        assert noop["head_length"] == 4
        assert noop["manifest_hash"] == base_hash
        assert noop["memory_rev"] == full0["memory_rev"]

        # 3) Delta Pure Append (warm midstate LRU)
        chat.user("Turn 2 user message.")
        chat.reply("Turn 2 assistant reply.")
        full_msgs = chat.manifest()["messages"]
        app1 = _delta_sync(client, chat, base_hash, base_commit, 4, 4, full_msgs[4:])
        assert app1["status"] == "applied"
        assert app1["commit_reason"] is None
        assert app1["head_length"] == 6
        expected_hash_6 = canonical.manifest_hash([(m["host_logical_id"], m["revision_hash"]) for m in full_msgs])
        assert app1["manifest_hash"] == expected_hash_6
        assert app1["memory_rev"] != full0["memory_rev"]

        # 4) Delta Pure Append (cold midstate LRU cleared -> DB head_keys fallback)
        with canonical._MIDSTATE_LOCK:
            canonical._MIDSTATE_CACHE.clear()
        chat.user("Turn 3 user message.")
        full_msgs = chat.manifest()["messages"]
        app2 = _delta_sync(client, chat, app1["manifest_hash"], app1["active_commit"], 6, 6, full_msgs[6:])
        assert app2["status"] == "applied"
        assert app2["commit_reason"] is None
        assert app2["head_length"] == 7
        expected_hash_7 = canonical.manifest_hash([(m["host_logical_id"], m["revision_hash"]) for m in full_msgs])
        assert app2["manifest_hash"] == expected_hash_7

        # 5) Delta K3 tail edit / reroll (delta_start = 6)
        chat.edit(6, "Turn 3 user message EDITED.")
        full_msgs = chat.manifest()["messages"]
        edit1 = _delta_sync(client, chat, app2["manifest_hash"], app2["active_commit"], 7, 6, full_msgs[6:])
        assert edit1["status"] == "applied"
        assert edit1["head_length"] == 7
        assert edit1["manifest_hash"] == canonical.manifest_hash(
            [(m["host_logical_id"], m["revision_hash"]) for m in full_msgs]
        )

        # 6) Delta H14 tail truncation (delete last 2 messages: delta_start=5, delta_messages=[])
        del chat.messages[5:]
        full_msgs = chat.manifest()["messages"]
        trunc1 = _delta_sync(client, chat, edit1["manifest_hash"], edit1["active_commit"], 7, 5, [])
        assert trunc1["status"] == "applied"
        assert trunc1["head_length"] == 5
        assert trunc1["manifest_hash"] == canonical.manifest_hash(
            [(m["host_logical_id"], m["revision_hash"]) for m in full_msgs]
        )
        # Verify full-manifest noop matches server state bit-for-bit!
        verify_full = sync(client, chat)
        assert verify_full["status"] == "noop"
        assert verify_full["manifest_hash"] == trunc1["manifest_hash"]

        # 7) Base mismatch -> need_full_manifest (mutates nothing)
        mismatch = client.post("/v1/sync/reconcile", json={
            "host": "pocketrisu",
            "chat_id": chat.id,
            "base_manifest_hash": "0" * 64,
            "base_length": 5,
            "delta_start": 5,
            "delta_messages": [],
        })
        assert mismatch.status_code == 200
        mm = mismatch.json()
        assert mm["status"] == "need_full_manifest"
        assert mm["head_length"] == 5
        assert mm["manifest_hash"] == trunc1["manifest_hash"]

        # 8) HTTP 422 validation on malformed / mixed payloads
        bad_payloads = [
            # Both full and delta
            {
                "host": "pocketrisu", "chat_id": chat.id,
                "messages": [], "delta_messages": [],
                "base_manifest_hash": trunc1["manifest_hash"], "base_length": 5, "delta_start": 5,
            },
            # Neither
            {"host": "pocketrisu", "chat_id": chat.id},
            # Missing base_length
            {
                "host": "pocketrisu", "chat_id": chat.id,
                "delta_messages": [], "base_manifest_hash": trunc1["manifest_hash"], "delta_start": 5,
            },
            # delta_start > base_length
            {
                "host": "pocketrisu", "chat_id": chat.id,
                "delta_messages": [], "base_manifest_hash": trunc1["manifest_hash"],
                "base_length": 5, "delta_start": 6,
            },
        ]
        for bp in bad_payloads:
            r_bad = client.post("/v1/sync/reconcile", json=bp)
            assert r_bad.status_code == 422, f"expected 422 for {bp}, got {r_bad.status_code}"


def test_delta_prefetch_sem_query_uses_db_previous_reply(migrated):
    """Delta bodies & delta noop reconcile prefetch short user messages with previous char reply from DB."""
    emb = Counting()

    chat = SimChat("phase75-delta-prefetch")
    chat.user("Tell me about the brass key.")
    chat.reply("The brass key unlocks the lighthouse attic at midnight.")

    with make_client(migrated, embedder=emb, embed_url="http://embed.local/v1",
                     embed_model="stub", packet_policy="packet-v20") as client:
        res0 = sync(client, chat)
        emb.texts.clear()

        # Short user message appended via delta -> bodies prefetch must pull previous char reply from DB!
        chat.user("Really?")
        res1 = _delta_sync(client, chat, res0["manifest_hash"], res0["active_commit"], 2, 2, chat.manifest()["messages"][2:])
        assert res1["status"] == "applied"
        assert emb.wait_calls(1)
        assert "Really?" in emb.texts[-1]
        assert "lighthouse attic" in emb.texts[-1]

        # Consume prefetched entry via real /v1/retrieve (must take prefetched with 0 extra embed calls!),
        # then delta noop reconcile re-prefetches with DB previous char reply.
        recall(client, chat, "Really?", previous_ai="The brass key unlocks the lighthouse attic at midnight.")
        assert len(emb.texts) == 1
        noop = _delta_sync(client, chat, res1["manifest_hash"], res1["active_commit"], 3, 3, [])
        assert noop["status"] == "noop"
        assert emb.wait_calls(2)
        assert "Really?" in emb.texts[-1]
        assert "lighthouse attic" in emb.texts[-1]


def test_memory_rev_endpoint_and_k59_invalidation_sources(migrated):
    """memory_rev is returned by all sync/retrieve/output/coverage/memory-rev routes and bumps on every mutation."""
    chat = SimChat("phase75-memrev")
    chat.user("Hana enters the workshop.")
    chat.reply("Mina greets her warmly.")
    src_chat = SimChat("phase75-memrev-src")
    src_chat.user("Earlier adventure.")
    src_chat.reply("Earlier ending.")

    with make_client(migrated) as client:
        r0 = sync(client, chat)
        conv_id = r0["conversation_id"]
        src_r = sync(client, src_chat)
        src_conv_id = src_r["conversation_id"]

        # 1) GET /v1/conversations/{id}/memory-rev (200) and unknown UUID (404)
        mr0 = client.get(f"/v1/conversations/{conv_id}/memory-rev")
        assert mr0.status_code == 200
        rev0 = mr0.json()["memory_rev"]
        assert rev0 == r0["memory_rev"]
        assert client.get(f"/v1/conversations/{uuid7()}/memory-rev").status_code == 404

        # 2) /v1/retrieve, /v1/output, and /coverage all report consistent memory_rev
        ret = recall(client, chat, "Where is Hana?")
        assert ret["freshness"] == "fresh"
        assert ret["memory_rev"] == rev0

        cov = client.get(f"/v1/conversations/{conv_id}/coverage")
        assert cov.status_code == 200
        assert cov.json()["memory_rev"] == rev0

        last_m = chat.manifest()["messages"][-1]
        out = client.post("/v1/output", json={
            "host": "pocketrisu",
            "chat_id": chat.id,
            "host_logical_id": last_m["host_logical_id"],
            "revision_hash": last_m["revision_hash"],
            "generation_id": "gen-1",
            "content": "Mina greets her warmly.",
        })
        assert out.status_code == 202
        assert out.json()["memory_rev"] == rev0

        # 3) owner_repair add & undo bump memory_rev
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            rid = uuid7()
            with conn.transaction():
                conn.execute(
                    "INSERT INTO owner_repair (id, conversation_id, kind, target)"
                    " VALUES (%s, %s, 'entity_exclude', %s::jsonb)",
                    (rid, conv_id, psycopg.types.json.Jsonb({"entity_type": "character", "name": "Hana", "scope": "cast"})),
                )
        rev1 = client.get(f"/v1/conversations/{conv_id}/memory-rev").json()["memory_rev"]
        assert rev1 != rev0

        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            with conn.transaction():
                conn.execute("UPDATE owner_repair SET removed_at = now() WHERE id = %s", (rid,))
        rev2 = client.get(f"/v1/conversations/{conv_id}/memory-rev").json()["memory_rev"]
        assert rev2 != rev1

        # 4) entity_link add bumps memory_rev
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            with conn.transaction():
                conn.execute(
                    "INSERT INTO entity_link (id, conversation_id, entity_type, name, same_as)"
                    " VALUES (%s, %s, 'character', 'Hana', 'Hanako')",
                    (uuid7(), conv_id),
                )
        rev3 = client.get(f"/v1/conversations/{conv_id}/memory-rev").json()["memory_rev"]
        assert rev3 != rev2

        # 5) conversation_carry link bumps memory_rev
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            with conn.transaction():
                conn.execute(
                    "INSERT INTO conversation_carry (id, source_conversation_id, target_conversation_id, mode,"
                    " cutoff_commit_id, cutoff_position, snapshot)"
                    " VALUES (%s, %s, %s, 'continue', %s, 1, '{}'::jsonb)",
                    (uuid7(), src_conv_id, conv_id, src_r["active_commit"]),
                )
        rev4 = client.get(f"/v1/conversations/{conv_id}/memory-rev").json()["memory_rev"]
        assert rev4 != rev3

        # 6) Finished job ('done') bumps memory_rev
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            with conn.transaction():
                conn.execute(
                    "INSERT INTO job (kind, conversation_id, payload, dedupe_key, status)"
                    " VALUES ('extract', %s, '{}'::jsonb, 'p75:done-job', 'done')",
                    (conv_id,),
                )
        rev5 = client.get(f"/v1/conversations/{conv_id}/memory-rev").json()["memory_rev"]
        assert rev5 != rev4

        # 7) Config change via PUT /v1/config (RuntimeSnapshot.config_rev) bumps memory_rev
        put_cfg = client.put("/v1/config", json={"facts_limit": 25})
        assert put_cfg.status_code == 200, put_cfg.text
        rev6 = client.get(f"/v1/conversations/{conv_id}/memory-rev").json()["memory_rev"]
        assert rev6 != rev5


def test_vector_candidates_tied_sim_order_is_deterministic(migrated):
    """2-stage vector late join breaks equal-similarity ties deterministically by `id` regardless of PG join plan."""
    from test_generations import EMB
    from test_vectors import FakeEmbedder, drain_embeddings

    chat = SimChat()
    for i in range(16):
        chat.user(f"Neutral turn {i}.")
        chat.reply(f"Neutral reply {i}.")
    chat.user("Final prompt.")

    emb = FakeEmbedder()
    with make_client(migrated, embedder=emb, **EMB) as client:
        sync(client, chat)
        drain_embeddings(migrated)
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            head = conn.execute("SELECT head_commit_id FROM conversation").fetchone()["head_commit_id"]
            proj = conn.execute("SELECT key FROM projection_generation WHERE kind = 'embed'").fetchone()["key"]
            qvec = emb.embed(["garden"], 1)[0]
            rows_default = vectors.vector_candidates(conn, head, qvec, proj, -1, limit=20)
            assert len(rows_default) == 20
            # Verify tied-sim rows are strictly ordered by `id` ascending
            tied = [r for r in rows_default if r["sim"] == rows_default[0]["sim"]]
            assert len(tied) >= 10
            assert [r["id"] for r in tied] == sorted(r["id"] for r in tied)
            # Force alternate join plan (disable hashjoin) and verify bit-identical ordering
            conn.execute("SET enable_hashjoin = off")
            try:
                rows_alt = vectors.vector_candidates(conn, head, qvec, proj, -1, limit=20)
            finally:
                conn.execute("SET enable_hashjoin = on")
            assert [r["id"] for r in rows_alt] == [r["id"] for r in rows_default]

