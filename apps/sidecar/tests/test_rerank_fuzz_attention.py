"""Regression tests for reranker payload compatibility, budget=0/punctuation fast paths, and attention cap."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from uuid import uuid4

import httpx
import psycopg
from psycopg.rows import dict_row

from nmos_sidecar import rerank, runtime, views
from nmos_sidecar.retrieval import RecallOptions, gather, retrieve
from conftest import make_client
from simchat import SimChat
from test_sidecar_integration import sync


def test_rerank_score_and_test_rerank_omit_top_n_and_surface_http_errors(monkeypatch, caplog):
    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen_payloads.append(body)
        if "top_n" in body:
            return httpx.Response(400, json={"detail": "Argument 'top_n' is not supported"})
        if body["model"] == "fail-400":
            return httpx.Response(400, json={"detail": "bad request"})
        return httpx.Response(200, json={
            "data": [
                {"index": i, "relevance_score": float(len(body["documents"]) - i) / 10.0}
                for i in range(len(body["documents"]))
            ]
        })

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        r_ok = rerank.Reranker(url="https://api.voyageai.com/v1", model="rerank-2.5-lite")
        scores = rerank.score(r_ok, "lighthouse", ["doc a", "doc b"], client=client)
        assert scores == [0.2, 0.1]
        assert rerank.last_outcome() == {"mode": "on", "status": 200}
        assert "top_n" not in seen_payloads[-1]

        r_bad = rerank.Reranker(url="https://api.voyageai.com/v1", model="fail-400")
        with caplog.at_level(logging.WARNING, logger="nmos.rerank"):
            assert rerank.score(r_bad, "lighthouse", ["doc a"], client=client) is None
        assert rerank.last_outcome() == {"mode": "http_400", "status": 400}
        assert any("status=400" in rec.message for rec in caplog.records)

    # Settings test_rerank() also omits top_n
    def fake_post(url, payload, headers, timeout_s, client):
        seen_payloads.append(payload)
        return httpx.Response(200, json={
            "data": [{"index": 0, "relevance_score": 0.9}, {"index": 1, "relevance_score": 0.1}],
        })

    monkeypatch.setattr(rerank, "_post", fake_post)
    out = runtime.test_rerank("https://api.voyageai.com/v1", "rerank-2.5-lite", api_key="secret-key")
    assert out["ok"] is True
    assert "top_n" not in seen_payloads[-1]


def test_budget_zero_and_punctuation_only_queries_skip_embed_and_rerank(migrated, monkeypatch):
    chat = SimChat()
    chat.user("어젯밤 등대 지하에서 놋쇠 열쇠를 찾았어.")
    chat.reply("서하는 등대 지하의 놋쇠 열쇠를 서랍에 숨겼다고 말했다.")
    chat.user("오늘 날씨가 맑네.")
    chat.reply("그래, 바람도 잔잔하네.")

    embed_calls = 0
    rerank_calls = 0

    class CountingEmbedder:
        def embed(self, texts, **_kwargs):
            nonlocal embed_calls
            embed_calls += 1
            return [[0.1, 0.2, 0.3] for _ in texts]

    def counting_rerank(*_args, **_kwargs):
        nonlocal rerank_calls
        rerank_calls += 1
        return [0.9]

    monkeypatch.setattr(rerank, "score", counting_rerank)

    with make_client(migrated) as c:
        sync(c, chat, character_name="Test")

    with psycopg.connect(migrated, row_factory=dict_row) as conn:
        conv = conn.execute(
            "SELECT id, head_commit_id FROM conversation WHERE host_chat_ref = %s",
            (chat.id,),
        ).fetchone()
        opts = RecallOptions(
            policy="packet-v22",
            embedder=CountingEmbedder(),  # type: ignore[arg-type]
            embed_projection="test-proj",
            reranker=rerank.Reranker(url="http://rerank.test/v1", model="m"),
        )

        # 1. budget_tokens=0 fast-path skips gather, embedder, and reranker completely
        req0 = SimpleNamespace(
            host="pocketrisu",
            chat_id=chat.id,
            query="등대 지하 놋쇠 열쇠 어디 있지?",
            previous_ai="",
            in_context_ids=[],
            budget_tokens=0,
            active_commit=None,
            manifest_hash=None,
            client_timings_ms={},
        )
        res0 = retrieve(conn, req0, opts)
        assert res0["text"] == "" and res0["tokens"] == 0 and res0["count"] == 0
        assert embed_calls == 0 and rerank_calls == 0

        # 2. Punctuation-only query skips lexical/keyword/embedder/reranker and returns 0 excerpts
        g = gather(conn, conv["head_commit_id"], "...?!", "", set(), opts)
        assert g.candidates == [] and g.ranked == []
        assert embed_calls == 0 and rerank_calls == 0
        assert g.rerank_note == "off"


def test_views_attention_caps_large_queue_with_truncation_badge():
    cid = str(uuid4())
    base = {
        "conv": {"id": cid, "name": "Long RP", "turns": 1440},
        "conflicts": [],
        "repairs": [],
        "owned_facts": {},
    }
    small_queue = [("모호한 이름", "도겸", "10", "") for _ in range(5)]
    small_html = views.attention({**base, "queue": small_queue}, "ko")
    assert "v-trunc" not in small_html
    assert small_html.count("v-card-warn") == 5

    big_queue = [("모호한 이름", f"항목 {i}", str(i), "") for i in range(views.ATTENTION_QUEUE_CAP + 45)]
    big_html = views.attention({**base, "queue": big_queue}, "ko")
    assert f'<span class="v-tag k-warn v-trunc">{views.ATTENTION_QUEUE_CAP}/{len(big_queue)}</span>' in big_html
    assert big_html.count("v-card-warn") == views.ATTENTION_QUEUE_CAP
