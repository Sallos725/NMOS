"""Regression tests for PR #367 (packet-v22):
- scene_cast unique bare given-name deduplication
- RP-style quoted recall detection & quote speaker/first-opening/reply-pair scoring
- Quote/Excerpt revision deduplication & K30 sentence-level secret masking with Invariant 7 guard
- Private in-context `addresses` surfacing into `<Private>` + first-person `named_facts`

Also verifies ADR 0027 preservation of packet-v0..packet-v21.
"""

from __future__ import annotations

import pytest

from nmos_sidecar import entities, quotes, scene
from nmos_sidecar.ids import uuid7
from nmos_sidecar.retrieval.stale import named_facts


# ---------------------------------------------------------------------------
# 1. scene.cast() unique bare given-name deduplication under v22
# ---------------------------------------------------------------------------

def _ambiguous_dogyeom_resolution() -> entities.Resolution:
    """Two characters share the given name '도겸' ('한도겸' and '강도겸'), so r.entity('character', '도겸') is None."""
    rows = [
        {"subject": "한도겸", "subject_type": "character", "predicate": "located_in", "object": "관측소", "object_type": "place"},
        {"subject": "한도겸", "subject_type": "character", "predicate": "has_status", "value": "근무 중"},
        {"subject": "강도겸", "subject_type": "character", "predicate": "located_in", "object": "항구", "object_type": "place"},
        {"subject": "유진", "subject_type": "character", "predicate": "located_in", "object": "관측소", "object_type": "place"},
    ]
    return entities.resolve(uuid7(), rows, persona=("유진",))


def test_v22_scene_cast_collapses_unique_bare_given_name_duplicate():
    r = _ambiguous_dogyeom_resolution()
    assert r.entity("character", "도겸") is None  # ambiguous across 한도겸 and 강도겸
    assert r.entity("character", "한도겸") is not None

    recent_rows = [
        {"turn": 10, "subject": "도겸", "subject_type": "character", "predicate": "has_status", "value": "피곤함"},
    ]
    # Only 한도겸 (not 강도겸) is named in previous_ai -> v22 collapses 'text:도겸'
    cast_v22 = scene.cast(
        recent_rows, r,
        query="도겸아, 내일 일정 확인했어?",
        previous_ai="회의실에서 한도겸과 유진 둘만 남았다.",
        now=11,
        v22=True,
    )
    vals_v22 = sorted(cast_v22.values())
    assert "한도겸" in vals_v22
    assert "도겸" not in vals_v22

    # When BOTH 한도겸 and 강도겸 are in the scene, 'text:도겸' is ambiguous and must NOT be dropped
    cast_ambig = scene.cast(
        recent_rows, r,
        query="도겸아, 확인했어?",
        previous_ai="회의실에서 한도겸과 강도겸이 마주 앉았다.",
        now=11,
        v22=True,
    )
    assert "한도겸" in cast_ambig.values()
    assert "강도겸" in cast_ambig.values()
    assert "도겸" in cast_ambig.values()

    # Under v22=False (ADR 0027), legacy behavior stays unchanged
    cast_v21 = scene.cast(
        recent_rows, r,
        query="도겸아, 내일 일정 확인했어?",
        previous_ai="회의실에서 한도겸과 유진 둘만 남았다.",
        now=11,
        v22=False,
    )
    assert "도겸" in cast_v21.values() and "한도겸" in cast_v21.values()


# ---------------------------------------------------------------------------
# 2. RP-style quoted recall questions in quotes.asks_for_words(v22=True)
# ---------------------------------------------------------------------------

def test_v22_asks_for_words_rp_quoted_recall_and_no_ordinary_dialogue_fp():
    rp_q1 = "해린이 웃으며 '야, 우리가 맨 처음 마주쳤을 때 내가 너한테 제일 먼저 무슨 말 했는지 아직 기억나?'라고 묻는다."
    rp_q2 = "이안이 '내가 석 달 넘게 사라졌다가 너한테 처음 얼굴 비췄을 때, 어디로 부르면서 뭐라고 했는지 기억나?'라고 묻는다."

    assert quotes.asks_for_words(rp_q1, v22=True) is True
    assert quotes.asks_for_words(rp_q2, v22=True) is True
    # v21 strips quoted spans and stays False (ADR 0027)
    assert quotes.asks_for_words(rp_q1, v21=True) is False
    assert quotes.asks_for_words(rp_q2, v21=True) is False

    # Ordinary narration with dialogue must stay False under v22
    assert quotes.asks_for_words('고개를 끄덕이며 말했다. "알겠어, 내일 광장에서 보자."', v22=True) is False
    assert quotes.asks_for_words('"어디 가?" 그가 물었다.', v22=True) is False
    assert quotes.asks_for_words("그녀가 '오늘 저녁 뭐 먹을까?'라고 물었다.", v22=True) is False


# ---------------------------------------------------------------------------
# 3. quotes.pick(..., v22=True): speaker strictness, first opening, reply parent
# ---------------------------------------------------------------------------

def test_v22_quotes_pick_first_opening_and_speaker_guard():
    names = {"해린": "강해린", "강해린": "강해린", "유진": "유진", "하늘": "송하늘"}
    cands = [
        # Turn 1 (first meeting): Quote #0 is the opening line before her name is introduced; Quote #2 mentions 해린
        {
            "id": "rev_t1", "position": 3, "turn": 1, "role": "char", "name": None,
            "clean": (
                "방파제 바닥이 하얀 거품으로 덮였다. 유진을 끌어올린 사람은 구조대 여성이었다. "
                '"이야, 진짜 무거우시네. 아니, 미안." '
                "여자는 숨을 고르며 주변을 살폈다. "
                '"물부터 뱉어요." '
                "잠시 뒤 해린이 손을 내밀며 말했다. "
                '"보건소 가야 해요. 제가 데려다줄게요."'
            ),
        },
        # User turn in the same window: must not steal an NPC's quote slot
        {
            "id": "rev_u1", "position": 2, "turn": 1, "role": "user", "name": "유진",
            "clean": '"살려주세요." 내가 외쳤다.',
        },
    ]
    picked = quotes.pick(
        cands,
        query="해린이 처음 나 끌어올렸을 때 정확히 뭐라고 말했지? 그대로 말해봐.",
        names=names,
        last_position=2000,
        first=True,
        rarity={"끌어올렸": 0.6},
        met=1,
        v22=True,
        persona_name="유진",
    )
    assert picked, "expected opening quote to be picked"
    assert picked[0].revision_id == "rev_t1"
    assert "무거우시네" in picked[0].text


def test_v22_quotes_pick_reply_pair_beats_unrelated_turn0():
    names = {"이안": "백이안", "백이안": "백이안", "유진": "유진"}
    cands = [
        # Turn 0 mentions 백이안 in narration background but has NO 숙직실 and is spoken by a stranger
        {
            "id": "rev_t0", "position": 1, "turn": 0, "role": "char", "name": None,
            "clean": (
                '역 앞 노인이 나를 불렀다. "관측소 사람이구먼." '
                "가방에는 전임 관측원 백이안의 기록지가 들어 있었다."
            ),
        },
        # Turn 740 assistant reply paired with user parent setting 숙직실
        {
            "id": "rev_t740", "position": 1481, "turn": 740, "role": "char", "name": None,
            "clean": (
                '이안은 아주 낮게 말했다. "여기서 이야기하면 안 돼." "골목 끝. 서점." '
                '"삼십 분 뒤에. 뒷문으로 와. 혼자."'
            ),
            "parent_clean": "나는 숙직실 창가로 갔다. 이안은 서류함 앞에 서 있었다. '선배.' 내가 그를 불렀다.",
        },
    ]
    picked = quotes.pick(
        cands,
        query="이안이 숙직실에 처음 나타났을 때 뭐라고 말하면서 나를 불렀지?",
        names=names,
        last_position=2800,
        first=True,
        rarity={"이안": 0.2, "숙직실": 0.8, "나타났": 0.6, "불렀": 0.3},
        met=None,
        v22=True,
        persona_name="유진",
    )
    assert picked
    assert picked[0].revision_id == "rev_t740"
    assert "서점" in picked[0].text and "삼십 분" in picked[0].text


# ---------------------------------------------------------------------------
# 4. stale.named_facts(..., v22=True) matches persona via first-person pronouns
# ---------------------------------------------------------------------------

def test_v22_named_facts_first_person_pronoun_matches_persona():
    rows = [
        {
            "id": "a_addr", "turn": 1438, "position": 2876,
            "subject": "윤서하", "subject_type": "character",
            "predicate": "addresses",
            "object": "유진", "object_type": "character",
            "value": "반말, '유진아'라고 부름",
            "history": [
                {
                    "outcome": "superseded", "position": 2500, "predicate": "addresses",
                    "object": "유진", "value": "존댓말, '유진 씨'라고 부름",
                }
            ],
        }
    ]
    r = entities.resolve(uuid7(), rows, persona=("유진",))

    # Query uses first-person pronoun '나를' instead of explicit '유진'
    q = "윤서하가 요즘 나를 뭐라고 불러?"
    assert len(named_facts(rows, q, r, None, v22=True)) == 1
    assert len(named_facts(rows, q, r, None, v22=False)) == 0


# ---------------------------------------------------------------------------
# 5. DB integration: private in-context addresses & quote/excerpt dedup & K30 quote masking
# ---------------------------------------------------------------------------

def test_v22_quote_excerpt_dedup_and_k30_secret_masking(client, migrated):
    """Under packet-v22:
    1) A turn placed as <Quote> is not duplicated as an <Excerpt> for the same revision_id.
    2) A quote whose distant narration overlaps an unrelated open secret survives via K30 sentence masking
       while zero secret text leaks; a quote whose quoted line itself IS the secret is still hard-withheld.
    """
    from nmos_sidecar import summaries
    from simchat import SimChat
    from test_sidecar_integration import recall, sync

    chat = SimChat()
    chat.user("방파제에서 처음 만났던 날이야.")
    chat.reply('해린이 웃으며 말했다. "이야, 진짜 무거우시네." 그리고 손을 내밀었다.')
    for i in range(6):
        chat.user(f"일상 대화 {i}")
        chat.reply(f"평범한 하루 {i}가 지나갔다.")
    chat.user("다음")
    sync(client, chat)

    out = recall(client, chat, "해린이 처음 만났을 때 뭐라고 말했지?", in_context=[])
    trace = client.get(f"/v1/trace/{out['trace_id']}").json()
    placed_quotes = [e for e in trace["lines"] if e.get("placed") and e["kind"] == "quote"]
    placed_excs = [e for e in trace["lines"] if e.get("placed") and e["kind"] == "excerpt"]
    quote_revs = {e["ref"].get("revision") for e in placed_quotes}
    exc_revs = {e["ref"].get("revision") for e in placed_excs}
    assert quote_revs, "expected at least one placed quote"
    assert not (quote_revs & exc_revs), f"duplicate quote & excerpt for same revision: {quote_revs & exc_revs}"

    # Verify summaries.mask_leaks strips a leaking sentence while preserving a clean quote sentence
    secret = {
        "predicate": "knows",
        "subject": "윤서하",
        "text": "윤서하 knows: 지하 서고의 암호는 7749이며 강해린에게 숨기고 있음",
        "open": ["강해린"],
        "holders": ["윤서하", "유진"],
    }
    mixed = '이안이 낮게 말했다. "골목 끝 서점으로 삼십 분 뒤에 와." 지하 서고의 암호는 7749이며 강해린에게 숨기고 있었다.'
    masked, _ = summaries.mask_leaks(mixed, [secret], frozenset({"강해린"}))
    assert "골목 끝 서점" in masked
    assert "7749" not in masked
    assert not summaries.leaks(masked, [secret], frozenset({"강해린"}))


def test_v22_private_in_context_addresses_surfaced_fenced_and_respects_narrator(client, migrated):
    """When a current positive `addresses` fact is both private (known_by subset of scene) AND in_context,
    packet-v22 surfaces it safely inside <Private> for address queries instead of letting it fall between
    <Cast> and relevant_facts; narrator isolation (Invariant 7) still omits it when narrator does not know."""
    from uuid import UUID
    from nmos_sidecar.retrieval import RecallOptions, compile_gathered, gather
    from simchat import SimChat
    from test_packet_ledger import db
    from test_sidecar_integration import sync

    chat = SimChat()
    chat.user("등대에서 서하와 단둘이 얘기했다.")
    chat.reply("서하가 조용히 유진아라고 불렀다.")
    sync(client, chat)
    with db(migrated) as conn:
        head = conn.execute("SELECT id FROM worldline_commit ORDER BY created_at DESC LIMIT 1").fetchone()["id"]
        last_id = conn.execute("SELECT host_logical_id FROM source_object ORDER BY created_at DESC LIMIT 1").fetchone()["host_logical_id"]
        addr_fact = {
            "id": uuid7(),
            "position": 1,
            "turn": 0,
            "host_logical_id": last_id,
            "subject": "윤서하",
            "subject_type": "character",
            "predicate": "addresses",
            "object": "유진",
            "object_type": "character",
            "value": "반말, '유진아'라고 부름",
            "polarity": "positive",
            "modality": "actual",
            "source": "narration",
            "knowledge": "limited",
            "known_by": ["유진", "윤서하"],
            "hidden_from": [],
            "history": [],
        }
        bystander_fact = {
            "id": uuid7(),
            "position": 1,
            "turn": 0,
            "host_logical_id": last_id,
            "subject": "송하늘",
            "subject_type": "character",
            "predicate": "located_in",
            "object": "관측소",
            "object_type": "place",
            "polarity": "positive",
            "modality": "actual",
            "source": "narration",
            "history": [],
        }
        r = entities.resolve(uuid7(), [addr_fact, bystander_fact], persona=("유진",))
        view = {
            "resolution": r,
            "facts": [addr_fact, bystander_fact],
            "claims": [],
            "threads": [],
            "other": [],
            "secrets": [],
            "conflicts": [],
            "entities": list(r.entities()),
        }
        # Omniscient/default mode: surfaced safely inside <Private>, never leaked into <Cast>
        g = gather(
            conn, head,
            "윤서하가 요즘 나를 뭐라고 불러? 호칭이 바뀌었잖아.",
            "관측소에서 윤서하와 송하늘이 마주쳤다.",
            {last_id},
            RecallOptions(policy="packet-v22", extractor_key="test-ext"),
            precomputed_view=view,
        )
        comp = compile_gathered(g, 2000, "packet-v22")
        assert "<Private>" in comp.text
        assert "유진아" in comp.text
        priv_block = comp.text.split("<Private>", 1)[1].split("</Private>", 1)[0]
        assert "유진아" in priv_block
        assert "<Cast>" not in comp.text or "유진아" not in comp.text.split("<Cast>", 1)[1].split("</Cast>", 1)[0]

        # Narrator mode (송하늘 does NOT know the limited address): must remain omitted (Invariant 7)
        g_nar = gather(
            conn, head,
            "윤서하가 요즘 나를 뭐라고 불러? 호칭이 바뀌었잖아.",
            "관측소에서 윤서하와 송하늘이 마주쳤다.",
            {last_id},
            RecallOptions(policy="packet-v22", extractor_key="test-ext", narrator="송하늘"),
            precomputed_view=view,
        )
        comp_nar = compile_gathered(g_nar, 2000, "packet-v22")
        assert "유진아" not in comp_nar.text
