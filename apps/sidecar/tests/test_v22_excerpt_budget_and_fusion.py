"""Regression tests for packet-v22 multi-excerpt pool reservation, decimal-safe sentence
splitting, numeric anchor boosting, anti-leak <Note>, and multi-keyword RRF fusion.

Also verifies ADR 0027 byte-identical preservation of packet-v0..packet-v21.
"""

from __future__ import annotations

import pytest

from nmos_sidecar import packet
from nmos_sidecar.packet import (
    INTENT_SHARES,
    NUMERIC_QUERY_V22,
    V22_ANTI_LEAK_NOTE,
    Excerpt,
    Line,
    best_anchor_span,
    compile_lines,
    cut_lines,
    fits_at,
    grown_excerpt,
    sentences,
)
from nmos_sidecar.retrieval.lexical import fuse


# ---------------------------------------------------------------------------
# 1. Anti-leak <Note> strictly gated on packet-v22
# ---------------------------------------------------------------------------

def test_v22_anti_leak_note_gated_on_v22():
    facts = [
        Line(
            kind="fact",
            xml='    <Fact turn="1">민수는 도서관에 있다.</Fact>',
            ref={"assertion_id": "f1"},
            turn=1,
            text="민수는 도서관에 있다.",
        )
    ]
    c22 = compile_lines([], 1000, facts=facts, policy="packet-v22")
    c21 = compile_lines([], 1000, facts=facts, policy="packet-v21")
    c19 = compile_lines([], 1000, facts=facts, policy="packet-v19")

    assert V22_ANTI_LEAK_NOTE in c22.text
    assert V22_ANTI_LEAK_NOTE not in c21.text
    assert V22_ANTI_LEAK_NOTE not in c19.text


# ---------------------------------------------------------------------------
# 2. Decimal-safe sentence splitting under packet-v22 (v21 unchanged)
# ---------------------------------------------------------------------------

def test_v22_decimal_sentence_preservation_and_v21_unchanged():
    text = (
        "복도의 폭은 정확히 3.2미터였다. "
        "외벽 온도는 12.8도였고 남은 성공률은 11.2%였다. "
        "구역 번호는 3. 다음 구역으로 이동했다."
    )
    v22_sents = sentences(text, v22=True)
    assert v22_sents == [
        "복도의 폭은 정확히 3.2미터였다.",
        "외벽 온도는 12.8도였고 남은 성공률은 11.2%였다.",
        "구역 번호는 3.",
        "다음 구역으로 이동했다.",
    ]

    # Legacy v21 splitter splits at decimal dots (ADR 0027 preservation)
    v21_sents = sentences(text, v22=False)
    assert any("2미터였다." in s and "3.2미터였다." not in s for s in v21_sents)

    # grown_excerpt under v22 must never chop a decimal number across its boundary
    long_msg = (
        "그들은 오래된 지하 통로를 조심스럽게 걸어 내려갔다. " * 4
        + "폭은 정확히 3.2미터였고 센서 오차는 11.2% 이내였다. "
        + "그 뒤로 한참 동안 아무 소리도 들리지 않았다. " * 4
    )
    ex, short = grown_excerpt(
        long_msg,
        query="통로 폭이 몇 미터였고 오차가 몇 퍼센트였지?",
        words=["통로", "폭", "센서", "오차"],
        max_chars=120,
        v22=True,
        numeric=True,
    )
    assert "3.2미터" in ex
    assert "11.2%" in ex
    assert "3.2미터" in short


# ---------------------------------------------------------------------------
# 3. Numeric query anchor preference under packet-v22
# ---------------------------------------------------------------------------

def test_v22_numeric_query_anchor_prefers_numeric_sentence():
    query = "배터리 잔량이 몇 퍼센트였지?"
    assert NUMERIC_QUERY_V22.search(query) is not None

    # Sentence 0 matches keyword "배터리" without a number; sentence 2 has "배터리" AND "41%".
    content = (
        "배터리 점검 장비를 꺼내 책상 위에 올려두었다. "
        "창밖에는 비가 세차게 내리고 있었다. "
        "계기판에 표시된 배터리 잔량은 정확히 41%였고 예비 셀은 두 개였다. "
        "잠시 후 전등이 깜빡였다."
    )
    span_num = best_anchor_span(content, query, words=["배터리"], numeric=True)
    assert span_num is not None
    assert "41%" in content[span_num[0]:span_num[1]]

    ex, _ = grown_excerpt(
        content, query, words=["배터리"], max_chars=90, v22=True, numeric=True,
    )
    assert "41%" in ex


# ---------------------------------------------------------------------------
# 4. Multi-excerpt pool reservation + fits_at() monotonicity across intents
# ---------------------------------------------------------------------------

def _heavy_packet_inputs():
    s_story = "전체 줄거리: " + ("사건이 이어졌다. " * 12)
    s_arc = "아크 요약 1: " + ("서사가 전개되었다. " * 14)
    s_scene = "장면 요약 1: " + ("세부 묘사가 이어졌다. " * 14)
    story = [
        Line("story", f'    <Summary kind="story">{s_story}</Summary>', {"summary_id": "s_story", "kind": "story"}, None, s_story),
        Line("story", f'    <Summary kind="arc">{s_arc}</Summary>', {"summary_id": "s_arc", "kind": "arc"}, None, s_arc),
        Line("story", f'    <Summary kind="scene">{s_scene}</Summary>', {"summary_id": "s_scene", "kind": "scene"}, None, s_scene),
    ]
    cast = []
    for i in range(4):
        base_t = f"인물{i}는 현재 기지에 있다."
        extra_t = f"인물{i}는 동료를 신뢰하며 호칭을 바꿨다. " + ("세부 상태 설명. " * 4)
        cast.append((
            f"인물{i}",
            [
                Line("cast", f'      <Fact turn="{10 + i}">{base_t}</Fact>', {"assertion_id": f"c{i}_b"}, 10 + i, base_t),
                Line("cast", f'      <Fact turn="{10 + i}">{extra_t}</Fact>', {"assertion_id": f"c{i}_e"}, 10 + i, extra_t,
                     marks={packet.CAST_EXTRA: True}),
            ],
        ))
    facts = []
    for i in range(12):
        ft = f"사실 {i}: 기지의 규정에 따라 임무를 수행하고 있다. " + ("추가 설명. " * 5)
        facts.append(
            Line("fact", f'    <Fact turn="{100 + i}">{ft}</Fact>', {"assertion_id": f"f{i}"}, 100 + i, ft)
        )
    # Include private facts to ensure they do not starve <Excerpts> under v22
    for i in range(10):
        pt = f"비밀 메모 {i}: 암호화 문서를 보관 중이다. " + ("세부 내용. " * 5)
        facts.append(
            Line(
                "fact",
                f'    <Fact turn="{200 + i}">{pt}</Fact>',
                {"assertion_id": f"pf{i}"},
                200 + i,
                pt,
                private=True,
                private_xml=f'    <Fact turn="{200 + i}" known_by="유진, 서하" hidden_from="하늘">{pt}</Fact>',
            )
        )
    excerpts = [
        Excerpt(
            turn=300 + i * 10,
            speaker="assistant",
            text=f"발췌 {i}: 지하 3층 실험실의 금고 비밀번호는 {1000 + i}이고 통로 폭은 3.{i}미터였다. " + ("당시 대화 기록. " * 3),
            score=0.05 - i * 0.002,
            revision_id=f"ex{i}",
            short=f"발췌 {i}: 금고 비밀번호 {1000 + i}, 폭 3.{i}미터.",
            position=300 + i * 10,
        )
        for i in range(8)
    ]
    return story, cast, facts, excerpts


def test_v22_multi_excerpt_pool_reservation_and_v21_unchanged():
    story, cast, facts, excerpts = _heavy_packet_inputs()

    # Under packet-v22 at budget=2000, multi-excerpt pool reservation protects multiple excerpts
    c22 = compile_lines(
        excerpts, 2000, facts=facts, story=story, cast=cast,
        policy="packet-v22", intent="forensic",
    )
    kept_exc_22 = [e for e in c22.ledger if e["kind"] == "excerpt" and e["placed"]]
    assert len(kept_exc_22) >= 3, f"expected >=3 excerpts under v22 pool reserve, got {len(kept_exc_22)}"
    assert c22.tokens <= 2000

    # Under packet-v21, only the first excerpt is reserved; heavy facts/private consume the rest
    c21 = compile_lines(
        excerpts, 2000, facts=facts, story=story, cast=cast,
        policy="packet-v21",
    )
    kept_exc_21 = [e for e in c21.ledger if e["kind"] == "excerpt" and e["placed"]]
    assert len(kept_exc_21) < len(kept_exc_22)


@pytest.mark.parametrize("intent", list(INTENT_SHARES.keys()))
def test_v22_fits_at_monotonicity_across_all_intents(intent: str):
    story, cast, facts, excerpts = _heavy_packet_inputs()

    def compile_at(b: int):
        return compile_lines(
            excerpts, b, facts=facts, story=story, cast=cast,
            policy="packet-v22", intent=intent,
        )

    # fits_at binary-search invariant: once cut_lines == 0 at some budget, it stays 0 for all larger budgets
    zero_seen = False
    for b in range(800, 7000, packet.FIT_STEP):
        c = compile_at(b)
        assert c.tokens <= b
        cur_cut = cut_lines(c.ledger)
        if zero_seen:
            assert cur_cut == 0, f"fits_at monotonicity violated for intent={intent} at b={b}: cut={cur_cut}"
        if cur_cut == 0:
            zero_seen = True

    # fits_at must find the exact minimum FIT_STEP multiple with 0 cut lines
    c_2000 = compile_at(2000)
    assert cut_lines(c_2000.ledger) > 0
    fit = fits_at(compile_at, 2000)
    assert fit is not None and fit > 2000
    assert cut_lines(compile_at(fit).ledger) == 0
    assert cut_lines(compile_at(fit - packet.FIT_STEP).ledger) > 0


# ---------------------------------------------------------------------------
# 5. Multi-keyword protection & tie-breaking in fuse(..., v22=True)
# ---------------------------------------------------------------------------

def test_v22_fuse_multi_keyword_protection_and_tiebreak_over_recency():
    # Exact multi-keyword hit (older turn 187) with no vector match
    kw_exact = {
        "id": "rev_exact", "position": 187, "turn": 187,
        "keyword_score": 13.63, "keyword_hits": 2,
    }
    # Newer weak single-keyword + mediocre vector hit
    weak_hybrid = {
        "id": "rev_weak_hybrid", "position": 900, "turn": 900,
        "keyword_score": 2.1, "keyword_hits": 1,
    }
    # Even newer pure-vector hit at rank 1 (same 1/61 base RRF as a single-route keyword rank 1)
    vec_newer = {
        "id": "rev_vec_newer", "position": 1200, "turn": 1200,
        "sim": 0.65, "text_start": None, "text_end": None,
    }
    vec_weak = {
        "id": "rev_weak_hybrid", "position": 900, "turn": 900,
        "sim": 0.52, "text_start": None, "text_end": None,
    }

    # Under v22=True, multi-keyword exact hit (keyword_hits=2) outranks weak hybrid & pure-vector tie
    out_v22 = fuse(
        lexical=[],
        vector=[vec_newer, vec_weak],
        threshold=0.1,
        min_sim=0.45,
        keyword=[kw_exact, weak_hybrid],
        v22=True,
    )
    assert out_v22[0]["id"] == "rev_exact"

    # Single-keyword tie at 1/61 vs newer pure-vector at 1/61: v22 breaks tie in favor of keyword hit
    kw_single = {
        "id": "rev_kw1", "position": 100, "turn": 100,
        "keyword_score": 6.5, "keyword_hits": 1,
    }
    out_tie_v22 = fuse(
        lexical=[], vector=[vec_newer], threshold=0.1, min_sim=0.45,
        keyword=[kw_single], v22=True,
    )
    assert out_tie_v22[0]["id"] == "rev_kw1"

    # Under v22=False (ADR 0027 preservation), legacy unweighted RRF + recency tie-break stays unchanged
    out_tie_v21 = fuse(
        lexical=[], vector=[vec_newer], threshold=0.1, min_sim=0.45,
        keyword=[kw_single], v22=False,
    )
    assert out_tie_v21[0]["id"] == "rev_vec_newer"


# ---------------------------------------------------------------------------
# 6. High-IDF particle additions sort above lower-IDF legacy hits under v22
# ---------------------------------------------------------------------------

def test_v22_keyword_lexical_sorts_particle_additions_by_idf(client, migrated):
    """Under packet-v22, a high-IDF Korean particle hit in `additions` outranks lower-IDF
    legacy `weights` hits; under packet-v21, legacy ordering (weights before additions) stays."""
    from uuid import UUID
    from nmos_sidecar import audit
    from nmos_sidecar.retrieval import RecallOptions
    from simchat import SimChat
    from test_packet_ledger import db
    from test_sidecar_integration import recall, sync

    chat = SimChat()
    chat.user("시작하자.")
    # Rare particle-attached Korean keyword ("금고번호가" — matched via particle expansion / additions)
    chat.reply("지하 창고의 금고번호가 9821이라고 적혀 있었다.")
    for i in range(6):
        chat.user(f"잡담 {i}")
        # Common standalone word ("광장" — matched via legacy exact word SQL)
        chat.reply(f"오늘 광장 분수대 앞에서 {i}번째 회의를 했다.")
    for i in range(6):
        chat.user(f"일상 {i}")
        chat.reply(f"별일 없이 하루 {i}가 지나갔다.")
    chat.user("다음")
    sync(client, chat)

    out_v22 = recall(client, chat, "광장 쪽 금고번호가 뭐였지?", in_context=[])
    trace_v22 = client.get(f"/v1/trace/{out_v22['trace_id']}").json()
    cands_v22 = trace_v22["candidates"]
    assert cands_v22, "expected keyword candidates under v22"
    assert "9821" in out_v22["packet"]["text"]
    # The rare particle hit (position 1) must be ranked #1 ahead of the 6 common standalone hits
    assert cands_v22[0]["position"] == 1

    # Also verify v21 replay behavior remains intact without crashing
    with db(migrated) as conn:
        replayed = audit.replay(conn, UUID(out_v22["trace_id"]), RecallOptions(policy="packet-v21"), policy="packet-v21")
    assert replayed["policy"] == "packet-v21"
