# Phase 76 Zero-Call 3-Round Replay Gate (`packet-v22` & `clean-v4` Promotion)

Date: 2026-11-30  
Branch: `feat/phase76-packet-v22-and-defaults` (stacked on Phase 75 `2b5bf0e` / PR #358)  
Cost: **0 paid LLM calls, 0 paid embedding calls, 0 DB migrations** (local PostgreSQL 16 + deterministic stub embedder/reranker only; Master Plan D3/D4/D7).

## Executive Verdict: **PASS — Promote `packet-v22` & `clean-v4` to Image Defaults**

All three zero-call replay rounds passed every promotion bar:
1. **Zero category regressions**: 53/53 gold across all 25 categories in `memeval.py` (66 cases), `0` true stale leaks, `0` irrelevant leaks, and 13/14 (13/13 gating positives) in `fixtures/recall/age76-particles.json` across all 8 policy × normalizer combinations.
2. **Clear recall & overuse improvements over `packet-v19`/`v20`/`v21` + `clean-v3`**:
   - **16/16 (100%)** on the 16-scenario Frontier RP + `clean-v4` benchmark (vs. **1/16** for `v19`/`v20`/`v21` + `clean-v3`, **3/16** for `v19`–`v21` + `clean-v4`, and **14/16** for `v22` + `clean-v3`), with **0 secret/private/excluded leaks** on adversarial 2-Hop graph cases.
   - **K45 Soft Decay Overuse**: on the 8-request un-echoed multi-turn sequence (`facts_limit=2`), `packet-v22` lowered overall `repeat_share` (`0.633 → 0.571`, -6.2%p) and `supportive.repeat_share` (`0.738 → 0.657`, -8.1%p), increased `supportive.new_share` (`0.262 → 0.343`, +8.1%p fresher fact rotation), lowered `stale_token_share` (`0.142 → 0.140`), and eliminated hard cliff-drop blackouts (`rested: 12 → 0`).
3. **100% ADR 0027 historical replay compatibility & latency headroom**:
   - `fixtures/upgrade/v0.6.0.sql` upgraded through migration `0046`, backfilled 28 `clean-v4` rows, and replayed cleanly across all 4 policies × both normalizers with 0 errors (`LEGACY_NORMALIZER = "clean-v3"` preserved).
   - 500-message warm `gather + compile_gathered` latency (15 trials, 200 active assertions): **`55.54 ms` p50** (+4.37 ms vs `packet-v21` `51.17 ms`, compile `0.31 ms`), well inside the 300 ms retrieval budget.

---

## Round 1 — `memeval.py` (66 Cases / 25 Categories) & `age76-particles.json`

Matrix: `packet-v19`, `packet-v20`, `packet-v21`, `packet-v22` × `clean-v3`, `clean-v4` (8 combinations).

| Policy + Normalizer | `memeval` Gold | Missed | True Stale Leaks | Settled Closed-Thread Markers (`<Thread status=...>`) | Irrelevant Leaks | Mean Tokens | `age76` Positives |
|---|---:|---|---:|---:|---:|---:|---:|
| `packet-v19` + `clean-v3` | **53/53** | none | 0 | 0 | 0 | 201.1 | 13/14 |
| `packet-v20` + `clean-v3` | **53/53** | none | 0 | 6 | 0 | 204.5 | 13/14 |
| `packet-v21` + `clean-v3` | **53/53** | none | 0 | 6 | 0 | 205.6 | 13/14 |
| `packet-v22` + `clean-v3` | **53/53** | none | 0 | 6 | 0 | **204.4** | 13/14 |
| `packet-v19` + `clean-v4` | **53/53** | none | 0 | 0 | 0 | 200.9 | 13/14 |
| `packet-v20` + `clean-v4` | **53/53** | none | 0 | 6 | 0 | 204.5 | 13/14 |
| `packet-v21` + `clean-v4` | **53/53** | none | 0 | 6 | 0 | 205.7 | 13/14 |
| **`packet-v22` + `clean-v4`** | **53/53** | **none** | **0** | **6** | **0** | **204.4** | **13/14** |

Notes:
- Under `SETTLED_POLICIES` (`packet-v20`–`packet-v22`), recently closed threads intentionally emit `<Thread status="broken|kept|achieved|answered|paid|averted">` instead of open `<Thread kind="...">` (6 cases in `memeval.py`); zero open threads or stale facts leaked.
- In `age76-particles.json`, the single non-hit across all 8 combinations is `S08/S08-b` (`"그가 자른 것은 무엇이었지?"`), a bare-pronoun non-gating query with vectors disabled. All 13 gating positive cases pass across every combination.
- `packet-v22` mean packet tokens (`204.4`) are lower than `packet-v21` (`205.7`).

---

## Round 2 — Historical Upgrade Replay (`v0.6.0.sql`) & K45 Overuse Sequence

### 2A. Historical Upgrade Fixture Replay (`fixtures/upgrade/v0.6.0.sql`)
- Restored `fixtures/upgrade/v0.6.0.sql` into a fresh Postgres 16 database, ran `apply_migrations` through `0046_scale_indexes.sql`, and backfilled **28** `clean-v4` rows alongside the existing `clean-v3` rows (`normtext.backfill`).
- `audit.compare()` over the fixture's recorded ledger traces (`packets=2`) produced identical clean results across all 8 combinations (`packet-v19..v22` × `clean-v3`/`clean-v4`): `tokens_mean=151`, `excerpt_offered=2`, `excerpt_placed=2`, `0` errors.
- Historical traces lacking `recall_options["normalizer"]` replay under `LEGACY_NORMALIZER = "clean-v3"` even when `normtext.active() == "clean-v4"` (ADR 0027 preserved).

### 2B. Multi-Turn Overuse Sequence (`tools/replay_sequence.py`, 8 Un-Echoed Requests, `facts_limit=2`)

| Policy | Requests | `repeat_share` | `stale_token_share` | `supportive.repeat_share` | `supportive.stale_token_share` | `supportive.new_share` | `supportive.rested` (Hard Bans) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `packet-v19` | 8 | 0.633 | 0.142 | 0.738 | 0.161 | 0.262 | 12 |
| `packet-v20` | 8 | 0.633 | 0.142 | 0.738 | 0.161 | 0.262 | 12 |
| `packet-v21` | 8 | 0.633 | 0.142 | 0.738 | 0.161 | 0.262 | 12 |
| **`packet-v22`** | **8** | **0.571** (-6.2%p) | **0.140** | **0.657** (-8.1%p) | **0.159** | **0.343** (+8.1%p) | **0** |

`packet-v22`'s continuous Soft Decay Overuse (`decay = 0.65 ** streak`, K45) rotates fresher supportive facts into the packet without dropping needed supportive facts into binary 2-turn blackouts.

---

## Round 3 — 16-Scenario Frontier RP + `clean-v4` Benchmark & Warm Latency

### 3A. 16-Scenario Frontier RP + `clean-v4` Matrix

| Scenario | `v19`–`v21` + `v3` | `v19`–`v21` + `v4` | `v22` + `v3` | **`v22` + `v4`** |
|---|:-:|:-:|:-:|:-:|
| `01_k46_vector_floor` (single-route K46 floor) | ✗ | ✗ | ✓ | **✓** |
| `02_logit_rerank_bar` (logit cross-encoder sigmoid bar) | ✗ | ✗ | ✓ | **✓** |
| `03_rerank_doc_anchor` (anchor-aligned rerank excerpt) | ✗ | ✗ | ✓ | **✓** |
| `04_korean_ellipsis_sem_query` (40–120 char ellipsis/anaphora) | ✗ | ✗ | ✓ | **✓** |
| `05_fact_fact_dedup` (same-subject redundant fact collapse) | ✗ | ✗ | ✓ | **✓** |
| `06_k45_soft_overuse` (soft decay instead of binary rest) | ✗ | ✗ | ✓ | **✓** |
| `07_colloquial_multilingual` (colloquial KO/EN/JA cues & stems) | ✗ | ✗ | ✓ | **✓** |
| `08_title_aliases_rank_hon` (NPC rank/role/honorific aliases) | ✗ | ✗ | ✓ | **✓** |
| `09_single_quote_sql` (single-quote speech extraction) | ✗ | ✗ | ✓ | **✓** |
| `10_dynamic_intent_budget` (5-intent adaptive section shares) | ✗ | ✗ | ✓ | **✓** |
| `11_cross_type_rerank` (single-RTT Excerpt + Fact + Summary rerank) | ✗ | ✗ | ✓ | **✓** |
| `12_two_hop_entity` (Read-Time 2-Hop entity graph) | ✗ | ✗ | ✓ | **✓** |
| `13_two_hop_cause_links` (Read-Time 2-Hop causal chain) | ✗ | ✗ | ✓ | **✓** |
| `14_two_hop_secret_isolation` (adversarial secret/private/excluded gate) | ✓ | ✓ | ✓ | **✓** |
| `15_clean_v4_prose_table_think` (`<신탁:...>` + Markdown table + `<think>`) | ✗ | ✓ | ✗ | **✓** |
| `16_clean_v4_overlap_chunks` (`chunk-v2`, 100-char chunk overlap) | ✗ | ✓ | ✗ | **✓** |
| **Total** | **1 / 16** | **3 / 16** | **14 / 16** | **16 / 16 (100%)** |

### 3B. 500-Message Warm `gather + compile_gathered` Latency (15 Trials, 200 Active Assertions, `clean-v4`)

| Policy | Total p50 (ms) | `compile_gathered` p50 (ms) | `keywords` p50 (ms) | `lexical` p50 (ms) | Delta vs `packet-v21` |
|---|---:|---:|---:|---:|---:|
| `packet-v19` | 50.91 | 0.19 | 39.56 | 7.99 | -0.26 ms |
| `packet-v21` | 51.17 | 0.20 | 40.33 | 7.67 | baseline |
| **`packet-v22`** | **55.54** | **0.31** | **40.48** | **7.92** | **+4.37 ms** (< 300 ms budget) |

---

## Default Promotion Actions Authorized by Gate Pass

1. `policies.DEFAULT_POLICY = "packet-v22"` (`packet-v0`…`packet-v21` remain selectable & replayable).
2. `normtext.NORMALIZER_VERSION = "clean-v4"`, `normtext.DEFAULT_NORMALIZER = "clean-v4"`, `normtext.LEGACY_NORMALIZER = "clean-v3"`, `config.NORMALIZERS = ("clean-v4", "clean-v3")`.
3. `extraction.DEFAULT_COMPILER = "extract-v16"` remains unchanged (zero re-extraction / zero paid LLM calls on upgrade from `v0.7.0`; switching `clean-v3 → clean-v4` classifies as `"carry"`, queuing local embeddings only).
