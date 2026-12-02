"""Phase 76 (W1-1 + W2-2): packet-v22 next-gen recall, 2-Hop secret isolation, and ADR 0027 replay tests."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from nmos_sidecar import (
    audit,
    canonfacts,
    entities,
    extraction,
    facts as facts_mod,
    keywords as kw_mod,
    normtext,
    overuse,
    packet,
    policies,
    quotes,
    rerank,
    retrieval,
    reveals,
    summaries,
    vectors,
)
from nmos_sidecar.config import Settings
from nmos_sidecar.ids import uuid7
from nmos_sidecar.packet import (
    Excerpt,
    INTENT_SHARES,
    Line,
    SLOT_BUNDLE,
    StateItem,
    best_anchor_span,
    compile_lines,
    cut_lines,
    fits_at,
    restated,
)
from nmos_sidecar.retrieval import (
    Gathered,
    RecallOptions,
    classify_intent,
    dedup_facts_v22,
    excerpt_floor_v22,
    expand_two_hop,
    needs_sem_query,
    rerank_doc,
    rerank_doc_v22,
    reranked_above_v22,
    sem_query,
    sem_query_for,
    title_aliases_v22,
)
from conftest import make_client
from simchat import SimChat
from test_sidecar_integration import recall, sync
from test_vectors import FakeEmbedder, drain_embeddings


@pytest.fixture(autouse=True)
def _restore_default_normalizer():
    yield
    normtext.use(normtext.DEFAULT_NORMALIZER)


# ---------------------------------------------------------------------------
# 1. PolicySpec registry & generation-key invariance
# ---------------------------------------------------------------------------

def test_packet_v22_registry_and_generation_key_invariance():
    assert "packet-v22" in policies.POLICIES
    assert policies.POLICIES[-1] == "packet-v22"
    assert policies.V22_POLICIES == frozenset({"packet-v22"})
    assert packet.V22_POLICIES is policies.V22_POLICIES
    spec = policies.policy_spec("packet-v22")
    assert spec.version == 22
    assert spec.v22 is True
    assert spec.v21 is True
    assert spec.entity_note is True
    assert spec.sem_query is True
    assert spec.non_ascii == 1.2

    # packet-v21 and older never carry v22
    for ver in range(22):
        assert policies.policy_spec(f"packet-v{ver}").v22 is False

    base_kwargs = dict(
        llm_url="http://llm.local/v1",
        llm_model="test-llm",
        embed_url="http://emb.local/v1",
        embed_model="test-embed",
    )
    s19 = Settings(**base_kwargs, packet_policy="packet-v19")
    s22 = Settings(**base_kwargs, packet_policy="packet-v22")
    assert extraction.extractor(s19).key == extraction.extractor(s22).key
    assert canonfacts.generation(s19).key == canonfacts.generation(s22).key
    assert summaries.summarizer(s19).key == summaries.summarizer(s22).key
    assert reveals.generation(s19).key == reveals.generation(s22).key
    assert vectors.projection(s19).key == vectors.projection(s22).key


# ---------------------------------------------------------------------------
# 2. K46 EXCERPT_FLOOR & logit-safe reranked_above_v22
# ---------------------------------------------------------------------------

def test_k46_excerpt_floor_v22_preserves_pure_vector_hits_and_guards_weak_tail():
    # Rank 0 hits all 3 routes (rrf = 3/61 ≈ 0.0492); rank 1 is pure vector semantic hit (rrf = 1/61 ≈ 0.0164)
    eligible = [
        {"id": "r0", "rrf": 3 / 61, "sim": 0.82, "user_score": 0.7, "keyword_score": 2.0},
        {"id": "r1", "rrf": 1 / 61, "sim": 0.74, "user_score": 0.0, "keyword_score": 0.0},
        {"id": "r2", "rrf": 1 / 62, "sim": 0.68, "user_score": 0.0, "keyword_score": 0.0},
        {"id": "r3", "rrf": 1 / 75, "sim": 0.43, "user_score": 0.0, "keyword_score": 0.0},
    ]
    # Under v14..v21 formula, floor = 0.5 * 3/61 = 0.0246 drops even r1 (0.0164)!
    legacy_floor = packet.EXCERPT_FLOOR * max(c["rrf"] for c in eligible)
    assert eligible[1]["rrf"] < legacy_floor

    # Under v22, rrf_floor is capped at single-route peak (0.5 / 61 ≈ 0.0082)
    rrf_floor, sim_floor = excerpt_floor_v22(eligible, lambda _: False)
    assert rrf_floor == pytest.approx(0.5 / 61)
    assert eligible[1]["rrf"] >= rrf_floor and eligible[1]["sim"] >= max(0.42, sim_floor)
    assert eligible[2]["rrf"] >= rrf_floor and eligible[2]["sim"] >= max(0.42, sim_floor)

    # Weak similarity tail behind a 0.96 peak is still caught by sim_floor (0.5 * 0.96 = 0.48 > 0.43)
    peaked = [
        {"id": "p0", "rrf": 2 / 61, "sim": 0.96},
        {"id": "p1", "rrf": 1 / 62, "sim": 0.43},
    ]
    _, p_sim_floor = excerpt_floor_v22(peaked, lambda _: False)
    assert peaked[1]["sim"] < max(0.42, p_sim_floor)


def test_reranked_above_v22_handles_positive_mixed_and_negative_logits():
    assert reranked_above_v22([{"id": 1, "rerank": 0.9}, {"id": 2, "rerank": 0.5}, {"id": 3, "rerank": 0.1}]) \
        == frozenset({"1", "2"})
    # Mixed logits (e.g. BGE-M3 cross-encoder)
    assert reranked_above_v22([{"id": 1, "rerank": 3.0}, {"id": 2, "rerank": 2.0}, {"id": 3, "rerank": -1.0}]) \
        == frozenset({"1", "2"})
    # All-negative logits: -1.0 is close to -0.5, -5.0 is far below
    assert reranked_above_v22([{"id": 1, "rerank": -0.5}, {"id": 2, "rerank": -1.0}, {"id": 3, "rerank": -5.0}]) \
        == frozenset({"1", "2"})
    assert reranked_above_v22([{"id": 1}]) == frozenset()


# ---------------------------------------------------------------------------
# 3. Anchor-aligned rerank_doc_v22
# ---------------------------------------------------------------------------

def test_rerank_doc_v22_centers_on_late_turn_answer_for_lexical_and_hybrid_hits():
    filler = "바람이 차갑게 불며 창문을 두드렸다. 거리는 고요했고 아무도 지나가지 않았다. " * 60
    answer = "하나는 붉은 봉인 열쇠를 북쪽 종탑 석상 뒤에 숨겨두었다."
    tail = "그 뒤로 두 사람은 말없이 계단을 내려갔다. " * 20
    clean = filler + answer + " " + tail
    assert len(clean) > 2500

    # Lexical/keyword candidate (no text_start/text_end)
    lex_cand = {"clean": clean}
    assert answer not in rerank_doc(lex_cand)  # v21 slices clean[:1000]
    doc_v22 = rerank_doc_v22(lex_cand, "봉인 열쇠 종탑", ["봉인", "열쇠", "종탑"])
    assert len(doc_v22) <= rerank.MAX_DOC_CHARS
    assert answer in doc_v22

    # Hybrid candidate whose vector chunk landed on filler while full turn holds the answer
    hyb_cand = {"clean": clean, "text_start": 0, "text_end": 700}
    assert answer not in rerank_doc(hyb_cand)
    doc_hyb_v22 = rerank_doc_v22(hyb_cand, "봉인 열쇠 종탑", ["봉인", "열쇠", "종탑"])
    assert answer in doc_hyb_v22

    # Best anchor span returns None when no signal matches -> graceful clean[:1000] fallback
    assert best_anchor_span(clean, "zzzzzz", ["없는단어"]) is None
    assert rerank_doc_v22({"clean": clean}, "zzzzzz", ["없는단어"]) == clean[:rerank.MAX_DOC_CHARS]


# ---------------------------------------------------------------------------
# 4. Korean subject-ellipsis sem_query + sync prefetch parity
# ---------------------------------------------------------------------------

def test_sem_query_v22_ellipsis_and_dialogue():
    prev_ai = "하나는 낡은 가죽 가방에서 은빛 회중시계를 꺼내 탁자 위에 올려두었다."
    # 46-char Korean anaphoric query (> 40 chars)
    q_anaphora = "아까 말한 그 일 말인데, 결국 내일 새벽에 어떻게 해결하기로 했는지 알려줘."
    assert len(q_anaphora) > 40
    assert sem_query(q_anaphora, prev_ai) is None  # v20/v21 unchanged
    assert needs_sem_query(q_anaphora, "packet-v21") is False
    assert needs_sem_query(q_anaphora, "packet-v22") is True
    got = sem_query_for(q_anaphora, prev_ai, "packet-v22")
    assert got == f"{prev_ai}\n{q_anaphora}"

    # Pure quoted dialogue (40..119 chars)
    q_dial = '"지금 당장 등대 지하로 내려가서 열쇠를 확인해보는 게 좋겠지?"'
    assert needs_sem_query(q_dial, "packet-v22") is True

    # Self-contained long narration >= 120 chars does NOT prepend previous_ai
    q_long = "오늘은 맑은 아침이었다. " * 12
    assert len(q_long) >= 120
    assert needs_sem_query(q_long, "packet-v22") is False
    assert sem_query_for(q_long, prev_ai, "packet-v22") is None


def test_sync_prefetch_matches_v22_ellipsis_sem_query_key(migrated):
    class CountingEmbedder(FakeEmbedder):
        def __init__(self):
            super().__init__()
            self.calls: list[str] = []

        def embed(self, texts, timeout_s):
            self.calls.extend(texts)
            return super().embed(texts, timeout_s)

    emb = CountingEmbedder()
    chat = SimChat()
    chat.user("등대에 도착했다.")
    prev_reply = "하나는 낡은 가죽 가방에서 은빛 회중시계를 꺼내 탁자 위에 올려두었다."
    chat.reply(prev_reply)
    for i in range(4):
        chat.user(f"잡담 {i}")
        chat.reply(f"응답 {i}")
    chat.reply(prev_reply)

    q_ellipsis = "아까 말한 그 일 말인데, 결국 내일 새벽에 어떻게 해결하기로 했는지 알려줘."
    with make_client(migrated, embedder=emb, embed_url="http://e", embed_model="fake",
                     packet_policy="packet-v22") as client:
        sync(client, chat)
        drain_embeddings(migrated)
        before = len(emb.calls)
        chat.user(q_ellipsis)
        sync(client, chat)  # prefetches with sem_query_for(..., "packet-v22")
        out = recall(client, chat, q_ellipsis, previous_ai=prev_reply)
        assert out["vectors"] == "on"
        # Exactly 1 query embed call -> retrieve hit the sync prefetch cache!
        assert len(emb.calls) == before + 1
        assert prev_reply in emb.calls[-1] and q_ellipsis in emb.calls[-1]


# ---------------------------------------------------------------------------
# 5. Fact<->Fact deduplication (pre-cap + restated) & boundary safety
# ---------------------------------------------------------------------------

def test_fact_dedup_v22_folds_near_duplicates_and_preserves_boundaries():
    # Pre-cap entity-ID dedup prefers locked > story > carried > canon
    rows = [
        {"id": "f-canon", "subject": "하나", "subject_entity": {"id": "e1"}, "predicate": "has_trait",
         "object": None, "value": "냉정하고 침착한 성격", "polarity": "positive", "canon": "c1", "turn": None},
        {"id": "f-story", "subject": "윤하나", "subject_entity": {"id": "e1"}, "predicate": "has_trait",
         "object": None, "value": "냉정하고 침착한 성격임", "polarity": "positive", "turn": 4},
        # Different polarity must NEVER fold
        {"id": "f-neg", "subject": "윤하나", "subject_entity": {"id": "e1"}, "predicate": "has_trait",
         "object": None, "value": "냉정하고 침착한 성격", "polarity": "negative", "turn": 5},
        # Distant events (|Δturn| > 1) must NEVER fold
        {"id": "ev1", "subject": "하나", "subject_entity": {"id": "e1"}, "predicate": "event",
         "object": None, "value": "등대 지하에서 은빛 열쇠를 발견했다", "polarity": "positive", "turn": 2},
        {"id": "ev2", "subject": "하나", "subject_entity": {"id": "e1"}, "predicate": "event",
         "object": None, "value": "등대 지하에서 은빛 열쇠를 발견했다", "polarity": "positive", "turn": 15},
        # Adjacent turn duplicate event DOES fold
        {"id": "ev3", "subject": "하나", "subject_entity": {"id": "e1"}, "predicate": "event",
         "object": None, "value": "등대 지하에서 은빛 열쇠를 발견했음", "polarity": "positive", "turn": 3},
        # Short distinct values (< 6 chars) must NEVER fuzzy-fold
        {"id": "s1", "subject": "하나", "subject_entity": {"id": "e1"}, "predicate": "has_trait",
         "object": None, "value": "검", "polarity": "positive", "turn": 6},
        {"id": "s2", "subject": "하나", "subject_entity": {"id": "e1"}, "predicate": "has_trait",
         "object": None, "value": "검은 상자", "polarity": "positive", "turn": 6},
    ]
    kept = dedup_facts_v22(rows)
    ids = [r["id"] for r in kept]
    assert "f-story" in ids and "f-canon" not in ids  # story replaced canon duplicate
    assert "f-neg" in ids  # polarity preserved
    assert "ev1" in ids and "ev2" in ids and "ev3" not in ids  # distant turn kept, adjacent folded
    assert "s1" in ids and "s2" in ids  # short values preserved

    # Compiler-level restated(..., v22=True) folds near-duplicate facts, preserves entity_note & private boundaries
    l1 = Line("fact", '    <Fact kind="has_trait" turn="4">하나 has trait: 냉정하고 침착한 성격</Fact>',
              {"assertion": "a1"}, 4, "하나 has trait: 냉정하고 침착한 성격", "냉정하고 침착한 성격")
    l2 = Line("fact", '    <Fact kind="has_trait" turn="5">하나 has trait: 냉정하고 침착한 성격임</Fact>',
              {"assertion": "a2"}, 5, "하나 has trait: 냉정하고 침착한 성격임", "냉정하고 침착한 성격임")
    l_priv = Line("fact", '    <Fact kind="has_trait" turn="5">하나 has trait: 냉정하고 침착한 성격임</Fact>',
                  {"assertion": "a3"}, 5, "하나 has trait: 냉정하고 침착한 성격임", "냉정하고 침착한 성격임",
                  private=True)
    l_note = Line("fact", '    <Fact kind="entity_note" source="owner" locked="true" type="character">하나: 냉정하고 침착한 성격</Fact>',
                  {"repair": "r1"}, None, "하나 has trait: 냉정하고 침착한 성격", "냉정하고 침착한 성격")
    assert restated([l1, l2], v22=False) == {}  # v4..v21 unchanged
    folded = restated([l1, l2, l_priv, l_note], v22=True)
    assert 1 in folded and folded[1] is l1
    assert 2 not in folded  # private boundary preserved
    assert 3 not in folded  # owner entity_note preserved


# ---------------------------------------------------------------------------
# 6. Soft Decay Overuse (K45)
# ---------------------------------------------------------------------------

def test_soft_decay_overuse_streaks_and_non_blackout():
    k_old = ("fact", "f-old")
    k_fresh = ("fact", "f-fresh")
    # 2 consecutive turns placed without echo -> streak = 2
    hist2 = [
        overuse.Recent(frozenset({k_old}), frozenset()),
        overuse.Recent(frozenset({k_old}), frozenset()),
    ]
    st = overuse.streaks(hist2)
    assert st[k_old] == 2
    assert overuse.decay_factor(1, 2) == 1.0
    assert overuse.decay_factor(2, 2) == 0.5
    assert overuse.decay_factor(3, 2) == 0.25
    assert k_old in overuse.tired(hist2, 2)  # legacy hard ban at 2
    assert k_old not in overuse.hard_tired_v22(hist2, 2)  # v22 does NOT cliff-drop at 2

    # Echo resets streak to 0
    hist_echo = [overuse.Recent(frozenset({k_old}), frozenset({k_old})), hist2[0]]
    assert overuse.streaks(hist_echo) == {}

    # 4 consecutive un-echoed turns -> hard cool-down
    hist4 = [overuse.Recent(frozenset({k_old}), frozenset()) for _ in range(4)]
    assert k_old in overuse.hard_tired_v22(hist4, 2)

    # relevant_facts with soft decay: fresh supportive fact outranks decayed one,
    # yet decayed fact STILL survives when limit allows (no blackout!)
    f_old = {"id": "f-old", "host_logical_id": "m1", "position": 10, "turn": 5, "subject": "Hana",
             "object": None, "predicate": "has_trait", "value": "clever", "names": ["Hana"], "polarity": "positive"}
    f_fresh = {"id": "f-fresh", "host_logical_id": "m2", "position": 8, "turn": 4, "subject": "Hana",
               "object": None, "predicate": "has_trait", "value": "patient", "names": ["Hana"], "polarity": "positive"}
    ranked = facts_mod.relevant_facts(
        [f_old, f_fresh], "What happened?", "Hana nodded.", set(), 2,
        v22=True, decay={"f-old": 0.5},
    )
    assert [f["id"] for f in ranked] == ["f-fresh", "f-old"]


# ---------------------------------------------------------------------------
# 7. Colloquial / multilingual cues, title_aliases_v22 & single-quote SQL
# ---------------------------------------------------------------------------

def test_colloquial_multilingual_cues_and_title_aliases_v22():
    assert facts_mod.FIRST_PERSON_V22.search("내가 아까 말했잖아")
    assert facts_mod.FIRST_PERSON_V22.search("I'm heading back now")
    assert facts_mod.FIRST_PERSON_V22.search("私の剣はどこ？")
    assert facts_mod.HISTORY_CUE_V22.search("그때 어땠더라?")
    assert facts_mod.HISTORY_CUE_V22.search("昔どこに住んでいた？")
    assert facts_mod.WHY_V22.search("어쩌다 그렇게 됐어?")
    assert facts_mod.WHY_V22.search("なんで怒ってるの？")

    assert "열쇠" in kw_mod.keywords("열쇠잖아 정말", v22=True)
    assert "단장" in kw_mod.keywords("단장께서 오셨나?", v22=True)
    assert "would" not in kw_mod.keywords("would they really remember the lighthouse", v22=True)
    assert "lighthouse" in kw_mod.keywords("would they really remember the lighthouse", v22=True)

    assert quotes.asks_for_words("단장님이 아까 뭐랬잖아", v22=True)
    assert quotes.asks_for_words("あの時何て言った？", v22=True)
    assert quotes.asks_for_words("What'd she say about the key?", v22=True)

    # title_aliases_v22 covers holds_rank, identity, relationship, carried fallback, and honorific stems
    raw_entities = [
        {"id": "e-user", "type": "character", "name": "지훈", "names": ["지훈", "{{user}}"], "persona": True},
        {"id": "e-verne", "type": "character", "name": "베른", "names": ["베른"], "persona": False},
        {"id": "e-mina", "type": "character", "name": "미나", "names": ["미나"], "persona": False},
        {"id": "e-kai", "type": "character", "name": "카이", "names": ["카이"], "persona": False},
    ]

    class _StubRes:
        persona_names = frozenset({"지훈", "{{user}}"})

        def entities(self):
            return raw_entities

        def entity(self, etype, name):
            for e in raw_entities:
                if e["type"] == etype and name in e["names"]:
                    return e
            return None

        def key(self, etype, name):
            e = self.entity(etype, name)
            return f"entity:{e['id']}" if e else f"text:{entities.norm(name)}"

        def names_persona(self, name):
            return name in self.persona_names

    view = {
        "facts": [
            {"predicate": "holds_rank", "subject": "베른", "object": None, "value": "기사단장: 북부 수비대",
             "polarity": "positive"},
            {"predicate": "relationship", "subject": "미나", "object": "지훈", "value": "스승",
             "polarity": "positive"},
            {"predicate": "identity", "subject": "카이", "object": None, "value": "길드장",
             "polarity": "positive", "carried": True},
            # Generic stop word must NOT become a title alias
            {"predicate": "relationship", "subject": "카이", "object": "지훈", "value": "친구",
             "polarity": "positive"},
        ],
        "excluded": [],
    }
    ta = title_aliases_v22(view, _StubRes())
    assert ta["기사단장"] == "베른"
    assert ta["기사단장님"] == "베른"
    assert ta["스승"] == "미나"
    assert ta["스승님"] == "미나"
    assert ta["길드장"] == "카이"
    assert "친구" not in ta


def test_single_quote_sql_prefilter_finds_single_quoted_dialogue_under_v22(migrated, db):
    chat = SimChat()
    chat.user("등대 비밀을 알려줘.")
    chat.reply("베른이 낮게 속삭였다. '등대 지하 비밀 통로는 북쪽 석상 뒤에 있어.' 그리고 등을 돌렸다.")
    for i in range(4):
        chat.user(f"다른 이야기 {i}")
        chat.reply(f"평범한 대답 {i}")
    chat.user("베른이 비밀 통로에 대해 뭐라고 말했지?")
    with make_client(migrated, packet_policy="packet-v22") as client:
        sync(client, chat)
        out = recall(client, chat, "베른이 비밀 통로에 대해 뭐라고 말했지?")
        assert "<Quote" in out["packet"]["text"]
        assert "북쪽 석상 뒤에 있어" in out["packet"]["text"]


# ---------------------------------------------------------------------------
# 8. Dynamic intent budgets & fits_at() monotonicity
# ---------------------------------------------------------------------------

def test_intent_dynamic_budget_shares_and_fits_at_monotonicity():
    assert classify_intent("이안이 뭐라고 말했어?", forensic=True) == "forensic"
    assert classify_intent("체력 언제 떨어졌어?", state_asked=True) == "state"
    assert classify_intent("처음 만났을 때 어땠더라?") == "history"
    assert classify_intent("하나는 왜 이안을 싫어해?") == "relational"
    assert classify_intent("문을 열고 안으로 들어갔다.") == "default"

    # Build a rich packet with state, story, lead, threads, facts, and excerpts
    state = [StateItem(key=f"stat_{i}", value=f"value_{i}_details", turn=i) for i in range(1, 9)]
    story = [
        Line("summary", f'    <Summary kind="story" turns="0–20">이야기 요약 {"가" * 40}</Summary>',
             {"summary": "s0"}, None, "story 0-20", "이야기 요약"),
        Line("summary", f'    <Summary kind="scene" turns="1–5">장면 요약 {"나" * 40}</Summary>',
             {"summary": "s1"}, 5, "scene 1-5", "장면 요약"),
    ]
    lead = [Line("fact", f'    <Fact kind="relationship" turn="1">Hana relationship Kaito: ally {i}</Fact>',
                 {"assertion": f"l{i}"}, 1, f"Hana relationship Kaito: ally {i}", f"ally {i}") for i in range(3)]
    facts = [Line("fact", f'    <Fact kind="has_trait" turn="{i}">Hana has trait: distinct trait number {i} {"다" * 12}</Fact>',
                  {"assertion": f"f{i}"}, i, f"Hana has trait: distinct trait number {i}", f"distinct trait number {i}")
             for i in range(1, 10)]
    excerpts = [
        Excerpt(turn=2, speaker="Hana", text="은빛 열쇠를 등대 지하에 숨겨두었으니 꼭 찾아야 해. " * 4,
                score=0.03, revision_id="r1", short="은빛 열쇠를 등대 지하에 숨겨두었어."),
        Excerpt(turn=4, speaker="Kaito", text="그날 밤 항구에서 우리는 다시 만나기로 약속했잖아. " * 3,
                score=0.02, revision_id="r2", short="항구에서 다시 만나기로 약속했잖아."),
    ]

    # fits_at() bisection monotonicity check across all 5 intents from budget 200 to 4000 (step 100):
    # once cut_lines(b) reaches 0, it stays 0 for all larger budgets, and fits_at returns the exact threshold.
    for intent in INTENT_SHARES:
        zero_seen = False
        first_zero: int | None = None
        for b in range(200, 4001, 100):
            comp = compile_lines(excerpts, b, state=state, facts=facts, lead=lead, story=story,
                                 policy="packet-v22", intent=intent)
            c = cut_lines(comp.ledger)
            if zero_seen:
                assert c == 0, f"fits_at threshold violated for intent={intent} at budget={b}: cut_lines={c}"
            elif c == 0:
                zero_seen = True
                first_zero = b

        assert first_zero is not None
        fit = fits_at(
            lambda b, _i=intent: compile_lines(excerpts, b, state=state, facts=facts, lead=lead, story=story,
                                               policy="packet-v22", intent=_i),
            200,
        )
        assert fit == first_zero
        assert cut_lines(compile_lines(excerpts, fit, state=state, facts=facts, lead=lead, story=story,
                                       policy="packet-v22", intent=intent).ledger) == 0
        assert cut_lines(compile_lines(excerpts, fit - 100, state=state, facts=facts, lead=lead, story=story,
                                       policy="packet-v22", intent=intent).ledger) > 0

    # Forensic intent gives a long quote more room than default at a tight budget
    long_quote = Excerpt(turn=2, speaker="Hana", text="비밀 금고의 암호는 보라일곱이고 열쇠는 등대 지하 세 번째 벽돌 뒤에 숨겨두었다." * 2,
                         score=1.0, revision_id="rq", cut_ok=False, quote=True)
    c_def = compile_lines([long_quote], 650, state=state[:2], facts=facts[:4], story=story,
                          policy="packet-v22", intent="default")
    c_for = compile_lines([long_quote], 650, state=state[:2], facts=facts[:4], story=story,
                          policy="packet-v22", intent="forensic")
    assert len(c_for.excerpts) >= len(c_def.excerpts)


# ---------------------------------------------------------------------------
# 9. Read-Time 2-Hop Entity & cause_links Graph + Adversarial Secret Isolation
# ---------------------------------------------------------------------------

def _make_stub_resolution(ent_list: list[dict], persona_names: frozenset[str] = frozenset({"지훈", "{{user}}"})):
    class _R:
        def __init__(self):
            self.persona_names = persona_names

        def entities(self):
            return ent_list

        def entity(self, etype, name):
            for e in ent_list:
                if e["type"] == etype and name in e["names"]:
                    return e
            return None

        def key(self, etype, name):
            e = self.entity(etype, name)
            return f"entity:{e['id']}" if e else f"text:{entities.norm(name)}"

        def names_persona(self, name):
            return name in self.persona_names

    return _R()


def test_two_hop_entity_and_cause_links_recall_and_adversarial_secret_isolation():
    ent_list = [
        {"id": "e-user", "type": "character", "name": "지훈", "names": ["지훈", "{{user}}"], "persona": True},
        {"id": "e-kyle", "type": "character", "name": "카일", "names": ["카일"], "persona": False},
        {"id": "e-hana", "type": "character", "name": "하나", "names": ["하나"], "persona": False},
        {"id": "e-guild", "type": "group", "name": "흑장미 길드", "names": ["흑장미 길드"], "persona": False},
        {"id": "e-verne", "type": "character", "name": "베른", "names": ["베른"], "persona": False},
        {"id": "e-cult", "type": "group", "name": "그림자 교단", "names": ["그림자 교단"], "persona": False},
        {"id": "e-assassin", "type": "character", "name": "암살자", "names": ["암살자"], "persona": False},
        {"id": "e-excl", "type": "group", "name": "제외길드", "names": ["제외길드"], "persona": False},
        {"id": "e-excl-boss", "type": "character", "name": "유령보스", "names": ["유령보스"], "persona": False},
    ]
    r = _make_stub_resolution(ent_list)

    cause_ev = {
        "id": "ev-festival", "host_logical_id": "m1", "position": 2, "turn": 1,
        "subject": "카일", "subject_type": "character", "subject_entity": {"id": "e-kyle"},
        "predicate": "event", "object": None, "value": "축제의 종을 부숴버렸다",
        "polarity": "positive", "salience": "major", "names": ["카일"],
    }
    feeling_1hop = {
        "id": "f-angry", "host_logical_id": "m3", "position": 6, "turn": 3,
        "subject": "하나", "subject_type": "character", "subject_entity": {"id": "e-hana"},
        "predicate": "feels_toward", "object": "카일", "object_type": "character", "object_entity": {"id": "e-kyle"},
        "value": "분노", "because": "축제의 종을 부숴버렸기 때문",
        "cause_event": {"turn": 1, "position": 2, "text": facts_mod.fact_text(cause_ev)},
        "polarity": "positive", "names": ["하나", "카일"],
    }
    # Safe public 2-Hop chain: 카일 --member_of--> 흑장미 길드 <--holds_rank-- 베른
    bridge_pub = {
        "id": "b-pub", "host_logical_id": "m2", "position": 4, "turn": 2,
        "subject": "카일", "subject_type": "character", "subject_entity": {"id": "e-kyle"},
        "predicate": "member_of", "object": "흑장미 길드", "object_type": "group", "object_entity": {"id": "e-guild"},
        "value": None, "polarity": "positive", "names": ["카일", "흑장미 길드"],
    }
    dest_pub = {
        "id": "d-verne-rank", "host_logical_id": "m4", "position": 8, "turn": 4,
        "subject": "베른", "subject_type": "character", "subject_entity": {"id": "e-verne"},
        "predicate": "holds_rank", "object": "흑장미 길드", "object_type": "group", "object_entity": {"id": "e-guild"},
        "value": "단장", "polarity": "positive", "names": ["베른", "흑장미 길드"],
    }
    # Adversarial Case 1: Secret bridge -> public destination (MUST BE BLOCKED!)
    bridge_secret = {
        "id": "b-sec", "host_logical_id": "m5", "position": 10, "turn": 5,
        "subject": "카일", "subject_type": "character", "subject_entity": {"id": "e-kyle"},
        "predicate": "member_of", "object": "그림자 교단", "object_type": "group", "object_entity": {"id": "e-cult"},
        "value": None, "polarity": "positive", "knowledge": "limited", "known_by": ["카일"], "hidden_from": ["하나"],
        "names": ["카일", "그림자 교단"],
    }
    dest_behind_secret = {
        "id": "d-assassin", "host_logical_id": "m6", "position": 12, "turn": 6,
        "subject": "암살자", "subject_type": "character", "subject_entity": {"id": "e-assassin"},
        "predicate": "holds_rank", "object": "그림자 교단", "object_type": "group", "object_entity": {"id": "e-cult"},
        "value": "교주", "polarity": "positive", "names": ["암살자", "그림자 교단"],
    }
    # Adversarial Case 2: Public bridge -> secret destination (MUST BE BLOCKED!)
    dest_secret = {
        "id": "d-verne-secret", "host_logical_id": "m7", "position": 14, "turn": 7,
        "subject": "베른", "subject_type": "character", "subject_entity": {"id": "e-verne"},
        "predicate": "knows", "object": "흑장미 길드", "object_type": "group", "object_entity": {"id": "e-guild"},
        "value": "금고 비밀 통로 위치", "polarity": "positive", "knowledge": "limited",
        "known_by": ["베른"], "hidden_from": ["하나"], "names": ["베른", "흑장미 길드"],
    }
    # Adversarial Case 3: Excluded entity bridge (MUST BE BLOCKED!)
    bridge_excl = {
        "id": "b-excl", "host_logical_id": "m8", "position": 16, "turn": 8,
        "subject": "카일", "subject_type": "character", "subject_entity": {"id": "e-kyle"},
        "predicate": "member_of", "object": "제외길드", "object_type": "group", "object_entity": {"id": "e-excl"},
        "value": None, "polarity": "positive", "names": ["카일", "제외길드"],
    }
    dest_excl = {
        "id": "d-excl-boss", "host_logical_id": "m9", "position": 18, "turn": 9,
        "subject": "유령보스", "subject_type": "character", "subject_entity": {"id": "e-excl-boss"},
        "predicate": "holds_rank", "object": "제외길드", "object_type": "group", "object_entity": {"id": "e-excl"},
        "value": "보스", "polarity": "positive", "names": ["유령보스", "제외길드"],
    }
    # Adversarial Case 4: Negated bridge / disputed destination (MUST BE BLOCKED!)
    dest_disputed = {
        "id": "d-disputed", "host_logical_id": "m10", "position": 20, "turn": 10,
        "subject": "베른", "subject_type": "character", "subject_entity": {"id": "e-verne"},
        "predicate": "has_trait", "object": "흑장미 길드", "object_type": "group", "object_entity": {"id": "e-guild"},
        "value": "배신자라는 소문", "polarity": "positive", "disputed_by": ["x1"], "names": ["베른", "흑장미 길드"],
    }

    view = {
        "entities": ent_list,
        "facts": [cause_ev, feeling_1hop, bridge_pub, dest_pub, bridge_secret, dest_behind_secret,
                  dest_secret, bridge_excl, dest_excl, dest_disputed],
        "excluded": ["e-excl"],
        "disguises": [],
    }
    g = Gathered(cast={"entity:e-hana": "하나", "entity:e-kyle": "카일"})
    opts = RecallOptions(policy="packet-v22", facts_limit=8)

    # Query mentions 카일 and asks why + guild rank -> gets BOTH dest_pub (2-Hop) AND cause_ev (cause_links),
    # while blocking EVERY secret/excluded/disputed row!
    added = expand_two_hop(
        view, r, "카일이 속한 길드 단장이 누구야? 그리고 하나가 왜 화났어?",
        set(), [feeling_1hop, bridge_pub], set(), g, opts,
    )
    added_ids = {x["id"] for x in added}
    assert "d-verne-rank" in added_ids
    assert "ev-festival" in added_ids
    assert "d-assassin" not in added_ids  # secret bridge blocked!
    assert "d-verne-secret" not in added_ids  # secret destination blocked!
    assert "d-excl-boss" not in added_ids  # excluded entity blocked!
    assert "d-disputed" not in added_ids  # disputed row blocked!
    # cause_event 3-key dict invariant preserved!
    assert set(feeling_1hop["cause_event"].keys()) == {"turn", "position", "text"}
    # 2-Hop never adds anything to g.named
    assert g.named == set()

    # Narrator mode: narrator-unknown destination blocked
    opts_narr = RecallOptions(policy="packet-v22", facts_limit=8, narrator="하나")
    dest_pub_narr = {**dest_pub, "knowledge": "limited", "known_by": ["베른"]}
    view_narr = {**view, "facts": [bridge_pub, dest_pub_narr]}
    assert expand_two_hop(view_narr, r, "카일 길드 단장 누구야?", set(), [bridge_pub], set(), g, opts_narr) == []


# ---------------------------------------------------------------------------
# 10. Unified single-RTT Cross-Type Rerank & offline ADR 0027 replay
# ---------------------------------------------------------------------------

def test_unified_cross_type_rerank_single_rtt_and_offline_replay(migrated, db, monkeypatch):
    calls: list[tuple[str, list[str]]] = []

    def fake_score(rk, query, docs, timeout_s=None):
        calls.append((query, list(docs)))
        # Give highest score to any doc mentioning "붉은 석류석", lowest to others
        return [0.95 if "붉은 석류석" in d else (0.60 if "은빛 열쇠" in d else 0.15) for d in docs]

    monkeypatch.setattr(rerank, "score", fake_score)

    chat = SimChat()
    chat.user("여행을 시작했다.")
    chat.reply("하나는 검술 수련을 했다.")
    chat.user("더 말해줘.")
    chat.reply("하나는 요리 실력이 뛰어나다.")
    chat.user("보석은?")
    chat.reply("하나는 붉은 석류석 반지를 소중히 간직한다. 또한 은빛 열쇠를 보관한다.")
    for i in range(4):
        chat.user(f"지나가는 이야기 {i}")
        chat.reply(f"지나가는 응답 {i}")
    chat.user("하나가 아끼는 보석이 뭐였지?")

    rk = rerank.Reranker(url="http://rerank.local", model="fake-rerank", timeout_ms=500)
    with make_client(migrated, packet_policy="packet-v22") as client:
        sync(client, chat)
        # Seed facts directly via extraction so the test stays 0-LLM-call
        head = db.execute("SELECT head_commit_id FROM conversation").fetchone()["head_commit_id"]
        revs = db.execute(
            "SELECT am.position, am.turn, am.turn_hash, am.source_revision_id AS rid FROM active_membership am"
            " WHERE am.commit_id = %s ORDER BY am.position", (head,)
        ).fetchall()
        ext_key = "extract-test-v22-rerank"
        db.execute(
            "INSERT INTO projection_generation (key, kind, model, endpoint, spec, activated_at)"
            " VALUES (%s, 'extract', 'test-model', 'http://llm.local', '{}'::jsonb, now()) ON CONFLICT (key) DO NOTHING",
            (ext_key,),
        )
        # Attach 3 supportive facts on turns 1..3 (so all are out of recent window)
        fact_specs = [
            (revs[1], "has_trait", "검술 수련을 매일 한다"),
            (revs[3], "has_trait", "요리 실력이 매우 뛰어나다"),
            (revs[5], "has_trait", "붉은 석류석 반지를 소중히 간직한다"),
        ]
        for rev, pred, val in fact_specs:
            eid = uuid7()
            db.execute(
                "INSERT INTO extraction (id, source_revision_id, extractor_key, window_hash, compiler_version, model, raw, members)"
                " VALUES (%s, %s, %s, %s, 'extract-v16', 'test-model', '{}'::jsonb, ARRAY[%s]::uuid[])",
                (eid, rev["rid"], ext_key, rev["turn_hash"], rev["rid"]),
            )
            db.execute(
                "INSERT INTO assertion (extraction_id, source_revision_id, subject, subject_type, predicate, value, status, polarity)"
                " VALUES (%s, %s, '하나', 'character', %s, %s, 'valid', 'positive')",
                (eid, rev["rid"], pred, val),
            )

        # Call retrieve directly with reranker + extractor_key
        from types import SimpleNamespace
        recent_ids = [m["chatId"] for m in chat.messages[-4:]]
        req = SimpleNamespace(
            host="pocketrisu", chat_id=chat.id, query="아끼는 반지가 뭐였더라?", previous_ai="하나가 미소지었다.",
            in_context_ids=recent_ids, budget_tokens=1200, active_commit=None, manifest_hash=None,
            client_timings_ms={}, trim=None, canon_manifest_id=None, canon_held=[],
        )
        opts = RecallOptions(policy="packet-v22", extractor_key=ext_key, reranker=rk)
        res = retrieval.retrieve(db, req, opts)
        assert len(calls) == 1  # Single RTT combining excerpts AND supportive facts!
        assert any("붉은 석류석" in d for d in calls[0][1])

        trace = db.execute("SELECT recall_options FROM retrieval_trace WHERE id = %s",
                           (res["trace_id"],)).fetchone()["recall_options"]
        assert trace["rerank_used"] is True
        assert trace.get("rerank_items"), "Cross-type rerank must persist item scores for offline replay"
        assert trace.get("intent") in INTENT_SHARES

        # Offline replay MUST make 0 rerank calls and reproduce exact packet!
        calls.clear()
        rep = audit.replay(db, res["trace_id"], RecallOptions(policy="packet-v22", extractor_key=ext_key))
        assert len(calls) == 0
        assert rep["status"] == "ok" and rep["reproduced"] is True
        assert rep["text"] == res["text"]


# ---------------------------------------------------------------------------
# 11. ADR 0027 LEGACY_NORMALIZER preservation & audit.replay(normalizer=...)
# ---------------------------------------------------------------------------

def test_legacy_normalizer_decoupled_from_default_and_replay_override(migrated, db):
    chat = SimChat()
    chat.user("시작.")
    chat.reply("<신탁: 북쪽 등대> 하나는 은빛 열쇠를 숨겼다.")
    for i in range(4):
        chat.user(f"잡담 {i}")
        chat.reply(f"응답 {i}")
    chat.user("열쇠 어디에 숨겼지?")

    # Serve a trace explicitly under clean-v3 (omits recall_options["normalizer"])
    with make_client(migrated, normalizer="clean-v3", packet_policy="packet-v21") as client:
        sync(client, chat)
        served_v3 = recall(client, chat, "열쇠 어디에 숨겼지?")
        t_v3 = db.execute("SELECT recall_options FROM retrieval_trace WHERE id = %s",
                          (served_v3["trace_id"],)).fetchone()["recall_options"]
        assert "normalizer" not in t_v3
        assert "신탁" not in served_v3["packet"]["text"]

    # Switch to clean-v4 and backfill clean-v4 rows
    with make_client(migrated, normalizer="clean-v4", packet_policy="packet-v22") as client:
        served_v4 = recall(client, chat, "열쇠 어디에 숨겼지?")
        t_v4 = db.execute("SELECT recall_options FROM retrieval_trace WHERE id = %s",
                          (served_v4["trace_id"],)).fetchone()["recall_options"]
        assert t_v4["normalizer"] == "clean-v4"
        assert "신탁" in served_v4["packet"]["text"]

        # Historical clean-v3 trace (missing "normalizer") STILL replays as clean-v3 even while clean-v4 is active!
        rep_v3 = audit.replay(db, UUID(served_v3["trace_id"]), RecallOptions())
        assert rep_v3["status"] == "ok" and rep_v3["reproduced"] is True
        assert "신탁" not in rep_v3["text"]

        # Explicit normalizer override enables zero-call clean-v3 -> clean-v4 A/B replay!
        rep_ab = audit.replay(db, UUID(served_v3["trace_id"]), RecallOptions(),
                              policy="packet-v22", normalizer="clean-v4")
        assert rep_ab["status"] == "ok"
        assert "normalizer changed" in rep_ab["notes"]
        assert "신탁" in rep_ab["text"]


def test_soft_decay_overuse_prevents_turn3_blackout_unlike_v21(migrated, db):
    """End-to-end DB check (K45): after 2 consecutive un-echoed turns, packet-v21 hard-bans a supportive fact,
    while packet-v22 soft-decays it so it stays present when no fresher fact competes."""
    from types import SimpleNamespace

    chat = SimChat()
    chat.user("하나에 대해 알려줘.")
    chat.reply("하나는 등대지기 출신의 지도 제작자다.")
    for i in range(4):
        chat.user(f"잡담 {i}")
        chat.reply(f"응답 {i}")

    ext_key = "extract-test-k45"
    with make_client(migrated, packet_policy="packet-v22") as client:
        sync(client, chat)
        head = db.execute("SELECT head_commit_id FROM conversation").fetchone()["head_commit_id"]
        rev1 = db.execute(
            "SELECT am.source_revision_id AS rid, am.turn_hash FROM active_membership am"
            " WHERE am.commit_id = %s AND am.position = 1", (head,)
        ).fetchone()
        db.execute(
            "INSERT INTO projection_generation (key, kind, model, endpoint, spec, activated_at)"
            " VALUES (%s, 'extract', 'test-model', 'http://llm.local', '{}'::jsonb, now()) ON CONFLICT (key) DO NOTHING",
            (ext_key,),
        )
        eid = uuid7()
        db.execute(
            "INSERT INTO extraction (id, source_revision_id, extractor_key, window_hash, compiler_version, model, raw, members)"
            " VALUES (%s, %s, %s, %s, 'extract-v16', 'test-model', '{}'::jsonb, ARRAY[%s]::uuid[])",
            (eid, rev1["rid"], ext_key, rev1["turn_hash"], rev1["rid"]),
        )
        db.execute(
            "INSERT INTO assertion (extraction_id, source_revision_id, subject, subject_type, predicate, value, status, polarity)"
            " VALUES (%s, %s, '하나', 'character', 'has_trait', '등대지기 출신의 지도 제작자', 'valid', 'positive')",
            (eid, rev1["rid"]),
        )

        # Simulate 2 consecutive turns where the supportive fact is placed and NOT echoed by replies
        for step in range(2):
            chat.user(f"계속 가자 {step}")
            sync(client, chat)
            req = SimpleNamespace(
                host="pocketrisu", chat_id=chat.id, query=f"계속 가자 {step}", previous_ai="하나가 고개를 끄덕였다.",
                in_context_ids=[m["chatId"] for m in chat.messages[-4:]], budget_tokens=800,
                active_commit=None, manifest_hash=None, client_timings_ms={}, trim=None,
                canon_manifest_id=None, canon_held=[],
            )
            r = retrieval.retrieve(db, req, RecallOptions(policy="packet-v22", extractor_key=ext_key))
            assert "지도 제작자" in r["text"]
            chat.reply(f"바람이 잔잔하게 불었다 {step}.")  # does NOT echo "지도 제작자"
            sync(client, chat)

        # Turn 3 (streak == 2): replay/compare v21 vs v22 on the same un-echoed history!
        chat.user("계속 가자 2")
        sync(client, chat)
        req3 = SimpleNamespace(
            host="pocketrisu", chat_id=chat.id, query="계속 가자 2", previous_ai="하나가 고개를 끄덕였다.",
            in_context_ids=[m["chatId"] for m in chat.messages[-4:]], budget_tokens=800,
            active_commit=None, manifest_hash=None, client_timings_ms={}, trim=None,
            canon_manifest_id=None, canon_held=[],
        )
        res_v22 = retrieval.retrieve(db, req3, RecallOptions(policy="packet-v22", extractor_key=ext_key))
        assert "지도 제작자" in res_v22["text"]  # K45: soft decay avoids cliff-drop blackout!
        rep_v21 = audit.replay(db, res_v22["trace_id"], RecallOptions(extractor_key=ext_key), policy="packet-v21")
        assert rep_v21["status"] == "ok"
        assert "지도 제작자" not in rep_v21["text"]  # v21 hard-banned it at streak == 2!


def test_phase76_promoted_defaults(monkeypatch):
    """D3: after the zero-call 3-round replay gate passed, packet-v22 and clean-v4 are the image defaults,
    extract-v16 stays the default extractor, and LEGACY_NORMALIZER stays clean-v3."""
    from nmos_sidecar import config, extraction

    monkeypatch.delenv("NMOS_PACKET_POLICY", raising=False)
    monkeypatch.delenv("NMOS_NORMALIZER", raising=False)
    monkeypatch.delenv("NMOS_EXTRACT_COMPILER", raising=False)
    assert policies.DEFAULT_POLICY == packet.DEFAULT_POLICY == "packet-v22"
    assert normtext.NORMALIZER_VERSION == normtext.DEFAULT_NORMALIZER == "clean-v4"
    assert normtext.LEGACY_NORMALIZER == "clean-v3"
    assert config.NORMALIZERS == normtext.NORMALIZERS == ("clean-v4", "clean-v3")
    assert extraction.DEFAULT_COMPILER == "extract-v16"
    s = Settings()
    assert s.normalizer == "clean-v4"
    assert s.packet_policy == ""


def test_section14_self_review_regressions():
    """§14 high-risk self-review regressions:
    1. `title_aliases_v22` never turns a secret/limited/known_by/disputed identity or rank into a public alias.
    2. `expand_two_hop` blocks `known_by`, `knowledge_scope='limited'`, `toward_guise`, and `gone` rows even with empty cast.
    3. `_similar_fact_content` never collapses facts differing in numbers (`chore 1` vs `chore 2`, `3층` vs `4층`).
    4. `dedup_facts_v22` preserves `disputed_by`, `when_happened`, and `timeline='previous'` boundaries."""
    from nmos_sidecar.entities import resolve
    from nmos_sidecar.retrieval.casting import title_aliases_v22
    from nmos_sidecar.retrieval.gating import dedup_facts_v22
    from nmos_sidecar.retrieval.graph import expand_two_hop

    # 1. Secret / disputed identity never enters title_aliases_v22
    conv = UUID(int=404)
    secret_rows = [
        {"id": 1, "subject": "레온", "subject_type": "character", "predicate": "identity", "object": None,
         "value": "암살자 길드장", "position": 1, "turn": 1, "polarity": "positive",
         "knowledge": "limited", "hidden_from": ["{{user}}"], "known_by": ["레온"]},
        {"id": 2, "subject": "카일", "subject_type": "character", "predicate": "holds_rank", "object": "수비대",
         "object_type": "group", "value": "부단장", "position": 2, "turn": 2, "polarity": "positive",
         "disputed_by": ["하나"]},
        {"id": 3, "subject": "베른", "subject_type": "character", "predicate": "holds_rank", "object": "수비대",
         "object_type": "group", "value": "기사단장", "position": 3, "turn": 3, "polarity": "positive"},
    ]
    r = resolve(conv, secret_rows)
    titles = title_aliases_v22({"facts": secret_rows, "excluded": {}}, r)
    assert "암살자 길드장" not in titles and "부단장" not in titles
    assert titles.get("기사단장") == "베른"

    # 2. 2-Hop blocks known_by / toward_guise / gone rows even when cast is empty
    hop_rows = [
        {"id": 10, "subject": "카일", "subject_type": "character", "predicate": "member_of", "object": "비밀결사",
         "object_type": "group", "value": None, "position": 1, "turn": 1, "polarity": "positive",
         "known_by": ["카일"]},  # no hidden_from, cast empty, still restricted!
        {"id": 11, "subject": "비밀결사", "subject_type": "group", "predicate": "located_in", "object": "지하묘지",
         "object_type": "place", "value": None, "position": 2, "turn": 2, "polarity": "positive"},
        {"id": 12, "subject": "카일", "subject_type": "character", "predicate": "member_of", "object": "수비대",
         "object_type": "group", "value": None, "position": 3, "turn": 3, "polarity": "positive"},
        {"id": 13, "subject": "수비대", "subject_type": "group", "predicate": "has_status", "object": None,
         "value": "해산됨", "position": 4, "turn": 4, "polarity": "positive", "gone": True},
        {"id": 14, "subject": "수비대", "subject_type": "group", "predicate": "identity", "object": None,
         "value": "위장 조직", "position": 5, "turn": 5, "polarity": "positive", "toward_guise": {"disguise": "g1"}},
    ]
    r2 = resolve(conv, hop_rows)
    for row in hop_rows:
        row["subject_entity"] = r2.entity(row["subject_type"], row["subject"])
        if row.get("object"):
            row["object_entity"] = r2.entity(row.get("object_type") or "character", row["object"])
    view2 = {"facts": hop_rows, "entities": r2.entities(), "excluded": {}}
    g_empty = retrieval.Gathered()
    added = expand_two_hop(view2, r2, "카일이 속한 조직 어디야?", set(), [], set(), g_empty,
                           RecallOptions(policy="packet-v22", facts_limit=8))
    assert added == []

    # 3. Numeric-token guard prevents collapsing numbered facts
    assert not packet._similar_fact_content("chore 1", "chore 2")
    assert not packet._similar_fact_content("항구 창고 3층에 보관함", "항구 창고 4층에 보관함")
    assert packet._similar_fact_content("항구 창고 3층에 보관함", "항구 창고 3층에 보관하고 있음")

    # 4. dedup_facts_v22 preserves disputed_by, when_happened, and timeline boundaries
    base = {"subject": "하나", "predicate": "event", "object": None, "value": "등대 지하에서 열쇠를 찾았다",
            "turn": 5, "polarity": "positive"}
    rows_d = [
        {**base, "id": 1},
        {**base, "id": 2, "disputed_by": ["카이토"]},
        {**base, "id": 3, "when_happened": "3년 전"},
        {**base, "id": 4, "timeline": "previous"},
    ]
    assert [x["id"] for x in dedup_facts_v22(rows_d)] == [1, 2, 3, 4]


def test_v22_cast_pins_query_named_addresses_and_persona_addresses():
    """packet-v22 pins query-named address targets in <Cast>, includes persona->scene addresses,
    and emits explicit XML `condition="public|private|situational"` attributes while keeping packet-v21 unchanged."""
    from uuid import uuid4
    from nmos_sidecar.entities import resolve
    from nmos_sidecar.retrieval.cast_section import cast_groups
    from nmos_sidecar.retrieval.options import RecallOptions, Shown

    conv = uuid4()
    rows = [
        # Persona status so persona <Cast> group exists in both v21 and v22
        {"id": 1, "subject": "유진", "subject_type": "character", "predicate": "located_in",
         "object": "관측소", "object_type": "place", "value": None, "position": 1, "turn": 1,
         "polarity": "positive", "knowledge": "public", "host_logical_id": "m1"},
        # Persona addresses target A (older, conditional public & private) and 3 newer targets B/C/D
        {"id": 2, "subject": "유진", "subject_type": "character", "predicate": "addresses",
         "object": "도겸", "object_type": "character", "value": "존댓말, '한 이사님'",
         "address_condition": {"scope": "public", "when": "공식 회의"},
         "position": 2, "turn": 2, "polarity": "positive", "knowledge": "public", "host_logical_id": "m2"},
        {"id": 3, "subject": "유진", "subject_type": "character", "predicate": "addresses",
         "object": "도겸", "object_type": "character", "value": "존댓말, '도겸 씨'",
         "address_condition": {"scope": "private", "when": "사석"},
         "position": 3, "turn": 3, "polarity": "positive", "knowledge": "public", "host_logical_id": "m3"},
        {"id": 4, "subject": "유진", "subject_type": "character", "predicate": "addresses",
         "object": "해린", "object_type": "character", "value": "반말, '해린아'",
         "position": 10, "turn": 10, "polarity": "positive", "knowledge": "public", "host_logical_id": "m10"},
        {"id": 5, "subject": "유진", "subject_type": "character", "predicate": "addresses",
         "object": "서하", "object_type": "character", "value": "존댓말, '서하 씨'",
         "position": 11, "turn": 11, "polarity": "positive", "knowledge": "public", "host_logical_id": "m11"},
        {"id": 6, "subject": "유진", "subject_type": "character", "predicate": "addresses",
         "object": "이안", "object_type": "character", "value": "존댓말, '선배'",
         "position": 12, "turn": 12, "polarity": "positive", "knowledge": "public", "host_logical_id": "m12"},
        # NPC 박정호 addresses 도겸 (older) plus 3 newer targets (해린, 서하, 이안)
        {"id": 7, "subject": "박정호", "subject_type": "character", "predicate": "addresses",
         "object": "도겸", "object_type": "character", "value": "냉랭한 존댓말, '한 이사님'",
         "address_condition": {"scope": "public", "when": None},
         "position": 4, "turn": 4, "polarity": "positive", "knowledge": "public", "host_logical_id": "m4"},
        {"id": 8, "subject": "박정호", "subject_type": "character", "predicate": "addresses",
         "object": "해린", "object_type": "character", "value": "반말, '해린아'",
         "position": 13, "turn": 13, "polarity": "positive", "knowledge": "public", "host_logical_id": "m13"},
        {"id": 9, "subject": "박정호", "subject_type": "character", "predicate": "addresses",
         "object": "서하", "object_type": "character", "value": "다정한 반말, '서하야'",
         "position": 14, "turn": 14, "polarity": "positive", "knowledge": "public", "host_logical_id": "m14"},
        {"id": 10, "subject": "박정호", "subject_type": "character", "predicate": "addresses",
         "object": "이안", "object_type": "character", "value": "반말, '이안이'",
         "position": 15, "turn": 15, "polarity": "positive", "knowledge": "public", "host_logical_id": "m15"},
    ]
    r = resolve(conv, rows, persona="유진")
    for row in rows:
        row["subject_entity"] = r.entity(row["subject_type"], row["subject"])
        if row.get("object"):
            row["object_entity"] = r.entity(row.get("object_type") or "character", row["object"])
    view = {"facts": rows, "threads": [], "entities": r.entities(), "excluded": {}, "secrets": []}
    cast = {r.entity("character", n)["id"]: n for n in ("유진", "박정호", "도겸", "해린", "서하", "이안")}
    query = "박정호가 도겸에게 인사를 건넨다. 유진도 도겸을 부른다."

    # packet-v22: pins query-named target 도겸 for both 박정호 and persona 유진, with explicit condition="..." XML attrs
    groups_v22, _ = cast_groups(
        view, cast, r, query, RecallOptions(policy="packet-v22"),
        shown_v21=Shown([], frozenset(), v22=True),
    )
    by_name_v22 = {name: [line.xml for line in lines] for name, lines in groups_v22}
    park_v22 = "\n".join(by_name_v22["박정호"])
    persona_v22 = "\n".join(by_name_v22["유진"])
    assert "박정호 addresses 도겸" in park_v22
    assert 'condition="public"' in park_v22
    assert "유진 addresses 도겸" in persona_v22
    assert 'condition="public"' in persona_v22
    assert 'condition="private"' in persona_v22

    # packet-v21: preserves prior behavior (no persona addresses, no condition="..." XML attr, newest-first only)
    groups_v21, _ = cast_groups(
        view, cast, r, query, RecallOptions(policy="packet-v21"),
        shown_v21=Shown([], frozenset(), v22=False),
    )
    by_name_v21 = {name: [line.xml for line in lines] for name, lines in groups_v21}
    assert "박정호 addresses 도겸" not in "\n".join(by_name_v21["박정호"])
    assert "유진 addresses 도겸" not in "\n".join(by_name_v21["유진"])
    assert 'condition="' not in "\n".join(by_name_v21["박정호"])




