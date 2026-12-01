"""Phase 78 — Hierarchical Arc Summaries (`scene → arc → story`, W2-4, K35 & K30, Migration 0047).

Zero paid LLM/embedding calls. Synthetic names only.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.errors import CheckViolation
from psycopg.rows import dict_row

from conftest import active_generation, make_client
from nmos_sidecar import archive, extraction, summaries, views
from nmos_sidecar.config import Settings
from nmos_sidecar.facts import memory_view
from nmos_sidecar.ids import uuid7
from nmos_sidecar.worker import run_once
from simchat import SimChat
from test_generations import EMB, LLM, conv_id
from test_sidecar_integration import recall, sync
from test_summaries import ON, drain, jobs, story_chat, stub, view
from test_vectors import FakeEmbedder


def _head(conn: psycopg.Connection, cid: str):
    return conn.execute("SELECT head_commit_id FROM conversation WHERE id = %s", (cid,)).fetchone()["head_commit_id"]


def test_migration_0047_allows_arc_and_rejects_unknown(migrated, db):
    chat = story_chat(14)
    with make_client(migrated, **ON) as c:
        sync(c, chat)
        cid = conv_id(c, chat)
        gen = active_generation(db, "summarize")
        # Valid level='arc' inserts cleanly under 0047_summary_arc.sql
        arc_id = uuid7()
        db.execute(
            "INSERT INTO summary (id, conversation_id, generation, level, window_key, members,"
            " first_turn, last_turn, text, raw) VALUES (%s, %s, %s, 'arc', 'arc-check', %s, 0, 39, 'Arc text.', '{}'::jsonb)",
            (arc_id, cid, gen.key, [uuid7()]),
        )
        got = db.execute("SELECT level, text FROM summary WHERE id = %s", (arc_id,)).fetchone()
        assert got["level"] == "arc" and got["text"] == "Arc text."
        # Unknown level is still rejected by summary_level_check
        with pytest.raises(CheckViolation):
            with db.transaction():
                db.execute(
                    "INSERT INTO summary (id, conversation_id, generation, level, window_key, members,"
                    " first_turn, last_turn, text, raw) VALUES (%s, %s, %s, 'chapter', 'bad', %s, 0, 7, 'Nope.', '{}'::jsonb)",
                    (uuid7(), cid, gen.key, [uuid7()]),
                )


def test_summarizer_generation_key_unchanged():
    """Zero-waste upgrade: VERSION, REVISION, SCENE_PROMPT, STORY_PROMPT and generation key remain stable."""
    assert summaries.VERSION == "summarize-v3"
    assert summaries.REVISION == 1
    assert summaries.ARC_SIZE == 5
    g = summaries.summarizer(Settings(**ON))
    assert g is not None
    assert g.spec["version"] == "summarize-v3"
    assert g.spec["revision"] == 1
    assert g.spec["prompt"] == summaries.generations.fingerprint(summaries.SCENE_PROMPT + summaries.STORY_PROMPT)


def test_below_arc_size_keeps_flat_scene_to_story_path(migrated, db):
    chat = story_chat(36)  # 4 due scenes (0–7, 8–15, 16–23, 24–31) < ARC_SIZE (5)
    with make_client(migrated, **ON) as c:
        sync(c, chat)
        assert drain(migrated) == 5  # 4 scenes + 1 flat story, 0 arcs
        v = view(migrated, c, chat)
        assert v["due"] == 4 and v["done"] == 4
        assert v["arcs_due"] == 0 and v["arcs_done"] == 0 and v["arcs"] == []
        assert v["story_current"]
        assert v["story"]["text"] == "Story of 0–7, 8–15, 16–23, 24–31"
        assert "arcs" not in (v["story"]["coverage"] or {})
        cid = conv_id(c, chat)
        insp = c.get(f"/inspector/c/{cid}", params={"lang": "en"}).text
        assert "Arc summaries" not in insp
        mem = c.get(f"/views/c/{cid}/memory", params={"lang": "en"}).text
        assert "arcs (" not in mem.lower()


def test_hierarchical_arc_rollup_inspector_views_and_immutable_reuse(migrated, db):
    # 60 replied turns -> due(60) = (60 - 4) // 8 = 7 scenes (0–55): 1 complete arc (0–39) + 2 tail scenes (40–55)
    chat = story_chat(60)
    calls: list[str] = []

    def counting_stub(system: str, user: str) -> tuple[dict, str]:
        if system == summaries.SCENE_PROMPT:
            calls.append("scene")
        elif system == summaries.ARC_PROMPT:
            calls.append("arc")
        elif system == summaries.STORY_PROMPT:
            calls.append("story")
        return stub(system, user)

    with make_client(migrated, **ON) as c:
        sync(c, chat)
        n = drain(migrated, counting_stub)
        assert n == 9  # 7 scenes + 1 arc + 1 story
        assert calls.count("scene") == 7 and calls.count("arc") == 1 and calls.count("story") == 1
        v = view(migrated, c, chat)
        assert v["due"] == 7 and v["done"] == 7
        assert v["arcs_due"] == 1 and v["arcs_done"] == 1
        arc0 = v["arcs"][0]["summary"]
        assert arc0 is not None
        assert arc0["level"] == "arc"
        assert arc0["first_turn"] == 0 and arc0["last_turn"] == 39
        assert len(arc0["members"]) == summaries.ARC_SIZE
        assert arc0["text"] == "Arc of 0–7, 8–15, 16–23, 24–31, 32–39"
        assert arc0["coverage"]["scenes"] == 5

        story = v["story"]
        assert v["story_current"]
        assert story["text"] == "Story of 0–39, 40–47, 48–55"
        assert len(story["members"]) == 3  # [arc0, scene5, scene6]
        assert story["members"][0] == arc0["id"]
        assert story["coverage"]["scenes"] == 7
        assert story["coverage"]["arcs"] == 1
        assert story["coverage"]["tail_scenes"] == 2

        cid = conv_id(c, chat)
        insp = c.get(f"/inspector/c/{cid}", params={"lang": "en"}).text
        assert "scenes 1–7 of 7" in insp  # true covered scene count, not len(members)==3
        assert "Arc summaries" in insp and "Arc of 0–7, 8–15, 16–23, 24–31, 32–39" in insp

        mem_en = c.get(f"/views/c/{cid}/memory", params={"lang": "en"}).text
        assert "1 arc summaries" in mem_en and "Arc of 0–7, 8–15, 16–23, 24–31, 32–39" in mem_en
        assert views.plain("arc 0–39: Arc of 0–7", "ko") == "t0–39: Arc of 0–7"
        assert views.plain("arc 0–39: Arc of 0–7", "en") == "t0–39: Arc of 0–7"

        # Append 24 more turns -> 84 replied turns -> 10 due scenes (0–79): 2 complete arcs, 0 tail scenes.
        # Arc 0 must NOT be rewritten (immutable reuse).
        calls.clear()
        for i in range(60, 84):
            chat.user(f"Turn {i} begins.")
            chat.reply(f"Reply {i} follows. More words here.")
        sync(c, chat)
        drain(migrated, counting_stub)
        assert calls.count("scene") == 3  # scenes 7, 8, 9
        assert calls.count("arc") == 1  # only arc 1 (40–79)
        assert calls.count("story") == 1
        v2 = view(migrated, c, chat)
        assert v2["arcs_due"] == 2 and v2["arcs_done"] == 2
        assert v2["arcs"][0]["summary"]["id"] == arc0["id"]  # immutable reuse
        assert v2["arcs"][1]["summary"]["first_turn"] == 40 and v2["arcs"][1]["summary"]["last_turn"] == 79
        assert v2["story"]["text"] == "Story of 0–39, 40–79"
        assert v2["story"]["coverage"]["scenes"] == 10 and v2["story"]["coverage"]["arcs"] == 2
        assert v2["story"]["coverage"]["tail_scenes"] == 0


def test_invariant7_edit_inside_arc0_masks_arc0_and_story_keeps_arc1_intact(migrated, db):
    """Invariant 7: editing a turn inside scene 1 immediately masks scene 1, arc 0, and story while arc 1 stays live."""
    chat = story_chat(84)  # 10 scenes -> 2 arcs (0–39, 40–79) + story
    with make_client(migrated, **ON) as c:
        sync(c, chat)
        assert drain(migrated) == 13  # 10 scenes + 2 arcs + 1 story
        v_before = view(migrated, c, chat)
        arc0_before = v_before["arcs"][0]["summary"]["id"]
        arc1_before = v_before["arcs"][1]["summary"]["id"]
        cid = conv_id(c, chat)
        gen_key = active_generation(db, "summarize").key

        # Edit turn 10 (position 20, inside scene 1: turns 8–15)
        chat.edit(20, "Turn 10 rewritten after plot change.")
        sync(c, chat)

        # Immediately BEFORE draining any worker job:
        v_masked = view(migrated, c, chat)
        assert v_masked["scenes"][1]["summary"] is None
        assert v_masked["scenes"][0]["summary"] is not None
        assert len(v_masked["arcs"]) == 1  # arc 0 block has a missing scene so only arc 1 chunk is complete
        assert v_masked["arcs"][0]["chunk"].index == 1
        assert v_masked["arcs"][0]["summary"]["id"] == arc1_before
        assert v_masked["story"] is None  # story referenced arc 0 -> immediately masked
        assert not v_masked["story_current"]

        # Read-time packet_lines also masks stale story/arc0/scene1 immediately
        lines = summaries.packet_lines(db, _head(db, cid), gen_key, [], "Turn 10 begins", set(), mask_sentences=True)
        assert all("Turn 10 begins" not in ln.text for ln in lines)
        assert all('kind="story"' not in ln.xml for ln in lines)

        # Re-draining rewrites ONLY scene 1, arc 0, and story (3 calls); arc 1 keeps its exact UUID.
        calls = 0

        def count(system: str, user: str) -> tuple[dict, str]:
            nonlocal calls
            calls += 1
            return stub(system, user)

        assert drain(migrated, count) == 3
        assert calls == 3
        v_after = view(migrated, c, chat)
        assert v_after["story_current"]
        assert v_after["arcs"][0]["summary"]["id"] != arc0_before
        assert v_after["arcs"][1]["summary"]["id"] == arc1_before
        assert "Turn 10 rewritten" in v_after["scenes"][1]["summary"]["text"]


def test_k35_story_prompt_hard_cap_at_150_and_500_scenes():
    """K35: story_prompt input stays strictly bounded at 1,200+ and 4,000+ turns while keeping origin + newest + tail."""
    # 30 arcs (150 scenes = 1,200 turns) + 3 trailing scenes, ~1,600 chars each (~52k chars uncapped)
    items = [
        {"level": "arc", "first_turn": i * 40, "last_turn": i * 40 + 39,
         "text": f"Arc {i} summary: " + ("narrative detail " * 90)}
        for i in range(30)
    ] + [
        {"level": "scene", "first_turn": 1200 + j * 8, "last_turn": 1200 + j * 8 + 7,
         "text": f"Tail scene {j} detail."}
        for j in range(3)
    ]
    prompt = summaries.story_prompt(items)
    assert prompt.startswith("ARCS AND SCENES:\n\n")
    assert "... (earlier arcs omitted for length)" in prompt
    assert "[turns 0–39]" in prompt  # earliest origin arc preserved
    assert "[turns 1160–1199]" in prompt  # newest arc preserved
    for j in range(3):
        assert f"Tail scene {j} detail." in prompt  # all trailing scenes preserved
    assert len(prompt) <= summaries.STORY_INPUT_CHARS + 200

    # Extreme 100-arc (4,000-turn) stress test stays under the exact same ceiling
    huge = [
        {"level": "arc", "first_turn": i * 40, "last_turn": i * 40 + 39,
         "text": f"Arc {i}: " + ("event " * 260)}
        for i in range(100)
    ]
    huge_prompt = summaries.story_prompt(huge)
    assert len(huge_prompt) <= summaries.STORY_INPUT_CHARS + 200
    assert "[turns 0–39]" in huge_prompt
    assert "[turns 3960–3999]" in huge_prompt


def test_k30_split_sentences_and_mask_leaks_unit():
    assert summaries.split_sentences('하나가 항구에 도착했다. "카이토가 웃었다!" 정말일까?\nハナは着いた。明朝出発する。') == [
        "하나가 항구에 도착했다.",
        '"카이토가 웃었다!"',
        "정말일까?",
        "ハナは着いた。",
        "明朝出発する。",
    ]

    # Multi-sentence text with 1 leaking sentence strips ONLY the leaking sentence
    sec = {"holders": ["하나"], "open": ["카이토"], "text": "하나 knows: 붉은 봉인은 탑 지하에 숨겨져 있다"}
    present = frozenset(["카이토"])
    text = (
        "두 사람은 비 오는 항구에서 재회했다. "
        "붉은 봉인은 탑 지하에 숨겨져 있다. "
        "그들은 내일 새벽 시장에서 다시 만나기로 했다."
    )
    cleaned, leaked = summaries.mask_leaks(text, [sec], present)
    assert leaked == [sec]
    assert "항구에서 재회했다" in cleaned
    assert "새벽 시장에서 다시 만나기로 했다" in cleaned
    assert "붉은 봉인" not in cleaned
    assert summaries.leaks(cleaned, [sec], present) == []

    # Single-sentence leak falls back to full hold ("")
    only_one, leaked_one = summaries.mask_leaks("붉은 봉인은 탑 지하에 숨겨져 있다.", [sec], present)
    assert only_one == "" and leaked_one == [sec]

    # Clean text returns untouched without leaking
    clean_text = "두 사람은 비 오는 항구에서 차를 마셨다. 저녁에 헤어졌다."
    same, none_leaked = summaries.mask_leaks(clean_text, [sec], present)
    assert same == clean_text and none_leaked == []

    # Cross-sentence valueless secret split ("김하나 possesses 은열쇠"): iterative re-check guarantees 0 residual leak
    valueless_sec = {
        "holders": ["김하나"],
        "open": ["이카이토"],
        "subject": "김하나",
        "predicate": "possesses",
        "text": "김하나 possesses 은열쇠",
    }
    split_text = "김하나는 밤늦게 정원을 걸었다. 탁자 위에 은열쇠가 반짝였다. 별빛이 밝았다."
    assert summaries.leaks(split_text, [valueless_sec], frozenset(["이카이토"]))  # combined text leaks
    cleaned_v, leaked_v = summaries.mask_leaks(split_text, [valueless_sec], frozenset(["이카이토"]))
    assert leaked_v == [valueless_sec]
    assert summaries.leaks(cleaned_v, [valueless_sec], frozenset(["이카이토"])) == []
    assert "별빛이 밝았다." in cleaned_v


def test_k30_packet_v22_sentence_masking_vs_v21_hold_unlisted_and_narrator(migrated, db):
    """End-to-end K30: packet-v22 masks only the leaking sentence; packet-v21 keeps full hold; unlisted holds always."""
    chat = story_chat(14)  # 1 due scene (0–7) + story
    secret_text = "붉은 봉인은 탑 지하 금고에 숨겨져 있다"
    sec_row = {
        "holders": ["Hana"],
        "open": ["Kaito"],
        "turn": 2,
        "position": 4,
        "text": f"Hana knows: {secret_text}",
    }
    leaking_story = (
        "Hana and Kaito met at the rainy harbor. "
        f"Secretly, {secret_text}. "
        "They agreed to depart for the northern pass at dawn."
    )

    def story_stub(system: str, user: str) -> tuple[dict, str]:
        if system == summaries.STORY_PROMPT:
            return {"summary": leaking_story}, "{}"
        return {"summary": "Harbor arrival and dawn travel plan."}, "{}"

    with make_client(migrated, **ON, **EMB, embedder=FakeEmbedder()) as c:
        sync(c, chat)
        assert drain(migrated, story_stub) == 2  # 1 scene + 1 story
        cid = conv_id(c, chat)
        head = _head(db, cid)
        gen_key = active_generation(db, "summarize").key

        # Mark the secret as listed in both scene & story coverage so unlisted() is empty
        db.execute(
            "UPDATE summary SET coverage = jsonb_set(coalesce(coverage, '{}'::jsonb), '{secrets}', %s::jsonb)"
            " WHERE conversation_id = %s",
            (f'["{summaries.secret_key(sec_row)}"]', cid),
        )
        present = frozenset(["kaito"])

        # packet-v22 path (mask_sentences=True): keeps clean sentences, strips leaking sentence, 0 leak
        hidden_v22: list[dict[str, Any]] = []
        lines_v22 = summaries.packet_lines(
            db, head, gen_key, [sec_row], "harbor", set(),
            present=present, hidden_entries=hidden_v22, mask_sentences=True,
        )
        story_v22 = [ln for ln in lines_v22 if 'kind="story"' in ln.xml]
        assert len(story_v22) == 1
        assert "rainy harbor" in story_v22[0].xml
        assert "northern pass at dawn" in story_v22[0].xml
        assert "붉은 봉인" not in story_v22[0].xml
        assert summaries.leaks(story_v22[0].content, [sec_row], present) == []
        assert summaries.leaks(story_v22[0].text, [sec_row], present) == []
        assert hidden_v22 == []

        # packet-v21 path (mask_sentences=False): legacy full hold (ADR 0027 replay fidelity)
        hidden_v21: list[dict[str, Any]] = []
        lines_v21 = summaries.packet_lines(
            db, head, gen_key, [sec_row], "harbor", set(),
            present=present, hidden_entries=hidden_v21, mask_sentences=False,
        )
        assert not [ln for ln in lines_v21 if 'kind="story"' in ln.xml]
        assert any(h["why"] == "secret_gate" for h in hidden_v21)

        # Unlisted (late) secret MUST STILL hold the entire story even under packet-v22
        late_sec = {
            "holders": ["Hana"],
            "open": ["Kaito"],
            "turn": 3,
            "position": 6,
            "text": "Hana knows: the silver key opens the lighthouse vault",
        }
        hidden_late: list[dict[str, Any]] = []
        lines_late = summaries.packet_lines(
            db, head, gen_key, [sec_row, late_sec], "harbor", set(),
            present=present, hidden_entries=hidden_late, mask_sentences=True,
        )
        assert not [ln for ln in lines_late if 'kind="story"' in ln.xml]
        assert any(h["why"] == "secret_gate" for h in hidden_late)

        # Narrator mode omits <Story> completely
        assert c.put(f"/v1/conversations/{cid}/memory-mode", json={"narrator": "Kaito"}).status_code == 200
        res = recall(c, chat, "harbor", budget=2000)
        assert "<Story>" not in res["packet"]["text"]


def test_k30_write_time_sanitize_inputs_preserves_safe_sentences():
    sec = {"holders": ["Hana"], "open": ["Kaito"], "text": "Hana knows: the map is hidden under the floorboards"}
    items = [
        {"first_turn": 0, "last_turn": 7,
         "text": "Hana arrived at the cabin. The map is hidden under the floorboards. She lit a lantern."},
        {"first_turn": 8, "last_turn": 15,
         "text": "The map is hidden under the floorboards."},
        {"first_turn": 16, "last_turn": 23,
         "text": "Morning broke over the pine ridge."},
    ]
    sanitized = summaries._sanitize_inputs(items, [sec])
    assert "arrived at the cabin" in sanitized[0]["text"] and "lit a lantern" in sanitized[0]["text"]
    assert "floorboards" not in sanitized[0]["text"]
    assert sanitized[1]["text"] == "(left out: it repeats a secret)"
    assert sanitized[2]["text"] == "Morning broke over the pine ridge."


def test_packet_v22_arc_recall_fallback_when_no_scene_matches(migrated, db):
    """Under packet-v22, if no individual scene hits SCENE_MIN, a matching older arc is offered as kind='arc'."""
    chat = story_chat(52)  # 6 due scenes (0–47) -> 1 arc (0–39) + 1 tail scene (40–47)

    def arc_phrase_stub(system: str, user: str) -> tuple[dict, str]:
        if system == summaries.ARC_PROMPT:
            return {"summary": "별빛천문대 황금나침반을 둘러싼 다섯 장면의 긴 여정."}, "{}"
        return stub(system, user)

    with make_client(migrated, **ON) as c:
        sync(c, chat)
        assert drain(migrated, arc_phrase_stub) == 8  # 6 scenes + 1 arc + 1 story
        cid = conv_id(c, chat)
        head = _head(db, cid)
        gen_key = active_generation(db, "summarize").key

        # packet-v22 returns <Summary kind="arc"> fallback
        lines_v22 = summaries.packet_lines(
            db, head, gen_key, [], "별빛천문대 황금나침반", set(), mask_sentences=True,
        )
        arc_lines = [ln for ln in lines_v22 if 'kind="arc"' in ln.xml]
        assert len(arc_lines) == 1 and 'turns="0–39"' in arc_lines[0].xml

        # packet-v21 keeps legacy scene-only matching (no kind="arc")
        lines_v21 = summaries.packet_lines(
            db, head, gen_key, [], "별빛천문대 황금나침반", set(), mask_sentences=False,
        )
        assert not [ln for ln in lines_v21 if 'kind="arc"' in ln.xml]


def test_legacy_flat_story_serves_and_upgrades_cleanly_with_replay(migrated, db):
    """A pre-Phase-78 flat story over 6 scenes still serves, upgrades to arc+tail cleanly, and replays historically."""
    chat = story_chat(52)  # 6 due scenes (0–47)
    with make_client(migrated, **ON) as c:
        sync(c, chat)
        cid = conv_id(c, chat)
        head = _head(db, cid)
        gen = active_generation(db, "summarize")

        # Drain ONLY the 6 scene jobs (stop before arc/story)
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
            scene_jobs = {"summarize": (gen.key, lambda cn, job: summaries.process(cn, job, stub, gen))}
            for _ in range(6):
                assert run_once(conn, scene_jobs)
        # Clear any auto-queued arc job and manually insert a pre-Phase-78 flat 6-scene story
        db.execute("DELETE FROM job WHERE kind = 'summarize' AND status = 'queued'")
        v_pre = view(migrated, c, chat)
        scene_ids = [s["summary"]["id"] for s in v_pre["scenes"]]
        assert len(scene_ids) == 6
        legacy_id = uuid7()
        db.execute(
            "INSERT INTO summary (id, conversation_id, generation, level, window_key, members,"
            " first_turn, last_turn, text, raw, coverage) VALUES (%s, %s, %s, 'story', %s, %s, 0, 47,"
            " 'Legacy flat six-scene story.', '{}'::jsonb, %s::jsonb)",
            (legacy_id, cid, gen.key, summaries.members_key(scene_ids), scene_ids, '{"scenes": 6, "secrets": []}'),
        )

        # Legacy flat story serves cleanly while arcs_done == 0
        v_legacy = view(migrated, c, chat)
        assert v_legacy["story"]["id"] == legacy_id
        assert v_legacy["story"]["text"] == "Legacy flat six-scene story."
        assert not v_legacy["story_current"]
        assert v_legacy["arcs_due"] == 1 and v_legacy["arcs_done"] == 0
        t_before = db.execute("SELECT now() AS t").fetchone()["t"]
        time.sleep(0.02)

        # Upgrading via schedule_story (as extract-history does) builds arc 0 then hierarchical story
        assert summaries.schedule_story(db, cid, head, gen.key) == 1
        assert drain(migrated) == 2  # arc 0 + hierarchical story
        v_upgraded = view(migrated, c, chat)
        assert v_upgraded["story_current"]
        assert v_upgraded["arcs_done"] == 1
        assert v_upgraded["story"]["text"] == "Story of 0–39, 40–47"

        # ADR 0027 historical replay at t_before still returns the exact legacy flat story
        replay_lines = summaries.packet_lines(
            db, head, gen.key, [], "Turn 0", set(), known_at=t_before, mask_sentences=False,
        )
        assert any("Legacy flat six-scene story." in ln.text for ln in replay_lines)


def test_branch_and_archive_roundtrip_with_arcs(migrated, database_url_factory, tmp_path: Path, db):
    """Branch inheritance copies complete arcs without re-calling LLM; archive export/restore preserves level='arc'."""
    chat = story_chat(84)  # 10 scenes -> 2 arcs + story
    with make_client(migrated, **ON) as c:
        sync(c, chat)
        assert drain(migrated) == 13
        v_origin = view(migrated, c, chat)
        assert v_origin["arcs_done"] == 2

        # Branch after 52 replied turns (104 messages -> index 103) -> 6 due scenes (1 complete arc + 1 tail scene)
        br = chat.branch(103, "ArcBranch")
        br.user("Branched turn.")
        sync(c, br)
        br_cid = conv_id(c, br)

        # Branch inherited 6 scenes + 1 complete arc; ONLY story should be queued (0 scene jobs, 0 arc jobs!)
        br_jobs = db.execute(
            "SELECT payload->>'level' AS level FROM job WHERE conversation_id = %s AND kind = 'summarize'"
            " AND status = 'queued' ORDER BY id",
            (br_cid,),
        ).fetchall()
        assert [j["level"] for j in br_jobs] == ["story"]
        v_br = view(migrated, c, br)
        assert v_br["due"] == 6 and v_br["done"] == 6
        assert v_br["arcs_due"] == 1 and v_br["arcs_done"] == 1
        assert v_br["arcs"][0]["summary"]["id"] != v_origin["arcs"][0]["summary"]["id"]  # fresh UUID, remapped members
        assert drain(migrated) == 1  # only story built from inherited arc + tail scene
        assert view(migrated, c, br)["story_current"]

    # Archive export -> restore into fresh DB preserves all level='arc' rows cleanly
    arc_path = tmp_path / f"phase78{archive.SUFFIX}"
    archive.export_file(migrated, str(arc_path))
    target = database_url_factory()
    done = archive.restore_file(target, str(arc_path))
    assert len(done.conversations) == 2
    with psycopg.connect(target, row_factory=dict_row) as tconn:
        arc_rows = tconn.execute(
            "SELECT level, first_turn, last_turn FROM summary WHERE level = 'arc' ORDER BY first_turn, id"
        ).fetchall()
        assert len(arc_rows) == 3  # 2 from origin + 1 from branch
        assert all(r["level"] == "arc" for r in arc_rows)


def test_claim_gates_summarize_behind_active_extract_per_conversation(migrated, db):
    """claim() holds summarize jobs behind active extract jobs of the same conversation & generation,
    never blocking other conversations, dead extracts, or extract-disabled workers."""
    chat_a, chat_b = story_chat(14), story_chat(14)
    with make_client(migrated, **ON) as c:
        sync(c, chat_a)
        sync(c, chat_b)
        cid_a, cid_b = conv_id(c, chat_a), conv_id(c, chat_b)
        ex_key = active_generation(db, "extract").key
        sm_key = active_generation(db, "summarize").key

        # Clear chat_b's extract jobs so only chat_b's summarize job remains; give chat_a's summarize higher priority
        db.execute("UPDATE job SET status = 'done' WHERE conversation_id = %s AND kind = 'extract'", (cid_b,))
        db.execute(
            "UPDATE job SET priority = 1 WHERE conversation_id = %s AND kind = 'summarize'",
            (cid_a,),
        )
        db.execute(
            "UPDATE job SET priority = 50 WHERE conversation_id = %s AND kind = 'summarize'",
            (cid_b,),
        )
        db.execute(
            "UPDATE job SET priority = 100 WHERE conversation_id = %s AND kind = 'extract'",
            (cid_a,),
        )

        handled = {"extract": ex_key, "summarize": sm_key}
        # chat_b has no active extract -> its summarize (priority 50) is claimable ahead of chat_a's extract (100),
        # while chat_a's summarize (priority 1) MUST wait behind chat_a's active extract!
        first = extraction.claim(db, handled)
        assert first is not None and first["kind"] == "summarize" and str(first["conversation_id"]) == cid_b
        extraction.finish(db, first["id"], "done", first["locked_at"])

        # Now only chat_a jobs remain: extract must be claimed even though chat_a's summarize has priority 1
        second = extraction.claim(db, handled)
        assert second is not None and second["kind"] == "extract" and str(second["conversation_id"]) == cid_a
        extraction.finish(db, second["id"], "dead", second["locked_at"])

        # Mark remaining chat_a extract jobs dead -> dead extracts must NOT block summarize
        db.execute(
            "UPDATE job SET status = 'dead' WHERE conversation_id = %s AND kind = 'extract' AND status = 'queued'",
            (cid_a,),
        )
        third = extraction.claim(db, handled)
        assert third is not None and third["kind"] == "summarize" and str(third["conversation_id"]) == cid_a
        extraction.finish(db, third["id"], "done", third["locked_at"])

    # When extract is not in handled (extract disabled), summarize is never gated even if extract jobs exist
    chat_c = story_chat(14)
    with make_client(migrated, **ON) as c:
        sync(c, chat_c)
        cid_c = conv_id(c, chat_c)
        sm_key = active_generation(db, "summarize").key
        claimed = extraction.claim(db, {"summarize": sm_key})
        assert claimed is not None and claimed["kind"] == "summarize" and str(claimed["conversation_id"]) == cid_c


def test_backfill_extract_then_summarize_runs_scenes_arcs_story_once(migrated, db):
    """Under concurrent extract + summarize backfill with secrets, all extracts run before summarize,
    yielding 0 duplicate scenes, 0 obsolete arcs, and exact minimal summary calls."""
    from memeval import stub_extractor

    chat = story_chat(44)  # 5 due scenes -> 1 arc + 1 story
    chat.messages[10]["data"] = "Hana keeps a secret from Kaito: the ledger is forged."
    chat.messages[30]["data"] = "Hana keeps a secret from Kaito: the key is under the floor."
    with make_client(migrated, **ON, extract_backfill=100) as c:
        sync(c, chat)
        cid = conv_id(c, chat)
        ex_gen = active_generation(db, "extract")
        sm_gen = active_generation(db, "summarize")

        def ex_handler(conn, job):
            st = extraction.process_extract(conn, job, stub_extractor, ex_gen, 8)
            if st == "done":
                with conn.transaction():
                    if not summaries.has_pending_extract(conn, job["conversation_id"], ex_gen.key,
                                                         exclude_job_id=job["id"]):
                        summaries.schedule_stale(conn, job["conversation_id"], sm_gen.key, priority=job["priority"])
            return st

        jobs = {
            "extract": (ex_gen.key, ex_handler),
            "summarize": (sm_gen.key, lambda conn, job: summaries.process(conn, job, stub, sm_gen)),
        }
        order: list[str] = []
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as wconn:
            for _ in range(200):
                j = extraction.claim(wconn, {k: v[0] for k, v in jobs.items()})
                if j is None:
                    break
                order.append(j["kind"])
                st = jobs[j["kind"]][1](wconn, j)
                extraction.finish(wconn, j["id"], st, j["locked_at"])

        # Every extract ran before the first summarize
        first_sum = order.index("summarize")
        assert all(k == "extract" for k in order[:first_sum])
        assert all(k == "summarize" for k in order[first_sum:])

        # Exact minimal summary rows & jobs: 5 scenes + 1 arc + 1 story, 0 discarded, 0 obsolete!
        counts = {
            r["level"]: r["n"]
            for r in db.execute(
                "SELECT level, count(*) AS n FROM summary WHERE conversation_id = %s GROUP BY 1", (cid,)
            ).fetchall()
        }
        assert counts == {"scene": 5, "arc": 1, "story": 1}
        assert db.execute(
            "SELECT count(*) AS n FROM summary WHERE conversation_id = %s AND discarded_at IS NOT NULL", (cid,)
        ).fetchone()["n"] == 0
        assert db.execute(
            "SELECT count(*) AS n FROM job WHERE conversation_id = %s AND kind = 'summarize' AND status = 'obsolete'",
            (cid,),
        ).fetchone()["n"] == 0


def test_schedule_arcs_defers_while_member_scene_jobs_queued_or_unlisted(migrated, db):
    """When all 5 scenes of an arc are queued for rewrite (late secret), finishing scenes 1–4 must NOT
    queue premature arc jobs; only after scene 5 finishes is exactly 1 arc job queued (0 obsolete)."""
    from memeval import stub_extractor
    from test_extraction import drain as drain_facts

    chat = story_chat(44)  # 5 scenes -> 1 arc + 1 story
    with make_client(migrated, **ON) as c:
        sync(c, chat)
        assert drain(migrated) == 7  # 5 scenes + 1 arc + 1 story
        cid = conv_id(c, chat)
        head = db.execute("SELECT head_commit_id FROM conversation WHERE id = %s", (cid,)).fetchone()["head_commit_id"]
        sm_key = active_generation(db, "summarize").key

        # Add a late secret on turn 44 (within NEAR of scene 4, and window_secrets covers all scenes after it?
        # Place it on turn 2 via edit or turn 0? Put on turn 44 -> wait: window_secrets checks turn <= last_turn + NEAR.
        # Add secret on turn 4 by editing turn 4's content via sync so all 5 scenes (last_turn >= 7) become unlisted!)
        chat.messages[8]["data"] = "Hana keeps a secret from Kaito: the harbor chart is fake."
        sync(c, chat)
        drain_facts(migrated, stub_extractor)
        head = db.execute("SELECT head_commit_id FROM conversation WHERE id = %s", (cid,)).fetchone()["head_commit_id"]
        # Drain the edited scene 0 if re-queued, then check schedule_stale for scenes 1..4
        secrets = memory_view(db, head, active_generation(db, "extract").key)["secrets"]
        assert secrets, "expected secret extracted from edited turn 4"
        queued_stale = summaries.schedule_stale(db, cid, sm_key, priority=summaries.BACKFILL_PRIORITY)
        assert queued_stale >= 4

        # Process scenes one by one while other scene jobs remain queued: NO premature arc job should be queued!
        sm_gen = active_generation(db, "summarize")
        arc_jobs_before_last = 0
        with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as wconn:
            while True:
                rem = wconn.execute(
                    "SELECT count(*) AS n FROM job WHERE conversation_id = %s AND kind = 'summarize'"
                    " AND status = 'queued' AND payload->>'level' = 'scene'", (cid,)
                ).fetchone()["n"]
                if rem == 0:
                    break
                j = extraction.claim(wconn, {"summarize": sm_gen.key})
                assert j is not None and j["payload"]["level"] == "scene"
                st = summaries.process(wconn, j, stub, sm_gen)
                extraction.finish(wconn, j["id"], st, j["locked_at"])
                if rem > 1:
                    arc_jobs_before_last += wconn.execute(
                        "SELECT count(*) AS n FROM job WHERE conversation_id = %s AND kind = 'summarize'"
                        " AND status = 'queued' AND payload->>'level' = 'arc'", (cid,)
                    ).fetchone()["n"]

        assert arc_jobs_before_last == 0
        queued_arcs = db.execute(
            "SELECT count(*) AS n FROM job WHERE conversation_id = %s AND kind = 'summarize'"
            " AND status = 'queued' AND payload->>'level' = 'arc'", (cid,)
        ).fetchone()["n"]
        assert queued_arcs == 1
        assert drain(migrated) == 2  # exactly 1 arc + 1 story
        assert db.execute(
            "SELECT count(*) AS n FROM job WHERE conversation_id = %s AND kind = 'summarize' AND status = 'obsolete'",
            (cid,),
        ).fetchone()["n"] == 0
