# NMOS Status

## Release v0.8.0 — prepared 2026-12-11

Phases 73–78 and follow-up fixes (#356–#368): Wave 0 performance/recall/UX/concurrency/security hardening,
zero-behavior modular refactoring (`PolicySpec`, `retrieval/`, `ui_common.py`, `routes/`, `ui-*.ts`), scale &
resilience engine (6 composite/partial indexes in `0046`, 2-stage vector late join, `memory_view` watermark LRU cache,
dual LLM/Embed worker lanes + 4xx/429 backoff, Suffix-Delta incremental sync, `memory_rev` K59 revalidation, plugin
IPC/K36/iOS hot-path optimizations), next-gen recall **`packet-v22`** and **`clean-v4`** default promotion (`extract-v16`
stays default; zero unsolicited LLM extraction backfill on upgrade; `clean-v3 → clean-v4` queues local embeddings
only), Trace X-Ray with 1-click zero-cost `/replay` diff & standalone browser `/views/*` edit console (per-request CSP
nonces & in-memory Bearer auth), hierarchical arc summaries (`scene → arc → story`, migration `0047`, K35 24,000-char
cap & K30 sentence-level `mask_leaks`), plus post-campaign recall/quote/perf/rerank/embed fixes (#362–#368) including
query-named conditional address pinning, `inject_role` option, O(N²) retrieval hotspot removal, multi-excerpt pool &
multi-keyword RRF, OpenRouter gzip/deflate rerank decoding, and `/embeddings` URL normalization. Two additive
migrations (`0046`–`0047`, `migrations/0001`–`0047`), `v0.7.0` upgrade fixture added (`test_upgrade.py` 12/12 passing),
and `K51–K59` classified for the 1.0 gate (`docs/KNOWN-ISSUES.md`). Live on the owner's active 6113 install since
`2026-12-09 18:39 KST` (`exp-v080-fbf5594`, code-identical to `main` `4766589`, followed by 6003 `exp-v080-4766589` at
`2026-12-09 21:23 KST`): **1.0 quiet-weeks count started `2026-12-09 18:39 KST` (earliest end `2026-12-23 18:39 KST`)**.
All pre-1.0 releases are GitHub pre-releases.

## Phase 78 — Hierarchical Arc Summaries (`scene → arc → story`, `W2-4`, K35 & K30, Migration `0047`) (merged in PR #361, in v0.8.0)

**Approved 2026-11-30 (owner approved `v0.8.0` Master Plan D1/D2/D4/D9 and Phase 78 kickoff after Phase 77 PR #360 — PRs #356–#360 all CI green; additive migration `0047_summary_arc.sql`, `migrations/0001`–`0047`, 0 paid LLM/embedding calls, 0 generation-key changes, 0 unsolicited backfill calls on upgrade, 0 new runtime deps), high risk (migration `0047`, hierarchical `scene → arc → story` summaries, read-time & write-time sentence-level K30 secret masking, branch inheritance, archive round-trip, ADR 0027 historical replay).** Final implementation phase of the `v0.8.0` campaign on `feat/phase78-hierarchical-arc-summaries` (stacked on PR #360; plugin unchanged at `4fa071a15a77`):
- **Additive Migration `0047_summary_arc.sql`**: widens `summary_level_check` on `summary.level` to `('scene', 'arc', 'story')` with zero table rewrite and zero backfill.
- **Immutable Hierarchical Arc Rollups & K35 Cap (`summaries.py`)**: rolls every `ARC_SIZE = 5` consecutive complete scenes (`40` turns) once into an immutable `level = 'arc'` summary (`ARC_CHARS = 1800`, `ARC_PROMPT`, `NO_CALL` skip when all 5 scenes are empty), keeping `< 5`-scene chats on the exact flat `scene → story` path; builds `story` from `[arcs..., tail_scenes...]` with `coverage = {"scenes": N, "arcs": M, "tail_scenes": T, "secrets": [...]}` and hard-caps `story_prompt` at `STORY_INPUT_CHARS = 24_000` (preserving earliest origin arc, newest arcs, and all trailing scenes). Keeps `VERSION = "summarize-v3"`, `REVISION = 1`, `SCENE_PROMPT`, `STORY_PROMPT`, and `summarizer()` keys byte-identical (0 unsolicited backfill calls on upgrade). Enforces Invariant 7 immediate masking via `_CURRENT`, `_arcs()`, and `_story()` (validating `members` against exact current scene/arc IDs, ranked by covered scene count `coalesce((coverage->>'scenes')::int, cardinality(members)) DESC`).
- **Sentence-Level Secret Masking (`mask_leaks`, K30) & Arc Recall Fallback (`summaries.py`, `retrieval/pipeline.py`)**: adds KO/EN/JA quote-preserving `split_sentences()` and iterative `mask_leaks()` guaranteeing `leaks(cleaned, secrets, present) == []` (catching cross-sentence valueless-object fragments too); applies sentence masking to `packet_lines(..., mask_sentences=v22)` under `packet-v22` (eliminating K30 whole-`<Story>` blackouts while preserving full hold for `unlisted` late secrets, `narrator` omission, and `packet-v8`..`v21` ADR 0027 replay fidelity) and write-time `_sanitize_inputs()` for `arc_prompt`/`story_prompt`; adds `<Summary kind="arc">` fallback under `packet-v22` when no individual scene hits `SCENE_MIN`.
- **Full Lifecycle Integration (`branch.py`, `usage.py`, `inspector.py`, `views.py`, `routes/views.py`, `ui_common.py`)**: copies complete `arc` summaries on branch inheritance without re-calling LLM; tracks `arc` + hierarchical `story` window keys in HUD `usage.work()`; displays true covered scene counts (`coverage.scenes`) and optional Arcs tables/folds ONLY when arcs exist (keeping all Phase 60 / Tier 3 / `panel-html-contract` goldens 100% byte-identical) and formats `arc` prefixes in `views.plain()`.
- **Checks & `§14` High-Risk Self-Review (all zero-call, 2026-11-30)**: full sidecar suite (`NMOS_TEST_REQUIRE_DB=1 uv run pytest -q`) **3,868 passed / 0 failed** (`895.77s`, incl. `test_phase78_arc_summaries.py` 12/12, all 7 pin/golden suites, `test_upgrade.py`, `test_archive.py`, `test_restore.py`, `test_tier4_branch_inherit.py`, `test_summaries.py`, `test_hidden_ledger.py`, `test_panel_html_contract.py`, `test_docs_consistency.py`, `test_plugin_build.py`, `test_compose_env.py`); plugin (`4fa071a15a77`, unchanged) `tsc --noEmit` 0 errors, `vitest` **47 files / 623 passed / 0 failed** (`6.88s`); `tools/check_release.py v0.7.0` exit 0; scoped `§14` high-risk self-review caught & fixed 3 edge cases (`summaries.held` monkeypatch compatibility in `packet_lines`, empty-arc `NO_CALL` short-circuit, and fixed-width quote-preserving KO/EN/JA `_SENT_SPLIT`). **Open**: stacked PR #361 push/review, stacked PR #356–#361 merge, and live `6113 → 6003` trial deploy after owner approval. [Spec](phases/PHASE-78.md).

## Phase 77 — Trace X-Ray, Full Browser Edit Console & RP Curation UX (`W1-2` UX + `W2-3` + Browser Edit) (merged in PR #360, in v0.8.0)

**Approved 2026-11-30 (owner approved `v0.8.0` Master Plan D6/D9 and Phase 77 kickoff after PR #358 `vectors.py` tie-breaker fix `fa0e2f0` & Phase 76 stacked PR #359 — both PR #358 & PR #359 CI all green; 0 DB migrations, 0 paid LLM/embedding calls, 0 new runtime deps), medium risk (UI + standalone browser `/views/*` edit console via per-request CSP nonces & in-memory `Authorization: Bearer`).** Implemented on `feat/phase77-xray-browser-console-ux` (stacked on PR #359, plugin build `4fa071a15a77`):
- **Trace X-Ray, Recent-20 Switcher & 1-Click Zero-Cost `/replay` Diff (`W2-3`)**: enriched `readmodel.traces()` with `policy`, `budget_tokens`, `placed_count`, and `dropped_count` (excluding `label='hidden'`); extended `GET /v1/trace/{id}/replay` with optional `budget` (`0..20000`) and `normalizer` (`clean-v4`/`clean-v3`) query params (zero reranker/LLM calls); added Layer-1 plugin module `ui-traces.ts` wired into Diagnostics (`X-Ray` sub-view) with recent-20 request picker, filterable "Placed vs Excluded" ledger + KO/EN reason/echo/leak pills, latency/intent/2-Hop/rerank header, and 1-click zero-cost `/replay` diff (`+`/`−` & token delta).
- **Settings 2-Tier Collapse, `This Chat` Scope Lock, Reranker Test & Combined Timeout Guard (`W2-3`)**: added `runtime.test_rerank()` and `kind="rerank"` support to `POST /v1/config/test` (with host-bound `rerank_api_key` withholding in `key_for()` and secret redaction); exposed active `policy`/`normalizer` on `GET /v1/health` and `recall.packet_policy` on `GET /v1/config`; collapsed expert settings into `<details class="adv-fold">` while keeping all inputs mounted for dirty tracking; added `This Chat` scope lock when viewing another chat (`inert` + capture guard + explicit unlock); added Reranker Test button and live `form.ts:combinedTimeoutTooLong` guard against `deadline_ms`.
- **Explorer Filter Persistence, Adaptive Debounce, Truncation Badge & Home Badges (`W1-2` UX)**: added `<span class="v-tag k-warn v-trunc">{shown}/{total}</span>` badges on capped Explorer sections in `views.py` (0 markup change on non-truncated fixtures); added per-chat Explorer filter persistence + 140 ms adaptive search debounce (`cards >= 40`) in `ui-inspector.ts`; surfaced plugin version-mismatch warning + matching download button and active engine badge (`packet-v22 · clean-v4`) on Dashboard Home (`refreshHomeQuick`); updated `carry.policy_note` for `packet-v22` default.
- **`fact_add` Entity Autocomplete & Past-Turn Selection (`W2-3`)**: added optional `turn: int | None` query filter on `GET /v1/conversations/{id}/messages` and `turn`-anchored `fact_add` support in `models.py` / `routes/repairs.py` (single & batch); added type-filtered entity `<datalist>` autocomplete and past-turn jump in plugin `ui-repairs.ts`.
- **Standalone Browser `/views/*` Full Edit Console (`D6`)**: kept `embed=True` panel fragments and `/inspector/c/{cid}` goldens 100% byte-identical; upgraded standalone browser `/views/*` routes (`routes/views.py`, `views.py`) to per-request cryptographic CSP nonces (`style-src 'nonce-…'; script-src 'nonce-…'; connect-src 'self'`, zero `'unsafe-inline'`, zero inline `style=` attributes, `Cache-Control: no-store`) and static DOM-only console hydration (in-memory closure `Authorization: Bearer` + `history.replaceState` `?token=` scrub + inline 401 password unlock bar + zero `innerHTML`/`localStorage`/`sessionStorage`/`alert`/`confirm`/`prompt`, covering all repair kinds, `entity_note` `0/300`, Attention bulk checkboxes, and `+ 사실 추가`).
- **Checks & Security/`§14` Self-Review (all zero-call, 2026-11-30)**: plugin `tsc --noEmit` 0 errors, `vitest` **47 files / 623 passed / 0 failed** (`6.75s`), build **`4fa071a15a77`**; sidecar expanded 18-suite sweep (`NMOS_TEST_REQUIRE_DB=1`) **415 passed / 0 failed** (`86.30s`, incl. `test_phase77_xray_console.py`, `test_phase60_views_unchanged.py`, `test_panel_html_contract.py`, `test_phase73_wave0.py`, `test_phase74_refactor.py`, `test_plugin_build.py`, `test_docs_consistency.py`, `test_compose_env.py`); `tools/check_release.py v0.7.0` exit 0; self-review caught & fixed 3 edge cases (`rerank_*` payload key aliasing & `format` null guard, URL `encodeURIComponent` defense-in-depth, and `views._svg` `data-fs` removing inline `style=`). **Open**: stacked PR #360 push/review and Phase 78 go-ahead. [Spec](phases/PHASE-77.md).

## Phase 76 — Next-Gen Recall `packet-v22` & `clean-v4` / `packet-v22` Default Promotion Gate (`W1-1` + `W2-2`) (merged in PR #359, in v0.8.0)

**Approved 2026-11-30 (owner approved `v0.8.0` Master Plan decisions D3/D4/D7 and Phase 76 kickoff after Phase 75 stacked PR #358; 0 DB migrations, 0 paid LLM/embedding calls, `extract-v16` default unchanged), high risk (recall policy `packet-v22`, 2-Hop secret isolation, default promotion of `packet-v22` + `clean-v4`, ADR 0027 historical replay preservation).** Implemented on `feat/phase76-packet-v22-and-defaults` (stacked on PR #358; plugin untouched at `dfa09e86aa28`):
- **Recall `packet-v22` (`W1-1` + `W2-2`, D99)**: registered `V22_POLICIES` (`policies.py`, pure stdlib leaf preserved; `packet-v0`–`v21` untouched). Implemented K46 single-route `EXCERPT_FLOOR` cap & logistic sigmoid logit rerank bar (`retrieval/lexical.py`), anchor-aligned `rerank_doc_v22` (`packet.py:best_anchor_span`), Korean subject-ellipsis/anaphora `sem_query_for` up to 120 chars shared with `routes/sync.py` prefetch (`retrieval/embedding.py`), pre-cap & compile-time guarded `Fact↔Fact` dedup (`retrieval/gating.py:dedup_facts_v22`, `packet.py:restated`), continuous Soft Decay Overuse replacing K45 cliff-drop bans (`overuse.py`, `facts.py`, `retrieval/gating.py`), colloquial KO/EN/JA cues + single-quote quote-route SQL + public-only NPC `title_aliases_v22` (`keywords.py`, `quotes.py`, `facts.py`, `retrieval/casting.py`, `retrieval/forensic.py`), monotonic 5-intent `INTENT_SHARES` dynamic budgets (`packet.py`, `retrieval/options.py`), unified single-RTT cross-type Excerpt + Fact/Claim rerank with offline `rerank_items` replay (`retrieval/pipeline.py`, `retrieval/runner.py`, `audit.py`), and zero-migration Read-Time 2-Hop entity & `cause_links` graph recall (`retrieval/graph.py`, L3 module).
- **ADR 0027 `LEGACY_NORMALIZER` & Default Promotion (`D3`)**: decoupled `normtext.LEGACY_NORMALIZER = "clean-v3"` from `DEFAULT_NORMALIZER`, added `audit.replay(..., normalizer=...)` and `--normalizer` in `tools/replay_packets.py` & `tools/eval_rp.py`. After passing the zero-call 3-round replay gate (`docs/perf/phase76-v22-clean-v4-gate.md`), promoted `DEFAULT_POLICY = "packet-v22"` and `DEFAULT_NORMALIZER = NORMALIZER_VERSION = "clean-v4"` (`config.NORMALIZERS = ("clean-v4", "clean-v3")`) while keeping `extract-v16` default (`clean-v3 → clean-v4` classifies as `"carry"`, queuing local embeddings only).
- **Zero-Call 3-Round Replay Gate (`docs/perf/phase76-v22-clean-v4-gate.md`, 2026-11-30)**:
  - **Round 1 (`memeval.py` 66 cases / 25 categories + `age76-particles.json`)**: `53/53` gold (0 missed, 0 category regressions, 0 true stale leaks, 0 irrelevant leaks; `packet-v22` mean `204.4` tok < `packet-v21` `205.7` tok) and `13/14` `age76` positives across all 8 `v19..v22 × clean-v3/v4` combinations.
  - **Round 2 (`fixtures/upgrade/v0.6.0.sql` + 8-turn overuse sequence)**: `v0.6.0.sql` migrated cleanly through `0046`, backfilled 28 `clean-v4` rows, 0 replay errors across all 8 combos; 8-request un-echoed overuse sequence (`facts_limit=2`) improved `repeat_share` `0.633 → 0.571` (-6.2%p), `supportive.repeat_share` `0.738 → 0.657` (-8.1%p), `supportive.new_share` `0.262 → 0.343` (+8.1%p), `stale_token_share` `0.142 → 0.140`, and eliminated cliff-drop blackouts (`rested: 12 → 0`).
  - **Round 3 (16-scenario Frontier RP + `clean-v4` corpus + 500-msg warm latency)**: `packet-v22+clean-v4` **16/16 (100%)** vs `1/16` (`v19..v21+v3`), `3/16` (`v19..v21+v4`), `14/16` (`v22+v3`), with 0 secret/private/excluded leaks; 500-msg warm `gather + compile_gathered` p50 `54.28 ms` (compile `0.31 ms`, well inside `300 ms` budget).
- **Checks & `§14` High-Risk Self-Review (all zero-call, 2026-11-30)**: full sidecar suite (`NMOS_TEST_REQUIRE_DB=1`) **3,837 passed / 10 failed** (`884.38s`), followed by scoped `§14` high-risk self-review & fixes (4 catches: public-only secret/disputed guard in `title_aliases_v22`, `scope="memory"` vs `scope="cast"` + `known_by`/`toward_guise`/`gone` guard in `graph.py`, numeric-token guard in `_similar_fact_content`, `disputed_by`/`when_happened`/`timeline` keys in `dedup_facts_v22`, plus backward-compatible optional `normalizer` forwarding in `audit.compare`/`eval_rp`); post-fix rerun across all 18 affected/core files **259 passed / 0 failed** (`127.13s`, incl. `test_phase76_packet_v22.py` 17/17, `test_memory_eval.py`, `test_upgrade.py` 11/11, `test_phase73..75`, `test_tier2_packet_v21.py`, `test_tier3_clean_v4.py`, `test_plugin_build.py`, `test_compose_env.py`, `test_docs_consistency.py`); post-§14 Round 3 re-check **16/16**; `tools/check_release.py v0.7.0` exit 0. **Open**: stacked PR #359 push/review and Phase 77 go-ahead (live `6113 → 6003` trial only after owner approval). [Spec](phases/PHASE-76.md), [Gate Report](perf/phase76-v22-clean-v4-gate.md).

## Phase 75 — Scale, Speed & Resilience Engine (`W1-3` + `W2-1` + `W1-2` Perf, Migration `0046`) (merged in PR #358, in v0.8.0)

**Approved 2026-11-30 (owner approved `v0.8.0` Master Plan & Phase 75 kickoff after Phase 74 stacked PR #357; additive migration `0046_scale_indexes.sql`, `migrations/0001`–`0046`, zero paid LLM calls, zero generation-key/policy/golden changes), high risk (migration `0046`, `memory_view` watermark LRU cache, 2-stage vector late join, dual-lane worker & 4xx/429 backoff, Suffix-Delta incremental sync, K59 `memory_rev` revalidation, plugin hot-path IPC/canon/manifest optimizations).** Implemented on `feat/phase75-scale-resilience` (stacked on PR #357, plugin build `dfa09e86aa28`):
- **Migration `0046_scale_indexes.sql` & `vectors.py` (`W1-3`)**: added 6 idempotent composite/partial indexes (`retrieval_trace_conversation_created`, `job_active_lookup`, `job_ready_by_kind`, `job_conversation_finished`, `summary_conversation_level_window`, `revision_embedding_projection_rev` with `INCLUDE`); rewrote `vector_candidates()` into a 2-stage late join keeping Stage-1 `EXISTS (SELECT 1 FROM revision_text ...)` filtering before `LIMIT`.
- **`facts.memory_view` Watermark LRU Cache & `cause_links` Turn Bucketing (`W2-1`)**: added bounded thread-safe 64-entry watermark LRU cache with MVCC `has_xid`/`clean_snap`, `record_anchors`, `entities.RESOLVER_VERSION`, `normtext.active()`, `ext_disc_max`, and fast `_clone_view()` mutation isolation (`clear_memory_view_cache()` wired on `archive.restore_archive` and `ledger.refresh_turns`); optimized `cause_links()` via `_unit(e)` bucketing + `bisect_left` + `suffix_min_pos` early break.
- **Worker LLM/Embed Lanes & 4xx/429 Smart Backoff (`W2-1`)**: added `NMOS_WORKER_EMBED_CONCURRENCY` (default `1`, compose env parity), disjoint LLM vs Embed worker lanes (`lane_handlers`, lane-scoped `claim()` skipping `ahead` CTE on embed lane), RFC 9110 `parse_retry_after()` (`[1.0, 600.0]s`), permanent 4xx immediate `'dead'` transition (revivable via `revive_failed`), `/v1/health` `features.delta_sync` + `worker` concurrency, and optional `/v1/worker/status?lanes=1`.
- **Suffix-Delta Sync & K59 `memory_rev` (`W2-1` + `W1-2`)**: added mutually exclusive full vs Suffix-Delta `ReconcileRequest` (`messages` omitted so pre-Phase-75 sidecars reject with HTTP 422), open-prefix SHA-256 midstate LRU (`canonical.py`), delta Noop / Pure Append / Divergence / `need_full_manifest` + delta-aware `sem_query` DB prefetch (`routes/sync.py`), read-only indexed `ledger.memory_rev()` (O(1) `LIMIT 8` non-provisional job walk + `RuntimeSnapshot.config_rev`), and `GET /v1/conversations/{id}/memory-rev`.
- **Plugin Hot-Path, K36 Prefilter, K59 `memory_rev` & iOS Low-Memory Cache (`dfa09e86aa28`)**: parallelized safe IPC in `host.ts` (`Promise.all`), added O(1) `canonTexts()` scope index + 262,144-bit trigram Bloom prefilter + per-chat exact canon snapshot cache + overlapped `host.lorebook()` (`canon.ts`, `core.ts`), replaced raw string retention in `manifest.ts` with compact 128-bit fingerprints (`MAX_CACHED_ENTRIES = 30_000`), added capability-gated Suffix-Delta client + K59 `memory_rev` passive/active revalidation (0 extra HTTP on H2 retries), and removed `arg.chat` retention / `host.card()` clones from `onOutput`/`outputSync`.
- **Checks (all zero-call, 2026-11-30)**: plugin `tsc --noEmit` 0 errors, `vitest` **46 files / 615 passed / 0 failed** (`6.21s`, +14 new tests in `phase75-perf.test.ts`), build **`dfa09e86aa28`**; sidecar `test_phase75_scale.py` **10/10 passed**, full sidecar suite (`NMOS_TEST_REQUIRE_DB=1`) **3,821 passed / 9 failed** (`876.84s`, catching `pins_by_card` tuple handling in `api.py` and provisional early-job filtering in `ledger.py`) followed by post-fix reruns **145 passed / 0 failed** (`29.54s`, all 4 affected files + Phase 73–75/build/contract/docs/compose) + `test_upgrade.py` **11/11 passed** (`21.25s`) + sync/ledger/extraction/coverage/entities **98/98 passed** (`26.63s`); `tools/check_release.py v0.7.0` exit 0; scoped `§14` high-risk self-review done (3 edge cases caught & fixed). **Open**: stacked PR #358 push/review and Phase 76 go-ahead. [Spec](phases/PHASE-75.md).

## Phase 74 — Zero-Behavior Structural Refactoring (`W2-5`: `PolicySpec`, `retrieval/`, `api.py` Routers, `ui.ts` Modules & UI Cycle Removal) (merged in PR #357, in v0.8.0)

**Approved 2026-11-30 (owner approved `v0.8.0` Master Plan decision 5 and Phase 74 kickoff after Phase 73 PR #356; zero DB migrations, zero paid LLM calls, zero generation-key changes, zero policy/golden changes, zero quiet-weeks reset), medium risk (zero-behavior structural refactor over request-path/recall/API/UI modules; full diff-scoped `§14` self-review completed).** Implemented on `feat/phase74-modular-refactor` (stacked on PR #356, plugin build `d3078b70cda7`):
- **`PolicySpec` (`policies.py` + `packet.py`)**: pure stdlib leaf `PolicySpec(frozen=True)` + `POLICY_SPECS` + `policy_spec()` deriving `POLICIES`, `NON_ASCII`, `_V8`, and all 35 legacy `*_POLICIES` frozensets re-exported identically by `packet.py` (`api.POLICIES is packet.POLICIES is policies.POLICIES`).
- **`retrieval/` package (`retrieval.py` 3,595L → 12 files)**: strict 6-layer acyclic package (`options`, `embedding`, `lexical`, `casting`, `forensic`, `stale`, `gating`, `cast_section`, `epistemic`, `pipeline`, `runner`, `__init__`) with `_RetrievalModule` `__setattr__`/`__delattr__` live monkeypatch sync across submodules.
- **`ui_common.py` cycle removal**: extracted 48 self-contained pure UI/i18n/badge/repair helpers (`inspector.py` 2,430L → 1,564L), breaking the `inspector <-> memorymap` cycle, removing all 11 deferred imports in `views.py` and both deferred imports in `inspector.py`, and decoupling `views.py`, `memorymap.py`, `notes.py`, and `divergence.py` from `inspector.py`.
- **`api.py` 10-router split (`api.py` 3,202L → 541L + `routes/`)**: introduced `AppContext` (`routes/_ctx.py`) and 10 domain `APIRouter` modules (`health`, `sync`, `traces`, `conversations`, `carry`, `repairs`, `archive`, `config`, `views`, `inspector`) with exact 100/100 route parity and live `api.<fn>` monkeypatch resolution.
- **`ui.ts` ES modularization (`ui.ts` 5,280L → 11 files)**: extracted `ui-styles.ts` (byte-identical 36,741-char CSS), `ui-dom.ts`, `ui-notes.ts`, `ui-carry.ts`, `ui-orphans.ts`, `ui-restore.ts`, `ui-chat-cards.ts`, `ui-repairs.ts`, `ui-inspector.ts`, `ui-settings.ts`, and `ui.ts` coordinator (1,135L) preserving all 7 public exports and strict 3-layer zero-cycle DAG.
- **Checks (all zero-call, 2026-11-30)**: full sidecar suite (`NMOS_TEST_REQUIRE_DB=1`, excl. plugin build) **3,818 passed / 0 failed** (`869.19s`) + `test_plugin_build.py`/`test_panel_html_contract.py`/`test_phase74_refactor.py`/`test_docs_consistency.py` **11 passed / 0 failed** (`1.64s`, **3,820 total sidecar tests passing**); plugin `tsc --noEmit` 0 errors, `vitest` **45 files / 601 passed / 0 failed** (`6.74s`), build **`d3078b70cda7`**; `tools/check_release.py v0.7.0` exit 0. Scoped `§14` self-review verified all structural, DOM-safety, monkeypatch, route-parity, and generation-key invariants (1 decorator placement bug caught & fixed during extraction: `@contextmanager` on `turn_links`). **Open**: stacked PR/owner review and Phase 75 go-ahead. [Spec](phases/PHASE-74.md).

## Phase 73 — Wave 0 Performance Regressions, Recall/UX Bugs, Concurrency & Security Hardening, and CI Acceleration (merged in PR #356, in v0.8.0)

**Approved 2026-11-29 (owner approved `v0.8.0` Master Plan decisions 1–9 and Phase 73 execution; zero DB migrations, zero paid LLM calls, zero generation-key changes, zero quiet-weeks reset), high risk (atomic `RuntimeSnapshot` swap & post-commit publish, `?token=` GET/HEAD-only auth, strict IPv6 `host_allowed`, security response headers, archive DoS caps, `packet-v21` alias secret-gating, HTTP Keep-Alive & `calls.write()` DB pooling).** Implemented `W0-1`–`W0-5` and `W1-4` on `feat/phase73-wave0-fixes-and-ci` (plugin build `ee18b12c221c`):
- **`W0-1` (`summaries.py`, `coverage.py`, `retrieval.py`)**: `coverage.read()` skips `_story()` and uses bounded thread-safe `_HELD_CACHE` keyed by `(summary_id, _secrets_fp(secrets, present))`; `retrieve()` reads carry once and shares one `memory_view` across `trim_old_turns` coverage, initial `gather()`, and empty-packet retry.
- **`W0-2` (`llm.py`, `rerank.py`, `calls.py`, `models.py`, `retrieval.py`, `api.py`, `core.ts`)**: shared HTTP Keep-Alive pools for sync/async LLM, embedding, and rerank calls (preserving exact `asyncio.timeout` total deadlines and test monkeypatch hooks); lightweight LIFO per-DSN DB connection pool in `calls.py`; single `card_of()` lookup per `/v1/sync/bodies` batch; `budget_ms` / `client_timings_ms.deadline_ms` reranker clamp; `prefetch_reconcile` on `POST /v1/sync/reconcile` (`trigger="request"`, `status != "needs_bodies"`).
- **`W0-3` (`quotes.py`, `facts.py`, `retrieval.py`, `tools/replay_sequence.py`)**: fixed `quotes.query_words(..., v21=v21)`, passed `aliases` into `forgot_lines`/`pin_gone`/`gone_lines` for secret isolation, suppressed stray values on valueless predicates under `packet-v21+` (`fact_text(..., strip_valueless=True)`), and aligned `replay_sequence.py` reroll position deduplication with live `overuse.recent`.
- **`W0-4` (`ui.ts`, `notes.ts`, `graph.ts`, `inspector.ts`, `views.py`, `inspector.py`, `api.py`)**: fixed 6 plugin UX defects (Escape form/card cancel, H15 `execCommand('copy')` + mounted section copy, `restoreLegacyActions` `factAddButton`, mobile `.bar`/`.nmos-top-btn`/`.nmos-toast` clearance, `switchSlot` other-chat & stale-async guards, touch vertical scroll escape on `svg.g-panel`) plus `?token=` propagation & read-only `embed=False` cleanup across all 8 standalone `/views/*` browser pages.
- **`W0-5` (`api.py`, `uploads.py`, `archive.py`, `config.py`, `docker-compose.yml`, `deploy/docker-compose.yml`, `test_compose_env.py`)**: frozen `RuntimeSnapshot` atomic swap + post-commit publish in `PUT /v1/config`, locked `startup_steps()` / LRU `held_seen` / `Uploads` transitions, compose env parity verified against `Settings`, `?token=` restricted to `GET`/`HEAD`, strict IPv6 `host_allowed` + bounded `refused`, response security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Content-Security-Policy`), and `archive.py` member/manifest/uncompressed/line-length DoS caps.
- **`W1-4` (`conftest.py`, `test_memory_eval.py`, `docs/ROADMAP-1.0.md`, `tools/check_release.py`, `fixtures/unit/panel-html-contract-v1.json`)**: PG16 Session Template DB fixture (`WAL_LOG`), deterministic test synchronization replacing blind sleeps, `ROADMAP-1.0.md` sync + continuous `migrations/0001–0045` check in `check_release.py`, and zero-dependency cross-language HTML/`safeFragment` contract tests (18 embedded fragments, 0 dropped elements, 0 stripped attributes).
- **Checks (all zero-call, 2026-11-30)**: full sidecar suite (`NMOS_TEST_REQUIRE_DB=1`) **3,814 passed / 0 failed** (`806.88s`), post-§14-self-review targeted rerun **121 passed / 0 failed** (`29.31s`); plugin `vitest` **45 files / 601 passed / 0 failed** (`6.30s`), `typecheck`, `build` (`ee18b12c221c`); `tools/check_release.py v0.7.0` exit 0. Scoped `§14` high-risk self-review caught and fixed 4 edge cases (`summaries.py:_secrets_fp`, `views.py:_secret_status`, `llm.py` teardown, `ui.ts` Escape `factAddCard`). **Open**: PR/owner review, live PocketRisu desktop/mobile smoke check (`ee18b12c221c`), and Phase 74 go-ahead. [Spec](phases/PHASE-73.md).

## Phase 72 — Inspector Section Tabs, Floating Back-to-Top Button & Sticky Explorer Toolbar (PR to `main`, 2026-11-28)

**Approved 2026-11-28 (owner selected Option 3 across both plugin panel and standalone browser `/inspector/*` & `/views/*`, updating browser `page()` golden baselines while keeping `<main>` and all embedded fragments byte-identical; PR to `main`, no tag yet), not high risk (pure presentation & client-side DOM navigation layer: zero DB migration, zero API/sanitizer/packet/recall/generation changes, zero HTML changes in `embed=True` Inspector or `views.memory`/`views.person`/`views.explore` fragments).**
- **Plugin (`4c4e6fe3c78a`)**:
  - `icons.ts` & `i18n.ts`: adds decorative stroke-only `arrowUp` SVG icon (`createElementNS`, `aria-hidden="true"`) and `nav.top`, `insp.tab_all`, `insp.tab_one` strings.
  - `ui.ts`: mounts fixed floating `.nmos-top-btn` (`Top`, visible when `root.scrollTop > 280`, positioned above `.nmos-bottomnav` on `<= 720px` mobile); transforms Raw Inspector `p.toc` + `details[id^="s-"]` into single-section `.toc.insp-tabs` tabs with `전체 펼치기`/`Show all` toggle, lazy timeline loading on tab select, `#s-...` focus handling, and refresh-state preservation via `Place.tab`; makes `.nmos.shell-on .exp-toolbar` sticky on desktop (`>= 721px`), static on mobile, and smooth-scrolls to top on category switch when scrolled down.
- **Sidecar (`tokens.py`, `inspector.py`, `views.py`)**:
  - `tokens.py`: adds shared `ARROW_UP_SVG`, `.nm-top` floating button CSS in `BROWSER_BAR_STYLE`, and `browser_top_button(lang, tab_labels=...)`.
  - `inspector.py`: adds `.toc.insp-tabs` styles and static `<script data-nmos-nav="1">` progressive tabbing + Back-to-Top navigation to standalone `page()` only (`embed=True` untouched). Verified browser golden snapshots (`api-inspector-chat.{ko,en}.html`, `tier3-w4/{stub-chat,v20-chat}.txt`) keep `<main>...</main>` and all 96 non-browser sections 100% byte-identical.
  - `views.py`: adds `.nm-top` button, desktop sticky `.v-explore .v-exp-toolbar-slot`, and DOM-built category tabs + live search to standalone `full_page()` (`PLACE`) while keeping `views.STYLE` strictly `.nmos`-scoped and all view fragments untouched.
- **Checks (all zero-call, 2026-11-28)**: plugin `vitest` **43 files / 591 passed**, `typecheck`, `build` (`4c4e6fe3c78a`); sidecar tests **127 passed / 0 failed** across `test_views.py`, `test_phase69_views.py`, `test_phase70_entity_notes.py`, `test_inspector.py`, `test_inspector_timeline.py`, `test_phase60_views_unchanged.py`, `test_tier3_inspector_ontology.py`, `test_docs_consistency.py`, and `test_plugin_build.py`. [Spec](phases/PHASE-72.md).

## Release v0.7.0 — prepared 2026-11-27

Phases 57–71 plus post-Phase-71 fixes (#333–#351): UI/UX overhaul (persistent 4-tab shell, card-based Memory Explorer,
focused Attention & Repairs tab, self-sufficient Person Sheet, Dashboard Home, semantic repair button clarity), direct
editing across categories and mention-triggered `entity_note` across all 5 entity types (migration `0045`), bulk orphan
chat cleanup, conversation carry/regression links, branch memory inheritance, extraction right after reply (`on_output`),
opt-in old-dialogue trimming, `[NMOS.memory]` placement, optional reranker, entity pins, custom extraction request JSON
and model-call log, configurable extraction/summary character cap (`NMOS_EXTRACT_TARGET_CHARS`), canon deduplication and
carry-on model switches, selectable `extract-v18`–`v21`, `packet-v20`/`v21`, and `clean-v4`, plus `extract-history`
summary recovery and next-scene turn hints. Defaults unchanged: `packet-v19`, `extract-v16`, `clean-v3`; 13 additive
migrations (`0033`–`0045`, `migrations/0001`–`0045`). All pre-1.0 releases are GitHub pre-releases.

## Phase 71 — Action Button vs. Metadata Tag Clarity & Raw Inspector Grouping (deployed to 6003 & 6113, 2026-11-26)

**Approved 2026-11-26 (owner requested drafting and implementing all three visual-clarity items from `0.6.0` user feedback), not high risk (pure presentation & client-side DOM styling layer: zero DB migration, zero API/sanitizer/packet/recall/generation changes, zero HTML markup changes in `inspector.py` or default `views.memory`/`views.person` goldens). Deployed on 2026-11-26 13:58 KST (6003 production) and 13:59 KST (6113 test) as `exp-p71-64db910` (`8b0220b23b4e`).**
- **Deployment (`exp-p71-64db910` → plugin build `8b0220b23b4e`, 585,075 bytes)**: built from `64db910`, over `exp-p70-fe70443`. Fresh `chmod 600` `pg_dump -Fc` backups (`24 MB` 6003 prod, `26 MB` 6113 test) and `.env`/`docker-compose.yml`/container env copies saved in `/home/grantkim725/nmos-eval/phase71-backup-20261126-1358/` with rollback scripts (`rollback-prod.sh`, `6113/rollback-6113.sh`). Upgraded 6003 then 6113, each with the worker held: **0 migrations, 0 new generations (`pre-active == post-active`), 0 jobs queued (`pre-jobs == post-jobs`), identical 6-table row fingerprints (`pre-fp == post-fp`)**; workers restarted cleanly. Verified `/v1/health` (`ok: true`, `plugin.expected: "8b0220b23b4e"`, including `pocketrisu -> http://nmos:8790/v1/health`), `/v1/views/style` (`.v-edit>summary::before` chevron & passive `cursor:default`), and `/v1/plugin/nmos-pocketrisu.js` on both installs. Re-import `adapters/pocketrisu-plugin/dist/nmos-pocketrisu.js` (`8b0220b23b4e`) in PocketRisu to activate the updated repair buttons, passive chip styling, and Raw Inspector `.rp-bar` grouping.
- **Plugin (`8b0220b23b4e`)**:
  - `icons.ts`: adds 4 stroke-only decorative SVG icons (`edit`, `lock`, `undo`, `eyeOff`) built via `document.createElementNS` (`aria-hidden="true"`).
  - `ui.ts`: classifies every repair button (`repairTone` / `repairIcon`) into semantic interactive styles (`rp-danger` for retract/exclude/dismiss, `rp-act` for correct/lock/hidden/note/close, `rp-undo` for undo) with subtle elevation shadow and icons while preserving exact `textContent`; styles inline `correctForm` and `hiddenForm` Save buttons with `primary`; softens `.insp .chip` into a flat, recessed, `cursor: default` passive pill; groups populated direct-child `span.rp` controls inside Raw Inspector `<td>` cells into `<div class="rp-bar">` (with `.has-sep` dashed top divider when paired with text/chips) without touching `inspector.py` HTML, `span.rq` bulk checkboxes, or dropped empty `span.rp` spans.
- **Sidecar (`views.STYLE`)**: softens passive `.v-tag` / `.v .chip` pills (`cursor: default`, muted translucent fill) and upgrades `.v-edit > summary` (`수정`) into a recognizable disclosure button with `▸`/`▾` chevron and accent hover/open state (all selectors strictly scoped under `.nmos`).
- **Checks (all zero-call, 2026-11-26)**: plugin `vitest` **42 files / 588 passed**, `typecheck`, `build` (`8b0220b23b4e`); sidecar tests **87 passed / 0 failed** across views, golden byte-identity, inspector, docs consistency, and plugin build checks. [Spec](phases/PHASE-71.md).

## Phase 70 — Direct Editing Across Categories & Entity Description Notes (deployed to 6113 & 6003, 2026-11-26)

**Approved 2026-11-26 (owner: Stage 1 + Stage 2 for the upcoming `0.7.0` release; PR #349 on `feat/phase70-entity-notes-and-edits`, stacked on Phase 69 PR #348), high risk (migration `0045_entity_note.sql`, `owner_repair` kind expansion, `fact_correct` `new_subject`, mention-triggered packet selection under `packet-v20`/`packet-v21` and as-of replay). Deployed on 2026-11-26 11:15 KST (6113 test) and 11:16 KST (6003 production) after owner approval ("태그는 진행하지 말고, 커밋, PR 및 배포까지 진행해줘"; no `0.7.0` tag created).** Zero LLM calls, zero extractor/canon/summary/embedding generation changes, zero jobs queued on upgrade, and zero tokens on turns where no noted entity (or noted-item holder) is mentioned.
- **Deployment (`exp-p70-fe70443` → plugin build `b709c0279a4a`, 568 KB)**: built from `fe70443`, over `exp-p68-p69-51f1436`. Fresh `chmod 600` `pg_dump -Fc` backups (`26 MB` 6113, `23 MB` prod — 20 active conversations / 1,401 revisions / 16,203 assertions) and `.env`/`docker-compose.yml` copies saved in `/home/grantkim725/nmos-eval/phase70-backup-20261126-1112/` with rollback scripts (`6113/rollback-6113.sh`, `rollback-prod.sh`). Isolated throwaway rehearsals on clones of BOTH dumps verified `0045_entity_note.sql` application, 0 jobs queued, identical row fingerprints/generations/jobs, and rollback compatibility of `exp-p68-p69-51f1436` reading a `0045`-migrated DB containing an `entity_note` row (`explore 200 OK`). Upgraded 6113 first (11:15 KST), then 6003 (11:16 KST), each with the worker held: **migration `0045_entity_note.sql` applied cleanly, 0 new generations (`pre-active == post-active`), 0 jobs queued (`pre-jobs == post-jobs`), all 6 table row fingerprints identical before and after**; workers restarted cleanly carrying unchanged active generations. Verified `/v1/health` (`ok: true`, `plugin.expected: "b709c0279a4a"`, `rerank.configured: true`, including `pocketrisu -> http://nmos:8790/v1/health` in 4.5 ms) and read-only smoke checks on `/v1/views/c/{id}/explore` (`entity_note:` present, zero `<table>`), `/v1/conversations/{id}/entities`, and `/v1/plugin/nmos-pocketrisu.js` (581,203 bytes) on both installs. Note: 6003 runs `packet-v20` (entity notes inject live on mention); 6113 keeps its existing default `packet-v19` (entity notes stored/editable, pre-v20 packets untouched). The 1.0 gate's quiet weeks restart from this migration deployment (earliest end `2026-12-10`). The owner re-imports `adapters/pocketrisu-plugin/dist/nmos-pocketrisu.js` (`b709c0279a4a`) in PocketRisu to activate the Explorer inline editors, upgraded `+ 사실 추가`, and Entity Note editor.
- **Stage 1 (Direct editing across categories)**:
  - `RepairRequest` adds optional `new_subject` (ADR 0029 `Text`, max 120 chars); `repairs._plan_fact` and `apply_facts` support `new_subject` under the same `version_key` guard as `new_object` (allowing item holder changes on `possesses` both in-place and from later turns while refusing cross-key `subject` edits at later turns); `inspector._corrections` exposes `"subject"` for `possesses`.
  - `views.explore` adds inline `.v-edit` repair drawers across `pairs` (relationship/role/feeling/address `fact_correct`/`fact_retract`/`undo`), `epistemic` secrets (underlying fact repairs + `secret_found_out`/`secret_keep`), `items` (current whereabouts fact + `entity_note`), and `entities` (`entity_note`); `views.person(..., rich=True)` adds entity note display and relationship edit drawers while `views.person(..., rich=False)` and `views.memory(..., rich=False)` stay byte-identical to Phase 60 goldens.
  - Upgraded `factAddCard` in `ui.ts` with localized predicate labels, dynamic `subject_type`/`object_type` selectors for multi-type predicates (`world_fact`, `located_in`, `possesses`, `event`, `goal`, `question`, `threat`, `owes`), and `destroyed`; deduplicated `fact_hidden` button injection inside Explorer `#s-facts`.
- **Stage 2 (`entity_note`, ADR 0096, D98, migration `0045`)**:
  - Additive migration `migrations/0045_entity_note.sql` widens `owner_repair_kind_check` with `'entity_note'` (older images ignore unknown repair kinds cleanly).
  - Supports all 5 entity types (`character`, `place`, `item`, `group`, `concept`) including persona, capped at 300 characters; saving a new note locks the conversation row and supersedes prior active notes for the resolved entity (`removed_at = now()`) in the same transaction; entities excluded with `scope="memory"` are refused/suppressed while `scope="cast"` keeps its note; survives rebuilds, tracks alias merges/splits (`entity_link`/`name_split`), inherits on branches (`branch.py`), round-trips in archives (`archive.py`), and deletes with the chat (ADR 0009).
  - Mention-triggered packet recall (`ENTITY_NOTE_POLICIES = {"packet-v20", "packet-v21"}`, matching `PIN_POLICIES` so frozen `packet-v19` and older remain untouched): Tier 1 (`query` mention or `FIRST_PERSON` for persona, score 3.0) and Tier 2 (`previous_ai` mention, score 2.0) enter `<Facts>` as `required` `<Fact kind="entity_note" source="owner" locked="true" type="...">` lines exempt from overuse rest; Tier 3 (pinned characters or items held via `possesses` by a character explicitly named in `query`/`previous_ai`, score 1.0) enters as `supportive`; capped at 5 notes/packet; stripped by `clean-v3` and `clean-v4`; reproduced by as-of replay (`ADR 0027`).
  - Plugin (`b709c0279a4a`): allows `entity_note` in `inspector.ts` `REPAIR` regex; inline `.rp-note-form` editor inside Explorer cards (prefilled safely from `.v-note-text`); dedicated `noteCard` on Person Sheet and Inspector entity pages (`/e/{eid}`) across all 5 entity types with live `0/300` counter, Save, and Delete.
- **Scoped high-risk self-review & checks (all zero-call, 2026-11-26)**: self-review caught and fixed three issues before finishing (tightened Tier 3 held-item trigger to explicitly named holders so unrelated turns stay 0-token, aligned `ENTITY_NOTE_POLICIES` to `packet-v20`/`v21` to preserve the frozen pre-v20 contract in `test_phase60_pins.py`, and added row-level `FOR UPDATE` locking on `entity_note` supersession + batch duplicate-entity guard). Plugin `vitest` **41 files / 585 passed**, `typecheck`, `build` (`b709c0279a4a`); sidecar tests (`NMOS_TEST_REQUIRE_DB=1`) green across Phase 70, views, golden byte-identity, packet policies, pins, repairs, upgrade fixtures, branch inherit, archive, docs consistency, and plugin build checks. **Open**: owner live PocketRisu check (re-import `b709c0279a4a`, test inline edits + entity notes on items/characters), PR #347/#348/#349 merge, and `0.7.0` tag. [Spec](phases/PHASE-70.md), [ADR 0096](adr/0096-entity-notes-and-direct-edits.md).

## Phase 69 — Memory Explorer, Focused Attention & Dashboard Home (deployed to 6113 & 6003, 2026-11-26)

**Approved 2026-11-26 (owner: Q1–Q3 all answered as recommended `(a)` — default `요약` with `탐색 · 수정` beside it, keep `원본 인스펙터` under `진단`, ship together with Phase 68 in `0.7.0`), not high risk (pure presentation layer: no DB migration, no generation change, no packet or recall change). Deployed together with Phase 68 on 2026-11-26 09:31 KST (6113 test) and 09:32 KST (6003 production) after owner approval ("PR 올리고 6003 및 6113에 배포해줘").**
- **Deployment (`exp-p68-p69-8c32b47` → updated plugin build `da4e0a67fcd2`, 553 KB)**: built from `feat/phase69-ui-ux-overhaul` (stacked on Phase 68 `c1868c7`; PRs #347 and #348), over `exp-tier14-ux-05e6e40`. Fresh `chmod 600` `pg_dump -Fc` backups (`26 MB` 6113, `113 MB` prod) and `.env`/`docker-compose.yml` copies saved in `/home/grantkim725/nmos-eval/p68-p69-backup-20261126-0930/` with rollback scripts (`6113/rollback-6113.sh`, `rollback-prod.sh`). Upgraded 6113 first, then 6003, each with the worker held: **0 migrations, 0 new generations (`pre-active == post-active`), 0 jobs queued (`pre-jobs == post-jobs`)**; workers restarted cleanly with unchanged active generations. Verified `/v1/health` (`ok: true`, `plugin.expected: "da4e0a67fcd2"` including `pocketrisu -> http://nmos:8790/v1/health`) and read-only smoke checks on `/v1/views/hub?compact=1`, `/v1/views/c/{id}/explore`, `/v1/views/c/{id}/attention`, `/v1/conversations/orphans/preview`, and `/v1/plugin/nmos-pocketrisu.js` on both installs. The owner re-imports `adapters/pocketrisu-plugin/dist/nmos-pocketrisu.js` (`da4e0a67fcd2`) in PocketRisu to activate the new UI, dismissable worker warning, and orphan cleanup card.
- **Sidecar**: card-based `views.explore()` (`GET /v1/views/c/{id}/explore`, `/views/c/{id}/explore`) across all 7 categories with zero `<table>` elements, `data-cat`/`data-who`/`data-canon` filter metadata, source-turn links, and collapsible `.v-edit` repair drawers; dedicated 3-section `views.attention()` (`GET /v1/views/c/{id}/attention`, `/views/c/{id}/attention`) preserving Phase 57 bulk checkboxes (`span.rq`) + conflict comparison cards + direct edit history; `views.person(..., rich=True)` (`?rich=1`) adding editable character facts, held items, disguises, status badges, and character switcher while preserving byte-identical default golden output; `views.hub(..., compact=True)` (`?compact=1`) removing duplicate nav tiles in favor of live status, progress bars, attention banner, latest-reply memory snapshot, and current-scene preview.
- **Plugin (`da4e0a67fcd2`)**: strict `safeFragment` allowlist extended only with safe read-only filter attributes (`data-cat`, `data-who`, `data-canon`) and `/explore`/`/attention` view routes; flattened 5-tab Memory bar (`요약 | 탐색 · 수정 | 확인 필요 | 관계도 | 진단`, defaulting to `요약`); interactive Explorer filter toolbar (category pills with live counts, text search, character dropdown, setting-only toggle, `+ 사실 추가` button wired to `factAddCard`); graceful 404 fallback to raw Inspector for older sidecars; `showLinks` redirects staying on `/v1/views/c/{id}/person/{eid}` when in views mode; unified plain-Korean/English labels; Home requests `compact=1`; **dismissable Model work trouble warning (`경고 무시`)** persisted per sidecar URL in `localStorage` (clock-skew-free server-timestamp/count watermark; automatically re-surfaces on any newer error or higher failure count and clears the red Status Pill).
- **Checks (all zero-call, 2026-11-26)**: plugin `vitest` **40 files / 581 passed**, `typecheck`, `build` (`da4e0a67fcd2`); sidecar (`NMOS_TEST_REQUIRE_DB=1`) **110 passed / 0 failed** (`test_phase69_views.py` 7, `test_views.py` 32, `test_memorymap.py` 19, `test_phase60_views_unchanged.py` 3 golden byte-identical, `test_phase60_carry_views.py` 2, `test_phase60_carry_data.py` 4, `test_phase60_happened_views.py` 10, `test_phase60_told_views.py` 13, `test_tier3_inspector_ontology.py` 16, `test_docs_consistency.py` 2, `test_plugin_build.py` 2). **Open**: owner visual check in PocketRisu (desktop + 390 px mobile) and Phase 68 live orphan scan/delete check before merging PRs #347/#348 and cutting `0.7.0`. [Spec](phases/PHASE-69.md).

## Phase 68 — Cleaning up conversations missing from the host (built on branch, 2026-11-26)

**Approved 2026-11-26 (owner: Q1–Q4 all answered as recommended `(a)`, built on `feat/phase68-orphan-delete` for the upcoming `0.7.0` release), high risk (bulk irreversible deletion of raw evidence via ADR 0009, H22 Trash/deactivated-character ambiguity, active `conversation_carry` link deletion).** Pulls in C10 / AGE-4 from "After 1.0" using already-measured host evidence H22 (`getDatabase(['characters'])`, on demand only, never on the request path). No DB migration, no generation change, no packet or recall change.
- **Sidecar**: `readmodel.orphan_conversations` (`POST /v1/conversations/orphans/preview`, no 200-row cap, includes `head_commit_id IS NULL` stubs per Q2, attaches active `conversation_carry` targets and `branch_children`), `ledger.delete_conversations_batch` (`POST /v1/conversations/delete-batch`, delegates each ID to `ledger.delete_conversation` preserving migration `0012`'s single-conversation DB trigger guard and per-conversation row locking; auth-guarded, D40 surrogate/NUL validation).
- **Plugin (`91cfb26a3199`)**: pure `orphans.ts` parser/summary helpers + on-demand `scanHostChats()` in `host.ts` (fails closed on permission denial, malformed DB, or 0 active chats per Q3) + Settings → Backup cleanup card (`#nmos-orphans`) with all-unchecked default (Q1), Select-all checkbox (`checked` / `indeterminate`), carry-link warning badges and live selection banner, and two-click confirmation that disarms on any checkbox change.
- **Checks (all zero-call, 2026-11-26)**: plugin `vitest` **39 files / 572 passed**, `typecheck`, `build` (`91cfb26a3199`); sidecar `test_orphan_delete.py` (5), `test_conversation_delete.py` (5), `test_phase60_carry_delete.py` (2), `test_unstorable_text.py` (3), `test_docs_consistency.py` (2), `test_plugin_build.py` (2), and `test_upgrade.py` all green against Postgres (`NMOS_TEST_REQUIRE_DB=1`). Scoped high-risk self-review (`AGENTS.md §14`) caught and fixed three edge cases before finishing (verbatim host chat IDs in `parseHostCharacters`, live summary/carry-target updates after partial deletion, and cross-host `target_missing` check in `readmodel.py`). **Open**: live host check on isolated PocketRisu / 6113 test install and deployment. [Spec](phases/PHASE-68.md).

## Phase 65–67 (Tier 1–4) on production & 6113 — 2026-11-25

**Deployed 2026-11-25 18:48 KST (6113 test) and 18:49 KST (6003 production) after owner approval ("6003 및 6113에 반영하고 PR 올려줘"), 6113 first.** Local image `exp-tier14-0fefb4c` built from `Sallos725/audit-conditional-address-terms` (`0fefb4c`), over Phase 64's `exp-phase64-cdf2c9a`. Additive nullable migrations `0041_extract_v21_ontology.sql`, `0042_branch_inherit.sql`, `0043_repair_anchor.sql`, and `0044_turn_persona.sql` applied cleanly with no backfill. Existing runtime settings were preserved unchanged (`NMOS_EXTRACT_COMPILER=extract-v20`, `NMOS_PACKET_POLICY=packet-v20` on prod, `NMOS_EXTRACT_TARGET_CHARS=36000`, `NMOS_EMBED_MAX_CHUNKS=52`, `clean-v3` default). After fresh `pg_dump -Fc` and `.env`/`docker-compose.yml` backups (`chmod 600`, `/home/grantkim725/nmos-eval/tier14-backup-20261125-1846/`) and isolated throwaway rehearsals on both dumps, each install was upgraded with its worker held: startup activated 4 `carry` generations (`canon`, `extract`, `reveal`, `summarize` at `revision=1`), left `embed` unchanged, queued **0 jobs of any kind**, and left all six row fingerprints identical before starting the worker. `/v1/health` reports `ok: true`, `plugin.expected: "789b1c4e237c"` (verified directly on 6113 and from the `pocketrisu` container on 6003, 1.8 ms, `rerank.configured: true`); the owner re-imports `adapters/pocketrisu-plugin/dist/nmos-pocketrisu.js` (`789b1c4e237c`, 478 KB) in PocketRisu to pick up the new plugin build. The 1.0 gate's quiet weeks restart from this deploy (earliest end 2026-12-09). What the branch holds:
- **PHASE-65 (Tier 1–2)**: Tier 1 bug fixes under every packet policy (extraction post-processing and worker story order,
  secret matching and carried secrets, `resolve-v6` identity with composite persona names, canon read under the chat's
  names with earlier `plain` reads carried forward, carry and regression, status questions and clock keys, plugin prompt
  matching, placement and trimming with default step 16), reveal check turn selection, `embed_max_chunks` in the panel
  (startup refuses > 64), author's note in the chat's language with cross-script secret check, status windows by more
  shapes with stored keys unmoved, and `packet-v21` (opt-in; `packet-v19` stays the default).
- **PHASE-66 (Tier 3)**: `extract-v21` typed ontology (opt-in; migration `0041_extract_v21_ontology.sql`), `clean-v4`
  normalizer (opt-in; `clean-v3` default) with zero-cost revision marker (`REVISION 1`, classified `carry` → 0 paid jobs
  queued on deploy over production keys) and query normalization, epistemic/guise/forgetting/secret engine and Inspector
  views.
- **PHASE-67 (Tier 4)**: extraction right after a reply (`extraction.on_output`, default on, plugin background sync with
  snapshot guards and `onUnload` teardown), branch memory inheritance (migration `0042_branch_inherit.sql`,
  `branch_inherit` preview/confirm UI), message-anchored owner repairs and new kinds (`fact_add`, `told_retract`,
  `fact_hidden`, `attention_dismiss`; migration `0043_repair_anchor.sql`, ADR 0044 Amendment 5), per-turn persona
  attribution (audit B4.3, migration `0044_turn_persona.sql`, `PERSONA_TTL_MS` 5 s), and Wave 5 iPhone Safari / WebKit
  memory & speed hardening (manifest 12 M-char cap, streaming retry digest, LRU card/canon caches, single prompt scan
  per request, HUD/adapter `dispose()` + panel close cleanup; plugin build `789b1c4e237c`, 478 KB) plus the
  `/v1/conversations/{id}/messages` `disabled = 'allBefore'` SQL fix.
- **Checks (all zero-call, 2026-11-25)**: full sidecar suite **3,737 passed / 0 failed** across all 223 test files (3
  parallel batches against PostgreSQL); plugin `typecheck`, `build`, and `vitest` **37 files / 554 passed / 0 failed**;
  `test_docs_consistency.py` and `test_plugin_build.py` green; zero-cost deploy over production keys verified on both
  6113 and 6003 (0 jobs queued); public-repo scrub verified (0 synthetic/local-name leaks in code/tests). Not yet met:
  zero-call replay of `packet-v21` beside `packet-v20` (`AGENTS.md §7` item 6), real-host checks (`onUnload`, `output`
  payload, iPhone Safari live check), and live extraction gate (not planned under the no-spend rule). Rollback scripts:
  `/home/grantkim725/nmos-eval/tier14-backup-20261125-1846/6113/rollback-6113.sh` and `rollback-prod.sh`.
  [Spec](phases/PHASE-65.md), ADRs [0092](adr/0092-packet-v21.md)–[0095](adr/0095-resolve-v6.md).

## Phase 64 on production — 2026-11-25

**Deployed 2026-11-25 00:25 KST (owner: "커밋, PR 및 프로덕션 및 테스트 동시적용"), the test install first.** Phase 64,
the local image `exp-phase64-cdf2c9a` built from PR #343 (`cdf2c9a`, `Sallos725/conditional-address-terms`), over Phase
62's `exp-phase62-4037cd8`; migration `0040_address_condition.sql` applied cleanly. One setting changed with it:
`NMOS_EXTRACT_COMPILER=extract-v20` (from `extract-v19` on production and `extract-v18` on 6113; `36000` target chars
and `52` embedding chunks kept). After a fresh `pg_dump` and backups of `.env` and `docker-compose.yml` (`chmod 600`),
with the worker held, in two stages: Stage A (the image alone at the deployed compiler) applied migration `0040`, made
no generation, and left the job table and all six row fingerprints identical; Stage B (`extract-v20`) activated new
`extract` (`extract-v20`, classified `adds` → **0 extract jobs queued**) and `canon` (`canon-v2` → **1,222** canon jobs
queued across 51 chats, 478 unique `(revision_hash, wtag)` inputs after Phase 57 deduplication, and nothing else), left
`embed`, `reveal` and `summarize` untouched, and changed no row. Both deploy and two-step rollback scripts were
rehearsed on fresh throwaway clones of both 6113 and production beforehand. The worker's handlers carry the active keys
(`extract-0da52ee4574a`, `canon-f79132e5979138`); no log errors; PocketRisu reaches `http://nmos:8790/v1/health` (`ok:
true`). **What is running now and costs:** `canon-v2` reads of active canon entries (478 unique LLM inputs on production
via `google/gemini-4-hydrogen`; the remaining 744 jobs copy identical reads via Phase 57 with zero model calls). Zero
already-served conversation turns are re-extracted; new turns use `extract-v20`. The plugin build is byte-identical
(`45708bcc7cb1`, `adapters/pocketrisu-plugin/` untouched): no plugin re-import is needed. **The 1.0 gate's two quiet
weeks restart at this deployment; earliest end 2026-12-09** (`ROADMAP-1.0.md`). Rollback:
`rollback64.sh exp-phase64-cdf2c9a` beside the backups in `~/nmos-eval/phase64-backup-20261125-0018/`: revert
`NMOS_EXTRACT_COMPILER` on the Phase 64 image first (worker held), then revert the image (`0040` stays applied safely).
**The test install (6113)**, 00:24 KST: the same image over `exp-phase62-4037cd8` (`extract-v18` → `extract-v20`);
Stage A applied `0040` with zero generation/job/row changes; Stage B queued 34 `canon-v2` jobs across 12 chats (22
unique inputs) and zero extract jobs; all 34/34 `canon-v2` jobs completed cleanly on `gemma4:31b-cloud`, extracting 15
live conditional address assertions (`public=4`, `private=4`, `situational=7`) with zero errors. Its rollback is
`6113/rollback-6113.sh exp-phase64-cdf2c9a` in the same folder, in the same two-step order.

## Phase 62 on production — 2026-11-24

**Deployed 2026-11-24 18:41 KST (owner: "둘다 올려줘. 36k로"), the test install first.** Phase 62, the local image
`exp-phase62-4037cd8` built from its branch at `4037cd8` (CI green; later commits docs only), over Phase 61's image; no
migration. Two settings changed with it: `NMOS_EXTRACT_TARGET_CHARS=36000` (the owner's value; 24,000 was the
proposal) and `NMOS_EMBED_MAX_CHUNKS=52` (36,400 characters), each passed to the sidecar and the worker through the
compose file's shared list, which did not pass either before. After a fresh `pg_dump` and backups of `.env` and the
compose file, with the worker held, in two stages: the image alone made no generation and left the job table and the
row fingerprints identical; the settings made new extract, reveal, summarize and embed generations, left canon as it
was, queued 1,382 embedding jobs and nothing else, and changed no row. The worker's handlers carry the active keys; no
log error; PocketRisu reaches the sidecar. Both scripts (deploy, and the rollback that sets the settings back first)
were rehearsed on a fresh copy of production before. **What is running now and costs:** the embedding of every chat
again at 52 chunks (the embedder's calls; until it ends, recall has part of its vectors). No extraction model was
called by the switch: turns extracted from now on are read whole, at more input per long turn, and scene summaries
too; turns already read keep their facts until the owner presses "Read the cut turns again" in a chat. The plugin
build changed (`45708bcc7cb1`, the new button): the owner re-imports the plugin from the sidecar and reloads the page
(H13). **The 1.0 gate's two quiet weeks restart at this deployment; earliest end still 2026-12-08** (`ROADMAP-1.0.md`).
Rollback: `rollback62.sh exp-phase62-4037cd8` beside the backups in `~/nmos-eval/phase62-backup-20261124-1833/`: the two
settings back on this image first, then the image (an older image must not meet a database left at another cap).
**The test install (6113)**, 18:40 KST: the same image over Phase 59's, so migrations `0036`–`0039` and Phases 60 and
61 came with it; `extract-v18` kept, the same two settings; the image alone changed nothing, the settings queued 478
embedding jobs and nothing else. Its rollback is `6113/rollback-6113.sh` in the same folder, in the same order.
**To watch (not measured before, by the owner's answer to Q2):** what the extraction model writes from a whole reply;
long turns failing or timing out (a failed call is tried up to five times at its full input); the largest
scene-summary window, about 198,000 characters in one call, which the test install's model may not take. The
model-call log (the panel's "Model work" card, the Inspector's "Model calls" page) shows each.

## Phase 61 on production — 2026-11-24

**Deployed 2026-11-24 02:41 KST (owner: "build now and deploy").** Phase 61, the local image `exp-phase61-dd36134` built
from its branch at `dd36134` (later commits docs only), over Phase 60's image; no migration and no setting changed.
After a fresh `pg_dump` and an `.env` backup, with the worker held: the extractor generation is the one that was active
(the owner had moved the extraction model to another endpoint and model the evening before), no generation was made, the
whole job table (5,444 rows) and the row fingerprints are identical before and after, no log error. The plugin build
changed (`5a803b19475d`): the owner re-imports the plugin from the sidecar and reloads the page (H13). The new settings
are at their defaults (`llm_extra_body` empty, a temperature of 0 sent); what a body does live is the owner's
experiment. **The 1.0 gate's two quiet weeks restart at this deployment; earliest end 2026-12-08** (`ROADMAP-1.0.md`).
Rollback: `rollback61.sh` beside the backups in `~/nmos-eval/phase61-backup-20261124-0221/`; it refuses while a body or
the no-temperature switch is set (clear both in the panel first, carry on), then changes the image only.
**Fix, 2026-11-24 08:16 KST** (found by the owner's first use): picking a reasoning effort in the dropdown wrote nothing
in a real browser, where a select fires `input` before `change` and the settings view's `input` handler set the
dropdown back from the unchanged text first; the tests had sent `change` alone. The dropdown now writes on `input`
too, and the tests pick an option as a browser does. Image `exp-phase61-9296889` (plugin build `870d9e00b6f7`; the
sidecar's code unchanged, so no generation was made and nothing queued; the owner's saved body kept).
**Amendments 1–2, 2026-11-24 10:35 KST** (the owner, after a save queued about 1,900 jobs against a provider answering
429 and 504 and the panel showed neither: "add it", then "keep a log on the server"): the Status tab's "Model work"
card (`GET /v1/worker/status`) and the log of model calls (`model_call`, migration `0039`, ADR 0089, D91; **high
risk**: a migration, rows deleted with their chat, a write beside every model call that must never fail or hold it).
Image `exp-phase61-9d2a80d` (plugin build `62c1881a8f8a`; later commits docs only). Checks, all zero-call: the sidecar
suite 2,864 passed and 2 failed, both the docs-consistency check on a decision range this change had not yet updated
(fixed, rerun clean); the plugin's 453 tests, typecheck and build; a scoped review whose two code findings (a NUL in a
provider's error lost the row; the database URL's own `options` were replaced) were fixed with tests. On a fresh copy
of production: `0039` applied with the same active extractor, no generation made, the job table and the row
fingerprints unchanged; three rows written and read back through the status summary, the calls route and the
Inspector page; the image before it ran on the migrated copy with rows present. On production the same, except that
the sidecar's start retired two queued canon jobs of a generation no longer active (as every start does), which the
script's job-table comparison stopped on with the worker held; checked and the worker started by hand. The provider's
own error message is the log's one free text and may quote the request (as a job's `last_error` already holds it).
**The quiet weeks restart at this deployment (a migration); earliest end still 2026-12-08.** Rollback:
`rollback61c.sh` in `~/nmos-eval/phase61-backup-20261124-1033-calls/` (the image only; the earlier image ignores the
table).

## Phase 60 on production — 2026-11-23

**Deployed 2026-11-23 22:34 KST (owner request: a trial on production, the quiet weeks knowingly restarted).** Phase 60,
the local image `exp-phase60-4a8cac1` built from the phase branch at `4a8cac1` (later commits docs only), with
`NMOS_EXTRACT_COMPILER=extract-v19` and `NMOS_PACKET_POLICY=packet-v20` (production's compose file passes the policy,
`NMOS_PIN_AT_MENTIONS` and `NMOS_RERANK_*` through since this deployment; no reranker is configured), after a fresh
`pg_dump`, an `.env` and a compose-file backup. Migrations `0036`–`0038` applied; the extractor switched from
`extract-v18` to `extract-v19` (`adds`): no job queued (the whole job table identical before and after, 2,822 rows), row
fingerprints of source revisions, assertions, extractions, summaries, owner repairs and conversations identical before
and after, no log error. The worker was held until that was checked. The plugin build changed (`ae1247ff5e6a`): the
owner re-imports the plugin and reloads the page (H13). The trial install (6113) was not changed. **The 1.0 gate's two
quiet weeks restart at this deployment; earliest end 2026-12-07** (`ROADMAP-1.0.md`). No paid gate: every check was
zero-call and the owner's use is the live check; a first live turn (the worker's first `extract-v19` job, the first
`packet-v20` request) had not been seen when this was written. Rollback is two steps with the worker stopped, the
compiler before the image, never a restore (PHASE-60 C3): `rollback.sh` beside the backups in
`~/nmos-eval/phase60-backup-20261123-2226/`. After a rollback an archive is restored with the new image (the previous
image refuses its own export of a `0038` database).

## Phase 58 on production — 2026-11-18

**Deployed 2026-11-18 15:36 KST (owner request: 6113 and 6003 at once, the quiet weeks restarted).** Phase 58 (#339),
the local image `trial-phase58-c357c4c` of its branch (later commits tests and docs only), with
`NMOS_EXTRACT_COMPILER=extract-v18` (production's compose file passes it through since this deployment), after a fresh
`pg_dump`, an `.env` and a compose-file backup. Migration `0035` applied; the extractor switched from `extract-v16` to
`extract-v18` (`adds`): no job queued, row fingerprints identical before and after, no log error. The worker was held
until the queue was checked. The plugin build is unchanged (`47b9fc37f004`), so nothing to re-import. The trial install
(6113) runs the same image since 15:35 KST, also with nothing queued. **The 1.0 gate's two quiet weeks restart at this
deployment; earliest end 2026-12-02** (`ROADMAP-1.0.md`). Q5 answered (owner): no paid gate; the owner's use is the
live check. Rollback: the backups named in `~/nmos-eval/phase58/deploy-prod.sh`; switching back to `extract-v16`
queues nothing.

## Phase 57 on production — 2026-11-17

**Deployed to production 2026-11-17 22:05 KST (owner request: 6113 and 6003 at once, the quiet weeks restarted).** Phase 57
(#333, #334) on `main` at `c394033`, the `:edge-c3940339…` image: `NMOS_VERSION` pinned to it (was `0.6.0`) after a
fresh `pg_dump` and an `.env` backup. Migrations `0033` and `0034` applied; every generation key is unchanged, so
nothing is re-extracted or re-read; no job queued, no log error. The sidecar expects plugin build `47b9fc37f004`; the
owner updates the plugin and reloads. The trial install (6113) runs the same image since 22:04 KST. **The 1.0 gate's two
quiet weeks restart at this deployment; earliest end 2026-12-01** (`ROADMAP-1.0.md`, R8 amended 2026-11-17). If they and
the gate's other conditions hold, this build is tagged `1.0.0`.

## Release v0.6.0 — tagged 2026-11-07

R8 as amended on 2026-11-07 (`ROADMAP-1.0.md`): Phases 53–56 (#323–#327), the owner's requests after `0.5.0`; the release
PR (#328) set the version to 0.6.0, rebuilt the plugin (build `11d481ba8f18`) and wrote the changelog's upgrade notes and
limits. Defaults unchanged: `packet-v19`, `extract-v16` (`extract-v17` selectable), `clean-v3`; migrations through `0032`.
Annotated tag `v0.6.0` points to `acb946e` (#329). All pre-1.0 releases are GitHub pre-releases.

The first [release run](https://github.com/Sallos725/NMOS/actions/runs/42346999897), on the tag at `d7afdc8` (#328),
stopped before publishing: GitHub retired its macOS 14 runners on 2026-11-02, so the macOS bundle's job could not start.
Nothing was published. #329 moved the job to macOS 15, set the deployment target of what the build compiles, and added a
check on what every binary declares; that check found the pinned PostgreSQL build declares macOS 15, as it did in `0.4.0`
and `0.5.0`, so the docs now say what has been checked rather than "macOS 13 or later". With the owner's approval the tag
was moved to its merge. The second [release run](https://github.com/Sallos725/NMOS/actions/runs/42351270149) passed and
published the [pre-release](https://github.com/Sallos725/NMOS/releases/tag/v0.6.0) with 6 assets: the plugin, the compose
file and the four portable bundles (Linux x64/arm64, macOS arm64, Windows x64). No failed run is erased.
`fixtures/upgrade/v0.6.0.sql` is a database this release's own sidecar and worker wrote (stub models, synthetic chats).

**Deployed to production 2026-11-07 17:09 KST (owner request), on the published `0.6.0` image.** `NMOS_VERSION=0.6.0` (was
the local `trial-phase56-b893536`, the same code before the version change) after a fresh `pg_dump` and an `.env` backup.
Schema stays 0032; row counts and id hashes are identical before and after, the extractor key is unchanged, so nothing
is re-extracted. No job queued, no log error. The sidecar expects plugin build `11d481ba8f18`; the owner updates the plugin
and reloads. The trial install (6113) stays on `trial-phase56-b893536`. **The 1.0 gate's two quiet weeks started at this
deployment; earliest end 2026-11-21** (`ROADMAP-1.0.md`, R8). The owner had not made a custom part when the tag was cut.

## Release v0.5.0 — tagged 2026-10-25

R8's contents are on `main` (#315–#319); the release PR (#320) set the version to 0.5.0, rebuilt the plugin and wrote
the changelog's upgrade notes and limits. Defaults: `packet-v19`, `extract-v16` (`extract-v17` selectable), `clean-v3`;
migrations through `0032`. Annotated tag `v0.5.0` points to `fa95e74` (#321). All pre-1.0 releases are GitHub
pre-releases.

The first [release run](https://github.com/Sallos725/NMOS/actions/runs/40150816472), on the tag at `89b9af6` (#320),
passed CI and the four bundles and then stopped at `tools/check_release.py`: this file's schema row still ended at
0029. Nothing was published. #321 corrected the row, and with the owner's approval the tag was moved to its merge.
The second [release run](https://github.com/Sallos725/NMOS/actions/runs/40153329160) passed and published the
[pre-release](https://github.com/Sallos725/NMOS/releases/tag/v0.5.0) with 6 assets: the plugin, the compose file and
the four portable bundles (Linux x64/arm64, macOS arm64, Windows x64). No failed run is erased.
`fixtures/upgrade/v0.5.0.sql` is a database this release's own sidecar and worker wrote (stub models, synthetic chats).

**Deployed 2026-10-25 (owner request), production and the trial install both on the published `0.5.0` image.**
- Production (6003): `NMOS_VERSION=0.5.0` (was the local `candidate-6d3f2f7`) after a fresh `pg_dump` and an `.env`
  backup. Schema 0029 → 0032. Row counts and id hashes of source revisions, assertions, extractions,
  conversations, owner repairs, settings and generations are identical before and after; the extractor key is
  unchanged, so nothing is re-extracted. No job queued, no log error.
- Trial install (6113): recreated on the `0.5.0` image after a database dump and a save backup; it had run the
  candidate `421dc0b` (same code, the owner checked it on 6131 that morning). The fingerprint is identical before
  and after.
- Both sidecars expect plugin build `024d6401c054`; the owner updates the plugin in each PocketRisu and reloads.
The 1.0 gate's two quiet weeks are counted again on this build (`ROADMAP-1.0.md`, R8).

## Release v0.4.0 — tagged 2026-10-10

PR #291 merged at `41f410d`; annotated tag `v0.4.0` points to that merge.
The integrated 19 superseded PRs and their 20 remote branches were closed/removed;
#280 remains excluded and open, and local worktrees/backups were preserved.
The release carries Stage 7, Phases 32–42 and the approved audit corrections,
with `packet-v18`, `extract-v16`, `clean-v3` and migrations through 0029.
No future phase is unlocked. All pre-1.0 releases are GitHub pre-releases.

[Publication workflow](https://github.com/Sallos725/NMOS/actions/runs/37958659536)
checks the tag's server/plugin and four native packages before publishing images
and [release assets](https://github.com/Sallos725/NMOS/releases/tag/v0.4.0).
The workflow and release page are the authoritative publication result; creating
a tag alone is not proof that the downloadable packages were published.

Final required [PR CI](https://github.com/Sallos725/NMOS/actions/runs/37957578496)
passed on `f16627d`: sidecar 1,531 tests and plugin 237 tests/typecheck/build.
The product runtime is byte-identical to `73f420f`, whose
[four native jobs](https://github.com/Sallos725/NMOS/actions/runs/37955036625) passed
(Linux x64/macOS/Windows full suite; Linux arm64 build/smoke). The final test-only
scheduling correction and earlier CI failures are recorded in
[Phase 42 evidence](perf/phase42-source-clock.md); no failed run is erased.

**Two quiet weeks (1.0 gate), from 2026-10-13 14:47 KST:** the trial install (6113) runs the 1.0 candidate `main` at
`6d3f2f7` with the build's defaults (`packet-v19`, `extract-v16`) and no experiment switch; the owner counts the two
weeks there (`docs/ROADMAP-1.0.md`). Production (6003) still runs the `v0.4.0` runtime and is unused since 2026-10-02.

**Coverage reasons and "Retry failed" (owner request, 2026-10-14; not a phase, not high risk):** the Inspector's
"partial" chip names its reasons (failed with the chat's last errors, in progress, not queued), a long message embedded
up to the chunk cap (K13) is a note rather than unfinished work, and the panel shows **Retry failed** while a chat has
failed jobs (`POST /v1/conversations/{id}/retry-failed`: dead jobs of the active generations only). Sidecar and plugin
tests pass; not tried on a live host. It comes after the candidate `6d3f2f7`, so it is not on the trial install.

**Installs on 2026-10-11** (read from the running containers' `/v1/health`, no writes): the owner's production
install runs the `v0.4.0` runtime (`:edge` at `6b6cbb2`, #292, documentation only after the tag; up since
2026-10-10 02:19 KST). The trial install (6113) ran official `v0.4.0` from 2026-10-10 02:21 KST (Linear AGE-55) and
since 2026-10-11 18:13 KST runs `main` at `1696474` (Phase 43 steps 2–4, Phase 41 amendments 2–3, #294, #296) with
`packet-v18`; its panel loaded the matching plugin build. The checks of that update are not recorded here.

Before the release the trial install ran the pre-release candidate `adf0baa`, which passed
[CI](https://github.com/Sallos725/NMOS/actions/runs/37941055331) and
[native checks](https://github.com/Sallos725/NMOS/actions/runs/37941055301),
with `packet-v18` and the existing card-bound Armor/Items/Weapons watch settings.
The stopped originals, private database dump and PocketRisu save backup are retained. Deployment checks preserved
all 11 inspected database table hashes, 423 raw revisions, settings and generation keys. PocketRisu on 6131 is
1.14.0; the owner confirmed the HTTPS panel connected normally after reload. Its transient null-version error's
root cause was not established. The nine status-configuration UI checks used isolated PocketRisu 1.13.0.

Final replay: 291/314 recall, 21/24 quotes; authored scenarios 22/22; fresh extraction six positive questions
and one negative control passed. These are packet checks, not final-answer accuracy. Known remaining misses,
name-based rule binding and capacity/time bounds are in the 0.4.0 changelog. Fresh host-answer scoring and the
1.0 two-week stability gate remain open; the release authorization does not turn them into passed tests.

This summary supersedes the earlier candidate, deployment, default-pending and release-authorization notes below;
those dated notes are retained as history.

A translation plugin's original-only derived text and its button marker are deferred to a follow-up patch by the owner (2026-10-10, AGE-79). The prototype is not adopted; clean-v3 remains unchanged. [Phase 49](phases/PHASE-49.md) closed it (owner, 2026-10-15): `clean-v3` stays. On a 50-turn copy the original only found 4 of 12 Korean questions, the translation only and both (`clean-v3`) 12, and `clean-v3` already drops the marker.

## Current phase

**Phase 65 — Tier 1 fixes and Tier 2: approved 2026-11-25 (the owner's remediation plan of the 52-gap audit, twelve
decisions, and four more during the run), a correction phase beside the current phase (`AGENTS.md §7` item 5), high
risk (memory selection under every policy, identity `resolve-v6`, canon reads, secrets, the worker's job order, status
keys, the plugin's request path).** Bug fixes under every packet policy, `packet-v21` behind its policy (not the
default), the author's note written in the chat's language by default with a check by meaning when it is written in
English, status windows by more shapes with stored keys unmoved. **State: built at `361130c` on
`Sallos725/audit-conditional-address-terms`, not merged, not deployed; next step: the zero-call replay of `packet-v21`
beside `packet-v20` and `packet-v19`, a full suite on the final commit, then the owner's call on merge and deploy.**
[Spec](phases/PHASE-65.md).

**Phase 64 — conditional forms of address: approved 2026-11-24 (owner request: `default`/`public`/`private` +
`situational` + `all`, canon included, build now), high risk (new extractor generation `extract-v20` and canon
generation `canon-v2`, migration `0040_address_condition.sql`, per-slot fact folding and memory selection).**
Selectable via `NMOS_EXTRACT_COMPILER=extract-v20` (`extract-v16` stays the code default; `canon-v1` and all earlier
pinned generation keys are unchanged). Adds nullable `assertion.address_condition jsonb` (`scope`: `public`, `private`,
`situational`, `all`; optional `when` ≤ 60 chars, required for `situational`, null for `all`), paired with `canon-v2`
when `extract-v20` is selected. Covers both settled situational rules and explicitly stated/narrated recurring habits
(such as involuntarily slipping back to a given name when flustered or overcome by emotion), while still rejecting
accidental one-off slips. Switching among `extract-v16`, `extract-v18`, `extract-v19` and `extract-v20` is classified
`adds` and queues zero already-served turns; `canon-v2` reads in-force canon once (deduplicated across chats by Phase
57). Read-side folding (`facts._address_versions`) keeps independent slots, per-slot histories, split cleanup when both
`public` and `private` supersede an older `default`, `scope="all"` unification (reversible on delete/retract), per-slot
locks/negations/repairs/dropped-restore, active-slot guard in `retrieval.replaced_marks`, situational cap (3 per
direction in packets), independent knowledge marks (`<Private>` and Author's Note secret gating), carry/archive
round-trip, and `[condition]` rendering across packet (`packet-v19`/`packet-v20`), Author's Note, Inspector, panel
views and timeline. **State: built with zero-call tests on PR #343 (`Sallos725/conditional-address-terms`, `cdf2c9a`;
full sidecar suite 2,920 passed with `NMOS_TEST_REQUIRE_DB=1`, including 30 Phase 64 tests, all 11 upgrade fixtures,
all earlier generation pins and docs consistency; `extract-v20` prompt +6.85 % over `extract-v19`; plugin untouched),
rehearsed (deploy + two-step rollback) on clones of 6113 and production, and deployed to 6113 (00:24 KST) and
production 6003 (00:25 KST) on 2026-11-25 (`exp-phase64-cdf2c9a`, `extract-v20` + `canon-v2`; 0 extract jobs queued).**
[Spec](phases/PHASE-64.md), [ADR 0091](adr/0091-conditional-addresses.md).

**Phase 60 — memory that knows where it stands: approved 2026-11-23 (an owner request: eight items approved together
in the dispatch brief, the 1.0 quiet weeks knowingly broken for a trial on production), high risk (a new extractor
generation whose switch must queue nothing, a new packet policy, migrations `0036`–`0038`, memory carried between
chats, the plugin leaving old dialogue out).** Opt-in trimming of old dialogue in steps that keep the prompt's prefix
stable, `[NMOS.memory]` placement and `end` before a prefill (plugin; ADR 0083); `packet-v20`: how far memory has got,
characters who are gone, a return after a long absence, threads that just closed, `happened`, `told`, owner pins and
`@name` (ADR 0082, 0087); a short message embedded with the reply before it and an optional, strictly opt-in reranker
(ADR 0084; amends `AGENTS.md §4`); a chat that carries another chat's memory, continuing it or as a regression (ADR
0085, migration `0036`); `extract-v19` on `extract-v18` with `when_happened` and `told`, a switch that queues nothing
(ADR 0086, migration `0037`). The defaults stay `packet-v19` and `extract-v16`. **State: built (steps 1–10) and on production since 2026-11-23 22:34 KST (step 11); the owner's trial is the live
check.** [Spec](phases/PHASE-60.md).

Phase 60's checks, on `4a8cac1` (all zero-call): the sidecar suite 2,524 passed (`NMOS_TEST_REQUIRE_DB=1`,
`tests/test_upgrade.py` included); the plugin's 424 tests, typecheck and build (`ae1247ff5e6a`); the pinned generation
keys unchanged and `extract-v18 ↔ v19` classified `adds` (A1, A2); the replay of production's 707 recorded requests
under `packet-v19`, three runs, byte-identical to the code before the phase outside that code's own run-to-run noise
(three traces whose packets vary with the lexical route's timing, each with a packet common to both sides; A3), and
under `packet-v20` no error, 62 of the 404 replayable packets differing; `extract-v19`'s system prompt 7.82 % longer
than `extract-v18`'s (A7). On a copy of production (C1) the switch queued nothing and changed no row fingerprint;
production gained two chats that evening, so C1 was repeated on a fresh dump right before the deployment, with the same
result. C2: one gone pin in all 58 chats, read against its source turns and right, no return-gap mark,
the largest `continue` reading 349 rows of the 2,000 allowed. C3: both rollback steps queued nothing, and the previous
image answered `/v1/retrieve` and the owner's pages without error on the migrated copy holding `told` rows, a
`when_happened`, a pin and a carry link. The coverage read costs about 4 ms a request on the copy. The scoped
self-review (six areas, high risk, `AGENTS.md §14`) found no defect in keys, replay, migrations or rollback; what it
found was fixed before the deployment: the gone rule marked living characters (S3 amended), a regression link ignored
the owner's memory exclusion, a carried persona read as the stored marker in a fresh chat, the coverage read was
unguarded on every request, the reranker could raise or outlast its timeout, four trim cases now refuse, a narrator chat
no longer trims, and a regression link could not be started for a source over the row cap. Not built: the `systemone`
rerank format. For the owner: `떠남` counts as gone only alone or for good; a character the story brought back is
recognized only inside the two-turn scene window; the trim's allowed message keys rest on a source reading of the host
(`HOST-FACTS.md`), not a runtime observation. Known limits: a told row kept from someone is not tracked as a secret and
no repair retracts one; a source persona's name inside free text is carried as written; a linked chat's request reads
its whole frozen reading (bounded by the row cap); a reranker URL holding credentials is logged by the HTTP client as
the other two endpoints' are; the short-message embedding reads the previous reply as the plugin sends it.

**Phase 62 — a long reply read to its end: approved 2026-11-24 (a correction found by measurement, K13; the owner's
answers: Q0 (a), Q1 (a), Q2 (a), Q3 (a), Q4 (b), Q5 (a)), high risk (new extract, reveal and summarize generations when
the setting is changed, a change that must queue nothing, what each long turn costs).** Extraction and scene summaries
show the model the first 6,000 normalized characters of each message; on production 432 of 685 character replies are
longer and 51.2 % of the target characters of 643 `extract-v18` turns were not shown to the model. The cap becomes a
setting (`NMOS_EXTRACT_TARGET_CHARS`, default 6,000: every key and prompt as it is), a change of it queues nothing,
and a per-chat action reads the cut turns again. **State: built, and on the test install and production since 2026-11-24 18:41 KST at 36,000 with
`NMOS_EMBED_MAX_CHUNKS=52` (the owner's go and value; above). The owner's use is the live check.** Zero-call checks on
a copy of production: [`docs/perf/phase62-check.md`](perf/phase62-check.md). [Spec](phases/PHASE-62.md).

Phase 62's checks (all zero-call): the pinned generation keys of Phases 60 and 61 unchanged at the default cap, and the
keys at 24,000 pinned; a change of the cap alone classified `reads` in both directions, with a compiler of `ADDS`, and
`model` with a model change; an assertion quoted from past character 6,000 parked at 6,000 and kept at 24,000; the
packet identical across the switch; "read the cut turns again" queuing exactly the cut turns once. On the copy of
production: the harness reproduced the five active keys; the change to 24,000 and back queued nothing and changed no
row; an image without the phase would have queued 643 extractions and 56 summaries on the database left at 24,000,
and nothing once the cap was set back first; 424 of 658 served turns would be read again (7.9 to 10.1 million input
tokens, estimated). Known limits: the dropped-fact comparison does not run for a re-read (another generation's
reading); the largest scene-summary window at 24,000 is about 188,000 characters in one call; what the model writes
from a whole reply is not measured until step 5.

**Phase 61 — what the model request carries: approved 2026-11-23 (an owner request during the Phase 60 trial; Q1–Q7
answered the same evening).** One setting, a JSON object added to every request made with the extraction model
(`llm_extra_body`, empty by default: requests and generation keys byte-identical to today's); in the generation only
when set, and a change of it handled as a model change (carry on by default, PHASE-57 A3); in the panel a JSON box and
a reasoning-effort dropdown that writes `reasoning.effort` into it; a switch that sends no `temperature` (Q4). High
risk (generation keys, rollback across the new spec fields, credentials kept out of the body). **State: built and on production since 2026-11-24 02:41 KST; amendments 1–2 (the "Model work" card and the log of model calls, migration `0039`) since 10:35 KST the same day.** [Spec](phases/PHASE-61.md).

Phase 61's checks, on `dd36134` (all zero-call): the sidecar suite 2,806 passed and 1 failed in the four-shard run, the
failure a reranker test of Phase 60 that compares the fused order of two requests (code this phase does not touch; its
file passed alone three times of three); the plugin's 442 tests, typecheck and build (`5a803b19475d`). With both
settings at their defaults every generation key, every spec and every request byte equals the code before the phase (the
pins, and a reviewer's comparison of 192 settings cases against the earlier tree). On a fresh copy of production the
image switch made no generation and queued nothing (C1); saving `{"reasoning": {"effort": "low"}}` with the temperature
switch on and "carry on" queued nothing, and the four generations' specs differ from the earlier ones in `request` and
`temperature` alone (the preview said "recent" would have queued 641 extractions); the rollback refused while they were
set and, after they were cleared, left the job table as it was before the deployment (C2). The scoped self-review (high
risk, `AGENTS.md §14`) found no defect in keys, classification, what activation queues or rollback; three findings were
fixed before the deployment: key names in the body are plain ASCII and a wider set of credential-like names is refused;
a body holding one of the install's own credentials in a value is refused (and a key the body already holds cannot be
saved); a number PostgreSQL would store in another form is refused. Not built: the Inspector does not show a
generation's body yet (the spec holds it). Known limits: the plugin reads the body through the browser's JSON, so an
integer beyond 2^53 loses precision if the owner edits the text; `NMOS_LLM_NO_TEMPERATURE` reads any value but empty and
`0` as on, as the other switches do; a provider's rejection of a body fails the job (shown in Status), by design.

**Phase 58 — how a feeling feels: its strength, its sign and a feeling under it: approved 2026-11-18 (an owner request;
Q1–Q4 answered by the owner), high risk (a new extractor generation, migration `0035`, a generation switch that queues
nothing).** `extract-v18` is `extract-v16` with a `feeling` on `feels_toward` (strength faint/clear/strong, sign
positive/negative, a feeling beneath it), stored in `assertion.feeling` (ADR 0081); a switch between `extract-v16` and
`extract-v18` re-extracts nothing (older turns keep their facts, "extract all history" fills a chat by hand); the
panel and the Inspector show the strength in words and a dot in the sign's colour (mixed for opposite signs); the
packet, the author's note and recall are byte-identical. Selectable, `extract-v16` stays the default. Built on #339
with zero-call tests; on a copy of production the switch and the switch back queued nothing and changed no row
(`docs/perf/phase58-switch.md`). Q5 answered (owner, 2026-11-18): no paid gate, the owner's use is the live check. On
6113 and production since 2026-11-18 15:36 KST (above); it ships in `1.0.0`.
[Spec](phases/PHASE-58.md).

**Phase 57 — pay once, and the Inspector's queue in bulk: approved 2026-11-08 (an owner request; Q1–Q5 answered as
recommended), high risk.** Canon read once for every chat that sends the model the same input
(copied per chat; a rebuild re-reads its own chat only); summaries served from an earlier generation as ADR 0014 serves
turns; a model change chosen in the panel, carrying on by default (nothing redone), the setting's re-read a checkbox;
**Needs attention** applied or retracted in bulk after a preview, and a conflicting statement corrected from its row.
Two pull requests: A (ADR 0078, ADR 0079, migration `0033`) and B (ADR 0080, migration `0034`, amendment 1: held alias
joins and previewed repairs stay one at a time; canon's correction is locked) built 2026-11-08. On the test install
and production since 2026-11-17; it ships in `1.0.0`, with no release of its own (owner, 2026-11-18).
[Spec](phases/PHASE-57.md).

**Phase 56 — the author's note gets a part the owner words (a custom prompt): approved 2026-11-05 (an owner request;
Q1–Q4 as recommended), high risk (secrets; model text pasted into every prompt).** A fifth part of the note, **Custom**:
the owner's prompt (one for every chat, `GET`/`PUT /v1/notes/prompt`, amendment 1) in a fixed frame over the
chronicle's story input and, behind its own toggle, Phase 53's setting side; one call to the extraction model, asked
again once on an unusable reply or a leaked secret, no fallback; the panel says NMOS did not check it. Steps 2–4 on
#327 (step 4: `docs/perf/phase56-custom-part.md`), in `v0.6.0`; the owner had not made a custom part when it was prepared (Q4). The calling of the host's main or auxiliary model was considered and dropped by the owner.
[Spec](phases/PHASE-56.md).

**Phase 55 — the memory map: approved 2026-11-02 (an owner request; Q1–Q6, Q8 as recommended; Q7 amended: the caps
stay the default, with a "show all" link).** One screen per chat, rendered by the sidecar from the read every request
makes: where the current facts came from (setting, story, the owner), who is tied to whom (a drawing in the browser and an interactive one in the panel,
lines in the panel, names that may be one person flagged), the story's events by turn, and how much an event record
holds. Read-only; no stored data, schema, extraction or packet change; not high risk. Steps 2–5 built; the hub's block
and the memory document's link only for a plugin that asks (`map=1`). On the trial install's longest chat it gives the
2026-11-02 prototype's numbers (80.3 % of current facts the setting's only, 2.8 story facts a turn). The owner
checked it on 2026-11-07, after amendment 2 (the whole drawing no longer cut off). In `v0.6.0`.
[Spec](phases/PHASE-55.md), [timings](perf/memory-map.md).

**Phase 54 — a name written in Hangul word by word is asked about by its first word: approved 2026-11-02 (an owner
request; Q1–Q3, Q6 as recommended; Q5 amended: ships before `1.0.0`, in a `0.6.0` if need be; Q4 amended: three- and
four-syllable names asked about only with a family name), high risk (identity).** On the trial install six characters
of one chat are two entities each (a full name of several Hangul words and its first word): NAME PAIRS (ADR 0064)
never list such a name. Steps 2–4 (`name_parts`, deterministic cases, ADR 0064 item 6) are #325, in `v0.6.0`; the
generation key is unchanged. Measured (three runs each, against `main`'s rule on the same turns): the split names join,
but a turn that lists a pair extracts fewer thread endings and `knows`; in story order that is one or two turns per
pair, and Q4 takes the block off the pairs the model always refuses. [Spec](phases/PHASE-54.md).

**R8 — `0.5.0` before `1.0.0` (owner, 2026-10-23, AGE-90).** `0.5.0` carries Phases 45, 47, 48, 50, 51 and the panel's
UI/UX overhaul (Phase 52, AGE-92), with one extractor generation `extract-v17` (Phases 45 and 51); each is
approved for implementation by this decision and still follows its own spec, paid measurements estimated first. The two
quiet weeks are counted again on `0.5.0`'s build, and the same build is tagged `1.0.0` if they and the gate's other
conditions hold. The count on the candidate `6d3f2f7` (from 2026-10-13) is kept as a record. [Roadmap R8](ROADMAP-1.0.md).
All merged: Phase 50 (#315) and Phase 52 (#316) on 2026-10-24; `extract-v17` (Phases 45 and 51, #317, migration
`0030`), Phase 47 ("not a character", ADR 0076, #318, `0031`) and Phase 48 step 2 (remember AI replies only, ADR 0077,
#319, `0032`) on 2026-10-25. `extract-v17`'s step 3 measurements passed ($75.08); its live gate and making it the
default come after 1.0.0 (owner, 2026-10-25), so `0.5.0` ships it selectable. Phase 48 step 3 (extraction and
summaries) waits for a real full-impersonation chat (K51). The release is prepared (above).

**Phase 50 — notes for the author's note (a chronicle, what changed from the setting, address and standing), made on
request for the owner to paste: approved 2026-10-23 (Q1–Q5 as recommended; AGE-88), high risk (canon, secrets).** An
owner request beside the 1.0 gate, not a roadmap stage. Built now and tried on the test install (6131/6113) first; it
reaches the install the owner uses only after the quiet weeks end (2026-10-27 at the earliest), the owner asked again
before that deploy. Steps 2–4 are merged (#315, 2026-10-24) and on the test install since 2026-10-23 20:52 KST (`trial-phase50-2dca211`); the database fingerprint is unchanged and the zero-call check passed on all 14 chats there. [Spec](phases/PHASE-50.md).

**Phase 43 — status windows by their shape, per chat, told as changes: approved 2026-10-11 (Q1–Q6 as recommended); steps 2–4 merged 2026-10-11 (#298 `a8f2421`, #299 `ff4cec0`), high risk; step 5 done 2026-10-11: A1–A5 measured on the merged code, and an archive correction (pinned status keys were left out of archives; high risk, restore compatibility). Steps 2–4 are on the trial install, not in production; the correction is on neither.**
[Step 5 evidence](phases/PHASE-43.md#step-5-evidence-a1a5-against-the-merged-code).
A built-in detector replaces card-name-bound regex setup, the panel shows the open chat only, and the packet carries
core status values plus changes even when the prompt strips status bars. Prototype detector on the trial install's
copy: equal to the bound rules on every reply of both configured cards, no recurring false block. Six owner
questions answered as recommended. [Spec](phases/PHASE-43.md).
S4 on the trial install's copy: the current date reached 15 of 15 replayed requests of the card it was missing from
(0 before), its status told in 280 instead of 469 characters, the 23-key card's in 790 instead of 1,805.

**Phase 41 amendment 2 — no supplemental lookup a legacy lookup already covers: approved by the owner, 2026-10-11.**
A read-only replay of the trial install's live packet-v18 requests (a private restored copy) measured the particle
supplement at about +30 ms median on the keyword route and found that it changed one request's candidates of 33
and no packet. Keywords of four or more syllables already reach the 0.8 fuzzy threshold with a particle attached
(n/(n + 1)); their supplemental lookups are no longer issued. Zero exceptions on the live copy and eight gate
copies; the cached-vector gate gives identical majority packet text for 338/338 probes (312/338 passing in both
lanes); the full local suite passes 1,534 tests; the supplement's median cost falls to about 6 ms on the live
replay. Merged 2026-10-11 (#293 `d73c44c`); on the trial install, not in production. A faster legacy lookup restricted to the head's
revisions is measured but not proposed until a 1k–10k-message check and the gate.
[Scope](phases/PHASE-41.md#amendment-2--no-supplemental-lookup-a-legacy-lookup-already-covers),
[evidence](perf/phase41-keyword-particles.md#amendment-2--live-requests-and-the-redundant-lookups).

**Phase 42 — source status-window clock: approved 2026-10-10.** The owner asked to correct past-scene time recall before release if feasible and authorized existing measured-data access. The correction is included in the v0.4.0 tag; its publication is gated by the tag workflow above. [Scope](phases/PHASE-42.md). Current clock storage works; the source-clock supplement is implemented. Local replay passes with 291/314 recall and 21/24 quotes unchanged; copied Voyage replay preserves original ledger majorities for all 85 requests. Full local suite: 1,528 passed; final focused module: 13 passed, including three subsequently added boundaries. Final required CI passed the combined 1,531-test tree. An existing S06 source-selection fixture failed twice on general CI while Linux/macOS native suites passed; its semantic check now has a test-local scheduling allowance, with product deadlines and dedicated cancellation tests unchanged. Exact runner timing was not logged; a controlled delay reproduced the assertion. [Evidence](perf/phase42-source-clock.md). No date arithmetic or inferred event timestamp is claimed.

**Phase 41 amendment 3 — a short head is looked up by its own revisions: approved by the owner, 2026-10-11.**
ADR 0052 amendment 1. Heads of at most 500 messages and 100,000 characters read their revision ids behind an
`OFFSET 0` fence instead of rechecking every chat's trigram candidates; the particle supplement stays index-first.
Same matches (all recorded live keywords, unit tests); recorded live requests: keyword p50 89.5 → 59.4 ms, whole-message
p50 141.3 → 27.5 ms, keyword candidates 231 → 285; a 41-message chat beside a 10,000-message one: whole-message
timeouts 6/30 → 0, p95 418 → 117 ms; the 10,000-message chat unchanged. Gate and native CI on the PR.
[Scope](phases/PHASE-41.md#amendment-3--a-short-head-is-looked-up-by-its-own-revisions),
[evidence](perf/head-first-lookup.md). Merged 2026-10-11 (#295 `515a20f`); on the trial install, not in production.

**Plugin corrections merged 2026-10-11, high risk:** a request skipped for want of the user turn now shows as skipped
in the HUD and status tab instead of passing silently (#294 `983d99d`); memory reads the reply text the host sends,
not the generated swipe, so a reply a script rewrote is stored as rewritten (#296 `1696474`). On the trial install,
not in production.

**Phase 39 amendment 2 — status configuration UX and required card binding:
approved by the owner, 2026-10-09.** Blank initial draft, explicit JSON/preset
selection and Apply to a named card; other cards preserved. Presets remain
separate from active rules. Unbound legacy rules remain reviewable but inactive;
existing bound rules keep their behavior. Implementation and local verification are done:
sidecar 1,518 tests and plugin 237 tests pass, including config rollback and preset archive restore.
The isolated PocketRisu v1.13.0 panel passed nine real UI checks (desktop Chromium, also a 390 px viewport).
Updated-head CI and all four native builds passed on `adf0baa`; it is deployed on 6113.
The current 6113 rules are both bound by name; deployment preserved live settings. Final host-answer checks remain separate. [Scope](phases/PHASE-39.md#amendment-2--explicit-card-bound-status-configuration-owner-2026-10-09).

**Phase 41 — AGE-76 Korean-particle keyword correction: approved 2026-10-09.**
Phase 39 remains current. The owner approved preserving legacy keyword scores and
order, then supplementing only free positions within 50, with the original
word/route budgets. The owner separately selected **packet-v18 as the 0.4.0
default**; this supersedes older default-pending paragraphs below.

The first candidate was rejected for one recall/two quote regressions. The r2/r3
correction passed 338 historical probes three times per snapshot: recall
289 to 291/314, quotes 21/24 unchanged, no new failed majority or forbidden phrase.
Authored stories improved 11/22 to 22/22 (21 acceptance, one observation), with
v17 and historical traces unchanged. A separately authorized fresh-model run
used 9 generative calls/28 embedded texts, USD 0.25171341 conservatively accounted:
six positive questions improved 4/6 to 6/6; the separate negative-selection
control stayed valid. These are source-linked packets, not generated answers.

Native macOS exposed two platform issues: locale-dependent CJK word boundaries
(fixed in r3) and SQL results arriving after their statement timeout. The r4
admission guard rejects a late supplement while preserving valid legacy hits;
a whole-route expiry still abstains. All 42 keyword checks pass, including a
regression that failed before the guard. All 22 authored queries, 66 v17 packets
and 12 historical packets retain their r3 results. The final r4 historical gate repeats 291/314 recall and 21/24 quotes with no new
failure or forbidden phrase; all 42 actual-model-data packets remain identical.
K32 results are unchanged. At `0c39265`, general CI 37934550605 and all four native
jobs in 37934550887 passed: sidecar 1,502 tests on Linux x64/macOS/Windows,
plugin 225 tests (arm64 Linux uses build/smoke). This precedes the status-configuration
amendment above; its newer source needs separate [PR #291 checks](https://github.com/Sallos725/NMOS/pull/291/checks).
Host evidence remains open.

The bounded design still cannot supplement a full 50-candidate list. Added
lookups cost time; r4 measured API p95 +23.565 ms at 10k synthetic messages, with zero whole-route
timeouts in 132 requests.
Voyage has weakly relevant required context in a changed packet and one unstable
packet with reduced useful context in r3. All r4 Voyage rounds match the earlier
r2 majority, but that does not erase the observed instability. No answer oracle exists for those records,
so hidden/budget compliance is not an accuracy score. [Scope](phases/PHASE-41.md),
[executed evidence](perf/phase41-keyword-particles.md), ADR 0073. The correction
is deployed on 6113 at `adf0baa`; fresh host answers and two-week stability remain
unverified. The current trial install is described above.

**Historical deployment (2026-10-09, 18:44 KST; superseded by `adf0baa` above):** fb095aa sidecar and worker
now run on 6113 with packet-v18 and Armor/Items/Weapons watch. Fresh private DB
backup and startup comparison preserved all 11 inspected table hashes, config,
source revisions and generations. Health and initial worker logs were normal.
This supersedes older 1e86796/v17 deployment notes below; it is not host answer
quality or two-week stability evidence. Actual-model synthetic tests on fb095aa
scored packet review 18/20 with no new v18 regression; AGE-76 remains unresolved.


**Phase 39 — Status windows NMOS holds: approved 2026-10-08 (the owner); Q3–Q5 decided as proposed; steps 2–5 done,
high risk (migration 0029, a packet policy).** Spec `docs/phases/PHASE-39.md`, ADR 0071.
A `block` rule reads a one-line status bar field by field (`separator`), and a rule can be bound to a card (`card`,
the chat's character name). On the owner's trial install, read only: every bar of two game-like chats read whole
(23/23 replies × 23 fields; 6/6 × 9), no key from the story's bracket windows. Step 3: the Inspector draws each key
over time; `packet-v17` (not the default) answers "레벨 언제 올랐어?" with the key's last changes (replay: 0 of 67
recorded requests change, `docs/perf/phase39-history.md`). Step 4: a rule's `watch` keys flag changes the reply's
story does not name (read only on the two chats: 5 flags on inventory and equipment in 23 replies, each real;
`docs/perf/phase39-flags.md`). Step 5: the anchor was already in place (no packet change). Open for the owner: the
global default policy. The owner reaffirmed on 2026-10-09 that watch setup was already approved and explicitly
selected packet-v17 for the 6113 trial install. At 13:50 KST the verified `1e86796` image was deployed there after
a fresh backup; both services now run it, with schema 0029. The first saved rule now watches `Armor`, `Items` and
`Weapons`, the exact three keys behind the earlier 16-change/5-flag measurement; the second rule is unchanged.
The config API rebuilt 974 state observations with identical values and rules version; all 430 raw revisions and
five model generation keys stayed unchanged, with no new queued jobs. The served plugin is build `4d4a525ed230`;
a 14:26 KST natural retrieve subsequently recorded that exact plugin fingerprint, packet-v17 and vectors on
(3,955/4,000 tokens). This confirms the installed plugin reached the sidecar; it is not a scored answer-quality gate.
Live read-only checks found six current watch flags, matching the Inspector. Repository default remains
v16. All in `0.4.0` (the owner).

**Historical integrated PR and trial deployment (2026-10-09; superseded above):** PR #291 now targets `main` and includes the contents of
20 PRs (#266, #272–#279, #281–#291); #280 remains excluded. The deployed runtime commit `1e86796` passed
sidecar/plugin and all four native CI jobs (37883424269/37883424276). The later documentation HEAD `fc588ec`
also passed CI (37886118924/37886118946); Linux arm64's actual Smoke step passed (job 113676391801), while its
full pytest step was skipped. Earlier "builds without smoke" descriptions were inaccurate.
The later deployment documentation does not change runtime code. Original containers and the fresh database
dump are retained; no main merge or release tag was made. See the audit record for deployment/rollback evidence.

**Release audit follow-up (2026-10-09, owner authorized all eleven fixes):**
[causes, corrections and verification](audits/0.4.0-fixes-2026-10-09.md). AGE-65–75 cover source-cluster status,
worker leases and canon rebuild races, unextracted recall slots and event rest quotas, malformed parser settings,
panel save failures, labels under a tiny budget, normalization CPU, query HTTP deadlines and idle upload cleanup.
This candidate changes no schema, extractor/normalizer output, provider payload or global packet default.
High risk: original data preservation, claim ownership, derived-memory recovery and recall selection. These corrections are now deployed on 6113 at `adf0baa`. Verification boundaries
are recorded in the linked follow-up; the owner separately authorized release on 2026-10-10.

**Authorized `0.4.0` gate corrections (2026-10-09, candidate branch work):**
[audit and evidence boundaries](audits/0.4.0-2026-10-09.md). Missing independent fixes from
#275 (persona part alias), #279 (CI requires its database), #281 (embedding wait setting and deadline warning), and
#286 (the byte-identical v0.3.0 database fixture) are integrated; #272's favicon was already in the candidate.
The fixture upgrades from 0028 through the current 0029 migration, checks the new repair kind and migration
idempotence; no old migration is changed. The query-embedding regression uses events and a logical duration, while
the separate test keeps the actual timeout check. Scoped correctness fixes also cover the final upload chunk's lost
acknowledgement, restored state after interrupted normalization, inactive replies affecting supportive-memory rest,
and an adoption copy whose PostgreSQL cannot be confirmed stopped. High risk: identity, derived-state recovery,
inactive-source isolation and preserving stored data during adoption. Defaults, watched keys and generations are
unchanged. Plugin verification: 222 tests, typecheck and actual dist build passed; the fixed snapshot reproduces the
same dist. Independent focused fix checks: 44 passed, no skips. The synthetic 10,000-message missing-state scan
visited each candidate once, kept the existing positive and took a median 1000.978 ms (old code skipped the scan;
0.718 ms); this is not a host latency gate. The isolated sidecar full suite passed 1,316 tests with no skips, failures
or errors (DB required on dedicated 55439; actual v0.3.0 upgrade included). Current Linux x64 artifact build
and smoke passed, including 0028→0029 and real cross-drive adoption; this does not prove every OS failure condition.
The Linux libxml2 pin was corrected to Ubuntu's verified security patch `.14` for both architectures, keeping the
version guard; arm64 smoke execution is unverified. The pre-hidden candidate `a17963f` subsequently passed sidecar,
plugin and all four native CI jobs (runs 37879393146/37879393148); the arm64 job builds without smoke. These results
are for that commit, not the hidden follow-up below. Historical measurements above do not claim current gates passed.
#280's Ubuntu canary remains excluded. The owner requested a follow-up PR on 2026-10-09; release publication remains pending.

**Known-issue priorities (owner, 2026-10-09):** K45–K47 improvements follow `0.4.0`, and on 2026-10-13 the owner put
them after `1.0.0` (AGE-56); K48 improvements follow `1.0.0`. K49 keeps the approved iPhone restore exclusion. Additional
K50 accounting is low priority and unscheduled; the partial-usage explanation remains. See `docs/KNOWN-ISSUES.md`.
These priorities do not change the packet default or complete the remaining live/device gates. Watch setup is
approved as recorded above. The owner reported the mobile timeline UI passed on 2026-10-09; a separate desktop
browser confirmation has not been recorded in this follow-up.

**Phase 40 — AGE-18 / K32 correction (owner, 2026-10-09), beside Phase 39:**
the owner reversed the brief deferral and includes the question-limited correction in `0.4.0`.
`packet-v18` is implemented and was the owner-selected default until 2026-10-13 (then `packet-v19`, Phase 46): at most two matching facts/attributed claims compete between current-query
and previous-reply mentions; existing event/token limits apply. This is separate from AGE-58's identity repair.
[Evidence](perf/phase40-persona-questions.md): original 17-probe case majority 9→10 with old flags retained,
12→14 with explicitly recorded current options, both target questions 3/3. Standard Recall 289/314 and quotes
21/24 by case majority remain; no newly failed/forbidden case. One quote run was 20/24 and is preserved.
Voyage 85×3 cached replays had no hidden/budget violation. Focused tests: 157 passed. Full checks belong to
this candidate's PR #291 CI, not the earlier commit. Synthetic 10k-message p95 was 223–248 ms for v17 and
225–241 ms for v18; no latency improvement claimed. Reduced live verification and adoption remain open;
The later owner decision selects repository default v18, and fb095aa/v18 is deployed on 6113; AGE-76 is not yet deployed. The owner also gave positive feedback on AGE-39's timeline; no additional
device/build details were supplied. AGE-39, AGE-58 and AGE-64 remain pending integration/merge in PR #291.

**Phase 38 — Restore from the panel, while NMOS runs: approved 2026-10-08 (the owner: the phase and a live restore), high
risk (stored data, an HTTP route that writes the database); Q1–Q7 answered (Q3 amended: chunks for the host's proxy,
the iPhone not a target); complete 2026-10-08 (the owner's restore of the trial install into a fresh one
matched the source row for row).** Spec `docs/phases/PHASE-38.md`.
The panel exports an NMOS Archive but only a command restores one, with the services stopped and only documented for
Docker, so a bundle user cannot restore at all. Decided: Settings → Restore from an archive…, uploaded in 8 MB chunks of
base64 in JSON (H23: a request body reaches the sidecar whole on both routes, Chromium and Firefox, up to 64 MB),
checked and summarized first, then restored with the shared ids' sequences held to the commit (readers continue, writers wait;
1.6 s at 10,000 messages, `docs/perf/panel-restore.md`)
with the startup steps run after it. Aimed at `0.4.0`.

**Phase 37 — The bundle's data lives outside the bundle: approved 2026-10-08 (the owner, as proposed; Q6 amended), high
risk (stored data, upgrades); complete 2026-10-08 (historical #285 at `c662930` green on four targets; the owner's Windows check passed).** Spec `docs/phases/PHASE-37.md`, ADR 0060
amendment 1. A user lost their database updating 0.2.0 → 0.3.0 (cause unconfirmed: the Docker install cannot drop it; a
switch to the new bundle starts empty). On Windows and Linux the bundle kept its database in the folder an update
replaces; the launcher now keeps it in a per-user folder and moves 0.3.0's `data/` there on the first start (a rename on
one drive; across drives a copy checked file by file and started once; the old folder renamed `data.moved`, never
deleted), refuses a database in both places, honours `NMOS_DATA_DIR` (relative to the bundle), and on Windows asks for a
folder when the per-user path is one PostgreSQL cannot open. Unit tests `apps/sidecar/tests/test_native_launcher.py`
(20, failures injected at each adoption step); the bundle smoke adopts real clusters on each target, and on Windows
CI asks the Q6 question in the console on a drive without short names (`ci_smoke.py ask`). Locally, a real
v0.3.0 linux-x64 bundle's data was adopted by the new launcher with its rows and migrations, and the full smoke passed
on it with the copy across drives (`/dev/shm`) (its version check skipped: v0.3.0 reports 0.0.0, fixed by #269). The owner's
Windows check (2026-10-08): a real v0.3.0 bundle's data, with a marker row, adopted by `NMOS.exe` into the per-user
folder, then the bundle folder deleted and a fresh one started on the same data. In `0.4.0`. The current candidate's macOS native run on #290 (`d4c98bd`, run 37800192235/job 113390008153) failed
one query-embedding timing assertion (1,288 passed, one failed); the historical `c662930` success above remains
historical. The event-based correction subsequently passed macOS, Windows and Linux x64 native CI at `a17963f`
(run 37879393148). A later candidate must be judged on its own CI.

**Phase 36 — A name in the message is not a question about everything (`packet-v16`): approved 2026-10-08 (the owner, as
proposed), a correction phase (AGENTS §7 item 5) beside Phase 34; complete: `packet-v16` the default (the owner; the
bench 289 of 314 by majority as `packet-v15`; required lines 76 % → 67 % on the trial chat).** Spec
`docs/phases/PHASE-36.md` (AGE-10), ADR 0070. A message naming a character makes every fact about it required (PHASE-34
Q1 as built), so it never rests: on the owner's trial chat 27 % of the required tokens were a named character's past
events and traits the message's words did not touch. `0.4.0` waits for it (the owner).

**Phase 35 — The excerpt lands on what was asked, not on when (`packet-v15`): approved 2026-10-08 (the owner, as
proposed), a correction phase (AGENTS §7 item 5) beside Phase 34; complete, `packet-v15` the default (the owner, on the
replay: the bench 289 of 314 against 286, S6 23 of 25 against 21, no case lost); no live run.** Spec
`docs/phases/PHASE-35.md` (AGE-10), ADR 0069. S6's two missed early-detail cases were found and placed but excerpted
from the wrong sentence (a history cue's words and one-syllable function words anchored it, and a vector chunk missed
the answer); `0.4.0` next.

**Phase 34 — Forensic recall, part 2 (Stage 7): what a line is for: approved 2026-10-07 (the owner: every question as
proposed), steps 2–5 done; `packet-v14` the default on 2026-10-08 (the owner, on the live run: echo of repeated lines
0.29 → 0.39, no repetition felt; `docs/perf/phase34-rest.md`, ADR 0068), in the default through `packet-v15` and
`packet-v16` since (ADR 0069, 0070); complete 2026-10-08.** Spec `docs/phases/PHASE-34.md`
(AGE-10): labels, supportive memory that rests after `rest_after` placements no reply used, and an activation threshold
for supportive excerpts. **Completion correction, 2026-10-09 (AGE-64):** Q1/Q7 promised `hidden` as the fourth label,
but it was missing from the original code. On the owner's request, the candidate now records redacted provenance and
the exclusion reason for candidates withheld by a mode or secret gate, and shows the Inspector's hidden chip.
These diagnostics never reach the model or affect packet tokens, selection, rest, offered or echo statistics.
The default remains `packet-v16`; the label applies to v14–v17. See the follow-up evidence in
`docs/audits/0.4.0-2026-10-09.md`; implementation in a candidate does not mean the running 6113 install was updated.
The frozen candidate's full sidecar suite passed **1,342 tests, zero skips/failures/errors** in 569.36 seconds on
dedicated 55439 with the database required, including 26 new hidden regressions. Lead and independent scoped review
found no unresolved defect. A lexical-only read-only replay of the 6113 copy matched all 84 eligible requests by
three-run majority (20 changed-prefix exclusions); it contained no hidden candidates and is not a live recall gate.

**Phase 33 — Forensic recall, part 1 (Stage 7): the source turn, quoted: approved 2026-10-07 (the owner: every
question as proposed); steps 2–4 done (the baselines, `docs/perf/phase33-baseline.md`: the quote set 4 of 24 under
`packet-v12`, the overuse baseline, K44; `packet-v13`, `docs/perf/phase33-replay.md`: the quote set 21 of 24, every bench set
equal to `packet-v12`, +102 ms at 10,000 messages; the Inspector's source-turn page); complete 2026-10-08 (in the default through `packet-v14`; the reduced live run
dropped by the owner, Q10 d).** Spec `docs/phases/PHASE-33.md` (AGE-10). Stage 7 is split in two
(Q0): this phase adds a speech-cue quote route with `<Quote turn speaker>` lines and turn and first anchors (no model
call), lets turns extraction has not reached keep their excerpts while a chat is caught up, diagnoses the missed
address-history case by replay, adds the Inspector's source-turn page, and reports the overuse baseline; Phase 34
(labels and the overuse penalty) follows, then `0.4.0`. Measured by a 24-case synthetic quote set, a zero-call replay
of the v0.3.0 bench databases and one reduced live run (S6 and the quote set; the cloud cost estimated for the owner
first). Phase 32 (the Inspector timeline, AGE-39, an exception to R7) is open beside it (#266 and its panel step
stacked on it), in `0.4.0` with the panel (owner, 2026-10-08).

**Phase 28 — A role that ends, and a name said two ways: approved 2026-10-03, complete (owner, 2026-10-07); step 2 merged (#251, 2026-10-04); step 3: `extract-v16` the default (2026-10-04, ADR 0064 accepted);
step 4, the live gate: paused after S0main ×3 on `7b7cc14` (memory cases 7, 5, 8 of 10: new roles and first events
lost to the always-on v16 rules); `extract-v16` focused (ADR 0064 item 5, `docs/perf/extract-v16-focus.md`); the gate on
`9947d2c` (2026-10-04/05, 17 runs) **not passed**: S0main 9/10 every run, S4b 3/3, no false join, but S1 turn 240 (19, bar
21), S2 (19, bar 22) and S3 (5/6, K43) missed for recall reasons shared with `extract-v15` (`docs/perf/phase28-live-gate-9947d2c.md`);
the correction is Phase 31 (approved 2026-10-05, complete, #264: Q1 amended (owner) and replayed; the second reduced live gate met every bar (S3 6/6, S2 23, S1 turn 240 23); `packet-v12` the default (owner, 2026-10-05); 0.3.0 next).** Spec `docs/phases/PHASE-28.md` (under AGE-24; a correction found by measurement, not a
roadmap stage). The owner's live run on `e13dee7` met the real-chat target (S0main full-history memory cases 8/10,
10/10, 8/10) but not the combined no-regression gate (S1 final 21/25 → 19/25, S2 full history 22/25 → 20/25, S3
6/6 → 5/6, S4b 3/3 → 2/3 against the historical lane; single runs, aggregates only, the result files stay with the
owner). Two defects confirmed in its traces: a role stays current after the story ends it (the ending extracted as
another predicate, or in other words), and a full name and its given name resolve to two entities with separate
histories. Approved answers: `extract-v16` shows the extractor the roles in force (`CURRENT ROLES`) and ends one
by its number, written by the worker with the listed value (ADR 0013 unchanged), and links a character written in full and by part of the name as an alias
(Q4, decided after the first answer was measured; below); behind `NMOS_EXTRACT_COMPILER`, off by default, measured by
the owner (per-defect replays, an `extract-v16` comparison after an approved estimate, then live runs three times
each, medians and every run). Excerpt and ranking changes wait for that re-measurement. **High risk (AGENTS.md
§14)**: identity and provenance, current versus historical state, extraction generations, knowledge boundaries,
replay.
Step 1 the spec (#250). **Step 2 (#251, merged 2026-10-04), off by default** — ADR 0064 (proposed), D73; `extract-v16`
(`NMOS_EXTRACT_COMPILER`; `extract-v15`'s key pinned unchanged): CURRENT ROLES and the alias of a name and its part
(the part checked on its own in the turn); `tools/eval_extract_sample.py --compiler`; deterministic cases in
`test_extract_v16.py`, the first-connection limit pinned. The first answer to Q4, a read-side join
(`given_name_join`), was measured by the owner on #251's head (nine preserved copies, 837 reads, no model call): no
join on any read, the S4b (2/3) and S2 (22/25) replays unchanged, since the split pairs occur together in the text of 3
and 20 turns but in no turn's assertions; withdrawn and removed before merge. The owner's `extract-v16` run on
`a5c888a` (S2's role-ending turns first; stopped at 39 of 1,440 calls by the stop condition): 0 of 6 listed roles
closed, the model giving the role's name without the listed description; the ending is now named by number (R1, …) and
written by the worker. Re-run on `4a7c11c` (22 calls): values exact, the employment ending 3/3 and the move 2/3, but the
stay ended on the eve of the move 3/3; each ending now states `when` and only one over in the TARGET turn ("now")
closes the role. On `37af724` (9 calls): eve kept 3/3 and resignation ended 3/3, the move 0/3 (a quote joining a CONTEXT
and a TARGET sentence with "..."); a joined quote now counts by its passage in the TARGET turn, at the same bar. On
`2e4ccfd` (9 calls): move 3/3, resignation 3/3, eve kept 2/3 (once "now" on a sentence about the next day); a quote
that places the change later (`LATER`) now closes nothing. On `162b515` (9 calls): eve 3/3, resignation 3/3, move 1/3
(twice quoting the previous turn's room assignment); the rule now asks for the TARGET turn's own words for what happens
there. On `c582343` the three checks passed 3/3 each, but the wider run stopped at 76 calls: a new job
wrongly ended a continuing mentorship at S2 turn 74 in 2/3 runs. The local correction clarifies that a job,
workplace or rank change does not itself end the relationship between the listed people. A 27-call remeasurement
kept that mentorship 3/3 and retained all three earlier checks (12/12 total); the sidecar suite passed 921 tests.
This is a bounded check with preserved v15 hints, not the complete Q5 (c) comparison or a sequential worker run.
Evidence and limitations: `docs/perf/extract-v16-role-continuity.md`. The owner also requested an independent story:
`tools/eval_story_probe.py` prepares 14 authored space-station cases, 42 calls for three runs; dry-run and nine
tool tests passed, with no model call on that new corpus. Next: the remaining Q5 (c) comparison, alias checks and
first-connection/backfill measurements; no default switch or acceptance checkbox is implied by this correction.
On `27c7658` the owner re-ran the core role checks (12/12 kept) and then every S2 turn that writes a known full name
and its part apart (27 turns × 3, 81 calls): no `also_called` at all, so the run stopped at 111 of 1,440 calls. Those
pairs are now listed to the model (NAME PAIRS, N1, …) and confirmed by number (`same_names`), the worker writing the
alias (ADR 0064 item 2). `LATER`'s 내주/내달 now count only as nouns, not inside 내주다/내달리다. On `0abb2fd` (90
calls): roles 12/12; the pairs were listed on 21 of the 27 turns, but 46 of 63 answers named a pair by its names
instead of its number and were refused (no alias kept, none wrong); the prompt now asks for the number, shown for N1.
On `073b7a1` (S2, 30 scenes × 3): both name pairs joined 3/3 (all answers by number), core roles 12/12, but turn 99's
bakery promotion ended the role toward the inn's owner in 2/3 runs (13/15 with it); the role rule and closing line now
say a new role or promotion toward someone else never ends a listed role toward a different person.
On `ed10842`, the same wrong ending persisted in 2/3 runs; stopped at 41 calls. The correction now requires the
listed counterpart's name or an unambiguous known alias in the shown TARGET, not merely in old hints. A quote-only
name check was rejected by offline measurement: it would also drop all 31 measured correct endings. Replaying
the actual guard keeps those 31 and rejects the eight known wrong endings. A fresh 90-call S2 probe passes the
five role checks in all three runs (15/15); both name pairs resolve in every run (6/6). The model still proposes one
wrong turn-99 ending, now blocked. Three further endings at the school departure (turn 219) are outside those core
checks; fixed v15 hints do not establish their true ending time. This is not the full Q5 (c) or a sequential v16
worker/backfill verdict. Evidence, tests and conservative misses: `docs/perf/extract-v16-role-target.md`.
The wider `f747f4f` comparison stopped at 507 successful samples (509 attempts, including two recovered JSON
format errors): S2 turn 144's shop closure incorrectly ended the resident's stay in 3/3 runs. The first divergence
is the model's role-ending decision, before retrieval. The system rule and closing reminder now distinguish
business closure from residence or mentorship, and check continued access at the end of the TARGET. A fresh
24-call check passes all six role cases (18/18) and both name joins per run (6/6); system-only wording had still
failed 2/3. Evidence and the JSON diagnosis: `docs/perf/extract-v16-role-closure.md`. The owner authorized a new
full run, preserving every result, with correction and restart for a defect found within its first quarter.
The fresh `7dbef46` comparison stopped at 739/1,440 samples (743 attempts; four recovered JSON errors).
S2's six declared role cases pass 18/18, S1's 15/18: the S1 resignation model output is correct under the
declared check, but the fixed v15 hint lacks the captain's full/given-name alias and the counterpart guard
rejects the endings in all three repeats. Separately, the independent glass-garden model probe passes its
first 24 role samples, then misses the explicit alias in sample 25; 17 samples remain unrun. Both are
criteria misses, not full acceptance. The failure is beyond the owner's 360-sample automatic correction
window; no further production patch or full restart was made. Evidence and isolated counterfactuals:
`docs/perf/extract-v16-fixed-hints-and-glass.md`. Sequential copies and a three-call concurrency cap are
prepared, with zero sequential model calls. Next: decide the follow-up for missing alias extraction and
measure whether sequential v16 hints resolve the conservative ending miss; no default change.
The counterpart check now also counts the counterpart's given name alone when no other known full name shares it
and it is not the persona's (ADR 0064 item 1), which is what blocked S1's resignation; not yet measured.
The owner then approved missing-alias correction, sequential verification and a fresh comparison capped at
three model calls. The v16 free-alias rule and closing check pass the unchanged independent glass-garden
probe 42/42 (no hints added); system-only wording had still missed the first name case 2/3. The new counterpart
path also needed a known-alias conflict guard: it had re-added a short name explicitly owned by another
character. Related tests pass 59/59; integrated offline replay keeps glass 42/42, closes the preserved S1
resignation 3/3, and blocks conflicting alias ownership 3/3. These replays are not new model or sequential
successes. The corrected full suite and sequential worker comparison are in progress; no default change or
Q5 completion. Evidence and the preserved runner migration-path error: `docs/perf/extract-v16-alias-reminder.md`.
Follow-up: that corrected suite passes 950 tests, but actual sequential S1 stopped at 88/240. It stored the
three intended name joins, then missed the move because the innkeeper's distinctive title alias was absent.
The v16 prompt now explicitly retains an evidenced distinctive title, without accepting a shared generic
title or promoting an unconfirmed identity claim. The unchanged original probe plus four separate controls
pass 54/54, including explicit employment termination despite continued friendship (3/3). Related tests
pass 59; a fresh full suite and sequential S1 are running. The new full comparison is prepared, not started.
That title candidate's suite passes 950 tests, but sequential S1 stops at 87/240: packed luggage and a stripped
bed are incorrectly marked as checkout on the eve of the move. A fingerprinted final completion check now
distinguishes preparation from a completed ending. The identical failed input passes 3/3 fresh calls; the
independent cases pass 54/54, related tests 60/60. The probe's resolver input was corrected to include valid
self-alias claims as production does; the earlier 54 replies still pass on regrading. That full sidecar suite
passes 951 tests; plugin tests 196, typecheck and build pass. Its sequential restart stops at 62 completed
jobs / 64 attempts: turn 62 has a trailing JSON comma twice. Audit also finds a teasing address wrongly
recorded as the speaker's own alias, making a correct full/given-name join ambiguous in stored state.
The next v16 prompt limits titles to explicitly introduced names containing a personal name, excludes
casual addresses, distinguishes the person named from the speaker, and asks for no trailing JSON comma.
Related tests pass 60; bounded model verification passes 69/69 (60 independent samples plus nine fresh
replies to the actual failed inputs; the three turn-62 replies check syntax only). Input 426,798 / output
54,939 tokens, no errors or retries. Fresh sequential S1 restarts from turn 0 under its new generation.
That candidate (`b3795df`) passes 951 full sidecar tests and 196 plugin tests/typecheck/build, but its worker
stops after 63/240 when a narrated bare age label (`영감`) makes an existing name ambiguous. Input
634,512 / output 69,971 tokens, no format errors or retries. Two further prompt-only candidates fail on
the preserved input after four and two calls. A v16-only guard now retains an exact bare person-label
alias as pending, preserving its raw reply and assertion. Its finite Korean/English set is fingerprinted
with the new prompt; even a nickname identical to a listed bare label remains pending. Named titles and
the `?description` reveal path still work. Scoped tests pass 48, including persistent worker/API readback
and a mutation that disables the guard. New model and sequential verification are in progress.
Paused by the owner before the next full run to extend the set with the forms of address role-play uses most
(아저씨, 언니, 오빠, 형, 누나, 아가씨, 도련님, 주인님, 꼬마, 사부, 대장, sir, my lady, young master, …): 60 → 107 exact
labels, a new generation, about 160 more system-prompt tokens; not yet measured (ADR 0064 item 2).
The first guard candidate misses the qualified title in all three independent repeats (57/60 total),
so the prompt now explicitly allows an introduced surname-and-title name and gives a synthetic positive
example. The new candidate passes 66 independent and 15 actual-input results: **82 attempts / 81 passes**,
input 592,225 / output 65,920 tokens, one trailing-comma failure recovered by one same-input retry.
Scoped tests pass 48; a fresh S1 backfill restarts at turn 0 (240 planned calls, input estimate 3,756,085).
The 1,440-call comparison still waits. All stopped copies are preserved; no parser, resolver, default or
Q5 gate changes. Details and limitations: `docs/perf/extract-v16-alias-reminder.md`.

The preserved `d870f33` sequential run stopped at 145 completed jobs / 146 attempts. Its first wrong
residence ending is turn 88, while settling into the new attic and comparing it with the former inn;
turn 144 only exposed the already-missing role. The owner approved a prompt correction together with
the 107-label set: match the listed role's place and counterpart to the arrangement actually ended,
and distinguish settling in from leaving. Explicit next-turn endings remain allowed; a proposed
previous-turn veto was withdrawn because a discarded ending need not be stated again. No pending-role
mechanism is added. The final v16 prompt is a new generation; v15 stays unchanged. Model verification,
sequential restart and the full comparison remain pending; the earlier passing replies do not verify
this candidate. Focused tests pass 65 and the full sidecar suite passes 975; validation and the bounded
next check are recorded in the same perf note.
The owner-approved bounded model check of `a1f4e81` then passes **12/12**: three fresh replies to the
preserved turn 88 retain the new residence, and three repeats each of explicit next-turn termination,
an older role restated before ending, and a former-home departure pass. Input **98,679** / output
**7,929** tokens; no errors or retries. This is fixed-input model output and production postprocessing,
not a fresh sequential worker run. The owner then approved a new S1 sequential copy under that same
generation. It stops at **turn 88 after 89/240 calls** (0-based turns 0–88), with **0 format errors or
retries**: the model again ends the new residence using a comparison with the former home. The worker
stores the negative, and a fresh read-only connection confirms that the residence is absent. The new
rule is present in both prompt blocks; the target/context match the bounded case, but sequentially
rebuilt hints differ. Thus the bounded 12/12 does not establish sequential correctness. Input
**1,020,111** / output **90,301** tokens; **318.977 s** to the stop. Raw replies, the stopped database
archive and causal readback are preserved. No correction or paid restart follows this failure.
The requested zero-call comparison rules out a stale former-inn role or mismatched R1: both inputs
list the identical new residence as R1, and both role lists rebuild from their respective databases.
The surrounding hints differ; causal sensitivity is not established. A proposed confirmation-only
experiment freezes TARGET plus one role and reports wrong-ending rejection beside normal-ending
pending rates. After owner review, version 2 uses **14 unique inputs once each** (8 normal, 6 non-ending),
including both S1 turn-233 directions with the full/given-name mismatch. The historical 31 correct and
8 wrong observations collapse to 5 unique confirmation inputs; all sources are mapped, not counted as
39 new cases. Semantic mistakes are recorded without stopping; only technical errors, changed hashes
or budgets stop the probe. The owner then approved it; **all 14 calls completed at 19:45 KST** with
no technical errors or retries. Normal endings pass the frozen grader **8/8**, including both S1
turn-233 directions; normal-ending `no` and total pending rates are **0/8**. Non-endings yield **2/6 valid
no, 3/6 wrong accepts, 1/6 invalid quote** (turn 88 returns no with empty evidence). Both valid rejections
are authored controls; preserved non-endings alone yield 0/4 valid no and 3/4 wrong accepts. One correct
yes also quotes text that does not itself establish termination; the frozen matcher does not check
entailment. **The pilot bar is missed.** Input **15,588** / output **501** tokens, elapsed **8.545 s**;
the exit code is 2 after all cases, not an early technical stop. The unexecuted 21-call plan remains superseded.
Six preserved sequential runs supply observed call counts; the new pilot usage calibrates explicitly
projected per-240 token costs. Spec, results and evidence: `docs/proposals/ROLE-END-CONFIRMATION-EXPERIMENT.md`.
The owner proposed restoring the existing role-ending rules and recent CONTEXT while excluding other
hint registries. V3 was prepared with the same 14 ROLE/TARGET pairs and full preserved preceding two turns
(the detailed turn-73 continuity exceeds the old 1,000-character context prefix), then approved separately.
All **14 calls complete at 20:12 KST**: decision labels **14/14**, wrong accepts **0/6** (v2: 3/6), normal
acceptance **8/8** and normal pending **0/8**. Valid no remains **2/6** because four no replies have empty
evidence (88, 74, 99 and the authored former-home control). The frozen grader stays **10/14**; all cases
run before exit 2. Separate evidence review marks four accepted resignation quotes as uncertain about
completion timing. Input **49,165** / output **402**, elapsed **14.609 s**, no errors or retries; request,
source and paired ROLE/TARGET hashes verify. The bounded decision bar passes; the evidence contract does not.
An offline sentence-LATER replay blocks no additional located wrong ending, including turn 86; one v2
quote cannot be located exactly, and a declared synthetic control exposes false withholding. Keep the
original guard for primary scoring and separately grade quote support/weakness/uncertainty. V3 supports
the revised direction on this sample without establishing causality or sequential correctness.
After owner review, the experiment contract requires a valid TARGET quote for yes and makes the no
quote optional. A zero-call regrade preserves all yes outcomes: **v3 14/14, v2 11/14**; the four absent
no quotes are now allowed, while uncertain yes evidence remains separately recorded. The owner separately
approved the **17-call** follow-up: **17/17 pass at 20:36 KST**, new-story diversity **5/5** and previously
used glass regressions **12/12**. Normal acceptance **8/8**, normal pending **0/8**, wrong acceptance **0/9**;
all eight yes quotes are literal and support termination in the recorded review. Three optional no quotes
are absent. Input **14,440** / output **478**, elapsed **9.436 s**, no errors/retries; frozen prompt, requests,
source hashes and fresh artifact readback verify. This is a short synthetic probe, not a sequential verdict.
Next: decide ADR 0064/phase amendment and v16 worker adoption scope before a fresh sequential S1 check
at turn 88. A pending-role review flow remains unimplemented.
First-connection, full-comparison and live gates remain open; NMO-24 still blocks
NMO-7. No default or generation change follows from recording these results.
Implemented after the owner's handoff (ADR 0064 item 4): under `extract-v16` each listed ending that passes the
existing checks is confirmed by one more call with the measured v3 prompt (ending rules, the role, the two preceding
turns whole, the TARGET; no other hints). Only a yes quoting the TARGET ends the role; a no, an invalid answer, a
quote check failure or a failed call holds it as a pending row (`role ending not confirmed: …`) with the first reply
and every confirmation kept in the extraction's raw record; usage sums them, kept apart under `confirm`. A new
generation (the confirmation is in v16's fingerprint); `extract-v15` unchanged. A held normal ending keeps the role
current; a review item is not implemented and not an approved policy. Tests use stand-in models only. Next: the
owner's fresh sequential S1 from turn 0 under this generation, with turn 88's stored state read back.
The owner's review of `62f10d0` found a confirmation reply that was not valid JSON lost its text and usage, and
replies were cut at 4,000 characters; corrected (the client's `ReplyError` keeps what came back and the call's usage;
replies are kept whole), with tests through the real client and a fresh database read. No model call; the
confirmation request has no output-token limit (the experiment's 512 was its own envelope).
The owner's review of `17f3900` found an error status (HTTP 400 or above) whose body reports usage counted the
call but not its tokens; the client reads usage from such a body now (none stays "not reported"). Client-only: the
generation key is unchanged.
The owner-approved fresh sequential S1 on `4e76c70` completed all **240 jobs / 247 calls**
(240 extraction + 7 confirmation) in **1,036.248 s**, with no technical errors or retries.
The seven declared role scenes pass: turn 88's wrong cleaning-as-ending candidate is held pending,
its residence survives a fresh DB read, and normal ending gold closes **2/2 scenes (3/3 roles),
pending 0**. But final name joins pass **1/3**, so the run exits 1, an accuracy failure.
The joins existed initially: a wrong `백이안 → 곽 조합장` alias at turn 81 breaks one; the legitimate
`윤하람 → 람이` alias at turn 182 makes the other ambiguous under the existing resolver's
multiple-neighbour rule. Read-only per-scene counterfactuals confirm the triggers; no rows were
changed. Other misattributed aliases at 200/237 and an uncertain sponsorship ending at 227 need
review. Input **2,901,339** / output **257,567**, confirmation separately **32,527 / 242**;
provider counts and stored totals agree on fresh readback. Next: alias attribution and legitimate
multiple-alias resolution review, not another model run. First connection, full comparison and
live gates remain unrun; v15 stays default. Details and limits:
`docs/perf/extract-v16-alias-reminder.md` (fresh S1 with worker confirmation). The owner-authorized
81/182/200/227/237 excerpts, preserving original/stored directions and actual entity hints,
are in `fixtures/model/phase28/2026-10-03-s1-confirmation-review/` for independent review.
Claude's review of those excerpts and the owner's decisions (2026-10-03): turns 81 and 200 joined a known character
the turn never names; under extract-v16 a known name now stands in only for a `?` description or a character the turn
writes another way (ADR 0064 item 2; offline on the preserved rows: 81 and 200 pending, 182 valid, 237 not caught).
Turn 227 is a wrong ending (the quote ends the patron's office, not the patronage); the confirmation prompt gains one
paragraph (v4, ADR 0064 item 4). Both are a new extract-v16 generation. The owner-approved **32-call v4
re-measurement on `443a5c4` passes 30/32 but fails its acceptance bar** (23:56 KST): original fourteen 13/14, additional seventeen 17/17,
turn 227 0/1. The patronage still ends on a quote of imprisonment; one normal captain-to-navigator ending
is withheld. Wrong acceptance **1/16**, normal pending **1/16**; turn 88 remains no. Input **71,382** /
output **894**, **23.791 s**, errors/retries 0, estimated **$0.01035108** without cache discount.
Source/request/response/usage readback and production grading agree; related tests **78 passed**.
Quote quality is reported separately (yes: Supports 10, Weak 4, Uncertain 2). See
`docs/proposals/ROLE-END-CONFIRMATION-EXPERIMENT.md` (v4 results). **Stop before fresh sequential S1**:
Claude reviews the two preserved failures; no automatic prompt revision or additional paid run is approved.
An alias confirmation for names the turn allows (237) and the resolver's treatment of one person's two names (182, ADR 0012) are NMO-35:
outside Phase 28, before 0.3.0, the resolver last. The implementation used no model calls; the subsequent
measurement above used 32.
Owner decision on that review (2026-10-03): **v4 withdrawn, v3 restored** (31/32 on the same inputs). The 227 class
(an arrangement ended on the counterpart's arrest, fall or loss of office) is a known, counted wrong ending that no
longer stops a run on its own (ADR 0064 item 4, PHASE-28 stop conditions). extract-v16 is still a new generation by
the alias rule. Next: a fresh sequential S1 from turn 0 on this head, with the owner's approval and budget.
Design review after v4 (Codex's recommendation; `docs/proposals/ROLE-END-REVIEW.md`): one model cannot be made exact on
endings, and a held ending only catches a disagreement. Owner decision, implemented (PHASE-28 Q7): the Inspector's
"Needs attention" lists every role ending applied in the last 30 turns (retract to keep the role) and every held one
(restore to end it at its turn), with existing repair kinds, no migration, no model call. Whether PHASE-28's
zero-wrong-ending condition becomes a counted ceiling is still the owner's to decide.
Owner decisions the same evening: the stop condition is now a ceiling (at most one wrong automatic role ending per
run, each counted; a new kind still stops, PHASE-28). And S1 turn 182 is fixed for extract-v16: a part checked apart
no longer makes its full name ambiguous (ADR 0012 amendment), so 윤하람 / 하람 / 람이 are one person and 237's wrong
alias leaves only 람이 ambiguous; extract-v15 resolves as before. Accepted cost: one wrong alias beside a full name's
part now joins. The next fresh S1 is the owner's (run by Codex) with an identity gate of 3/3.
Codex's S1 on `c0b0a5b` (2026-10-04, `docs/perf/extract-v16-c0b0a5b-sequential.md`) stopped at turn 233 (a
resignation called `planned`, its reverse left out) with names 2/3 (turn 200's `윤하람 → 도도`, NMO-35); its retry
stopped at turn 117 on the experiment's 4,096-token output cap. Owner decisions (2026-10-04): an ending marked planned,
and the reverse of an ending, are asked of the confirmation and held for the owner on a yes, never applied (PHASE-28
Q7 amendment, ADR 0064 item 4); the next S1's experimental output cap is **8,192** tokens per main call (production
sends none), recorded as a changed condition. More confirmation calls than the earlier 32-call ceiling assumed.
The S1 on `4cc7ddd` (generation `extract-ba2d952e57b5e468cef813c6e6f52273`, 8,192-token cap,
`docs/perf/extract-v16-4cc7ddd-sequential.md`) is **incomplete**: it stopped at turn 62 after 62/240 jobs and 63 calls
(701,043 input / 65,299 output, about $0.124 uncached) on a reply with a trailing comma (`"hidden_from": [],` before
`}`); 0–61 had eight correct aliases, no role ending, names 3/3 at 61. The same comma at the same place broke turn 62 in
every earlier run that reached that state, a same-input retry included, so the worker's retry could never pass it. A reply is now parsed without a comma that ends a list or an object, outside
strings, and only after the strict parse failed (`llm.without_trailing_commas`): replaying 1,329 preserved replies,
1,323 parse exactly as before, the five turn-62 replies now parse, and a reply cut by the output cap still fails. No
prompt or fingerprint changes, so no generation key changes (`extract-v15`'s included); the raw reply is kept as it came.
The owner's fresh S1 on that fix (`8fe66d1`, same generation and envelope, `docs/perf/extract-v16-8fe66d1-sequential.md`)
completed 240/240 turns: the declared role scenes pass 7/7 (233's resignation applied in both directions, 88's wrong
ending held by a confirmation no), 6 endings applied, 1 held, 1 planned doubt dropped (158), no wrong ending, no false
join; but names 2/3 at 239, the turn-200 alias `윤하람 → 도도` recurring (NMO-35). 248 calls, 2,906,444 input /
255,349 output, about $0.509 uncached, 18 min 20 s. No reply needed the comma fix (turn 62's input differed).
Phase 29 step 2 (NMO-35; spec #256, approved 2026-10-04), on this branch: inside `extract-v16`, a free character alias
that would newly join two names is confirmed by one more call about those two names (ADR 0064 item 2 amendment); a
held alias is pending, joins nothing and is listed under Needs attention. A new `extract-v16` generation; `extract-v15`
unchanged. The fixed-input probe passed 60/60 ($0.023; `docs/perf/phase29-alias-confirmation-probe.md`). Owner decisions
the same day: a held alias in Needs attention carries the owner link (Q5 A, a plugin change), and under extract-v16 the
presence check reads a Hangul or Latin name only as a word of its own (no stored S1 row changes). The fresh S1 on the
new generation then passed (`9aa7c57`, `extract-b88669ca66664b77df6ac117d741ea8e`,
`docs/perf/extract-v16-9aa7c57-sequential.md`): 240/240 turns, **names 3/3, role scenes 7/7**, no wrong ending, no false
join; at turn 200 the main reply wrote `윤하람 → 도도` again and the alias confirmation held it (no); 250 calls, about
$0.509 uncached, 19 min. One development story only: S2, the independent probe, the 1,440-call comparison, first
connection, the 10k gate and the live runs remain.
Thirteen independent synthetic scenarios from the owner's diversity pack, through the worker on `9aa7c57` (live lane,
`docs/perf/phase29-diversity-smoke.md`): 12/13 pass the expectations fixed before the run; R04 fails by a naming error in
those expectations (the stored state is right, a post-hoc regrade passes); no wrong ending, no false join; $0.049.
Q5 (c) on S1 (`docs/perf/extract-v16-q5c-s1.md`): the fixed-input comparison (S1 × 3 on the v15 hints, two workers)
passes 21/21 declared role checks with names 3/3 in every run, no wrong ending, no false join ($1.54); it found that a
`?description` revealed by name was always held, fixed in `cd68657` (`extract-v16` now `extract-ccb3d153…`). The
first-connection lane (newest first) gets 4/7 and names 1/3 with no false join: no turn sees any earlier role or name,
so the corrections do not apply to a long chat NMOS sees for the first time ($0.47). Backfill, how an existing chat
re-extracts, is the passing sequential lane. A change to first-sight order is the owner's decision.
The Codex review of `bcce836` found four defects, fixed with regression tests and no model call: a quietly ended secret
role was stored public (an ending now keeps the role's knowledge scope); a free negative written under a joined alias
skipped the numbered ending and its confirmation (now dropped by party: name, persona, joined aliases); a held alias's
repeat in other case stayed valid; the comparison tool failed on a checkout without confirmations. `extract-v16` is now
`extract-409d69e00030e6052c6125fa4520d5db` (`extract-v15` unchanged); the measurements above were on earlier v16 keys.
On that generation (`6e4ca05`, `docs/perf/extract-v16-6e4ca05-sequential.md`): replaying the `9aa7c57` run's replies changes
none of its 240 turns (zero calls), and a fresh sequential S1 passes again: names 3/3, roles 7/7, no wrong ending, no
false join ($0.51).

**Phase 29 — Whose name is it: approved 2026-10-04, complete (owner, 2026-10-07); step 2
merged, inside `extract-v16` in #251 (above).** Spec `docs/phases/PHASE-29.md` (NMO-35 under AGE-24). Phase 28's S1 runs fail the
identity gate on one alias class left after ADR 0064 item 2: both names in the TARGET, the alias given to the wrong
person (turn 200 `윤하람 → 도도` in three runs, turn 237 `람이 → 도도`). Approved answers: one confirmation call per free
character alias that would newly join two names (not NAME PAIRS, not the persona's, not a `?description` revealed by
name), on the two names (NAME_A with its already joined names), the two preceding turns and the TARGET; a quoted yes keeps it, anything else holds it as a pending row with its record; held aliases listed
under Needs attention with the owner link; a new `extract-v16` generation, `extract-v15` unchanged. Measured by a 60-call
fixed-input probe (bar: measured wrong 6/6 held, authored negatives 12/12 held, correct free aliases 9/9 kept, authored
positives ≥ 11/12), then one fresh sequential S1 (names 3/3, roles 7/7), each after its estimate is approved. **High
risk (AGENTS.md §14)**: identity and provenance, knowledge boundaries through an alias, extraction generations.

**Phase 30 — A chat seen for the first time is extracted in story order: approved 2026-10-04, complete (#260;
owner, 2026-10-07).** Spec `docs/phases/PHASE-30.md` (NMO-36 under AGE-24; a correction
found by measurement, not a roadmap stage). A first sight extracted its window newest first, so every turn's lists were
empty and `extract-v16`'s corrections never applied to a long chat connected for the first time (#251,
`docs/perf/extract-v16-q5c-s1.md`: roles 4/7, names 1/3; story order 7/7, 3/3). Approved answers: the window oldest
first (`FIRST_PRIORITY`), a live turn behind its chat's pending window, a dead job holding nothing, each turn extracted
once; every generation, no prompt, key, setting or migration change (ADR 0065, D74; `tests/test_first_sight_order.py`).
Measured (b) on `1388ea2`: S1 first connection 7/7 and 3/3, no false join, $0.51 (`docs/perf/phase30-first-s1.md`; one
wrong timing outside the declared scenes, the 227 class). Next: the owner's merge decision (step 4). **High risk (AGENTS.md §14)**: extraction order and generations, current versus historical role state,
identity and provenance.

**Phase 32 — Memory on a time axis: approved 2026-10-05 as an exception to R7; in `0.4.0` with the panel (owner,
2026-10-08).** Spec `docs/phases/PHASE-32.md` (AGE-39; not a roadmap stage, pulled in by name as Phase 23 was). The browser
Inspector's character page draws that character's facts, relationships from them and threads as bars over turns, and
their events as dots, and the conversation page gets one line per character. Owner amendments: Q2 brings the panel in too (step 3,
high risk: a plugin change to its sanitizer, behind a flag), Q3 adds the mockup's detail column (a short inline script
in the browser), and Q7 sets the recent window to 25 turns. Step 2 done (the browser Inspector, sidecar only: `timeline.py`, `tests/test_inspector_timeline.py`; the panel's bytes
checked identical to `main`'s). Step 3 (the panel, **high risk**: the plugin's sanitizer) done after the owner's try and design review (2026-10-06 and
2026-10-07, the spec's two amendment sections), in review on a draft PR stacked on #266. Step 4: the timings at 10,000 messages measured (criterion 7 met,
`docs/perf/inspector-timeline.md`); the owner's look open.

**No other phase is current.** Phase 23's final owner check passed on Windows and Mac (2026-10-02); the small
dashboard Refresh follow-up is recorded below. Stage 7 part 2 is Phase 34 (complete 2026-10-08); Stage 8 is not
authorized (after 1.0, R7).

**Phase 27 — The excerpt lands on the answer (`packet-v11`): approved, measured and complete 2026-10-02, not
released.** Spec `docs/phases/PHASE-27.md` (AGE-31 under AGE-24; a correction found by measurement, not a roadmap
stage, run beside Phase 23, then current, as Phases 24 and 25 were; the owner's order: before 0.3.0, AGE-7).
From the diagnosis of draft PR #241: the request often retrieves the
message that holds the answer and excerpts another part of it. Two rules in a new packet policy: a message found by a
word route and by vectors excerpts within its vector chunk, and a why or contents question grows its excerpt by
characters (320) instead of four sentences; the prototype's one-case rules and passage embeddings stay out. The
review of #242 measured the other suspected cause, the embedding chunk cap: the M0 main packets are the same under a
cap of 24. Step 1 the spec (#243). Step 2 the implementation behind `NMOS_PACKET_POLICY` (#245; ADR 0063, D72; twelve
deterministic cases; the tie-break anchor as the recorded recall option `excerpt_anchor`), measured by the owner on
#245's head with both anchors (#246, `docs/perf/answer-span.md`: twelve sets, three runs each; the M0 main scores the
same in every run, a few other sets varying by one case within the bound):
the M0 main cases that need memory with vectors `packet-v10` 16/23, `packet-v11` with today's anchor 18/23, with the
question's keywords 19/23 (without vectors 14 → 15 → 16); forbidden phrases over the twelve sets 93 → 96 → 87; no set
worse by more than one case; no set's median packet size larger by more than 0.11 % (main, within the 5 % bound),
sample 2's smaller (−14.88 % with vectors, −6.96 % without).
Step 3 (the owner's two decisions, 2026-10-02): **Q1b, the keywords anchor** (today's anchor met a stop condition,
the forbidden rise); **Q5's size bound one-sided** (smaller packets allowed: the rules bound excerpts below
`excerpt_chars` by construction, and the case and forbidden criteria caught no loss); **`packet-v11` the default**,
`packet-v10` kept as `NMOS_PACKET_POLICY=packet-v10`. Every acceptance criterion met: the latency one by
`tools/bench_story.py 10000` (three rounds a side: p50 218.9 ms under `packet-v10` against 211.5 under `packet-v11`,
the rounds overlapping). The owner's live run that followed, and the Phase 28 it led to, are above.
**High risk (AGENTS.md §14)**: memory selection (what text an excerpt shows; pinned by `test_packet_v11.py`,
`test_packet_v10.py`, `test_memory_eval.py`; recorded requests replay as they were) and K39 (the cue growth within
320 characters; noted there).

**Phase 22 — A re-extraction that keeps what it found: approved and complete 2026-10-01, not released.** Spec `docs/phases/PHASE-22.md`
(AGE-25 under AGE-24, an urgent correction found by measurement): "Extract all history" asks a small reveal check
instead of extracting again a turn extracted before an earlier turn's secret (K29), and a narrated fact a
re-extraction of the same generation dropped is listed in "Needs attention" with a Restore repair (`fact_restore`).
The owner chose the direction (Q1) and accepted every proposed answer (Q2–Q8), among them one row per dropped fact
with its own Restore and the same generation only in the panel. Step 1 (the spec) done. Step 2 (ADR 0057, D66,
migration 0028): "Extract all history" queues a reveal check (kind `reveal`) for each turn extracted before an earlier
turn's secret and keeps its extraction; a check lists the turn's OPEN SECRETS and answers `secrets` only, and its
`learned` rows are served while the extraction it checked serves the turn; the chat's coverage counts checks. No
plugin change. Amended after a post-merge review (ADR 0057 amendment 1): a check is asked again when it listed a secret
an earlier turn found out (either finishing order), and a turn's latest check is served, not its generation's latest
activation (replays unchanged by an activation). Step 3 (ADR 0044 amendment 3): a narrated fact a re-extraction of
the same generation dropped (matched one to one with the new rows; held nowhere else in memory) is listed in "Needs
attention" with **Restore**, counted on the panel's chat card and by `GET …/dropped`; `fact_restore` adds it back as
the owner's version at its turn while the turn reads the same, and applies to the story's row when the turn states it
again. A new plugin build. Step 4 (`docs/perf/reextract-loss.md`, `tools/reextract_loss.py`): listed now, 31 on the
M0 main chat (AGE-25's occupation among them), 24 and 95 on the bench's other chats, 0 on the restored production copy
(its re-extractions were under generations no longer serving; the spec's 106 counted those) and 66 on that copy
re-extracted with `extract-v14`; on the damaged M0 copy the occupation restored passes AGE-25's case and Undo fails it
again. The paid run (the owner's OK for 68 calls, `gemma4:31b`): no extraction discarded, 324k input and 1.5k output
tokens against the press's 727k and 85k, M0 main 36/40 (as before the press, the damaged copy 35/40), AGE-25's case
passed; the checks found every reveal the press found of the secrets both read the same way but one, which reads as
the press's false positive (a plan carried out, not found out): that criterion missed as written, and the owner
accepted it (2026-10-01). Keeping a re-extraction's dropped facts automatically (the owner's option 3): not now (owner,
2026-10-01; K29 no longer re-extracts and Restore is there). Phase 22 complete. Latency at 10,000 messages unchanged (fact read p50 105.2 → 105.9 ms). High risk (AGENTS.md §14): stored data,
re-extraction and owner repairs.

**Phase 21 — "At first": how it started, when the message asks: approved and complete 2026-10-01, not released.** Spec
`docs/phases/PHASE-21.md` (AGE-26 under AGE-24, a correction found by measurement): a message with a first cue (처음,
최초, 예전, 원래, "at first", …) gets the oldest of several similar events and a standing fact's earlier versions that
the chat window no longer holds. The owner approved every proposed answer (Q1–Q6) and asked that a model call
classifying the message be reviewed later, outside this phase. Step 1 (the spec) done. Step 2 (ADR 0056, D67): the cue
(`facts.FIRST_CUE`), events mentioned first and then oldest with no lexical bar for `minor` ones, equal scores to the
older fact, a standing fact in the window kept when an earlier version starts before it; recorded as `first_cue`, off
in a replay of an older trace. Ordered by whether an event is mentioned, not by the mention's score (which carries a
secret's or the persona's bonus): the M0 main case passes only so (replays: 6/10 → 7/10). After review, an earlier
version counts only when the prompt does not hold it (a canon statement whose key the prompt held does not) and every
such version has the current one's knowledge marks (K42): the `extract-v14` copy's first-cue probes 6/8 → 7/8, the
eighth's first version is the persona card the prompt holds. No migration, no plugin build. K42, found in that
review (earlier versions printed under the current version's knowledge marks, since `packet-v5`), fixed at the owner's
request (ADR 0038 amendment 1, recorded as `history_marks`): no case of any set changes. Step 3
(`docs/perf/first-cue.md`): every criterion met — M0 main 6 → 7 of the 10 cases that need memory, the restored copies'
first-cue probes 5/5 and 6 → 7 of 8, the synthetic 25-case sets unchanged (23, 24), no new forbidden phrase; retrieve
p50 at 10,000 messages +1.9 ms without the cue and +1.2 ms with it, within the rounds' spread. Phase 21 complete. High
risk (AGENTS.md §14): memory selection.

**Phase 24 — A name as the story says it: approved and complete 2026-10-01, not released.** Spec
`docs/phases/PHASE-24.md` (AGE-28 under AGE-24, a correction found by measurement): a character's three-syllable
Korean name is also mentioned by its given name, and a Hangul word by a character held under a romanized name, on a
fixed spelling key; wherever a message is matched against names, behind the recorded option `name_variants`. Step 1
(the spec) done. Step 2 (ADR 0058, D68): `variants.py` gives each request one mapping of the other names its characters
go by, used by fact selection (a mention and a secret's holder addressed), threads, the scene's cast and its names; a
name only knowledge marks hold counts too, so a secret kept from a character addressed by a variant stays private;
`<Cast>` puts the characters the message names first (a given name in the previous reply had pushed the one asked
about out of its four groups); recorded as `name_variants`, older traces replay without it; no migration, no plugin
build. High risk (AGENTS.md §14): memory selection. Step 3 (`docs/perf/name-variants.md`, three runs of every set):
the synthetic first-cue cases 5 → 8 of 15, the restored copies' Hangul probes for romanized characters 8 → 10 of 24
and 0 → 2 of 6, every other set unchanged, no new forbidden phrase; retrieve p50 at 10,000 messages −0.6 ms, +2.5 ms
with every question naming a character, within the rounds' spread. Phase 24 complete. K32 measured and left out.

**Phase 25 — `extract-v15`: a role between two people, its own fact: approved and complete 2026-10-01, not
released.** Spec `docs/phases/PHASE-25.md` (AGE-27 under AGE-24): a new predicate `role_toward` (tenant of, employer of,
teacher of…; one current value per direction) next to a pair's relationship, read as a standing fact; one extractor
generation that replaces the unreleased `extract-v14` before `0.3.0`. Step 1 (the spec) done. Step 2 (ADR 0059, D69):
`extract-v15` implemented on its branch (`role_toward` in the registry, `relationship` narrowed to personal ties, the
prompt's line on a place and a role with a synthetic example; `role_toward` in `facts.STANDING` and
`canonfacts.PREDICATES`; the Inspector's pair view has a Role column), merged with step 3 (#232).
Step 3 (`docs/perf/extract-v15.md`, owner OK 2026-10-01; 449 calls, 3.90M input and 0.57M output tokens, the output
43 % above the estimate, owner accepted): every criterion met — the AGE-27 role in 3 of 3 runs; sampled turns 116 ledger facts
(lowest `extract-v14` run 113), `relationship` rows at the bar; the M0 chats +1 case on the main chat, sample 2 equal,
the AGE-27 case passing with vectors off. High risk (AGENTS.md §14): stored data (a new generation) and memory
selection (a new standing predicate). Per call `extract-v15` reads about 3.5 % more input and writes 5.5 % more
output than `extract-v14` on the same turns. Phase 25 complete. Next, outside the phase: the owner deploys `:edge`,
rebuilds production with `extract-v15` and dumps it; Stage 6's repair-survival check on that dump; AGE-23; `0.3.0`.

**Phase 26 — A repair whose item is gone suggests where it belongs now: approved and stopped 2026-10-01, nothing
merged.** Spec `docs/phases/PHASE-26.md` (Stage 6, AGE-23; an exception to R7 granted by the owner). Step 2 (PR #238,
closed, branch kept) was measured on the `extract-v15` production copy: 40 of the owner's 68 repairs apply, none missed
where its item is still quoted; the owner read all 18 repairs with candidates and found every item gone for good, none
come back reworded. The owner stopped the phase; Stage 6's done criterion is reworded ("or, when the generation no
longer states its item, is listed under Needs attention") and met: **Stage 6 complete** (`docs/ROADMAP-1.0.md`).
The review's measure of re-extraction drift (same generation 74 % of facts again, `extract-v14` → `extract-v15` 61 %)
is on AGE-30. Next: `0.3.0` (AGE-7) with the owner's OK for the tag.

**Under AGE-24, not a phase (2026-10-02): vectors that arrive in time, and the chunk cap a setting (ADR 0061, D70;
ADR 0062, D71; K34, K13).** The four sub-issues of AGE-24 are done (Phases 21, 22, 24, 25); its criterion (the M0
main cases that need memory at 8 of 10 or better, measured live by the owner's bench harness) stood at 7 of 10 in
replays with vectors off, and live requests lost what vectors add (one or two such cases per M0 run, and the AGE-27
excerpt) when the query's embedding missed its 300 ms (70 % of production recalls on the proxy path, K34). Three
changes, none to the ranking, the budget or the recorded options: (1) the query's embedding call runs on its own thread
while lexical recall, the facts, threads, cast and summaries are read, and the request waits for it at most
`embed_timeout_ms` after those reads, so no request waits longer for the embedding and the embedder has the reads'
time too (one that now has vectors pays the search and a fuller packet, as any request with vectors did); (2) a sync
whose bodies carry the chat's newest user message starts that text's embedding at once, and the retrieve that follows
(the plugin's query is that text) takes it, so the embedder has the sync's time as well and such a request waits for
nothing — the entry is the projection's and the embedder object's it was asked of, so a settings save in between
leaves it unused (the first draft keyed it by `id()`, which a rebuilt embedder can reuse: Codex on #242 reproduced a
stale vector that way); (3) the chunk cap is a setting, `NMOS_EMBED_MAX_CHUNKS`, part of the projection key, default
8 as before. The first draft raised the default to 24 on the belief that the cap cut the owner's ≈10,000-character
replies in half; measured on the M0 v2 main chat's evaluation copy (Codex, on #242) its 147 messages normalize to at
most 5,481 characters (15,621 raw), no span changes between 8 and 24, and a copy re-embedded under 24 compiled the
same 40 packets (16/23 needing memory, 32/40 in all) — so the default stays, the key is the release before's, and
nothing re-embeds on upgrade. Deterministic cases in `test_query_embedding.py`, `test_prefetch.py`, `test_vectors.py`,
`test_long_messages.py`. Measured (`docs/perf/query-embedding.md`): at 10,000 messages a 400 ms stub embedder gave
`main` 0 of 15 requests with vectors at 644 ms p50 and this branch 15 of 15 at 534 ms; on the owner's host against the
real Ollama (40 questions × 3 rounds a side, the sidecar's sync → retrieve path) the median went 226.83 → 163.52 ms
on production's direct path (1,000 ms timeout) and 322.93 → 176.88 ms on the former proxy path (300 ms), every request
took its sync's embedding (120 of 120), and no request fell back on either side — production reaches Ollama directly
now, so K34's 70 % is the proxy path's history, not a figure this run can show shrinking. **High risk (AGENTS.md
§14)**: memory selection (vector candidates reach the fusion where the embedding used to miss its timeout; the
ranking, the bars and the budget are unchanged), projection provenance and isolation (the default projection's key is
unchanged, pinned by `test_long_messages.py`; a raised cap is its own projection, which embeds by the cap its spec
records; a query searches the active projection's vectors only, pinned by `test_generations.py`; a prefetched
embedding is given only to the projection and embedder object it was asked of, `test_prefetch.py`), and fail-open
(`test_query_embedding.py`, `test_vectors.py`: a slow or failed embedder leaves the request lexical, with the reason in
the trace). Replays of recorded requests (an evaluation gives the embedding 5,000 ms) do not show (1)–(2), and the
10,000-message bench chat does not show the real chats; the owner's live bench harness (`~/nmos-eval/three-bench`, the
NMOS lane, the embedder as in production) is where AGE-24's criterion is measured. Phase 27 and the live run on
`e13dee7` that followed are complete: the real-chat target met, the combined no-regression gate not; Phase 28 above
corrects the two state defects it found.

**Phase 23 — NMOS without Docker: approved 2026-10-01, complete 2026-10-02, not released.** Spec `docs/phases/PHASE-23.md`
(AGE-29; the owner pulled it in before 1.0, an exception to R7): a bundle for each PocketRisu portable target
(win-x64, macos-arm64, linux-x64, linux-arm64; Termux later) with a portable PostgreSQL 16, Python, the sidecar and the plugin;
Windows as a zip with `NMOS.exe` in the notification area, macOS as a menu-bar app signed ad hoc and allowed once
with Open Anyway. The spike (`spike/native-bundle`) ran on all four targets. Step 1 (the spec) done. Step 2
(`tools/native/`, `native.yml`): every download pinned by SHA-256 (`sources.json`), the sidecar's packages by
`uv.lock`'s hashes, the Linux libraries a bundle carries by their Ubuntu package versions in a digest-pinned build
image; the launcher refuses a second launcher on the same data, data written by a newer NMOS, and a port in use,
and keeps the data its owner's only (on Windows by ACL). On each target, from a folder named "한글 폴더": first start,
Korean `pg_trgm`, stop, restart and the three refusals; the sidecar suite (783) passes against the bundle's
PostgreSQL on linux-x64, macos-arm64 and win-x64. High risk (AGENTS.md §14): the bundle's stored data. Step 3
(Windows): `NMOS.exe` with the plugin's icon starts a notification-area tray (status, copy the sidecar URL, the plugin
and log folders, start at login through the user's Run key, quit); a failed or interrupted start leaves nothing
running; checked on CI from a Korean folder, a sign-in included by starting the Run entry's command. The Windows
suite's one intermittent failure was the sidecar's clock (fixed in #228: canon facts follow the database's clock).
Step 4 (macOS): `NMOS.app`, a menu-bar item, in a `.dmg`, every binary in it signed ad hoc; data in
`~/Library/Application Support/NMOS/` (App Translocation; the owner's Q3/Q9 exception); checked on CI from the `.dmg`,
sealed while running. Merged after #233 (story facts read up to a request's message follow the request's
transaction start, not the sidecar's clock: the Windows-only replay failures, 9 of 40 before, 0 of 40 after). Step 5:
`/dashboard`, the Inspector's first page with the version and recent job errors added, opened from the tray and the
menu bar. Step 6: `release.yml` builds the four bundles through `native.yml` with the tag's version and attaches them
after their checks; the smoke adds an update (data of the version before starts and migrates, nothing lost, on another
database port: the launcher now passes `NMOS_DB_PORT` at every start, which a changed port needed); README "Without
Docker" and the Korean guide (the shared `.env.example` needs `NMOS_DB_PORT=54390`; updates keep `.env` too);
ADR 0060; `ARCHITECTURE.md` §6. The owner's Windows and macOS checks (2026-10-02, AGE-29): memory injection works,
PostgreSQL shuts down, and data remains after restarting (owner reports; the OS/host versions and bundle builds
were not supplied). The requested small follow-up adds a **Refresh / 새로고침** button to the standalone dashboard's
first page: a read-only GET keeps its token and language and reads the status again. The owner explicitly confirmed
the Mac browser-download / Open Anyway path without Terminal too. The last owner-check boundary is met; Phase 23
is complete, its acceptance criteria checked against `native.yml` run 36855596213 (a second `NMOS.exe` or app's
notice, the worker checked stopped after a quit, and a real sign-out and in are not run in CI: owner accepted).
Bundles ship with the next tagged release; no tag is authorized by these checks.
Refresh follow-up verified locally: the dashboard test submits the rendered GET form, keeps auth and language,
and reads a job's changed status; the embedded panel has no added form. The full sidecar suite passes (898 tests),
`git diff --check` passes, and the diff-scoped self-review found no remaining issue. The native bundles were not
rebuilt for this UI-only follow-up; the owner's checks above concern the bundles they already ran.

**0.3.0 preparation (2026-10-03, superseded by the release below):** the [release preparation](releases/0.3.0-preparation.md)
was first drafted while the Phase 28 gate and the final extractor were still open; it is now the record of how the
release was checked.

**Release `v0.3.0` (2026-10-05), the second milestone (`docs/ROADMAP-1.0.md`), at the owner's request.** Stage 6
(verification and repair) complete, with the recall and extraction work since `v0.2.0` (Phase 14 step 6, Phases
15–31): extractor `extract-v16`, packet policy `packet-v12`, a 4,000-token default budget, first sight in story order,
bundles without Docker, NMOS Archive, the join preview and repairs that survive a new generation (`extract-v16`: 39/68
of the owner's repairs on the re-extracted production copy, `extract-v15` 40/68), model-call usage and `/dashboard`;
migrations 0027–0028. The gate: Phase 31's second reduced live run met every bar (`docs/perf/phase31-live-gate.md`).

**Release `v0.2.0` (2026-09-28), the first milestone (`docs/ROADMAP-1.0.md`), at the owner's request.** Stage 4
(knowledge and secrets, Phase 10) complete, with Stage 5 (Phases 11–12) and Stage 6 so far (Phase 13, Phase 14 steps
1–5) from `main`: secrets and memory modes, open business and causes, relationship pairs, summaries in `<Story>` and
`<Cast>`, owner repairs and the lock, canon sources, names and facts. Extractor `extract-v13`, normalizer `clean-v3`,
packet policy `packet-v8`, migrations 0021–0026. Phase 14 step 6 (canon facts measured, real-host smoke) followed on
`main`, then Phase 15 (complete 2026-09-29): `packet-v9` and a 4,000-token default budget (ADR 0049), M0 +6 cases
needing memory; 70 % of production recalls went without vectors (K34), now shown in the Status tab.

**Phase 20 — A name join shown before it is made: approved and complete 2026-10-01, not released.** Spec
`docs/phases/PHASE-20.md` (C7 of `docs/proposals/IDEA-SURVEY-2026-09-29.md`, Stage 6's remaining items): a preview
of what a join, a split or an undo changes in the chat's memory, a check that memory did not change since, and the
re-extraction of turns extracted while a join held. The owner accepted every proposed answer (Q1–Q10), among them
no side chosen per fact (Q5) and re-extraction of just the turns a join covered, on the owner's click (Q7); no
release. Step 1 (the spec) done. Step 2 (ADR 0055, D65): a preview of a join, a split and the undo of either
(`POST …/entity-links/preview`, `…/entity-links/{link}/remove/preview`, `…/repairs/preview`,
`…/repairs/{repair}/remove/preview`), the difference of two reads of the head, nothing written; the action answers
409 with a fresh preview when its `expect` fingerprint no longer matches. Step 3: after an
undo, `POST …/entity-links/{link}/reextract` discards the extractions of the turns extracted while the join held
(their hints list the two names as one) and queues just those turns; the undo's preview counts them. Step 4: the
panel shows the preview in place before a join, a split, or the undo of either (warnings first; a 409 shows the new
preview), and an undo of a join offers the re-extraction as a box, off by default. On an isolated PocketRisu v1.13.0
(stub models): a join previewed and made, then undone with its three covered turns re-extracted, none left joined.
A new plugin build. Step 5 (`docs/perf/join-preview.md`): on the restored copies each of the owner's seven joins,
undone and joined again, did exactly what its preview said (14 of 14); four change nothing, two replace a current fact;
125 turns would be re-extracted by their undos (the spec's 72 read only the active generation); a preview takes at most
35.4 ms on the 147-message chat. Phase 20 complete.

**Phase 19 — One extractor generation, `extract-v14`: approved 2026-09-30, complete 2026-10-01, not released.** Spec `docs/phases/PHASE-19.md`:
the changes queued for the next extractor generation (below) and a shorter context shipped together, so each chat's
re-extraction is paid once: each context message cut at 1,000 characters instead of 2,000 (measured before the spec:
17 % fewer input tokens, as many ledger facts found), the prompt's examples from the owner's chat replaced by
synthetic ones, and a turn extraction's assertion parked when its quote (12 characters or more) is not in the target
turn. Offline measurements first, then a paid evaluation from the implementation branch after the owner's OK for its
estimate; the implementation merges only when that evaluation meets the criteria. The owner accepted every proposed
answer (Q1–Q6); no release. Step 1 (the spec) done. Step 2 (`docs/perf/extract-v14.md`, no model call): the
evidence check would park 0.5 % (`deepseek`) and 5.0 % (`gemma`) of the evaluation copies' valid `extract-v13` rows,
55 of 66 quoting a context turn; six of them are placed in passed M0 v2 packets and answer none, and leaving them all
out loses one case (`gemma`, main chat, through a thread a misplaced `resolved` closed), which the owner accepted as
the criterion (at most one case per run); the shorter context repeats a pair's current value no more often. Step 3
(ADR 0054, D64): `extract-v14` implemented on its branch (context messages at 1,000 characters, synthetic examples, a
quote not in the target turn parks its row; the canon generation changes through the `addresses` description), with
`tools/eval_extract_sample.py` for step 4. Step 4 (`docs/perf/extract-v14.md`, 880 paid calls, about 7.9M input
and 2.9M output tokens): on sampled turns `extract-v14` found more ledger facts (mean 115 against 106–109) with 16 %
less input, the check parking 0.4–0.9 % of valid rows and no fact; re-extracted, `gemma4:31b` kept the M0 cases within
one per run and the synthetic cuts passed one more, but `deepseek-v4.1-flash` passed two fewer M0 cases on three runs
(K41), not through the check. The owner accepted `extract-v14` (2026-09-30). Step 5: README, the Korean guide and the
CHANGELOG say what an upgrade re-extracts and what a pending fact is. Phase 19 complete.

**Phase 17 — Model-call cost and fallback outcomes: approved 2026-09-29, complete 2026-09-30, not released.** Spec
`docs/phases/PHASE-17.md` (C4 and C5 of `docs/proposals/IDEA-SURVEY-2026-09-29.md`): the tokens each model call of
the worker used (extraction, summaries, canon reads; embeddings as input tokens), as the provider reports them and
never estimated, stored with the row they produced; totals per chat and generation in the Inspector and one line in
the Status tab, no money; the HUD tells "injected, lexical only" (K34) and "injected (reused)" apart and says what
background work produced. One migration. The owner accepted every proposed answer (Q1–Q7), and moved the embeddings'
usage from the job (pruned after 7 days) to each embedded chunk; no release. Step 2 (ADR 0051, D61, migration
0027): `ChatModel.complete_metered` and `Embedder.embed_metered` read the response's `usage`; each extraction, canon
read, summary and embedded chunk keeps its call's usage (NULL before the migration, `{"calls": 0}` without a call);
the archive carries it. Nothing is shown yet (step 3). The hosted check (Q7, `gemma4:31b-cloud` through Ollama, the owner's choice): three
calls recorded the input and output tokens of each response's `usage` exactly, and Ollama's own count of the same
prompts agreed (46/51, 50/86, 55/150); the provider names the model `gemma4:31b`. The local embedding check waits
for a model that is not production's request-path embedder. Step 3: `GET /v1/conversations/{id}/coverage?usage=true`
totals the chat's usage per generation (calls, calls reported, input / output / cached / reasoning tokens, results
from before recording), discarded results included; the HUD's polls leave it out. A "Model usage" section on the
Inspector's conversation page, and one line in the panel's "This chat" card. A new plugin build. Step 4: the HUD
says "· lexical only" when the recall's vectors fell back (K34) and "· reused" for a cached packet, in the injected
style; background work that added facts or summaries ends with "✓ facts +N · summaries +M" (the coverage view's new
`produced` counts, compared from when the work was first seen), else "✓ Processing done". On the isolated PocketRisu
v1.13.0 (stub models; the query embedding held past a 150 ms timeout): "✓ 기억 주입 (639자) · 어휘 검색만", on the
second reroll "… · 재사용 · 어휘 검색만", "✓ 사실 1개 추가" after a turn's extraction, and the Status-tab and Inspector
usage. A new plugin build. Step 5 (`docs/perf/model-usage.md`): recorded usage equals the provider's on a local
model too (an isolated CPU Ollama: `qwen2.5:0.5b`, cached input included, and `all-minilm` embeddings); request-path
latency at 10,000 messages unchanged (p50 301.6 → 301.1 ms); an evaluation copy at schema 0025 restores through
migration 0027 with usage "not recorded" and round-trips byte for byte. Phase 17 complete.

**Phase 18 — Recall by the words that matter: approved and complete 2026-09-30, not released.** Spec
`docs/phases/PHASE-18.md`: a keyword lexical route beside the whole-message one (ADR 0052, D15 amended, D62) and
`packet-v10` excerpts that grow from their best sentence (ADR 0053, D63; before, two sentences, a median of 69
characters at every budget). Step 2 done: lexical recall found a candidate for 30 % of evaluation queries. Step 3: the
keyword route (up to four words, each looked up alone, a word in more than 200 messages or half the chat dropped,
25 ms a word within the lexical budget; keyword-only excerpts that repeat a secret left out). Step 4: `packet-v10`,
the default, grows an excerpt by up to four sentences within its length; at 4,000 on M0 v2, +6 cases needing
memory without vectors and a median excerpt of 98 characters. Step 5: on 34 of the owner's recorded
requests (read-only, counts only) it placed 24 excerpts without vectors where `packet-v9` placed none, and no secret
or thread `packet-v9` would not; the isolated PocketRisu v1.13.0 injected a grown excerpt the keyword route found;
latency +11.9 ms p50 at 10,000 messages (+29 ms for a question of four common keywords alone, accepted); K39 (grown
excerpts carry replaced values) and K40 (a short keyword with a particle attached is not found) recorded
(`docs/perf/lexical-recall.md`).

**Phase 16 — Export and restore (Stage 6, part 3): approved and complete 2026-09-29, not released; the owner's iPhone check done 2026-10-01 (K38).** Spec
`docs/phases/PHASE-16.md`: an "NMOS Archive" (`.nmos.zip`: a manifest and one JSON Lines file per table) of the
whole install or chosen chats, with the ledger, canon, the owner's input, recorded requests and settings without
secrets, by default the model's work too (embeddings optional); restore into an install without those chats, same or
newer NMOS, never merged; export from the panel as well as a command, restore a command. Host evidence first (can the
plugin's frame save a file). The owner accepted every proposed answer; no release. Step 2 done (`docs/HOST-FACTS.md`
"Saving a file from the plugin frame", H21): on v1.13.0 the frame saves a Blob (Chromium and Firefox in that probe;
the owner's iPhone checked later, K38) and `nativeFetch` carries a 30 MB binary body whole on both routes; a link to the file breaks the panel, so
Export saves a Blob. Step 3 (ADR 0050, D60): the NMOS Archive and its export: `GET /v1/archive`, `python -m
nmos_sidecar.archive export`, and the panel's **Export this chat** (Inspector) and **Export everything** (Settings);
one read-only snapshot, the ledger, canon, the owner's input, recorded requests and generations always, settings
for the whole install, the model's work by default, embeddings when asked; any credential refuses the export. A new
plugin build; no migration. Step 4 (ADR 0050 amendment 1): `python -m nmos_sidecar.archive restore [--check]`: every
file checked first; refused for a newer archive or a conversation already here (never merged); the archive's schema
built in a scratch schema, rows loaded, later migrations applied, copied in with ids and timestamps kept (shared
sequenced ids moved past the install's own when taken, with the recorded requests' refs); a whole install restored
into a fresh one re-exports to the same bytes and replays the same; a Phase 13 archive restores as the upgrade would.
Step 5 (`docs/perf/archive.md`): on copies of the two measured chats (schema 0025, migrated on restore) every table
equal, every recorded request compiled the same, M0 and the secret gate identical, rebuilds equal; the production-sized
copy exports in 2.6 s (15.3 MB with embeddings, 2.1 MB without) and restores in 2.9 s; a real-host smoke of both
Export buttons on v1.13.0. On the owner's iPhone (2026-10-01) **Export everything** saved its file, and the host then
showed its own reload alert (K38).

**Phase 14 — Verification and Repair, part 2: canon sources (Stage 6): approved 2026-09-28, complete 2026-09-29.** Spec
`docs/phases/PHASE-14.md`: the character card, the lorebooks, the persona and the author's note as
immutable sources of each chat; names from canon; canon facts read by the extraction model as their own projection
(the message extractor unchanged), superseded by the story from the turn it says something new; contradictions in
"Needs attention"; a canon lock. Host evidence first, on the owner's PocketRisu v1.13.0. Export/restore is Phase 16 (Q0; renumbered 2026-09-29).
The owner accepted every proposed answer; no release. Step 2 done (`docs/HOST-FACTS.md` "Canon sources", H19,
`docs/perf/canon.md`): every canon source is readable on v1.13.0, the card only off the request path (reading it
clones the chat, 82–93 ms at 10,000 messages); sample 2's lorebook keys cover six given names (K31). Step 3 (ADR 0045,
D55, migration 0025): canon kept per chat as immutable revisions and manifests, a request recording its manifest
and the keys its prompt held (it replays with its own canon), uploads in the background, a "Canon" section in the
Inspector; a new plugin build. Step 4 (ADR 0046, D56): a lorebook entry's keys become aliases of the one
character they name (K31); on sample 2 with its canon the given-name probes find their fact 2 of 3 (0 before), M0
unchanged. Step 5 (ADR 0047, D57, migration 0026): a `canon` generation reads the card, the persona, the note and each
lorebook entry once a prompt held it; its facts are before turn 0 and the story supersedes them; a story that changes
who someone is or how two stand is listed in "Needs attention" with the owner's choices; `fact_lock` keeps a canon fact
or a correction current; a canon fact whose text the prompt held is not sent again; a new plugin build (the switch,
the lock button, macro-aware "held"). Step 6 (`docs/perf/canon.md`, "Evaluation"; ADR 0047 amendment 1): on both
measured chats with their canon, M0 and the secret gate unchanged case by case; canon took 12 and 66 model calls (26 on
production); only relationships are listed as conflicts with canon now (the owner's choice: the identities listed were
the same one in two languages, K37); latency with a 200-entry lorebook read whole +33.7 ms, accepted (K36); an upgrade
fixture from Phase 13 `main`; a real-host smoke on v1.13.0 passed and found an Inspector display bug (fixed).

**Owner request (2026-09-28), outside the Phase 14 steps: NMOS off for one chat** (ADR 0048, D58). The plugin arg
`disabled_chats` lists chats whose requests pass through untouched (nothing synced, uploaded or retrieved; what NMOS
keeps stays). Switched from the chat input's ☰ menu and a "This chat" card at the top of the panel's Status tab; the
panel also opens from the sidebar's ☰ menu. A new plugin build; no migration. Plugin tests pass; the real-host smoke
(the two menus, the arg surviving a reload and an update) is not yet run.

**Owner request (2026-09-28): a new icon.** NMOS's own SVG line icon (an N with a memory node, `src/icon.ts`) replaces
🧠 in the three menus and before "Recalling memory…" in the progress display. A new plugin build. Source reading and
a local DOMPurify check say the host keeps it (`docs/HOST-FACTS.md` "Plugin icons"); the real-host look is not yet
checked.

**Phase 13 — Verification and Repair, part 1 (Stage 6): complete (2026-09-28), not released.** Spec
`docs/phases/PHASE-13.md`: the owner repairs memory in the panel (close or reopen a thread, retract or correct a
fact, mark a secret found out, split two names), stored as owner input that survives rebuilds and new extractor
generations and finds its target by what it says; a "Needs attention" queue per chat. Canon sources are Phase 14
and export/restore Phase 15. The owner answered every question with the recommended answer; no release. Step 2 done
(`docs/perf/repair.md`): the owner confirmed NMOS's lists (50 of 59 open threads ended, 6 of 14 kept secrets found out,
2 never kept); on `main` all 40 M0 packets carry a thread the owner closed. Step 3 (ADR 0044, D54, migration 0024):
owner repairs as owner input, found by what their target says; threads closed or reopened and secrets found out or
kept, through the API, listed in the Inspector. Step 4: facts retracted or corrected, two names split (K8). Step 5:
the panel's repair buttons (bulk close, undo, splits on an entity page) and each chat's "Needs attention" list; the
plugin build changed. Step 6 (`docs/perf/repair.md`): with the owner's decisions made as repairs, no thread the
owner closed reaches a packet on either measured chat (113 lines in 40 packets and 45 in 17 before); M0 27 of 28
(one more) and 5 of 12, the second chat's 17 cases unchanged; the secret gate 6 of 6 with `<Story>` back in all six
scenes, judged by the owner's list (the owner's decision: words of a secret the character found out are told, not
forbidden); an upgrade from every fixture and a real-host smoke pass (a thread closed in the panel leaves the next
packet, undo brings it back). K8 and K23 are rewritten to what remains. One criterion is missed and the owner
accepted it: retrieve at 10,000 messages is +7.0 ms p50 over Phase 12 `main` with 100 fact repairs (the spec allows
+5; +1.7 with none, about +2 with the owner's own mix). A first run was +66 ms; the fact repairs' reads were fixed.

**Phase 12 — Narrative Engine, part 2 (Stage 5): complete (2026-09-28), not released.** Spec
`docs/phases/PHASE-12.md`: scene summaries of 8-turn windows and a story so far, as a rebuildable `summarize`
projection written by the extraction model; secrets left out and checked, no `<Story>` in narrator mode; a `<Cast>`
block of each scene character's state from facts; `packet-v8` with `<Story>` in at most 30% of the budget; new M0
cases whose answers lie outside the prompt window. The owner answered every question with the recommended answer;
no release is decided. Done: step 1 (spec); step 2, 12 owner-confirmed M0 cases whose answers lie outside the
prompt window, 2 of 12 on `main` (`docs/perf/m0-baseline.md`); step 3, the summary projection (ADR 0042, migration
0023), off by default and not yet in packets; step 4, secrets in the summary prompt and a read-time check
(`docs/perf/summaries.md`: `gemma4` 18/24, `deepseek` 24/24; `gemma4` wrote a secret twice, both held by the
read-time check); step 5, `packet-v8` with `<Story>` and `<Cast>` (ADR 0043), summaries on by default and the default
memory budget 2,000 (owner: the story did not fit 30 % of 800). M0 with `gemma4` extraction: 2 → 5 of the 12 new cases,
26 of 28 as before, nothing forbidden placed. Two faults found on the owner's chat and fixed: a finished goal in an
unrelated packet, and a secret stated after its summary (ADR 0042 amendment 2). The secret gate passes 6 of 6 with a
stricter check in front of the character a secret is kept from (amendment 3). Step 6: the Inspector shows each
summary's state and why one is not used, and a character's `<Cast>` state and open goals. Step 7: the deterministic
cases, an upgrade from Phase 11 `main` and a real-host smoke pass (`docs/perf/summaries.md`, "Acceptance"); two faults
found and fixed (ADR 0042 amendment 4: a long append left the story unwritten; a request's `<Story>` read cost about
180 ms at 10,000 messages, now about 10). One criterion is not met, and the owner accepted it: retrieve at 10,000
messages is +13.1 ms p50 over Phase 11 `main` with a summary for each of 624 windows (the spec allows +10). With
Phases 11 and 12, Stage 5 of the roadmap is done on `main`. The owner decided no release for now and chose Stage 6
next: Phase 13 is current (below).

**Phase 11 — Narrative Engine, part 1 (Stage 5): complete (2026-09-28), not released.** Spec
`docs/phases/PHASE-11.md`: the M0 evaluation on real chats (a restored backup, read-only), relationship history
per pair (K24), goal, question, threat and debt threads with a lifecycle, and explicit links, in one extractor
generation (`extract-v13`). The owner answered every question with the recommended answer; no release is decided.
Part 2 (summaries, character state) is Phase 12. Done: steps 1–3 (spec; M0 on a restored backup,
`docs/perf/m0-baseline.md`; relationship pairs, the persona's full name and `packet-v5`, ADR 0038, K24's direction
case closed). M0: 5 → 7 of 12; on the 28 cases the owner confirmed later, 13 → 15. Steps 4–5 (`extract-v13`,
ADR 0039, migration 0022; one pull request, since the prompt's OPEN THREADS need the read side): synthetic tier
`gemma4` 41/42, `deepseek` 42/42; M0 on the copy re-extracted with it 17 of 28, no category worse than the baseline
(`docs/perf/extract-v13.md`). The first 12 cases had stopped it on one wording; the owner then confirmed 28.
Step 6 (ADR 0040, `packet-v6`): stated causes in the packet and linked in the Inspector. M0's scoring now counts
answers the prompt's own last messages hold (`docs/perf/m0-baseline.md`): 23 → 26 of 28, and of the 9 cases that
need memory 5 → 7. Step 7: the Inspector's Relationships section per pair and threads by kind. Step 8: every
thread kind opened, ended, deleted and edited back in the memory evaluation (53 of 53), a real-host smoke on
PocketRisu v1.13.0, an upgrade from Phase 10 `main`, retrieve +1.2 to +4.7 ms p50 at 10k. One criterion is partly
met, and the owner accepted it: goals end (9 of 48 on the owner's chat) but 37 stay open (K23; closing a thread by
hand is Stage 6, `docs/perf/extract-v13.md`).

Outside the phase (found in the Phase 11 real-host smoke; owner decision 2026-09-28): `packet-v7`, the default, numbers
an excerpt's `turn` and a state item's `as_of_turn` by the turn of their message, as facts and threads are numbered
(ADR 0041, D51); earlier policies and their traces are unchanged. The compose files pass the packet policy empty, so a
compose install gets the sidecar's default (they had pinned `packet-v4`).

**Phase 10 — Knowledge and Secrets (Stage 4): complete (2026-09-27), not released (owner).** Spec
`docs/phases/PHASE-10.md` (every acceptance criterion met), ADRs 0033–0037, D43–D47, migration 0021. A secret is
what the story keeps from someone and ends when they find it out (`extract-v12`); what someone in the scene does
not know goes in a `<Private>` section with a rule; a chat can choose strict or a first-person narrator; the
Inspector shows a chat's secrets. Along the way, by the owner's requests: the default reserve 800, a Status-tab
notice with the budget that holds what was left out and `packet-v4` (ADR 0036), and the plugin build check (ADR
0037, K19). Evidence: `docs/perf/secrets-eval.md` — on the owner's real scenes, 48 replies of Opus 5.5 and Gemini
3.1 Pro with no leak, the holder remembering the secret as often as the pilot's best condition once a thread
ranking fault was fixed (ADR 0019 amendment 1). Released in `v0.2.0` (2026-09-28).

**Phase 9 — Accountable Packets: complete (2026-09-26), released in `v0.1.0-beta.19`.** The owner asked for
the work on a new branch and approved the merge after review. Spec `docs/phases/PHASE-9.md` (Track B, B6
narrowed to recording and budgeting what the packet holds), ADR 0027, D39, migration 0020. Every request
records a ledger of what its packet offered and held, with provenance. `packet-v1` keeps room for the
best excerpt. A recorded request replays as of its time (story position and knowledge time), and
`tools/replay_packets.py` compares policies offline. Echo reports what the next reply reused. Evidence:
`docs/perf/phase9-packets.md`, including a real-host smoke and an answer probe with two response models.
Every acceptance criterion is met. No phase is current.

**Phase 8 — Event Participants: complete (2026-09-24), released in `v0.1.0-beta.15`.** Spec
`docs/phases/PHASE-8.md` (Track B, B3 narrowed to typed participants of `event`, `goal`, `knows`,
`destroyed`), approved with the recommended answer to every question (Q1–Q5). Typed participants
(ADR 0021, D33), `extract-v8`, migration 0017, `resolve-v2`, Inspector "With" and "Takes part in".
Evidence: `docs/perf/phase8-extraction.md`. Every acceptance criterion met; the Phase 7 minor-event
scene "chores" (1/3 with `extract-v8`, no event extracted; ten more runs: v7 3/10, v8 4/10) was accepted
by the owner as not a regression. No phase is current. Next: the rest of Track B, B3, not authorized.

**Phase 7 — Promise Threads and Event Salience: complete (2026-09-24), released in
`v0.1.0-beta.14`.** Spec `docs/phases/PHASE-7.md` (Track B, B3 narrowed to promise threads and event salience),
approved with the recommended answer to every question (Q1–Q5). Promise threads (ADR 0019), event cap
and salience (ADR 0020), `extract-v7` with `fulfilled` and OPEN PROMISES, migration 0016, D32, Inspector
promises. Evidence: `docs/perf/phase7-extraction.md` (real-model tier, fact-read latency, real-host
smoke, upgrade from a `v0.1.0-beta.13` database).

**Phase 6 — Item Transitions and Conflicts: complete (2026-09-24), released in `v0.1.0-beta.13`.**
Spec `docs/phases/PHASE-6.md` (Track B, B2), approved 2026-09-24 with the recommended answer to every
question (Q1–Q5). One whereabouts per item (ADR 0016), `destroyed` with `extract-v6` and
`disputed="true"` (ADR 0017), D30, Inspector item timelines and conflicts. Every acceptance criterion
met: `docs/perf/phase6-extraction.md` (real-model tier, fact-read latency, real-host smoke, upgrade from
a `v0.1.0-beta.12` database).

**Phase 5 — Entity Identity and Semantic Assertions: complete (2026-09-24), released in
`v0.1.0-beta.12`.** Spec `docs/phases/PHASE-5.md`, ADRs 0012–0014 (0012/0013 amended by the owner after
the real-model tier), D26/D27, D7/D20 amended. Every acceptance criterion met: deterministic cases in
CI, the real-model tier on the release candidate and a real-host smoke (`docs/perf/phase5-extraction.md`),
latency (`docs/perf/scale.md`), a real upgrade from a `v0.1.0-beta.10` database. Next: Track B, B2
(transition verifier), not authorized yet.
Outside the phase (owner decision 2026-09-24, D28): an optional progress display on the chat screen,
released in `v0.1.0-beta.12`.
Outside the phase (owner-reported bug 2026-09-24, ADR 0023, D34, released in `v0.1.0-beta.16`): the persona's name as
the host reports it is the persona, so `{{user}}` and a named persona are one entity; the plugin
reads it with the host's "db" permission, asked at load (real-host check: `docs/HOST-FACTS.md`, "Persona
name"). Migration 0018, `resolve-v3`.
Outside the phase (owner report 2026-09-25, ADRs 0024 and 0025, D35 and D36, released in `v0.1.0-beta.17`): `extract-v9` labels an
event major by what it changes, in action or in words (admissions, speech-level and address changes, a relationship
allowed, an incident others must deal with), names a character shown without a name by a `?` description and links
it when a later turn reveals the name; the owner can join two names of a chat by hand in the panel (migration 0019,
`resolve-v4`). Evidence: `docs/perf/extract-v9.md`.
Outside the phase (owner request 2026-09-24, ADR 0022): Google Vertex AI service-account keys for the
extraction LLM, released in `v0.1.0-beta.15`. Mocked token exchange in CI; verified against real Vertex on
2026-09-26 with the owner's key (`google/gemini-3.8-flash`: connection test, extraction, recall; ADR 0022).
Amendment 1 (owner request 2026-10-04, unreleased): **Load key file** in the panel and a model list from Vertex's
publisher-model catalog. Mocked in CI; the catalog checked against real Vertex with the owner's key (global host, 14
chat models kept of 26); the picker checked in a real PocketRisu v1.13.0 (Chromium; HOST-FACTS); Safari/iPhone not
yet checked.
Outside the phase (owner report 2026-09-26, ADR 0026, D37, released in `v0.1.0-beta.19`): characters forgot settled things (a 반말 agreement
went back to 존댓말). Reproduced read-only on the owner's database: in a crowded scene the fact ranking was decided by
`known_by` lists, so trivia took the four facts a 600-token packet holds. Now how the cast stand with each other
(`relationship`, `feels_toward`) and major events come first among equal mentions, standing facts take the budget before
threads, and the trace and Inspector show how many facts fit. Read side only.
Outside the phase (owner decision 2026-09-26 on `docs/proposals/SPEECH-AND-ADDRESS.md`, recommended answers; ADR 0028,
D38, released in `v0.1.0-beta.19`): `extract-v10` adds `addresses`, how one character speaks to and calls another, per direction, only when
the story settles it (a slip is not recorded); it ranks with relationships. Evidence: `docs/perf/extract-v10.md`
(owner's model on the owner's chat: 18/18 settled turns, 0/3 on the slip, 0/12 routine; synthetic 21/21 on two models;
isolated real host).
Outside the phase (owner request 2026-09-25, released in `v0.1.0-beta.18`): the Status tab shows the exact text the last request
injected ("Show the injected memory"), held in the plugin's memory only. Real-host check on
`ghcr.io/pocketrisu/pocketrisu:latest` at 1280 px and 390 px; the text matched what the stub model received.

Outside the phase (owner decision 2026-09-27, unreleased): `extract-v11`, made before its milestone at the owner's
request. It carries the two queued audit items: the prompt says notes outside the story are not evidence (A-12;
an OOC note in a reply 0/3 → 3/3 ignored, the control kept 3/3) and the registry drops `Predicate.epistemic`
(A-14). Evidence: `docs/perf/extract-v11.md`. Memory-shaped markup still became a fact, because the normalizer
stripped the tag and kept the text; the owner then chose a normalizer generation (2026-09-27, unreleased):
`clean-v3` drops NMOS's own memory markup with its content (K27; `docs/perf/memory-poisoning.md`).

Outside the phase (owner decision on K26, 2026-09-26, ADR 0032, D42, unreleased): the default packet policy
is `packet-v2`, which estimates Korean at 1.2 tokens a character instead of 1.5, so more of the reserve is
used. Evidence: `docs/perf/token-estimate.md` (three tokenizers, a replay of the owner's recorded requests,
an answer probe with two response models).

**Phase 0 — complete (2026-09-22).** Phase 0A exit criteria and all Phase 0B acceptance criteria are met.

**Public beta `v0.1.0-beta.21` (2026-09-26), public repository and image.** The rest of the 2026-09-26
audit: deadline warnings in the plugin, a host check without a token (ADR 0030), the per-message extraction
window retired (ADR 0031), startup backfills committed step by step, one environment for sidecar and worker,
upgrade tests from beta.7/beta.16 databases, Vertex AI verified; no schema or generation change.
`v0.1.0-beta.20` (2026-09-26): Three fixes from the
2026-09-26 audit: a broken emoji no longer stops a chat's sync (A-01, ADR 0029), a reply quoting the
memory tag no longer turns memory off (A-02), and one bad job no longer stops the worker (A-04).
`v0.1.0-beta.19` (2026-09-26): Phase 9 (accountable
packets: packet ledger, `packet-v1`, echo, as-of replay), standing facts first (ADR 0026) and speech
level and forms of address (`extract-v10`, ADR 0028); migration 0020.
`v0.1.0-beta.18` (2026-09-25): The Status tab shows the
memory the last request injected (plugin only).
`v0.1.0-beta.17` (2026-09-25): `extract-v9` (salience by
what an event changes, unnamed characters and revealed names, ADR 0024) and owner entity links (ADR
0025); migration 0019.
`v0.1.0-beta.16` (2026-09-24): Bug fix: a named persona is
the persona (ADR 0023, above); migration 0018.
`v0.1.0-beta.15` (2026-09-24): Phase 8 (above), Google
Vertex AI keys for extraction (ADR 0022), an Inspector status-window example; migration 0017.
`v0.1.0-beta.14` (2026-09-24): Phase 7 (above); migration
0016. `v0.1.0-beta.13` (2026-09-24): Phase 6 (above) and O5
resolved: superseded vectors pruned (ADR 0015), full-manifest host observations compacted losslessly
(ADR 0018); migration 0015. `v0.1.0-beta.12` (2026-09-24): Phase 5 (above), `clean-v2`
normalizer (inline images no longer read as story), optional progress display (D28); migration 0014.
`v0.1.0-beta.11` (2026-09-24): Phase 5 step 1: a new LLM
model re-extracts only each chat's recent window and older turns keep the previous model's facts (ADR
0014, D20 amended); fact and state reads no longer stall for seconds after an edit, reroll or swipe in a
long chat. No schema change. `v0.1.0-beta.10` (2026-09-23): Track A stabilization:
verified append fast path and incremental plugin manifest (ADR 0010, migration 0013), default request
deadline 3 s after a real-host check at 5k/10k/15k messages (D24), one current holder per item (ADR
0011, D25), broad lexical queries stopped at 200 matches, and a deterministic memory evaluation
(`docs/perf/eval-baseline.md`). Evidence: `docs/perf/scale.md`. `v0.1.0-beta.9` (2026-09-23): the owner can delete a
conversation from the panel's Inspector, raw messages included (ADR 0009, D23, invariant 1 amended;
migration 0012). Evidence: `docs/perf/scale.md` (delete timings, sync A/B), real-UI host check in
ADR 0009. `v0.1.0-beta.8` (2026-09-23): facts are extracted per turn
(user message + reply) with turn-counted backfill, and each chat has "extract all history" and
"rebuild memory" in the Inspector (ADR 0008, D7/D17 revised, D22; migration 0011). Evidence:
`docs/perf/turn-extraction.md` (model comparison, real-UI host check), `docs/perf/scale.md` re-check.
`v0.1.0-beta.7` (2026-09-23): main-generation gating no
longer assumes a preset layout (ADR 0001 amendment 2): presets that add instructions after the user's
turn got no memory in beta.6 and earlier. `v0.1.0-beta.6` (2026-09-23): the Inspector opens inside
the NMOS panel (Status | Inspector | Settings tabs): PocketRisu sandboxes plugins without
`allow-popups`, so the beta.5 link could not open a tab (ARCHITECTURE H15). One PocketRisu settings
entry. `v0.1.0-beta.5` (2026-09-23) was a packaging release: multi-arch image (`linux/amd64`,
`linux/arm64`), `:latest` tag on every release, Inspector "—" for never-enabled features, README
screenshots. `v0.1.0-beta.4` (2026-09-23) was the
stabilization release (issues #6–#19) and UI review on top of `v0.1.0-beta.3` (2026-09-22). Phases 1–3 complete. Phase 4 soft
subset complete (knowledge scope `public` / `limited` / `unknown`, D19, `docs/phases/PHASE-4.md`).
Plugin settings panel configures providers, embeddings, tuning and parser rules. Validated with a
real RisuRealm sim bot and a fresh install from release assets. Still outside the beta: hard
character-POV isolation, threads/causal links, verifier, MCP (Phase 5+; not authorized).

**beta.4 contents.** Projection generations and coverage (D20, ADR 0006), normalized text (D21),
knowledge scope (ADR 0007), CORS PUT, large-chat envelope (`docs/perf/scale.md`), release gate, no
search of unverifiable beta.3 vectors (#17), immediate provider disable (#18), strict config types
(#19), one NMOS panel (status/settings tabs, chat-menu entry, Korean/English), Inspector labels.
Known issues (current list): `docs/KNOWN-ISSUES.md`.

**Outside a phase, after 0.3.0 (AGE-40, asked for by the owner 2026-10-05):** embedding models compared on the M0
chats (`docs/perf/embedders.md`). `voyage-4-large` matches `qwen3-embedding` with the vector bar at 0.30
(main 33 of 40, sample 2 10 of 15; qwen3 0.6b 33 and 9, no vectors 32 and 7), `voyage-4-lite` is worse than no
vectors, the contextual model gains nothing; a query takes about 340 ms on a new connection, inside what a request
allows since ADR 0061. The plugin's embedding presets gain Voyage AI, a measured preset sets its own bar, and an
embedding's `total_tokens` reported alone counts as its input. Not measured: `voyage-4`, OpenAI's embedding model, a
live request with Voyage, the settings panel on a real host.

## What exists

| Part | Where | State |
|---|---|---|
| Host evidence | `docs/HOST-FACTS.md`, `fixtures/host/a14c911-2026-09-22/` | S1–S14 (S13 N/A), Q1–Q8, 0B runtime findings |
| Architecture | `ARCHITECTURE.md` | H1–H23, D1–D99, O1/O2/O3/O4/O5 resolved |
| Sidecar + worker | `apps/sidecar` (Python 3.12, FastAPI, psycopg 3, httpx) | sync, hybrid recall, state, facts, inspector; `nmos-worker` jobs |
| Schema | `migrations/0001`–`0047` | source layer, state, extraction/jobs, embeddings, config, knowledge, normalized text, projection generations, knowledge scope, conversation labels, turn extraction, conversation delete, append rows, assertion semantics, observation compaction, event salience, assertion participants, conversation persona, owner entity links, packet ledger, conversation memory mode, thread outcome and cause, summaries, owner repairs, canon, canon facts and lock, model-call usage, reveal checks and dropped-fact restore, status-flag dismissal, quote speakers and thread horizons, entity exclusion, replies-only flag, canon input lookup, repair batch, feeling detail, conversation carry, when_happened and story_clock, entity pins, model call log, conditional forms of address, extract-v21 ontology, branch inheritance, repair anchors and kinds, per-turn persona, entity notes (`0045`), scale composite/partial indexes (`0046`), hierarchical arc summary level (`0047`) |
| Plugin | `adapters/pocketrisu-plugin` → `dist/nmos-pocketrisu.js` | gating (D13), manifest, sync, recall injection, fail-open |
| Deployment | `docker-compose.yml`, `docker/sidecar.Dockerfile`, `.env.example` | postgres 16 + sidecar |
| Tests | `apps/sidecar/tests` (754), `adapters/pocketrisu-plugin/test` (193; DOM code under `happy-dom`) | all passing; the M0 real-chat evaluation is `docs/perf/m0-baseline.md` (28 owner-confirmed cases; 9 need memory: 5 before Phase 11, 7 now) and, on a second chat, `docs/perf/m0-sample2.md` (17 cases; 8 of the 13 that need memory); deterministic memory evaluation `docs/perf/eval-baseline.md` (with budget pressure since Phase 9) |
| Performance | `docs/perf/phase0.md`, `docs/perf/scale.md` | Phase 0 targets met. Since beta.10: sidecar append 715 → 156 ms and plugin manifest 175 → 17 ms at 10k (ADR 0010). Real host (PocketRisu v1.12.0): ≈1.5 s at 5k, ≈2.7 s at 10k, ≈4.1 s at 15k per warm generation (host stall after `getChatFromIndex`); default deadline 3 s covers up to ≈10k without extraction and embeddings (D24); with both on (15k facts, 15k vectors) 10k takes ≈3.2 s (A-09); K3 on the real host (2026-09-27): rerolls and last-reply swipes stay on the fast path, an edit of an older message at 10k takes 3.6–3.8 s |
| Known issues | `docs/KNOWN-ISSUES.md` | K1–K59 (K8, K10, K23, K33, K42 and K43 resolved; 1.0 gate classification of 2026-10-12 AGE-82 updated 2026-12-11 for `v0.8.0` / K51–K59: every open row is a host limit or accepted trade-off, with K30, K35, K45, K46, K54 and K59 mitigated in `v0.8.0`), each with workaround and tracking; resolved limitations listed |
| Next work | `docs/ROADMAP-1.0.md`, `docs/proposals/` | Road to 1.0: stages 4–7 of the original roadmap, one release each (R7, 2026-10-01: Stage 8 after 1.0, Stage 6 ends with Phase 20, new phases only for Stage 7; R1, R5, R7 decided, R2–R4 open). Track A (stabilization) A1–A5 done; Track B B1 = Phase 5, B2 = Phase 6 (complete); B3 narrowed = Phase 7 (complete); the rest of B3 and B4–B7 not authorized |
| Decisions | `docs/adr/0001`–`0096` | gating, branches, token (optional), recall scoring, hybrid tuning, projection generations, knowledge scope, turn extraction, conversation delete, append fast path, item holder; Phase 5: entity identity, assertion semantics, generation fallback; superseded projection retention; Phase 6: item whereabouts, item end; observation compaction; Phase 7: promise threads, event salience; Phase 8: typed participants; Vertex AI service-account keys; persona name; salience by change and revealed names; owner entity links; standing facts first; speech level and address; text PostgreSQL cannot store; host check without a token; per-message window retired; Korean token estimate; Phase 10: secrets, private section, memory mode, budget pressure; plugin build check; Phase 11: relationship pairs, open business, stated causes; Phase 12: scene summaries, story and cast; Phase 13: owner repair; Phase 14: canon sources, names from canon, canon facts and lock; NMOS off for one chat; Phase 15: a packet that fills its budget; Phase 16: NMOS Archive; Phase 17: model-call usage; Phase 18: keyword lexical recall, excerpts that fill their length; Phase 19: `extract-v14`; Phase 20: join preview; Phase 21: first cue; Phase 22: reveal checks; Phase 24: name variants; Phase 25: `role_toward`; Phase 23: portable bundles; the query embedded while recall reads (K34); the chunk cap a setting of the projection (K13); Phase 27: `packet-v11`, the excerpt lands on the answer; Phase 28: `extract-v16`, CURRENT ROLES and a name said two ways (the default); Phase 30: first-sight order; Phase 31: `packet-v12`, recall that knows what changed; Phase 33: `packet-v13`, the words said; Phase 34: `packet-v14`, what a line is for; Phase 35: `packet-v15`, the anchor is what was asked; Phase 36: `packet-v16`, a name is not a question; Phase 39: a status window over time (`packet-v17`, flags); Phase 40: explicit third-person persona questions (`packet-v18`, the default 2026-10-09 to 2026-10-13); Phase 41: bounded particle supplementation (verified for release, host answers open); Phase 42: source status-window clocks (implemented/replayed; included in v0.4.0); Phase 46: small talk keeps the configured limits (`packet-v19`, the default since 2026-10-13); Phase 47: not a character; Phase 48: remember AI replies only (recall); Phase 57: a model change carries on (summaries served from an earlier generation), canon read once per input, Needs attention in bulk; Phase 58: how a feeling feels (`extract-v18`); Phase 60: a packet that knows where it stands (`packet-v20`), memory where the preset says and old dialogue left out in steps, a short message and an optional reranker, a chat that carries another, when it happened and who was told (`extract-v19`), the owner pins a character; Phase 61: what the model request carries (`llm_extra_body`, `llm_no_temperature`), a log of model calls; Phase 62: a long reply read to its end (`NMOS_EXTRACT_TARGET_CHARS`); Phase 64: conditional forms of address (`extract-v20`, `canon-v2`); Phase 65: `packet-v21`, the author's note in the chat's language with a check by meaning, status windows whose keys stay, `resolve-v6`; Phase 70: entity notes (`entity_note`) and direct editing across categories |
| Phase specs | `docs/phases/PHASE-0.md`–`PHASE-78.md` | 0–3 met; 4 soft subset met; 5–10 met; 11 met but one criterion partly (owner accepted); 12 met but the latency criterion missed by 3 ms (owner accepted); 13 met but the latency criterion missed by 2 ms (owner accepted); 14 met but the latency criterion missed by 29 ms with a 200-entry lorebook read whole (owner accepted); 15 met (packet fill); 16 met (the owner's iPhone check 2026-10-01; the host's alert is K38); 17 met; 18 met (latency measured over the benchmark's questions, owner accepted); 19 met but for `deepseek-v4.1-flash`'s M0 criterion (owner accepted, K41); 20 met; 21 met; 22 met but the paid run's reveal count missed by one (owner accepted); 23 met (owner Windows and Mac checks 2026-10-02; a second start's notice, the worker after a quit and a real sign-in not run in CI, owner accepted); 24 met; 25 met (the paid run's output tokens 43 % above the estimate, owner accepted); 26 stopped (not merged; Stage 6's criterion reworded); 27 complete (2026-10-02; Q1b the keywords anchor and Q5's bound one-sided by the owner on the measurement); 28 approved (2026-10-03) and 29 approved (2026-10-04), step 2 merged (#251); `extract-v16` the default since 2026-10-04 (28 step 3), the live gate next; 30 approved (2026-10-04), complete (#260); 31 complete (2026-10-05; the second reduced live gate met every bar; `packet-v12` the default); 32 approved (2026-10-05, an exception to R7; in `0.4.0`); 33 complete (2026-10-08; Stage 7 part 1; the reduced live run dropped by the owner, Q10 d); 34 complete (2026-10-08; Stage 7 part 2; `packet-v14` the default, in the default through `packet-v16`); 35 complete (2026-10-08; `packet-v15`); 36 complete (2026-10-08; `packet-v16` the default); 37 complete (2026-10-08); 38 complete (2026-10-08); 39 approved (2026-10-08), steps 2–5 done (inherited by v18; 6113 v18/watch applied); 40 approved (2026-10-09), bounded persona-question correction implemented and replayed, default v18 selected, host answer check open; 41 approved (2026-10-09), bounded particle supplementation under amendment 1, verified for release with host answers open; 42 approved (2026-10-10), source-clock supplement verified and included in v0.4.0; 43 approved (2026-10-11), status windows by shape, per chat, told as changes, step 2 in review; 44 draft (2026-10-12), a read-only recall tool, stopped at its zero-call step 1 (go/no-go not met; R5 stands); 45 draft (2026-10-12), speakers recorded at extraction for the quote route (K47), held; 46 complete (2026-10-13), small talk keeps the configured limits, `packet-v19` the default; 47 draft (2026-10-14), the owner leaves a name out of the cast and relationships (`entity_exclude`), Q1–Q3 answered as recommended, not approved to implement; 48 draft (2026-10-15), replies only (`replies_only`, a per-chat switch that leaves the user's messages out of memory), after 1.0.0, Q1–Q6 answered, implementation design and read-only count added (2026-10-15), not approved to implement; 49 closed (2026-10-15), a translation plugin's markup: `clean-v3` stays (Q5 measured: the original only found 4/12 Korean questions, both 12/12), nothing built; 53 approved (2026-11-01), the author's note says where the story left the setting (reworks Phase 50), steps 2–4 built; 54 approved (2026-11-02), a name written in Hangul word by word asked about by its first word, steps 2–4 on a draft PR (measured; Q3 b not met as worded, accepted); 55 approved (2026-11-02), the memory map, steps 2–6 built, the owner's look done (2026-11-07); 56 approved (2026-11-05), the custom part of the author's note, steps 2–4 built (high risk); 57 approved (2026-11-08), canon read once per input, a model change that carries on, the Inspector's queue in bulk (high risk); 58 approved (2026-11-18), how a feeling feels, `extract-v18` (high risk); 59 approved (2026-11-21), panel UI/UX overhaul (persistent 4-tab shell, chat switcher, memory workspace, Author's Note studio, 2-column settings, refined dark visual system; not high risk); 60 approved (2026-11-23), eight owner-approved items in one phase (`packet-v20`, `extract-v19`, a carry link between chats, opt-in trimming, placeholder and reranker; high risk), spec and ADRs 0082–0087 written, implementation next; 62 approved (2026-11-24), a long reply read to its end: extraction's 6,000-character cap per message as a setting with the default unchanged, a change of it queuing nothing, a per-chat action that reads the cut turns again (K13 measured again on production: 432 of 685 character replies exceed the cap, 51.2 % of the target characters of 643 `extract-v18` turns were not shown to the model), cost estimated from recorded usage, Q0–Q5 answered by the owner, steps 2–4 done (built; zero-call checks on a copy of production), step 5 done 2026-11-24 (the test install and production at 36,000, the owner's value); 63 closed (owner, 2026-11-24), vector recall against the chat's background (mean-centered scene contrast over `pgvector` deliverable chunks, stopped at zero-call Step 1, `docs/perf/phase63-scene-contrast.md`, nothing built); 64 approved (2026-11-24), conditional forms of address (`address_condition`, `extract-v20`, `canon-v2`, migration `0040`, ADR 0091, high risk), built with zero-call tests and deployed 2026-11-25 to 6113 and production 6003 (`exp-phase64-cdf2c9a`, PR #343); 65 approved (2026-11-25), Tier 1 fixes and Tier 2 (`packet-v21`, the author's note in the chat's language, status windows by more shapes; ADRs 0092–0095, high risk), built on the Tier 1–4 branch at `361130c`, not merged, not deployed, the replay of `packet-v21` not yet run; 68 approved (2026-11-26: Q1–Q4 `(a)`), cleaning up conversations missing from the host (C10/AGE-4, H22, preview with carry warnings and Select-all checkboxes, two-step batch delete via ADR 0009, high risk); 69 approved (2026-11-26: Q1–Q3 `(a)`), Memory Explorer, Focused Attention & Dashboard Home UI/UX overhaul (deployed with Phase 68 to 6113 & 6003, not high risk); 70 approved (2026-11-26: Stage 1 + Stage 2 for `0.7.0`), direct editing across categories & mention-triggered entity notes (`entity_note`, ADR 0096, migration `0045`, high risk), built on branch with zero-call tests green; 71 approved (2026-11-26), action button vs. metadata tag clarity & Raw Inspector `.rp-bar` grouping (UI polish from `0.6.0` feedback, not high risk), built on branch with zero-call tests green; 72 approved (2026-11-28), Inspector section tabs, floating Back-to-Top button & sticky Explorer toolbar across panel and browser (UI polish from `0.7.0` feedback, not high risk), built on branch with zero-call tests green; 73–78 merged in PRs #356–#361 and shipped in `v0.8.0` (2026-12-11) with follow-up fixes #362–#368: 73 Wave 0 perf/security/UX/CI hardening; 74 zero-behavior structural refactoring (`PolicySpec`, `retrieval/`, `ui_common.py`, `routes/`, `ui-*.ts`); 75 scale/speed/resilience engine (`0046`, dual worker lanes, Suffix-Delta, `memory_rev` K59); 76 `packet-v22` + `clean-v4` default promotion (`D99`, 3-round zero-call replay gate); 77 Trace X-Ray & standalone browser `/views/*` edit console; 78 hierarchical arc summaries (`0047`, K35/K30) |
| Retro | `docs/phases/PHASE-0-RETRO.md` | |
| Audits | `docs/audits/NMOS-AUDIT-2026-09-26.md` + `-REVIEW.md` | A-01 (ADR 0029, D40), A-02, A-04 fixed in `v0.1.0-beta.20`; A-03, A-05 (ADR 0030), A-06, A-07, A-08, A-10 (verified), A-15 (ADR 0031), A-16 fixed, A-09 measured with deadline warnings, A-12 measured (K27), in `v0.1.0-beta.21`; after it, A-11 fixed (access log), A-13 documented (K28), A-18 documented (K21), A-19 fixed (plugin tests); A-17 is a caution (K15), not a defect; A-12's prompt line and A-14 in `extract-v11`, and A-12's markup half in `clean-v3` (both unreleased) |

## Evidence status (Phase 0A)

| Scenario | Status | Fixture/evidence |
|---|---|---|
| S1–S12 | run | `fixtures/host/a14c911-2026-09-22/` (S4b, S8b variants) |
| S13 | not executable on `a14c911` (no group chat); N/A accepted by owner | HOST-FACTS S13 |
| S14 | run (100 / 1,000 messages) | `…/*S14*` |

## Audit follow-up (2026-09-27)

A read-only audit of `69800f0` is recorded in [Original vision → stable](proposals/ORIGINAL-VISION-TO-STABLE-2026-09-27.md) (Korean, at the owner's request; proposal only). Its isolated API/worker probes reproduced a reveal being applied to a different secret after an old source edit (G1), the K29 history-extraction workaround queuing no work for already compiled turns (G2), and malformed assertion output being recorded as complete (G3). The 421 sidecar and 104 plugin tests that existed then passed and did not cover these cases.

- **Fixed on `main` (unreleased):**
  - G1: a reveal links to its listed turn only while that turn reads as it did (ADR 0033 amendment 2).
  - G2: "Extract all history" also extracts again the turns extracted before an earlier turn's secret, so K29's workaround works (amendment 2).
  - G3: an answer without an `assertions` list fails the job (retried, then counted failed) instead of counting as compiled.
  - Each is covered in `test_secrets.py` / `test_extraction.py`; they were strict xfails before the fix.
- Exposure before the fix: G1 and G2 came with Phase 10, which production runs from `:edge`; no tag has them. G3 dates from `e21e9cd` (Phase 2) and is in every release up to `v0.1.0-beta.21`.
- No extractor generation change: the prompt, registry and normalizer are unchanged; the listed turn's hash is stored with the hints only. Reveals extracted before the fix carry no hash and keep the old linking.

The audit's other findings (G4–G17) stay proposals. No phase authorization or release decision was made.

A second analysis the same day (an external document the owner shared, not in the repository) was reviewed against
the code. Its confirmed defects are fixed on `main` as bug fixes (CHANGELOG, Unreleased): a saved API key is sent
only to the host it was saved for, the plugin's host reads count against the request deadline and its budget and
deadline arguments are capped, the worker waits for the sidecar's migrations, a recall reads the chat as its
request had it, and the plugin's DOM code has tests (`happy-dom`, owner-approved dev dependency). Not adopted: its
advice to tag `0.2.0` now (it missed G1–G3), a Dockerfile `HEALTHCHECK` (the worker runs the same image),
removing the assertion's `epistemic` field (it is live: `certainty="implied"`; A-14 removed only
`Predicate.epistemic`), and a plugin update channel (on hold by the owner; the host offers an update only for a
higher `//@version`). Its Stage 5–8 items remain phase work; next, once G1–G3 were fixed: M0 and Stage 5 (owner,
2026-09-28).

## Anonymous design survey (2026-10-03)

The owner's requested [anonymous comparison](proposals/IDEA-SURVEY-2026-10-03.md) records current NMOS behavior,
approaches observed in other projects and possible follow-up measurements. Static source reading only: no runtime
comparison, model calls or claimed recall gains. Current NMO-24 (formerly AGE-24) help is limited to the existing
Phase 28 role-ending checks and diagnosis; support retrieval, route coverage and story selection wait for corrected
state and separate scope approval. Optional UI feedback remains a proposal. No new phase or release gate is added.
The [earlier survey](proposals/IDEA-SURVEY-2026-09-29.md#7-follow-up-2026-10-03) now marks completed candidates and
later deferrals. External project identities and identifying source references are omitted at the owner's request.

## Open owner decisions

- Phase 26 (a repair whose item is gone suggests where it belongs now; Stage 6, AGE-23) — approved 2026-10-01, then
  stopped by the owner the same day after the review on the copy (`docs/phases/PHASE-26.md`, "Outcome"); Stage 6's
  criterion reworded and met.
- O1 — resolved 2026-09-30: NMOS is an independent project, no longer related to MIRRA or VEIL
  (owner decision [NMO-16](https://linear.app/sallos725/issue/NMO-16); Git record aligned by NMO-32,
  `ARCHITECTURE.md` §9).
- O5 — resolved 2026-09-24: superseded vectors and text pruned (ADR 0015, D29), full-manifest host
  observations compacted losslessly (ADR 0018, D31), everything else on abandoned worldlines kept.
- Phase 9 (accountable packets): complete, released in `v0.1.0-beta.19`.
- Phase 11 (Stage 5, part 1): approved 2026-09-28 with the recommended answers (Q0–Q8); complete 2026-09-28, the
  goal pile-up criterion partly met and accepted (owner); release on hold.
- Phase 12 (Stage 5, part 2: summaries, character state): approved 2026-09-28 with the recommended answers
  (Q1–Q9, `docs/phases/PHASE-12.md`); complete 2026-09-28, the latency criterion missed by 3 ms and accepted
  (owner). No release for now (owner, 2026-09-28).
- Phase 13 (Stage 6, part 1: owner repair and a needs-attention queue): approved 2026-09-28 with the recommended
  answers (Q0–Q9, `docs/phases/PHASE-13.md`); complete 2026-09-28, the latency criterion missed by 2 ms and accepted
  (owner); no release.
- Phase 14 (Stage 6, part 2: canon sources): approved 2026-09-28 with every proposed answer (Q0–Q10,
  `docs/phases/PHASE-14.md`); export/restore is Phase 16 (Q0; renumbered 2026-09-29); complete 2026-09-29, the latency
  criterion missed (+33.7 ms with a 200-entry lorebook read whole) and accepted (owner); no release.
- Phase 15 (a packet that fills its budget; P1 of `docs/proposals/PUBLIC-RELEASE-AND-BENCHMARK.md`): approved
  2026-09-29 with the proposed answers (Q0–Q8, `docs/phases/PHASE-15.md`); before export/restore, after Phase 14
  step 6; default budget 4,000, fixed; no release.
- Phase 16 (Stage 6, part 3: export and restore): approved 2026-09-29 with every proposed answer (Q0–Q9,
  `docs/phases/PHASE-16.md`); an Export button in the panel too (owner); complete 2026-09-29; no release.
- Phase 17 (model-call cost and fallback outcomes; C4 and C5 of `docs/proposals/IDEA-SURVEY-2026-09-29.md`): the
  owner chose 2026-09-29 to run it after Phase 16; approved 2026-09-29 with every proposed answer (Q1–Q7,
  `docs/phases/PHASE-17.md`); complete 2026-09-30 (`docs/perf/model-usage.md`); no release.
- Phase 18 (recall by the words that matter): approved 2026-09-30, complete 2026-09-30
  (`docs/perf/lexical-recall.md`); no release. The owner accepted the latency criterion as measured over the
  benchmark's questions and chose to measure a lower keyword threshold (K40) separately: measured 2026-09-30, 0.65 found less and 0.7 differed only by run-to-run noise; 0.8 kept.
- Phase 19 (one extractor generation, `extract-v14`; the queue below and a shorter context): approved
  2026-09-30 with every proposed answer (Q1–Q6, `docs/phases/PHASE-19.md`); every paid run after the owner's OK for
  its estimate; the step-2 criterion amended and `deepseek`'s M0 miss accepted (K41) by the owner; complete 2026-10-01;
  no release.
- Phase 20 (a name join shown before it is made; C7, Stage 6's remaining items): approved 2026-10-01 with every
  proposed answer (Q1–Q10, `docs/phases/PHASE-20.md`); the owner kept Q7 knowing its limit; complete 2026-10-01; no
  release.
- Phase 21 ("at first": how it started, when the message asks; AGE-26): approved 2026-10-01 with every proposed
  answer (Q1–Q6, `docs/phases/PHASE-21.md`); a model call classifying the message (Q1's alternative) to be reviewed
  later, outside this phase (owner); complete 2026-10-01 (`docs/perf/first-cue.md`); K42, found in its review, fixed at
  the owner's request (ADR 0038 amendment 1); no release.
- Phase 22 (a re-extraction that keeps what it found: a reveal check instead of K29's re-extraction, and the narrated
  facts a re-extraction dropped, with a Restore repair; AGE-25, urgent): the owner chose the direction 2026-10-01
  (AGE-25); approved 2026-10-01 with every proposed answer (Q2–Q8, `docs/phases/PHASE-22.md`); complete 2026-10-01
  (`docs/perf/reextract-loss.md`), the paid run's reveal count missed by one (owner accepted); option 3 (keeping dropped
  facts automatically) not now; no release.
- Phase 23 (NMOS without Docker: a bundle for each PocketRisu portable target; AGE-29): the owner pulled it in before 1.0
  (2026-10-01, an exception to R7) and chose zip + `NMOS.exe` for Windows; a spike on `spike/native-bundle` ran on all
  four targets; approved 2026-10-01 with every proposed answer but Q6, where the owner chose ad hoc signing and
  "Open Anyway" over `xattr -cr`; Windows and Mac checked by the owner, including the Mac browser-download /
  Open Anyway path without Terminal, complete 2026-10-02 (`docs/phases/PHASE-23.md`); no release.
- Phase 24 (a name as the story says it: a given name alone, and a Hangul word for a character held under a romanized
  name; AGE-28 under AGE-24, one of the fixes `0.3.0` waits for): approved 2026-10-01 with every proposed answer
  (`docs/phases/PHASE-24.md`); the owner noted that the fixes keep adding rules for small gains (every rule behind a
  recorded option, no set may get worse); Q3 widened in the spec's review to every place a message is matched against
  names; K32 measured with it and left out; complete 2026-10-01 (`docs/perf/name-variants.md`); no release.
- Phase 25 (`extract-v15`: a role between two people, its own fact; AGE-27 under AGE-24, the last fix `0.3.0` waits
  for): approved 2026-10-01 (`docs/phases/PHASE-25.md`); the owner chose Q1's alternative, a new predicate
  `role_toward`, over widening `relationship` ("quality before time"), the rest as proposed; the paid run's estimate
  (about 450 calls, ≈3.8M input tokens) is part of the spec; complete 2026-10-01 (449 calls, 3.90M input and 0.57M
  output tokens, the output above the estimate, owner accepted). Phase 26+ (Stages 7–8): not authorized then (Stage 7
  later as Phases 33 and 34, approved 2026-10-07; Stage 8 after 1.0, R7).
- K26 — decided 2026-09-26: change the estimate (1.5 → 1.2 tokens per non-ASCII character, `packet-v2`,
  ADR 0032, D42); the default reserve stays 600. Raised to 800 on 2026-09-27 (owner; ADR 0035).
- Release cadence — decided 2026-09-26, revised 2026-09-27: one release per roadmap stage, urgent patches
  only in between, `:edge` built from every `main` merge (`AGENTS.md` §13).
- Roadmap to 1.0 — decided 2026-09-27: not stable until stages 4–8 of the original roadmap are done
  (`docs/ROADMAP-1.0.md`). Open: R2 public benchmark, R3 and R4 stage scope.
- R1 and R5 — decided 2026-10-01: Stage 7 (forensic recall) before Stage 8 (PocketRisu bridge); read-only MCP leaves
  the 1.0 scope. Stage 6's K8 and K23 are closed: the owner's repair in the panel is the fix (automatic
  detection not planned).
- R7 — decided 2026-10-01: 1.0 needs stages 4–7. Stage 8 (PocketRisu bridge; R6 moot) and Stage 6's transition
  rules and conflict queue move after 1.0; Stage 6 ends with Phase 20. Until 1.0 a new phase is a Stage 7 item,
  urgent fixes excepted; C10 (deleted-chat memory, AGE-4) waits until after 1.0 unless the owner pulls it in.
- `0.3.0` after AGE-24 — decided 2026-10-01: `0.3.0` waits for the urgent AGE-24 fixes (AGE-26 first cue,
  AGE-28 given names, AGE-27 role relationships), so the release does not ship the real-chat recall gaps it
  knows about. AGE-27 needs `extract-v15`; it replaces the unreleased `extract-v14` before the tag (the
  one-generation rule counts what a release carries, `AGENTS.md` §13), so `0.3.0` moves from `extract-v13` to
  `extract-v15` and its users re-extract once. Cost accepted: the owner's production chats, rebuilt with
  `extract-v14`, are rebuilt again, and Stage 6's repair-survival check (40/68 on `extract-v14`) is measured
  again on an `extract-v15` rebuild before the tag. `extract-v15` is on `main` (Phase 25, complete
  2026-10-01). Order: AGE-26 → AGE-28 (with K32) → AGE-27 → production rebuild and Stage 6 re-check →
  AGE-23 → `0.3.0` (AGE-7).
- Stage 4 — decided 2026-09-27: first milestone (R1); recommended answers to Q1–Q5; no release yet. Spec
  `docs/phases/PHASE-10.md`, approved 2026-09-27. Tentative: a holder's own slip is direction, not a leak.

## Queued for the next extractor generation

A change to the extraction prompt or registry makes a new generation and re-extracts each chat's recent
window at the provider's cost (ADR 0006, 0014). Owner-approved changes wait for the next one, so the cost is
paid once (owner decision 2026-09-26). A-12 and A-14 shipped in `extract-v11` (owner decision 2026-09-27,
`docs/perf/extract-v11.md`). The synthetic prompt examples (owner decision 2026-09-28, PR #149) and evidence
found in the turn for every assertion (owner decision 2026-09-29, C2 of `docs/proposals/IDEA-SURVEY-2026-09-29.md`)
shipped in `extract-v14` with a shorter context (Phase 19, ADR 0054, `docs/perf/extract-v14.md`). AGE-27, a role
between two people, shipped in `extract-v15` (Phase 25, ADR 0059, `docs/perf/extract-v15.md`), which replaces the
unreleased `extract-v14` before `0.3.0` (owner decision 2026-10-01, Decisions above). `extract-v17` (Phases 45, 51) shipped selectable in
`0.5.0`. `extract-v18` (Phase 58, how a feeling feels) is `extract-v16` plus one field and re-extracts nothing when
selected (ADR 0081); it ships selectable in `1.0.0`. Queued: nothing.

## Public release checklist (done 2026-09-23)

| Item | State |
|---|---|
| Security notice (plain-text API keys in `app_config`, no internet exposure, token for LAN/Tailscale) | done — README "Security", guide.ko "보안 주의" |
| README/guide claims scoped to the tested PocketRisu build | done |
| Private IP in experiment notes generalized (`192.168.x.x`) | done |
| Outdated agent docs (`CODEX-PROMPT.md`, `STARTER-CONTENTS.md`) archived to `docs/reference/`; `AGENTS.md` current; `PHASE-4.md` added | done |
| Commit author email in git history | done — `main` and tags `v0.1.0-beta.1`–`3` rewritten to the GitHub noreply address; later commits use it |
| Repository description/topics | done |
| Repository visibility → Public | done 2026-09-23 (after `v0.1.0-beta.4`) |
| GHCR `nmos-sidecar` package visibility → Public | done 2026-09-23 (owner) |
| Anonymous `docker pull` + fresh install from release assets | done 2026-09-23 — `0.1.0-beta.4` and `beta` pulled without login (same image); release compose file up with migrations 0001–0010; release plugin file installed in PocketRisu `a14c911`, synced a 37-message chat, Inspector showed it as *bot · chat* in Korean |
| README screenshot (settings panel or Inspector) | done 2026-09-23 — `docs/images/` (panel Status tab, Inspector), taken on the `v0.1.0-beta.4` release stack |
