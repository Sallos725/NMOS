"""Phase 73 Wave 0 regression, concurrency, pooling, recall, UX and security tests (W0-1 through W0-5)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from uuid import UUID
import zipfile

import psycopg
from psycopg.rows import dict_row
import pytest

from conftest import make_client
from memeval import StubEmbedder
from nmos_sidecar import (
    api,
    archive,
    calls,
    coverage,
    db,
    facts,
    llm,
    quotes,
    rerank,
    retrieval,
    summaries,
    views,
)
from nmos_sidecar.entities import Resolution
from nmos_sidecar.rerank import Reranker
from simchat import SimChat
from test_packet_ledger import settings_for, story
from test_prefetch import Counting
from test_sidecar_integration import recall, sync


# ---------------------------------------------------------------------------
# W0-1: coverage.read() & trim_old_turns duplicate memory_view elimination
# ---------------------------------------------------------------------------

def test_w01_coverage_read_skips_story_and_uses_held_cache(migrated, monkeypatch):
    """coverage.read() never builds <Story> and reuses summaries._HELD_CACHE across repeated calls."""
    with summaries._HELD_LOCK:
        summaries._HELD_CACHE.clear()
    monkeypatch.setattr(summaries, "WINDOW", 2)
    monkeypatch.setattr(summaries, "LAG", 1)
    chat = SimChat("phase73-w01-cov")
    for i in range(6):
        chat.user(f"Hana walks near pier {i}.")
        chat.reply(f"Mina responds about pier {i}.")
    with make_client(migrated, llm_url="http://llm.local/v1", llm_model="fake-llm") as client:
        sync(client, chat)
        with psycopg.connect(migrated, row_factory=dict_row) as conn:
            conv = conn.execute("SELECT id, head_commit_id FROM conversation WHERE host_chat_ref = %s",
                                (chat.id,)).fetchone()
            sm = summaries.summarizer(api.Settings(
                database_url=migrated, llm_url="http://llm.local/v1", llm_model="fake-llm"))
            assert sm is not None
            windows = summaries.windows(conn, conv["head_commit_id"])
            assert windows
            w = windows[0]
            assert summaries._insert(conn, conv["id"], sm, "scene", w.key, list(w.members),
                                     w.first_turn, w.last_turn, "Hana walked by the pier.",
                                     "Hana walked by the pier.", None, None)
            conn.commit()

            # 1) coverage.read() must NEVER invoke summaries._story()
            monkeypatch.setattr(summaries, "_story", lambda *_a, **_k: (_ for _ in ()).throw(
                AssertionError("_story() must not be called by coverage.read()")))

            held_calls = 0
            orig_held = summaries._ORIG_HELD

            def spy_held(*args, **kwargs):
                nonlocal held_calls
                held_calls += 1
                return orig_held(*args, **kwargs)

            monkeypatch.setattr(summaries, "_ORIG_HELD", spy_held)
            monkeypatch.setattr(summaries, "held", spy_held)

            served = frozenset(range(w.first_turn, w.last_turn + 1))
            secrets = [{"id": 1, "turn": 100, "text": "unrelated distant secret", "holders": ["Hana"], "open": ["Mina"]}]
            r1 = coverage.read(conn, conv["id"], conv["head_commit_id"], sm.key, secrets=secrets, served=served)
            r2 = coverage.read(conn, conv["id"], conv["head_commit_id"], sm.key, secrets=secrets, served=served)
            assert r1 == r2 and w.first_turn in r1.covered_turns
            assert held_calls == 1, f"expected 1 held() call (cached on 2nd), got {held_calls}"

            # Changing secrets invalidates the cache key.
            secrets2 = [*secrets, {"id": 2, "turn": w.first_turn, "text": "Hana walked by the pier.",
                                   "holders": ["Hana"], "open": ["Mina"]}]
            r3 = coverage.read(conn, conv["id"], conv["head_commit_id"], sm.key, secrets=secrets2, served=served)
            assert held_calls == 2, f"expected cache invalidation on secret change, got {held_calls}"
            assert w.first_turn not in r3.covered_turns  # leaked summary -> held, turns not covered

            # Changing subject/predicate on a valueless secret also invalidates _secrets_fp.
            v_a = [{"id": 3, "turn": 1, "subject": "Hana", "predicate": "possesses",
                    "text": "Hana possesses key", "holders": ["Hana"], "open": ["Mina"]}]
            v_b = [{**v_a[0], "predicate": "located_in"}]
            v_c = [{**v_a[0], "subject": "Sora"}]
            assert summaries._secrets_fp(v_a, frozenset()) != summaries._secrets_fp(v_b, frozenset())
            assert summaries._secrets_fp(v_a, frozenset()) != summaries._secrets_fp(v_c, frozenset())


def test_w01_trim_old_turns_calls_memory_view_once_including_empty_retry(migrated, monkeypatch):
    """trim_old_turns=True computes memory_view once per /v1/retrieve (including empty-packet retry)."""
    calls_count = 0
    orig_mv = retrieval.memory_view

    def spy_mv(*args, **kwargs):
        nonlocal calls_count
        calls_count += 1
        return orig_mv(*args, **kwargs)

    monkeypatch.setattr(retrieval, "memory_view", spy_mv)

    chat = SimChat("phase73-w01-trim")
    for i in range(4):
        chat.user(f"Hana visits harbor {i}.")
        chat.reply(f"Mina replies at harbor {i}.")
    with make_client(migrated, **settings_for("full")) as client:
        sync(client, chat)
        calls_count = 0
        # trim_old_turns=True with all messages in_context (produces empty packet -> triggers empty retry too)
        res = client.post("/v1/retrieve", json={
            "host": "pocketrisu", "chat_id": chat.id,
            "query": "hello", "in_context_ids": [m["chatId"] for m in chat.messages],
            "budget_tokens": 600, "trim_old_turns": True, "trim_keep_recent": 2,
        })
        assert res.status_code == 200, res.text
        assert calls_count == 1, f"expected 1 memory_view call with trim_old_turns=True, got {calls_count}"


# ---------------------------------------------------------------------------
# W0-2: HTTP Keep-Alive pooling, calls.write() DB pooling, card_of N+1,
#       reranker budget_ms guard, reconcile query prefetch
# ---------------------------------------------------------------------------

def test_w02_embedder_and_rerank_reuse_keepalive_connections():
    """Embedder.embed and rerank.score reuse persistent HTTP/1.1 Keep-Alive connections across calls."""
    llm.close_http_pools()
    rerank.close_http_pool()

    conn_lock = threading.Lock()
    new_conns = 0

    class KeepAliveHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            nonlocal new_conns
            with conn_lock:
                new_conns += 1
            super().setup()

        def log_message(self, *_args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            if self.path.endswith("/embeddings"):
                payload = json.dumps({"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]}).encode()
            else:
                payload = json.dumps({"results": [{"index": 0, "relevance_score": 0.9}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), KeepAliveHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        emb = llm.Embedder(f"{base}/v1", "embed-test")
        for _ in range(3):
            vecs = emb.embed(["hello world"], timeout_s=2.0)
            assert vecs == [[0.1, 0.2, 0.3]]
        assert new_conns == 1, f"Embedder opened {new_conns} TCP connections for 3 calls"

        new_conns = 0
        rk = Reranker(url=f"{base}/rerank", model="rerank-test", timeout_ms=1000)
        for _ in range(3):
            scores = rerank.score(rk, "query", ["doc"])
            assert scores == [0.9]
        assert new_conns == 1, f"Reranker opened {new_conns} TCP connections for 3 calls"
    finally:
        llm.close_http_pools()
        rerank.close_http_pool()
        server.shutdown()
        server.server_close()
        thread.join(2)


def test_w02_calls_write_reuses_pooled_db_connection(migrated, monkeypatch):
    """calls.write() caches and reuses idle DB connections per DSN instead of connecting per write."""
    calls.close_pools()
    connect_count = 0
    orig_connect = calls.psycopg.connect

    def spy_connect(*args, **kwargs):
        nonlocal connect_count
        connect_count += 1
        return orig_connect(*args, **kwargs)

    monkeypatch.setattr(calls.psycopg, "connect", spy_connect)
    monkeypatch.setattr(calls, "_ORIG_CONNECT", spy_connect)
    try:
        for i in range(3):
            row = {c: None for c in calls.COLUMNS} | {
                "id": api.uuid7(), "kind": "test", "endpoint": "http://llm.local/v1",
                "model": f"m{i}", "outcome": "ok", "http_status": 200, "ms": 12,
            }
            ok = calls.write(migrated, row)
            assert ok is True
        assert connect_count == 1, f"expected 1 psycopg.connect across 3 writes, got {connect_count}"
        with psycopg.connect(migrated) as conn:
            n = conn.execute("SELECT count(*) FROM model_call").fetchone()[0]
            assert n == 3
    finally:
        calls.close_pools()


def test_w02_sync_bodies_calls_card_of_once_for_batch(migrated, monkeypatch):
    """POST /v1/sync/bodies looks up card_of once per batch, not once per body (N+1 elimination)."""
    card_rules = {"version": "v1", "rules": [{"id": "hp", "card": "Hana", "role": "char",
                                              "kind": "regex", "key": "hp", "pattern": r"HP:\s*(?P<value>\d+)"}]}
    chat = SimChat("phase73-w02-cardof")
    for i in range(5):
        chat.user(f"turn {i}")
        chat.reply(f"HP: {100 - i}")

    with make_client(migrated, **settings_for("full")) as client:
        put_res = client.put("/v1/config", json={"parsers": card_rules})
        assert put_res.status_code == 200, put_res.text
        # Seed conversation once first
        chat0 = SimChat("phase73-w02-cardof")
        chat0.user("init")
        sync(client, chat0)

        card_of_calls = 0
        orig_card_of = api.card_of

        def spy_card_of(*args, **kwargs):
            nonlocal card_of_calls
            card_of_calls += 1
            return orig_card_of(*args, **kwargs)

        monkeypatch.setattr(api, "card_of", spy_card_of)
        # Reconcile to find needed bodies, then POST /v1/sync/bodies without then_reconcile
        rec = client.post("/v1/sync/reconcile", json=chat.manifest()).json()
        assert rec["status"] == "needs_bodies" and len(rec["needed_bodies"]) >= 8
        card_of_calls = 0
        res = client.post("/v1/sync/bodies", json={
            "host": "pocketrisu", "chat_id": chat.id, "hash_version": 1,
            "bodies": chat.bodies(rec["needed_bodies"]),
        })
        assert res.status_code == 200, res.text
        assert card_of_calls == 1, f"expected 1 card_of call for {len(rec['needed_bodies'])} bodies, got {card_of_calls}"


def test_w02_rerank_respects_budget_ms_and_client_deadline_ms(migrated, monkeypatch):
    """Reranker skips when remaining request budget <= 150ms reserve and tightens timeout_s otherwise."""
    seen_timeouts: list[float | None] = []

    def spy_score(rk, query, docs, *, timeout_s=None, client=None):
        seen_timeouts.append(timeout_s)
        return [0.9 - 0.01 * i for i in range(len(docs))]

    monkeypatch.setattr(retrieval.rerank, "score", spy_score)

    cfg = {**settings_for("lexical"), "packet_policy": "packet-v21",
           "rerank_url": "http://rerank.local/rerank", "rerank_model": "rk-1", "rerank_timeout_ms": 800}
    with make_client(migrated, **cfg) as client:
        chat = SimChat("phase73-w02-rerank")
        for i in range(12):
            chat.user(f"기록 #{i}: 하나는 등대 열쇠 이야기를 다시 꺼냈다.")
            chat.reply(f"알겠어, 다음 장면 ({i}).")
        sync(client, chat)
        q = "등대 열쇠 이야기"
        in_ctx = [m["chatId"] for m in chat.messages[-2:]]
        # 1) Tight budget_ms (100ms < 150ms reserve) -> reranker skipped
        seen_timeouts.clear()
        r1 = client.post("/v1/retrieve", json={
            "host": "pocketrisu", "chat_id": chat.id, "query": q,
            "in_context_ids": in_ctx, "budget_tokens": 600, "budget_ms": 100,
        })
        assert r1.status_code == 200, r1.text
        assert seen_timeouts == [], f"reranker should be skipped under tight budget_ms=100, got {seen_timeouts}"

        # 2) Tight client_timings_ms deadline_ms - before_retrieve = 80ms -> reranker skipped
        seen_timeouts.clear()
        r2 = client.post("/v1/retrieve", json={
            "host": "pocketrisu", "chat_id": chat.id, "query": q,
            "in_context_ids": in_ctx, "budget_tokens": 600,
            "client_timings_ms": {"deadline_ms": 200, "before_retrieve": 120},
        })
        assert r2.status_code == 200, r2.text
        assert seen_timeouts == [], f"reranker should be skipped under tight client deadline, got {seen_timeouts}"

        # 3) Moderate budget_ms=450 -> reranker called with timeout_s <= 0.30 (450ms - 150ms reserve)
        seen_timeouts.clear()
        r3 = client.post("/v1/retrieve", json={
            "host": "pocketrisu", "chat_id": chat.id, "query": q,
            "in_context_ids": in_ctx, "budget_tokens": 600, "budget_ms": 450,
        })
        assert r3.status_code == 200, r3.text
        assert len(seen_timeouts) == 1 and seen_timeouts[0] is not None and seen_timeouts[0] <= 0.31


def test_w02_reconcile_prefetches_query_on_noop_and_skips_output_trigger(migrated):
    """POST /v1/sync/reconcile (trigger='request', status!='needs_bodies') prefetches query embedding."""
    emb = Counting()
    with make_client(migrated, embedder=emb, **settings_for("full")) as client:
        chat = story(client, migrated, vectors=True)
        question = "혹시 그 반짝이는 은빛 물건은 어디 숨겼지?"
        chat.user(question)
        before = len(emb.texts)
        sync(client, chat)  # initial bodies sync prefetches once
        assert emb.wait_calls(before + 1)
        prev_ai = next((m["data"] for m in reversed(chat.messages[:-1]) if m["role"] == "char"), "")
        out1 = recall(client, chat, question, in_context=[m["chatId"] for m in chat.messages[-2:]], budget=600,
                      previous_ai=prev_ai)
        assert out1["vectors"] == "on"

        # Now send reconcile-only (noop, e.g. reroll/retry) -> must prefetch again!
        before_noop = len(emb.texts)
        rec = client.post("/v1/sync/reconcile", json=chat.manifest())
        assert rec.status_code == 200 and rec.json()["status"] == "noop"
        assert emb.wait_calls(before_noop + 1)
        out2 = recall(client, chat, question, in_context=[m["chatId"] for m in chat.messages[-2:]], budget=600,
                      previous_ai=prev_ai)
        timings2 = client.get(f"/v1/trace/{out2['trace_id']}").json()["latency_ms"]
        assert timings2["embed_lead"] >= 0 and len(emb.texts) == before_noop + 1

        # Output trigger reconcile must NOT prefetch.
        body_out = {**chat.manifest(), "trigger": "output"}
        rec_out = client.post("/v1/sync/reconcile", json=body_out)
        assert rec_out.status_code == 200
        assert len(emb.texts) == before_noop + 1


# ---------------------------------------------------------------------------
# W0-3: packet-v21 recall & replay correctness fixes
# ---------------------------------------------------------------------------

def test_w03_quotes_query_words_uses_v21_stemmer():
    """quotes.query_words(..., v21=True) strips Korean compound particles like '에게서'."""
    q = "하나에게서 열쇠를 받았어?"
    words_v20 = quotes.query_words(q, v21=False)
    words_v21 = quotes.query_words(q, v21=True)
    assert "하나" in words_v21
    assert "열쇠" in words_v21
    assert isinstance(words_v20, list)


def test_w03_forgot_and_gone_lines_block_secrets_via_character_alias():
    """forgot_lines and gone_lines pass `aliases` to scene.names so aliased kept_from characters block leaks."""
    r_split = Resolution(
        UUID("0190f3a4-1b2c-7d3e-8f40-123456789abc"),
        rows=[
            {"predicate": "located_in", "subject_type": "character", "subject": "Hana",
             "object_type": "place", "object": "Harbor", "turn": 1, "position": 1},
            {"predicate": "located_in", "subject_type": "character", "subject": "Mina",
             "object_type": "place", "object": "Tower", "turn": 1, "position": 2},
        ],
    )
    hana_id = str(r_split.entity("character", "Hana")["id"])
    mina_id = str(r_split.entity("character", "Mina")["id"])
    aliases = {"hana": frozenset({"harbor keeper"})}
    secret = {"id": 9, "text": "hidden cipher under the pier", "holders": ["Mina"],
              "kept_from": ["Harbor Keeper"], "open": ["Harbor Keeper"], "ended": {}}

    view = {
        "secrets": [secret],
        "facts": [{
            "id": 20, "predicate": "has_status", "subject": "Mina", "value": "left because of hidden cipher under the pier",
            "polarity": "positive", "turn": 5, "position": 10, "gone": True,
            "subject_entity": {"id": mina_id, "name": "Mina", "type": "character"},
            "history": [{"turn": 5, "position": 10, "value": "left because of hidden cipher under the pier",
                         "outcome": "current"}],
        }],
        "forgotten": [{
            "id": 30, "who": "Hana", "subject": "Hana", "turn": 6, "position": 12,
            "withdrew": [{"id": 99, "text": "Mina hid the hidden cipher under the pier"}],
            "subject_entity": {"id": hana_id, "name": "Hana", "type": "character"},
        }],
    }
    opts = retrieval.RecallOptions(policy="packet-v21")
    cast = {hana_id: "Hana"}
    g = SimpleNamespace(cast=cast, history=(), facts=[], events=[], threads=[], hidden_entries=[])

    f_lines = retrieval.forgot_lines(g, view, r_split, opts, aliases=aliases)
    assert f_lines == [], f"secret leaked through forgot_lines despite alias: {f_lines}"

    g_lines = retrieval.gone_lines(view, r_split, cast, 6, opts, aliases=aliases)
    assert all("hidden cipher under the pier" not in ln.text for ln in g_lines)


def test_w03_v21_strips_valueless_predicate_value_while_v20_preserves_legacy():
    """facts.fact_text(..., strip_valueless=True) strips stray values on valueless predicates like 'located_in'."""
    row = {"predicate": "located_in", "subject": "Hana", "object": "North Harbor",
           "value": "North Harbor", "polarity": "positive"}
    assert facts.fact_text(row, strip_valueless=True) == "Hana located in North Harbor"
    assert facts.fact_text(row, strip_valueless=False) == "Hana located in North Harbor: North Harbor"


def test_w03_replay_sequence_dedupes_consecutive_rerolls_under_v21(monkeypatch):
    """tools/replay_sequence.py collapses consecutive same-upto_position rerolls under packet-v21."""
    tools_dir = str(Path(__file__).resolve().parents[3] / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import replay_sequence  # noqa: PLC0415

    fake_rows = [
        {"id": "t1", "upto_position": 10, "query": "q1", "previous_ai": "", "created_at": 1, "head_commit_id": "h1"},
        {"id": "t2", "upto_position": 10, "query": "q1", "previous_ai": "", "created_at": 2, "head_commit_id": "h1"},
        {"id": "t3", "upto_position": 12, "query": "q2", "previous_ai": "", "created_at": 3, "head_commit_id": "h1"},
    ]

    class FakeConn:
        def execute(self, *_a, **_k):
            return SimpleNamespace(fetchall=lambda: fake_rows)

    monkeypatch.setattr(replay_sequence.rest, "reply_text", lambda *_a, **_k: "")
    seen_recent: list[list[Any]] = []

    def fake_replay(_conn, tid, _opts, _policy, recent=None, **_kw):
        seen_recent.append(list(recent or []))
        return {
            "status": "ok", "policy": _policy, "tokens": 50,
            "lines": [{"kind": "fact", "ref": {"assertion": f"k-{tid}"}, "text": f"text-{tid}", "placed": True,
                       "tok": 10, "label": "supportive"}],
            "rested": 0,
        }

    monkeypatch.setattr(replay_sequence.audit, "replay", fake_replay)
    replay_sequence.sequence(FakeConn(), "cid", "packet-v21", retrieval.RecallOptions(policy="packet-v21"))
    # t1 (pos 10): recent []
    # t2 (pos 10, reroll): excludes pos 10 -> recent []
    # t3 (pos 12): collapses consecutive pos 10 to newest (t2 only!) -> len == 1 with t2's line
    assert len(seen_recent[0]) == 0
    assert len(seen_recent[1]) == 0
    assert len(seen_recent[2]) == 1
    assert any("k-t2" in str(x) for x in seen_recent[2]) and not any("k-t1" in str(x) for x in seen_recent[2])


# ---------------------------------------------------------------------------
# W0-4: Standalone browser /views/* token propagation, nonce CSP & edit console (upgraded in Phase 77)
# ---------------------------------------------------------------------------

def test_w04_views_browser_routes_propagate_token_and_hide_empty_edit_drawers(migrated):
    """All 8 /views/* routes propagate ?token= with nonce CSP & no-store, /inspector links /views/chats?token=,
    browser /explore,/attention,/person expose Phase 77 live console markers, and read-only embed=False omits drawers."""
    tok = "tok-phase73-views"
    with make_client(migrated, auth_token=tok, **settings_for("full")) as client:
        client.headers["Authorization"] = f"Bearer {tok}"
        chat = story(client, migrated, vectors=False)
        cid = client.get("/v1/views/hub", params={"chat": chat.id}).json()["conversation"]
        ents = client.get(f"/v1/conversations/{cid}/entities").json()
        char = next((e for e in ents if e["type"] == "character"), ents[0])
        eid = char["id"]

        # Drop Authorization header and authenticate purely via ?token= (GET)
        client.headers.pop("Authorization")
        routes = [
            f"/views/hub?chat={chat.id}&token={tok}",
            f"/views/chats?token={tok}",
            f"/views/c/{cid}/memory?token={tok}",
            f"/views/c/{cid}/explore?token={tok}",
            f"/views/c/{cid}/attention?token={tok}",
            f"/views/c/{cid}/working?token={tok}",
            f"/views/c/{cid}/person/{eid}?token={tok}",
            f"/views/c/{cid}/map?token={tok}",
        ]
        for url in routes:
            res = client.get(url)
            assert res.status_code == 200, f"{url} returned {res.status_code}"
            html = res.text
            assert f"token={tok}" in html, f"{url} dropped token in chrome/links"
            csp = res.headers["content-security-policy"]
            assert "'nonce-" in csp and "'unsafe-inline'" not in csp and "connect-src 'self'" in csp
            assert res.headers.get("cache-control") == "no-store"
            if any(k in url for k in ("/explore", "/attention", "/person/")):
                assert f'data-conv="{cid}"' in html, f"{url} missing browser console conversation id"
                assert 'data-auth-required="1"' in html

        # Explicit read-only views.explore(..., embed=False) (default interactive=None) still omits drawers
        ro_html = views.explore({"conv": {"id": cid, "name": "Test", "turns": 1}, "facts": [
            {"id": "f1", "predicate": "located_in", "subject": "Hana", "object": "Lighthouse", "turn": 0, "position": 0}
        ]}, "ko", embed=False)
        assert 'class="v-edit"' not in ro_html and "data-repair=" not in ro_html

        # Inspector index link to /views/chats must also preserve token
        insp = client.get(f"/inspector?token={tok}")
        assert insp.status_code == 200
        assert f'href="/views/chats?token={tok}"' in insp.text


# ---------------------------------------------------------------------------
# W0-5: Security hardening, strict IPv6 Host, headers, archive caps,
#       atomic RuntimeSnapshot post-commit publish
# ---------------------------------------------------------------------------

def test_w05_query_token_only_on_get_and_head_never_mutations_or_override(migrated):
    """?token= authenticates GET/HEAD only; POST/PUT/DELETE require Authorization and invalid header never falls back."""
    tok = "sec-tok-phase73"
    with make_client(migrated, auth_token=tok) as client:
        client.headers.pop("Authorization")
        assert client.get(f"/v1/health?token={tok}").status_code == 200
        # Invalid Authorization header must NOT fall back to a valid ?token=
        assert client.get(f"/v1/health?token={tok}", headers={"Authorization": "Bearer wrong"}).status_code == 401
        # Mutating methods must reject ?token= without Authorization
        assert client.put(f"/v1/config?token={tok}", json={"recall_top_k": 5}).status_code == 401
        assert client.post(f"/v1/config/models?token={tok}", json={"url": "http://x/v1"}).status_code == 401
        assert client.delete(f"/v1/conversations/0190f3a4-1b2c-7d3e-8f40-123456789abc/carry?token={tok}").status_code == 401


@pytest.mark.parametrize("bad", [
    "[evil.com]",
    "[evil.com]:8790",
    "[::1]junk",
    "[127.0.0.1]",
    "[::1]:99999",
    "[::1]:0",
    "[fe80::1%eth0]",
    "localhost:evil",
    "localhost:0",
    "localhost:70000",
    "evil.com@localhost",
    "local host",
    "::1",
    "",
])
def test_w05_host_allowed_rejects_malformed_ipv6_and_ports(bad):
    assert not api.host_allowed(bad, ())


@pytest.mark.parametrize("good", [
    "[::1]",
    "[::1]:8790",
    "[2001:db8::1]",
    "[2001:db8::1]:443",
    "localhost",
    "localhost:8790",
    "127.0.0.1:8790",
])
def test_w05_host_allowed_accepts_valid_ipv6_and_loopback(good):
    assert api.host_allowed(good, ())


def test_w05_security_response_headers_on_api_and_html(migrated):
    """All API, HTML, and error responses include nosniff, DENY, no-referrer, and tight CSP headers."""
    with make_client(migrated, auth_token="hdr-tok") as client:
        client.headers["Authorization"] = "Bearer hdr-tok"
        r_api = client.get("/v1/health")
        assert r_api.status_code == 200
        assert r_api.headers["x-content-type-options"] == "nosniff"
        assert r_api.headers["x-frame-options"] == "DENY"
        assert r_api.headers["referrer-policy"] == "no-referrer"
        assert r_api.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"

        r_html = client.get("/views/hub")
        assert r_html.status_code == 200
        assert r_html.headers["x-content-type-options"] == "nosniff"
        assert r_html.headers["x-frame-options"] == "DENY"
        assert r_html.headers["referrer-policy"] == "no-referrer"
        csp = r_html.headers["content-security-policy"]
        assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "base-uri 'none'" in csp

        client.headers.pop("Authorization")
        r_401 = client.get("/v1/health")
        assert r_401.status_code == 401
        assert r_401.headers["x-content-type-options"] == "nosniff"
        assert r_401.headers["x-frame-options"] == "DENY"


def test_w05_archive_caps_reject_zip_bombs_and_malformed_manifests(tmp_path, monkeypatch):
    """archive.check_archive enforces member count, manifest size, bool rejection, uncompressed cap, and line cap."""
    empty_sha = archive.hashlib.sha256(b"").hexdigest()
    required_tables = ("conversation", "source_object", "source_revision", "worldline_commit", "projection_generation")

    def make_zip(path: Path, files_data: dict[str, bytes], manifest: dict) -> None:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest))
            for name, raw in files_data.items():
                zf.writestr(name, raw)

    # 1) Too many members
    z1 = tmp_path / "many.zip"
    with zipfile.ZipFile(z1, "w") as zf:
        for i in range(6):
            zf.writestr(f"f{i}.txt", "x")
    monkeypatch.setattr(archive, "MAX_MEMBERS", 5)
    with pytest.raises(archive.ArchiveError, match="too many files"):
        archive.check_archive(str(z1))
    monkeypatch.setattr(archive, "MAX_MEMBERS", 500)

    # 2) Oversized manifest.json (bounded read, immune to spoofed zip header)
    z2 = tmp_path / "big_manifest.zip"
    with zipfile.ZipFile(z2, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", " " * 300)
    monkeypatch.setattr(archive, "MANIFEST_MAX", 256)
    with pytest.raises(archive.ArchiveError, match="manifest is too large"):
        archive.check_archive(str(z2))
    monkeypatch.setattr(archive, "MANIFEST_MAX", 4 * 1024 * 1024)

    # 3) Bool in manifest counts/bytes
    z3 = tmp_path / "bool_manifest.zip"
    entries3 = [{"table": t, "path": f"tables/{t}.jsonl",
                 "rows": True if t == "conversation" else 0, "bytes": 0, "sha256": empty_sha}
                for t in required_tables]
    make_zip(
        z3,
        {f"tables/{t}.jsonl": b"" for t in required_tables},
        {"format": archive.FORMAT, "format_version": archive.FORMAT_VERSION, "scope": "install",
         "schema_level": "0001", "migrations": ["0001"], "conversations": [], "files": entries3},
    )
    with pytest.raises(archive.ArchiveError, match="unexpected file"):
        archive.check_archive(str(z3))

    # 4) Exceeding MAX_UNCOMPRESSED_BYTES and 5) Exceeding MAX_LINE_BYTES
    z4 = tmp_path / "bomb.zip"
    big_line = (json.dumps({"id": 1, "pad": "a" * 600}) + "\n").encode()
    big_sha = archive.hashlib.sha256(big_line).hexdigest()
    entries4 = [
        {"table": t, "path": f"tables/{t}.jsonl",
         "rows": 1 if t == "conversation" else 0,
         "bytes": len(big_line) if t == "conversation" else 0,
         "sha256": big_sha if t == "conversation" else empty_sha}
        for t in required_tables
    ]
    raw4 = {f"tables/{t}.jsonl": (big_line if t == "conversation" else b"") for t in required_tables}
    bundled = archive._bundled()
    schema_obj = {"level": bundled[-1][0], "migrations": [{"version": v, "checksum": h} for v, h in bundled]}
    make_zip(
        z4, raw4,
        {"format": archive.FORMAT, "format_version": archive.FORMAT_VERSION, "scope": "install",
         "schema": schema_obj, "conversations": [1], "files": entries4},
    )
    monkeypatch.setattr(archive, "MAX_UNCOMPRESSED_BYTES", 200)
    with pytest.raises(archive.ArchiveError, match="uncompressed size"):
        archive.check_archive(str(z4))
    monkeypatch.setattr(archive, "MAX_UNCOMPRESSED_BYTES", 4 * 1024 * 1024 * 1024)

    monkeypatch.setattr(archive, "MAX_LINE_BYTES", 200)
    with pytest.raises(archive.ArchiveError, match="line longer than"):
        archive.check_archive(str(z4))


def test_w05_put_config_failure_leaves_live_runtime_snapshot_untouched(migrated, monkeypatch):
    """If PUT /v1/config fails inside the DB transaction, the live RuntimeSnapshot is never mutated."""
    with make_client(migrated, **settings_for("full")) as client:
        assert client.put("/v1/config", json={"recall_top_k": 6}).status_code == 200
        assert client.get("/v1/config").json()["recall"]["top_k"] == 6

        def boom(*_args, **_kwargs):
            raise RuntimeError("simulated DB failure mid-save")

        monkeypatch.setattr(api.extraction, "schedule_generation", boom)
        with pytest.raises(RuntimeError, match="simulated DB failure"):
            client.put("/v1/config", json={"recall_top_k": 11, "llm_model": "brand-new-model"})

        # Live snapshot must still reflect the pre-failure committed value (6), not 11!
        cfg = client.get("/v1/config").json()
        assert cfg["recall"]["top_k"] == 6
        assert cfg["llm"]["model"] != "brand-new-model"
