"""Phase 77 tests — Trace X-Ray APIs, Reranker Test, fact_add by Turn, Truncation Badges, and Standalone Browser Edit Console."""

from __future__ import annotations

import re

import httpx
import psycopg
from psycopg.rows import dict_row
import pytest

from conftest import make_client
from nmos_sidecar import normtext, rerank, runtime, views
from nmos_sidecar.packet import DEFAULT_POLICY
from test_packet_ledger import settings_for, story
from test_sidecar_integration import recall


# ---------------------------------------------------------------------------
# 1. Enriched traces & zero-cost /replay (budget + normalizer)
# ---------------------------------------------------------------------------

def test_traces_include_policy_budget_and_placed_dropped_counts(migrated):
    with make_client(migrated, **settings_for("full")) as client:
        chat = story(client, migrated, vectors=False)
        cid = client.get("/v1/views/hub", params={"chat": chat.id}).json()["conversation"]

        # Perform a live retrieve so a trace with lines is recorded
        ret = recall(client, chat, "Where did Hana leave the silver key?", budget=1200)
        trace_id = ret["trace_id"]

        rows = client.get(f"/v1/conversations/{cid}/traces", params={"limit": 20}).json()
        assert len(rows) >= 1
        top = next(r for r in rows if r["id"] == trace_id)
        assert top["policy"] == DEFAULT_POLICY
        assert top["budget_tokens"] == 1200
        assert isinstance(top["placed_count"], int) and isinstance(top["dropped_count"], int)

        aud = client.get(f"/v1/trace/{trace_id}/audit").json()
        assert top["placed_count"] == aud["summary"]["placed"]
        assert top["placed_count"] + top["dropped_count"] == aud["summary"]["offered"]

        # Trace with NULL lines degrades cleanly to 0/0 without SQL error
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            conn.execute("UPDATE retrieval_trace SET lines = NULL WHERE id = %s", (trace_id,))
        rows_null = client.get(f"/v1/conversations/{cid}/traces", params={"limit": 20}).json()
        top_null = next(r for r in rows_null if r["id"] == trace_id)
        assert top_null["placed_count"] == 0 and top_null["dropped_count"] == 0


def test_trace_replay_supports_budget_and_normalizer_and_validates_inputs(migrated):
    with make_client(migrated, **settings_for("full")) as client:
        chat = story(client, migrated, vectors=False)
        ret = recall(client, chat, "Where is Hana and the key?", budget=1200)
        trace_id = ret["trace_id"]

        # Valid zero-cost replay with alternate policy, tighter budget, and alternate normalizer
        r = client.get(
            f"/v1/trace/{trace_id}/replay",
            params={"policy": "packet-v21", "budget": 120, "normalizer": "clean-v3"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["policy"] == "packet-v21"
        assert body["tokens"] <= 120
        assert "budget changed" in body["notes"]
        assert "normalizer changed" in body["notes"]

        # Validation guards
        assert client.get(f"/v1/trace/{trace_id}/replay", params={"normalizer": "clean-v99"}).status_code == 422
        assert client.get(f"/v1/trace/{trace_id}/replay", params={"budget": -1}).status_code == 422
        assert client.get(f"/v1/trace/{trace_id}/replay", params={"budget": 20001}).status_code == 422
        assert client.get(f"/v1/trace/{trace_id}/replay", params={"policy": "packet-nope"}).status_code == 422


# ---------------------------------------------------------------------------
# 2. /v1/health & /v1/config active policy/normalizer + Reranker Test
# ---------------------------------------------------------------------------

def test_health_and_config_expose_active_policy_and_normalizer(migrated):
    with make_client(migrated) as client:
        h = client.get("/v1/health").json()
        assert h["policy"] == DEFAULT_POLICY
        assert h["normalizer"] == normtext.active()

        cfg = client.get("/v1/config").json()
        assert cfg["recall"]["packet_policy"] == DEFAULT_POLICY


def test_config_test_rerank_success_errors_and_host_bound_key_withholding(migrated, monkeypatch):
    captured: list[tuple[str, dict, dict]] = []

    def fake_post(url: str, payload: dict, headers: dict, timeout_s: float, _client):
        captured.append((url, payload, dict(headers)))
        if "timeout.test" in url:
            raise TimeoutError("timed out")
        if "bad-status.test" in url:
            return httpx.Response(500, text="upstream boom rk-secret-123456")
        if "bad-json.test" in url:
            return httpx.Response(200, text="not-json")
        if "bad-shape.test" in url:
            return httpx.Response(200, json={"results": [{"index": 0}]})
        if "other-host.test" in url:
            return httpx.Response(401, text="missing key")
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.12},
                    {"index": 0, "relevance_score": 0.94},
                ]
            },
        )

    monkeypatch.setattr(rerank, "_post", fake_post)

    with make_client(
        migrated,
        rerank_url="https://rerank.example.com/v1",
        rerank_model="bge-reranker-v2",
        rerank_api_key="rk-secret-123456",
    ) as client:
        # 1. Same host reuses saved key and returns parsed scores in input order
        ok = client.post("/v1/config/test", json={"kind": "rerank"}).json()
        assert ok["ok"] is True
        assert ok["scores"] == [0.94, 0.12]
        assert captured[-1][0] == "https://rerank.example.com/v1/rerank"
        assert captured[-1][2].get("Authorization") == "Bearer rk-secret-123456"

        # 1b. Plugin payload shape (rerank_* keys) sends explicit rerank_api_key, timeout, format
        ok_plugin = client.post(
            "/v1/config/test",
            json={
                "kind": "rerank",
                "rerank_url": "https://rerank.example.com/v1",
                "rerank_model": "bge-reranker-v2",
                "rerank_api_key": "rk-override-key",
                "rerank_timeout_ms": 800,
                "rerank_format": "standard",
            },
        ).json()
        assert ok_plugin["ok"] is True
        assert captured[-1][2].get("Authorization") == "Bearer rk-override-key"

        # 2. Different host MUST withhold saved key and include withheld note
        other = client.post(
            "/v1/config/test",
            json={"kind": "rerank", "url": "https://other-host.test/v1", "model": "bge-reranker-v2"},
        ).json()
        assert other["ok"] is False
        assert "Authorization" not in captured[-1][2]
        assert "only sent to https://rerank.example.com:443" in other["error"]

        # 3. Error redacts echoed API key
        err_http = client.post(
            "/v1/config/test",
            json={
                "kind": "rerank",
                "url": "https://bad-status.test/v1",
                "model": "m",
                "api_key": "rk-secret-123456",
            },
        ).json()
        assert err_http["ok"] is False
        assert "rk-secret-123456" not in err_http["error"]
        assert "[redacted]" in err_http["error"]

        # 4. Timeout, bad JSON, malformed shape, bad bounds, unknown kind
        t_out = client.post(
            "/v1/config/test", json={"kind": "rerank", "url": "https://timeout.test/v1", "model": "m", "timeout_ms": 200}
        ).json()
        assert t_out["ok"] is False and "timed out" in t_out["error"]

        bad_json = client.post(
            "/v1/config/test", json={"kind": "rerank", "url": "https://bad-json.test/v1", "model": "m"}
        ).json()
        assert bad_json["ok"] is False and "valid JSON" in bad_json["error"]

        bad_shape = client.post(
            "/v1/config/test", json={"kind": "rerank", "url": "https://bad-shape.test/v1", "model": "m"}
        ).json()
        assert bad_shape["ok"] is False and "response shape" in bad_shape["error"]

        bad_ms = client.post(
            "/v1/config/test", json={"kind": "rerank", "url": "https://rerank.example.com/v1", "model": "m", "timeout_ms": 10}
        ).json()
        assert bad_ms["ok"] is False and "timeout_ms" in bad_ms["error"]

        assert client.post("/v1/config/test", json={"kind": "invalid"}).status_code == 422


# ---------------------------------------------------------------------------
# 3. /messages?turn=N & fact_add anchored by turn
# ---------------------------------------------------------------------------

def test_messages_turn_filter_and_fact_add_by_turn(migrated):
    with make_client(migrated, **settings_for("full")) as client:
        chat = story(client, migrated, vectors=False)
        cid = client.get("/v1/views/hub", params={"chat": chat.id}).json()["conversation"]

        all_msgs = client.get(f"/v1/conversations/{cid}/messages", params={"limit": 50}).json()
        assert len(all_msgs) >= 2
        turns = sorted({m["turn"] for m in all_msgs})
        t0 = turns[0]

        t0_msgs = client.get(f"/v1/conversations/{cid}/messages", params={"turn": t0}).json()
        assert t0_msgs and all(m["turn"] == t0 for m in t0_msgs)

        # Missing turn returns empty list
        assert client.get(f"/v1/conversations/{cid}/messages", params={"turn": 9999}).json() == []

        # Single fact_add with omitted item + turn resolves turn anchor cleanly
        add = client.post(
            f"/v1/conversations/{cid}/repairs",
            json={
                "kind": "fact_add",
                "turn": t0,
                "fact": {
                    "predicate": "has_trait",
                    "subject": "Hana",
                    "subject_type": "character",
                    "value": "afraid of thunderstorms",
                },
            },
        )
        assert add.status_code == 200, add.text
        rep = add.json()["repair"]
        assert rep["target"]["turn"] == t0
        assert rep["target"]["message"] == t0_msgs[0]["host_logical_id"]

        # Non-existent turn returns 422
        bad_turn = client.post(
            f"/v1/conversations/{cid}/repairs",
            json={
                "kind": "fact_add",
                "turn": 9999,
                "fact": {
                    "predicate": "has_trait",
                    "subject": "Hana",
                    "subject_type": "character",
                    "value": "quiet",
                },
            },
        )
        assert bad_turn.status_code == 422

        # Non-fact_add with empty item is still rejected (422)
        bad_empty = client.post(
            f"/v1/conversations/{cid}/repairs",
            json={"kind": "fact_retract", "item": ""},
        )
        assert bad_empty.status_code == 422

        # Batch fact_add by turn works for valid turn & flags missing turn cleanly in preview
        batch_prev = client.post(
            f"/v1/conversations/{cid}/repairs/batch",
            json={
                "preview": True,
                "items": [
                    {
                        "kind": "fact_add",
                        "turn": t0,
                        "fact": {
                            "predicate": "has_trait",
                            "subject": "Hana",
                            "subject_type": "character",
                            "value": "left-handed",
                        },
                    },
                    {
                        "kind": "fact_add",
                        "turn": 9999,
                        "fact": {
                            "predicate": "has_trait",
                            "subject": "Hana",
                            "subject_type": "character",
                            "value": "ghost",
                        },
                    },
                ],
            },
        )
        assert batch_prev.status_code == 200
        bdata = batch_prev.json()
        assert bdata["errors"] == 1
        assert "error" not in bdata["plan"][0]
        assert "no message at turn 9999" in bdata["plan"][1]["error"]


# ---------------------------------------------------------------------------
# 4. Explorer truncation badge (zero markup bloat on non-truncated chats)
# ---------------------------------------------------------------------------

def test_explorer_truncation_badge_only_when_exceeding_cap():
    small_data = {
        "conv": {"id": "0190f3a4-1b2c-7d3e-8f40-123456789abc", "name": "Small", "turns": 5},
        "facts": [
            {"id": f"f{i}", "predicate": "has_trait", "subject": "Hana", "value": f"trait {i}", "turn": 0, "position": i}
            for i in range(3)
        ],
        "entities": [{"id": "e1", "type": "character", "name": "Hana", "mentions": 3}],
    }
    small_html = views.explore(small_data, "ko")
    assert "v-trunc" not in small_html

    big_data = {
        "conv": {"id": "0190f3a4-1b2c-7d3e-8f40-123456789abc", "name": "Big", "turns": 500},
        "facts": [
            {"id": f"f{i}", "predicate": "has_trait", "subject": "Hana", "value": f"trait {i}", "turn": i, "position": i}
            for i in range(305)
        ],
        "threads": [
            {"id": f"th{i}", "kind": "promise", "status": "open", "by": "Hana", "text": f"p{i}", "turn": i}
            for i in range(104)
        ],
        "entities": [
            {"id": f"0190f3a4-1b2c-7d3e-8f40-{i:012x}", "type": "character", "name": f"Char {i}", "mentions": 1}
            for i in range(155)
        ],
        "canon_rows": [{"key": f"lore:k{i}", "content": "text"} for i in range(205)],
    }
    big_html = views.explore(big_data, "ko")
    assert '<span class="v-tag k-warn v-trunc">300/305</span>' in big_html
    assert '<span class="v-tag k-warn v-trunc">100/104</span>' in big_html
    assert '<span class="v-tag k-warn v-trunc">150/155</span>' in big_html
    assert '<span class="v-tag k-warn v-trunc">200/205</span>' in big_html


# ---------------------------------------------------------------------------
# 5. Standalone Browser /views/* Nonce CSP, Security Invariants & Bearer Console
# ---------------------------------------------------------------------------

def test_standalone_views_nonce_csp_security_invariants_and_bearer_mutations(migrated):
    tok = "phase77-browser-console-tok"
    with make_client(migrated, auth_token=tok, **settings_for("full")) as client:
        client.headers["Authorization"] = f"Bearer {tok}"
        chat = story(client, migrated, vectors=False)
        cid = client.get("/v1/views/hub", params={"chat": chat.id}).json()["conversation"]
        ents = client.get(f"/v1/conversations/{cid}/entities").json()
        char = next((e for e in ents if e["type"] == "character"), ents[0])
        eid = char["id"]

        client.headers.pop("Authorization")
        r1 = client.get(f"/views/c/{cid}/explore?token={tok}")
        r2 = client.get(f"/views/c/{cid}/explore?token={tok}")
        assert r1.status_code == 200 and r2.status_code == 200

        # Distinct per-request cryptographic CSP nonces matching <style> and <script>
        csp1 = r1.headers["content-security-policy"]
        csp2 = r2.headers["content-security-policy"]
        m1 = re.search(r"script-src 'nonce-([^']+)'", csp1)
        m2 = re.search(r"script-src 'nonce-([^']+)'", csp2)
        assert m1 and m2 and m1.group(1) != m2.group(1)
        n1 = m1.group(1)
        assert f"style-src 'nonce-{n1}'" in csp1
        assert "connect-src 'self'" in csp1
        assert "'unsafe-inline'" not in csp1
        assert r1.headers.get("cache-control") == "no-store"
        assert f'<style nonce="{n1}">' in r1.text
        assert f'<script nonce="{n1}">' in r1.text

        # Security checklist on standalone browser HTML & JS
        html = r1.text
        for forbidden in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "localStorage",
            "sessionStorage",
            "alert(",
            "confirm(",
            "prompt(",
            'style="',
        ):
            assert forbidden not in html, f"forbidden pattern {forbidden!r} found in /views/explore"
        assert "history.replaceState" in html
        assert "Authorization" in html and "Bearer " in html
        assert f'data-conv="{cid}"' in html
        assert 'class="v-edit"' in html and "data-repair=" in html

        # Person sheet standalone console also exposes entity_note / repair markers
        p_res = client.get(f"/views/c/{cid}/person/{eid}?token={tok}")
        assert p_res.status_code == 200
        assert "entity_note:" in p_res.text and "'unsafe-inline'" not in p_res.headers["content-security-policy"]

        # Auth invariant: ?token= MUST still be rejected on POST mutations; Bearer MUST succeed
        payload = {"kind": "entity_note", "item": eid, "new_value": "Lighthouse keeper with a silver key."}
        assert client.post(f"/v1/conversations/{cid}/repairs?token={tok}", json=payload).status_code == 401
        ok_mut = client.post(
            f"/v1/conversations/{cid}/repairs",
            headers={"Authorization": f"Bearer {tok}"},
            json=payload,
        )
        assert ok_mut.status_code == 200

        # API CSP stays exact (unchanged)
        h_res = client.get("/v1/health", headers={"Authorization": f"Bearer {tok}"})
        assert h_res.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
