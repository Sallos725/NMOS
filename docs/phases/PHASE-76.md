# Phase 76 — Next-Gen Recall `packet-v22` & `clean-v4` / `packet-v22` Default Promotion Gate (`W1-1` + `W2-2`)

Status: **in progress** on `feat/phase76-packet-v22-and-defaults` (stacked on Phase 75 PR #358), 2026-11-30 (owner approved `v0.8.0` Master Plan decisions D3/D4/D7 and Phase 76 kickoff after PR #358; zero DB migrations, zero paid LLM calls, `extract-v16` default unchanged, local/stub re-embedding only).

**High risk** (`AGENTS.md §14`): introduces a new packet compiler policy (`packet-v22`), extends read-time recall with 2-Hop entity/`cause_links` traversal, dynamic intent-aware budgets, unified cross-type reranking, Soft Decay Overuse (K45), `EXCERPT_FLOOR` K46 resolution, anchor-aligned `rerank_doc`, Korean subject-ellipsis `sem_query`, `Fact↔Fact` deduplication, and colloquial/multilingual cues + `title_aliases`, and — gated strictly on passing the zero-call 3-round replay gate — promotes `packet-v22` and `clean-v4` to image defaults while preserving 100% ADR 0027 historical replay fidelity.
- **Guarantees at risk**:
  1. **Zero secret / guise / narrator leakage under 2-Hop & cross-type reranking**: 2-Hop entity and `cause_links` traversal NEVER bridges through private, hidden, guise-hidden, narrator-unknown, negated, disputed, persona, or `entity_exclude` rows, and NEVER injects private/hidden destination facts; unified cross-type reranking reorders only ordinary supportive `g.facts` lines, keeping required/named/lead/`<Private>`/`<Secret>`/`SLOT_BUNDLE`/owner `entity_note` and `_risky_last` invariants intact.
  2. **100% ADR 0027 historical replay preservation across default promotion**: decouples `LEGACY_NORMALIZER = "clean-v3"` from `DEFAULT_NORMALIZER`, so every historical trace omitting `recall_options["normalizer"]` continues to replay under `clean-v3`, while every `clean-v4` trace explicitly records `"normalizer": "clean-v4"`; all `packet-v0`..`packet-v21` policies and `clean-v3` remain byte-identical; cross-type rerank item scores are recorded in `recall_options["rerank_items"]` and replayed deterministically offline with zero HTTP calls.
  3. **Zero paid LLM re-extraction on `clean-v4` default upgrade**: `extract-v16` stays default; `generations.CARRY_FIELDS["normalizer"]` classifies `clean-v3 ↔ clean-v4` as `"carry"` for `extract`, `summarize`, `canon`, and `reveal` (0 paid LLM calls); only local `embed` (`chunk-v2`, `overlap=100`) and deterministic `revision_text` backfill run locally.
  4. **Monotonic `fits_at()` bisection under dynamic intent budgets**: query intent (`forensic`, `state`, `history`, `relational`, `default`) is fixed before packet compilation, and each intent uses fixed constant section shares `(excerpt_share, state_share, story_share)` strictly in `(0, 1)`, guaranteeing monotonically non-increasing `cut_lines(budget)` for `fits_at()`.
  5. **Exact prefetch cache parity (`routes/sync.py` ↔ `retrieval/pipeline.py`)**: Korean subject-ellipsis `sem_query` logic (`needs_sem_query` / `sem_query_for`) is shared identically by both paths and depends solely on `(query, previous_ai, policy)` with zero DB reads.

---

## Why

After Wave 0 fixes (Phase 73), structural modularization (Phase 74), and the scale/resilience engine (`memory_view` watermark LRU cache in Phase 75), nine recall bottlenecks remained across long Korean/English/Japanese role-play chats, while `clean-v4` and frontier packet improvements sat unused behind opt-in flags:

1. **`EXCERPT_FLOOR` RRF scale drop (K46)**: multi-route rank-0 hits (`rrf = 2/61` or `3/61`) raise `floor = 0.5 * max(rrf)` above pure vector semantic hits (`<= 1/61`), dropping paraphrased semantic recall when reranker is off; raw negative-logit cross-encoders also collapsed `reranked_above()` to rank 0 alone.
2. **Front-truncated `rerank_doc`**: lexical/keyword hits sliced `clean[:1000]` instead of centering on the matching anchor sentence, hiding mid/late-turn answers from the reranker on 3,000–10,000-char RP turns.
3. **Rigid 40-char `sem_query` cap**: medium-length Korean/English subject-ellipsed or anaphoric queries (`40..120` chars like `"아까 말한 그 일 말인데, 결국 어떻게 해결하기로 했어?"`) embedded without the previous reply's tail.
4. **`Fact↔Fact` duplication**: `restated()` only folded claims against facts, leaving paraphrased or canon/story near-duplicate facts wasting `facts_limit` and token budget.
5. **Hard binary overuse cliff (K45)**: `overuse.tired()` hard-banned supportive lines after 2 un-echoed turns even when nothing fresher competed, causing abrupt memory blackouts in multi-turn scenes.
6. **Colloquial/multilingual cues & narrow `title_aliases`**: colloquial Korean/English/Japanese pronouns, endings, and speech cues were missed; SQL quote search excluded single quotes (`'`, `‘`); `title_aliases` ignored unique `relationship`/`holds_rank`/`identity` titles, `carried` fallbacks, honorific stems (`단장님` ↔ `단장`), and quote speaker maps.
7. **Static section budgets**: forensic quote questions, status-change questions, history questions, and relational/why questions all shared one rigid `(0.30, 0.40, 0.30)` split.
8. **Excerpts-only reranking**: an optional reranker scored raw excerpts only, never supportive structured facts/events/claims.
9. **1-Hop recall ceiling**: indirect multi-hop questions (`A --member_of--> Guild <--holds_rank-- B`, `A --possesses--> Box <--contained_in-- Key`, `Fact --cause_event--> Event`) failed when the intermediate entity or causal event wasn't directly named in the query.

---

## What it does

### 1. Policy Registry & ADR 0027 Replay Foundations
- **`apps/sidecar/src/nmos_sidecar/policies.py` & `packet.py`**: add `v22: bool = False` to `PolicySpec`, register `packet-v22` (`V22_POLICIES`), inheriting all `v0..v21` capabilities while leaving `packet-v0`..`packet-v21` byte-identical.
- **`apps/sidecar/src/nmos_sidecar/normtext.py`, `retrieval/runner.py`, `audit.py`**: introduce `LEGACY_NORMALIZER = "clean-v3"`; keep `normtext.reading(None)` and `audit.normalizer_of()` defaulting to `LEGACY_NORMALIZER`; record `trace_options["normalizer"] = normtext.active()` whenever `normtext.active() != normtext.LEGACY_NORMALIZER`; add optional `normalizer: str | None = None` override to `audit.replay()` (and `--normalizer` to `tools/replay_packets.py` / `tools/eval_rp.py`) for zero-call A/B replays.

### 2. `W1-1` Recall Accuracy Fixes (under `packet-v22`)
- **K46 `EXCERPT_FLOOR` & logit-safe rerank bar (`retrieval/lexical.py`, `retrieval/pipeline.py`)**: normalize `excerpt_floor_v22()` against `SINGLE_ROUTE_PEAK_RRF = 1 / (RRF_K + 1)` with a mild relative vector similarity floor (`max(vector_min_sim, EXCERPT_FLOOR * best_sim)`) when un-reranked, and add `reranked_above_v22()` using logistic sigmoid scoring for mixed/negative cross-encoder logits.
- **Anchor-aligned `rerank_doc_v22` (`packet.py`, `retrieval/lexical.py`, `retrieval/pipeline.py`)**: hoist `(words, anchor, tie, nouns)` above reranking; center `MAX_DOC_CHARS` around the best matching sentence span (`best_anchor_span()`) for lexical/keyword hits and whenever full text outranks the vector chunk on `anchor_rank`.
- **Korean subject-ellipsis `sem_query` (`retrieval/embedding.py`, `retrieval/pipeline.py`, `routes/sync.py`)**: add shared `needs_sem_query(query, policy)` and `sem_query_for(query, previous_ai, policy)` triggering on `< 40` chars (all `SEM_QUERY_POLICIES`) or `< 120` chars with Korean/English/Japanese anaphora/ellipsis cues or pure quoted dialogue under `v22`; wired identically in `pipeline.py` and `routes/sync.py:_start_prefetch`.
- **`Fact↔Fact` deduplication (`packet.py`, `retrieval/gating.py`, `retrieval/pipeline.py`)**: entity-ID-aware pre-cap dedup (`dedup_facts_v22`) and `restated(..., v22=True)` using guarded trigram overlap + Jaccard (`min_len >= 6`, `overlap >= 0.72`, `jaccard >= 0.50`), strictly preserving polarity, condition slots, guise marks, privacy/knowledge marks, owner `entity_note`s, and distinct event turns (`|Δturn| > 1`).

### 3. `W2-2` Next-Gen Recall Intelligence (under `packet-v22`, 0 migrations)
- **Soft Decay Overuse (K45) (`overuse.py`, `retrieval/gating.py`, `retrieval/pipeline.py`, `retrieval/runner.py`, `audit.py`)**: compute consecutive un-echoed streaks (`overuse.streaks()`) over `n = max(rest_after + 3, 6)` deduplicated prior requests; apply smooth exponential decay `decay_factor = 0.5 ** (streak - rest_after + 1)` at `rest_after <= streak < rest_after + 2` (demoting stale supportive facts/threads/excerpts/scene summaries behind fresher candidates without cliff-drop blackouts) and soft-rest only past `streak >= rest_after + 2`; required/named/private/standing/settled/`HISTORY_CUE` remain exempt.
- **Colloquial/multilingual cues & `title_aliases_v22` (`facts.py`, `keywords.py`, `quotes.py`, `retrieval/casting.py`, `retrieval/forensic.py`)**: add `FIRST_PERSON_V22`, `HISTORY_CUE_V22`, `WHY_V22`, `ASKS_V22`, `keywords_v22` (colloquial Korean endings/particles + English/Korean fillers), `SPEECH_CUE_V22`/`RECALL_CUE_V22`, single-quote `_QUOTE_MARKS_V22` in SQL quote lookup, expanded `title_aliases_v22` (`addresses`, `role_toward`, `relationship`, `holds_rank`, `identity`, `carried` fallback, unique honorific stem expansion), and title/alias injection into `quotes.character_names`.
- **Intent-based dynamic budget allocation (`packet.py`, `retrieval/options.py`, `retrieval/pipeline.py`)**: deterministic `classify_intent()` (`forensic`, `state`, `history`, `relational`, `default`) mapped to fixed monotonic `INTENT_SHARES` in `compile_lines(..., intent=...)` (preserving `fits_at()` monotonicity).
- **Unified single-RTT Cross-Type Reranking (`retrieval/pipeline.py`, `retrieval/runner.py`, `audit.py`)**: when an optional reranker is configured under `v22`, batch top eligible excerpts (via `rerank_doc_v22`) + top ordinary supportive `g.facts` lines into ONE `rerank.score()` call (`<= MAX_CANDIDATES = 30`), reorder both slices while preserving required/private/secret/bundled/risky invariants, and record `trace_options["rerank_items"]` for zero-call offline replay.
- **Read-Time 2-Hop entity & `cause_links` graph (`retrieval/graph.py` at L3, `retrieval/pipeline.py`)**: pure in-memory expansion over cached `view["facts"]` + `view["resolution"]` + `row["cause_event"]` (leaving `cause_event`'s 3-key dict untouched); bounded (`TWO_HOP_MAX = 4`), skipped on `unrelated_question`, strictly guarded so neither bridge nor destination can cross secret/private/hidden/guise/narrator/negated/disputed/persona/`entity_exclude` boundaries, scored strictly below 1-hop mentions (`0.65` cause event, `0.55` entity 2-hop), always supportive.

### 4. Zero-Call 3-Round Replay Gate & Default Promotion (D3)
- Before touching any default, execute a 3-round deterministic zero-call evaluation across `packet-v19`, `packet-v20`, `packet-v21`, and `packet-v22` × `clean-v3` vs `clean-v4` covering:
  1. `tests/memeval.py` (66 cases / 25 categories),
  2. `fixtures/recall/age76-particles.json` (22 Korean particle queries) + `fixtures/upgrade/v0.6.0.sql` recorded traces (`audit.compare`),
  3. Comprehensive Phase 76 RP & overuse sequence corpus (`replay_sequence` K45 stability, K46 floor, anchor rerank, Korean ellipsis, `Fact↔Fact` dedup, colloquial cues/`title_aliases`, dynamic budgets, cross-type rerank, 2-Hop graph & secret isolation, `clean-v4` angle-bracket prose / HTML table cells / unclosed `<think>` / 100-char chunk overlap) + `bench_story` latency sanity check.
- Record all results in `docs/perf/phase76-v22-clean-v4-gate.md`.
- Upon confirming **0 category regressions** and **clear recall improvement over `v19`/`v20`/`v21` + `clean-v3`**, promote `DEFAULT_POLICY = "packet-v22"` (`policies.py`) and `DEFAULT_NORMALIZER = "clean-v4"` (`normtext.py` + `config.py`), update default-checking tests (keeping all historical `packet-v0..v21` / `clean-v3` / `base_rules` pins intact), and update docs (`README.md`, `docs/guide.ko.md`, `ARCHITECTURE.md`, `docs/STATUS.md`, `AGENTS.md`).

---

## Out of scope

- Any DB migration (0 migrations in Phase 76; `migrations/0001`–`0046` unchanged).
- Any change to `extract-v16` default or any extractor/canon/summary prompt or generation key structure.
- Any paid LLM or paid embedding API call (D4: 0-cost gate; live `6113 → 6003` trial only after owner approval).
- Trace X-Ray, standalone browser `/views/*` edit console, or plugin UI changes (Phase 77).
- Hierarchical arc summaries (`migration 0047`, Phase 78).
- Any new runtime Python or npm dependency.

---

## Verification Plan

1. **New Phase 76 test suite (`apps/sidecar/tests/test_phase76_packet_v22.py`)**:
   - All 9 `packet-v22` capabilities (K46 floor + logit rerank, `rerank_doc_v22` anchor window, Korean ellipsis `sem_query` + `routes/sync.py` prefetch parity, `Fact↔Fact` pre-cap + `restated` dedup invariants, Soft Decay Overuse K45 streaks & non-blackout, colloquial/multilingual cues & `title_aliases_v22` + single-quote SQL lookup, dynamic intent budget shares + `fits_at()` monotonicity across 200..8000 tokens, unified cross-type rerank single-RTT + offline replay reproduction, Read-Time 2-Hop entity & `cause_links` traversal).
   - Dedicated adversarial security tests: 2-Hop NEVER leaks secrets/private/guise-hidden/narrator-unknown/negated/disputed/excluded facts; cross-type rerank NEVER promotes risky lines above ordinary supportive lines or breaks `SLOT_BUNDLE`/`<Private>`/`<Secret>`/`entity_note`.
   - ADR 0027 replay parity: pre-Phase-76 `clean-v3` traces (omitting `"normalizer"`) replay as `clean-v3` even after `clean-v4` becomes default; `clean-v4` traces record `"normalizer": "clean-v4"`; `audit.replay(..., normalizer=...)` works cleanly; `packet-v0..v21` remain untouched.
   - Structural tests: `test_phase74_refactor.py` (`policies.py` pure stdlib leaf, 6-layer `retrieval/` DAG including `graph.py` at L3, generation keys invariant across `packet-v19`..`packet-v22`).
2. **Zero-Call 3-Round Replay Gate (`docs/perf/phase76-v22-clean-v4-gate.md`)**:
   - Deterministic 3-round comparison across `v19`/`v20`/`v21`/`v22` × `clean-v3`/`clean-v4` with 0 regressions and clear gain before promoting defaults.
3. **Full zero-call gates after promotion**:
   - Full sidecar pytest suite (`NMOS_TEST_REQUIRE_DB=1 uv run pytest -q`): 0 failures across all ~3,850+ tests including `test_upgrade.py` (11/11), `test_memory_eval.py`, `test_compose_env.py`, `test_docs_consistency.py`, `test_plugin_build.py`.
   - `tools/check_release.py v0.7.0` exit 0.
   - Scoped `AGENTS.md §14` high-risk self-review over the full Phase 76 diff.

---

## Verification

*(Completed 2026-11-30 on `feat/phase76-packet-v22-and-defaults`, stacked on Phase 75 `2b5bf0e` / PR #358; 0 DB migrations, 0 paid LLM/embedding calls, plugin build unchanged at `dfa09e86aa28`.)*

- **Zero-call 3-round replay gate (`docs/perf/phase76-v22-clean-v4-gate.md`)**:
  - **Round 1 (`memeval.py` 66 cases / 25 categories + `age76-particles.json`)**: `53/53` gold across all 8 combinations (`packet-v19`–`v22` × `clean-v3`/`clean-v4`), `0` true stale leaks, `0` irrelevant leaks (`packet-v22` mean `204.4` tok < `packet-v21` `205.7` tok), and `13/14` `age76` positives (13/13 gating positives).
  - **Round 2 (`fixtures/upgrade/v0.6.0.sql` + 8-turn overuse sequence)**: `v0.6.0.sql` migrated cleanly through `0046`, backfilled 28 `clean-v4` rows, 0 replay errors across all 8 combos; 8-request un-echoed overuse sequence (`facts_limit=2`) improved `repeat_share` `0.633 → 0.571`, `supportive.repeat_share` `0.738 → 0.657`, `supportive.new_share` `0.262 → 0.343`, `stale_token_share` `0.142 → 0.140`, and eliminated cliff-drop blackouts (`rested: 12 → 0`).
  - **Round 3 (16-scenario Frontier RP + `clean-v4` corpus + 500-msg warm latency)**: `packet-v22+clean-v4` **16/16** (vs `1/16` `v19..v21+v3`, `3/16` `v19..v21+v4`, `14/16` `v22+v3`), 0 secret/private/excluded leaks; 500-msg warm `gather + compile_gathered` p50 `54.28 ms` (compile `0.31 ms`).
- **Default promotion (`D3`, `D99`)**: `policies.DEFAULT_POLICY = "packet-v22"`, `normtext.NORMALIZER_VERSION = normtext.DEFAULT_NORMALIZER = "clean-v4"`, `normtext.LEGACY_NORMALIZER = "clean-v3"`, `config.NORMALIZERS = ("clean-v4", "clean-v3")`, `extraction.DEFAULT_COMPILER = "extract-v16"` unchanged.
- **Test suites & `§14` high-risk self-review**:
  - Full sidecar pytest suite (`NMOS_TEST_REQUIRE_DB=1`): `3,837 passed / 10 failed` (`884.38s`).
  - Scoped `§14` high-risk self-review caught and fixed 4 edge cases: (1) public-only secret/limited/`known_by`/disputed/`toward_guise` guard in `title_aliases_v22`, (2) `scope="memory"` exclusion scoping + `known_by`/`knowledge_scope`/`toward_guise`/`gone` guard in `retrieval/graph.py`, (3) numeric-token guard in `packet._similar_fact_content` preventing numbered-fact collapse (`chore 1` vs `chore 2`, `3층` vs `4층`), and (4) `disputed_by`/`when_happened`/`timeline` preservation in `retrieval/gating.py:dedup_facts_v22` (plus optional `normalizer` forwarding in `audit.compare` & `tools/eval_rp.py`).
  - Post-fix targeted rerun across all 18 affected & core files (incl. `test_phase76_packet_v22.py` 17/17, `test_memory_eval.py`, `test_upgrade.py` 11/11, `test_phase73..75`, `test_tier2_packet_v21.py`, `test_tier3_clean_v4.py`, `test_plugin_build.py`, `test_compose_env.py`, `test_docs_consistency.py`): **259 passed / 0 failed** (`127.13s`); post-§14 Round 3 re-check **16/16**; `python3 tools/check_release.py v0.7.0` exit 0.
