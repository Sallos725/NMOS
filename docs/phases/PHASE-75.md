# Phase 75 — Scale, Speed & Resilience Engine (`W1-3` + `W2-1` + `W1-2` Perf, Migration `0046`)

Status: **implemented & locally verified** on `feat/phase75-scale-resilience` (stacked on Phase 74 PR #357), 2026-11-30 (owner approved `v0.8.0` Master Plan & Phase 75 kickoff after PR #357; 1 additive index-only DB migration `0046_scale_indexes.sql`, zero paid LLM calls, zero generation-key/policy/golden changes, plugin build `dfa09e86aa28`).

**High risk** (`AGENTS.md §14`): introduces migration `0046_scale_indexes.sql`, request-path `memory_view` watermark LRU caching, 2-stage vector candidate late join, dual-lane worker execution & 4xx/429 failure transitions, Suffix-Delta incremental sync wire protocol, `memory_rev` cache revalidation (K59), and plugin hot-path IPC/canon/manifest optimizations.
- **Guarantees at risk**:
  1. **Zero stale or torn `memory_view` reads**: cache key captures DB identity, epoch, `worldline_append` seq, `active_membership` tail, `extraction` active/total/max, `assertion` total/max, `owner_repair`/`entity_link`/`canon_manifest`/`canon_applied`/`projection_generation` `xmin` watermarks, `normtext.active()`, and `carried` fingerprint; bypasses uncommitted caller transactions (`has_xid`) and `what_if`; skips storing on concurrent write XIDs (`not clean_snap`) or live `record_anchors()` writes; fast recursive `_clone_view()` isolates cached dicts from caller mutations (`with_participants`, `repair_view`, `inspector_character_html`).
  2. **Zero silent history retraction on Suffix-Delta sync or sidecar downgrade**: delta requests use mutually exclusive `delta_messages` (omitting required `messages`) and are activated only when the sidecar advertises `head_length: int`; older sidecars deterministically reject delta requests with HTTP `422` (mutating nothing); base mismatches return `status="need_full_manifest"` and the plugin automatically retries once with the full manifest; `manifest_hash` computed via open-prefix SHA-256 midstate is 100% bit-identical to full-manifest hashing.
  3. **Exact vector recall & `cause_links` parity**: 2-stage late join in `vectors.py` keeps all row-filtering predicates (including `EXISTS (SELECT 1 FROM revision_text ...)`) in Stage 1 before `LIMIT`; `cause_links` turn bucketing uses `bisect_left` + `suffix_min_pos` preserving exact equivalence even for `turn=None` and non-monotonic inputs.
  4. **Worker reliability & zero starvation**: disjoint LLM vs Embed lanes (`NMOS_WORKER_EMBED_CONCURRENCY`, default `1` preserving local Ollama responsiveness); permanent 4xx (`400..499` excluding `408`/`425`/`429`) fail immediately to `'dead'` (revivable via `/retry-failed`); `429`/`503` respect clamped RFC 9110 `Retry-After` headers (`[1.0, 600.0]s`).
  5. **Additive upgrade compatibility & host safety**: `migrations/0046_scale_indexes.sql` uses transactional `CREATE INDEX IF NOT EXISTS` (no `CONCURRENTLY`), passes all 11 historical upgrade fixtures (`test_upgrade.py`), and plugin hot-path changes obey H1–H23 and preserve all 601 existing plugin tests.

---

## Why

At 5,000–10,000+ messages (and on mobile Safari / iOS WebKit), five scaling bottlenecks dominate end-to-end latency, memory pressure, and background throughput:

1. **Missing DB indexes & wide vector pre-`LIMIT` joins (`W1-3`)**: `retrieval_trace` lacks `(conversation_id, created_at DESC, id DESC)`, `job` full-scans every second on worker stale-lock checks and mixes queued `embed`/`extract` rows, `summary` cannot use its partial `generation`-led unique index when `fallback=True` or on replays, and `revision_embedding` touches 4–12 KB vector heap pages for metadata queries and joins TOASTed `revision_text.clean_content` across 10k rows before `LIMIT 50`.
2. **Repeated `memory_view` & O(N²) `cause_links` (`W2-1`)**: every `/v1/retrieve`, view, and Inspector call re-reads and re-folds thousands of assertions (`280–600 ms` at scale), and `cause_links()` scans all events per causal row (`O(R × E)`).
3. **Worker lane starvation & naive retries (`W2-1`)**: slow 30–120s LLM jobs starve fast 25ms `embed` jobs (and 2,000-msg `embed` backfills starve `extract`); permanent 4xx errors waste 5 retries across 15+ minutes while `429` ignores `Retry-After`.
4. **Full 10k-message sync uploads (`6–12 MB/turn`) & iOS raw-string cache bloat (`W2-1`)**: every turn serializes and uploads the entire 10k-message manifest twice (`/reconcile` + `/bodies` `then_reconcile`), and `manifest.ts` pins raw message text for a single huge chat in iframe RAM.
5. **Plugin serial IPC, lorebook K36 re-hashing, stale K59 packet cache, & `outputSync` card clones (`W1-2` Perf)**: `host.ts` runs 11 serial `getArgument` IPC calls per turn; `canon.ts` re-scans/re-hashes 200-entry lorebooks every turn; K59 serves cached packets up to 10 minutes after background extraction or browser edits; `outputSync` triggers `host.card` full-chat clones and retains `arg.chat` in `onOutput`.

---

## What it does

### 1. Migration `0046_scale_indexes.sql` & `vectors.py` 2-Stage Late Join (`W1-3`)
- **`migrations/0046_scale_indexes.sql`** (additive, idempotent, zero table rewrites):
  - `retrieval_trace_conversation_created ON retrieval_trace (conversation_id, created_at DESC, id DESC)`
  - `job_active_lookup ON job (status, kind, conversation_id, id) WHERE status IN ('queued', 'running', 'dead')`
  - `job_ready_by_kind ON job (kind, priority, id) WHERE status = 'queued'`
  - `job_conversation_finished ON job (conversation_id, updated_at DESC, id DESC) WHERE status IN ('done', 'obsolete')`
  - `summary_conversation_level_window ON summary (conversation_id, level, window_key, created_at DESC)`
  - `revision_embedding_projection_rev ON revision_embedding (projection, source_revision_id, chunk) INCLUDE (dim, text_end, created_at)`
- **`apps/sidecar/src/nmos_sidecar/vectors.py`**:
  - Rewrite `vector_candidates()` into 2-stage late join (`elig` + Index-Only `EXISTS (SELECT 1 FROM revision_text ...)` → 40-byte fixed-width `best` `DISTINCT ON (e.id)` → `top AS MATERIALIZED` `ORDER BY sim DESC LIMIT %(limit)s` → Stage 2 join of `source_revision`, `source_object`, `revision_text` for `<= limit` rows only).

### 2. `facts.memory_view` Watermark LRU Cache & `cause_links` Turn Bucketing (`W2-1`)
- **`apps/sidecar/src/nmos_sidecar/entities.py`**: initialize `self._entity_cache = {}` in `Resolution.__init__` so read-only `Resolution` objects are safely shareable across cloned views.
- **`apps/sidecar/src/nmos_sidecar/facts.py`**:
  - Add thread-safe bounded LRU cache (`maxsize = 64`) in `memory_view()` backed by a single read-only PK/Index-Only watermark query (~0.5–1.5 ms), MVCC guards (`has_xid` bypass, `clean_snap` store guard), live `record_anchors()` store guard, `carried` content fingerprint, fast recursive `_clone_view()`, and `clear_memory_view_cache()` (invoked on `archive.restore_archive` and `ledger.refresh_turns`).
  - Optimize `cause_links()` with per-event precomputation grouped by `_unit(e)` + `bisect_left` + `suffix_min_pos` early break (100% output equivalence).

### 3. Worker LLM/Embed Lane Separation & Smart 4xx/429 Backoff (`W2-1`)
- **`apps/sidecar/src/nmos_sidecar/llm.py`**: add `retry_after_s: float | None = None` & `status_code` property on `LLMError`/`ReplyError`; add `parse_retry_after()` (RFC 9110 delay-seconds, HTTP-date, `retry-after-ms`, clamped to `[1.0, 600.0]s`); wire into `ChatModel._complete_metered` and `Embedder._decode`.
- **`apps/sidecar/src/nmos_sidecar/extraction.py`**: add `TRANSIENT_4XX_STATUSES = {408, 425, 429}`, `RETRY_AFTER_STATUSES = {429, 503}`, `is_permanent_http_status()`, `backoff_seconds()`; extend `fail(..., *, permanent=False, retry_after_s=None)`; optimize `claim()` to skip the `ahead` CTE when `"extract"` is absent and scope stale-lock recovery to `AND kind = ANY(%(kinds)s)`; add optional `include_lanes: bool = False` on `worker_status()`.
- **`apps/sidecar/src/nmos_sidecar/config.py`, `worker.py`, `docker-compose.yml`, `deploy/docker-compose.yml`, `.env.example`**:
  - Add `worker_embed_concurrency: int` (`NMOS_WORKER_EMBED_CONCURRENCY`, default `1`) with compose env parity.
  - Keep `worker.handlers()` unified; filter `holder["jobs"]` by `lane` (`"llm"` vs `"embed"`) in `worker.loop()`; spawn separate LLM and Embed threads in `worker.main()` with idle-embed skip and bounded 10s shared shutdown deadline; classify permanent 4xx → `'dead'` and 429/503 `Retry-After` in `worker.run_once()`.
  - Expose `"worker": {"llm_concurrency": ..., "embed_concurrency": ...}` in `/v1/health` and optional `?lanes=1` on `/v1/worker/status`.

### 4. Backward-Compatible Suffix-Delta Sync & `memory_rev` (K59 Fix) (`W2-1` + `W1-2`)
- **Wire contract**:
  - `ReconcileRequest`: mutually exclusive full mode (`messages`) vs delta mode (`base_manifest_hash`, `base_commit_id`, `base_length`, `delta_start`, `delta_messages`; `messages` omitted so pre-Phase-75 sidecars reject with HTTP 422).
  - `ReconcileResponse`: adds `status="need_full_manifest"`, `head_length: int | None = None`, `memory_rev: str | None = None`.
  - `RetrieveResponse`: adds optional `memory_rev: str | None = None` (computed *before* `api.retrieve`).
  - `POST /v1/output`, `GET /v1/conversations/{conv_id}/coverage`, and new lightweight `GET /v1/conversations/{conv_id}/memory-rev` return `memory_rev`.
  - `GET /v1/health` advertises `features.delta_sync = True`.
- **`apps/sidecar/src/nmos_sidecar/canonical.py`**: bounded thread-safe open-prefix SHA-256 midstate LRU cache (64 entries) for O(|suffix|) bit-identical `manifest_hash`.
- **`apps/sidecar/src/nmos_sidecar/api.py`, `ledger.py`, `routes/sync.py`, `routes/conversations.py`, `routes/health.py`**:
  - `RuntimeSnapshot.config_rev` + read-only indexed `ledger.memory_rev(conn, conv_id, snap)` (zero lock contention on `conversation`).
  - Delta Noop, Delta Pure Append (midstate LRU + `plan_append`), Delta Divergence (reroll/swipe/tail edit/tail delete), `need_full_manifest` base-mismatch handling, `_compact_observation` support for `Entry` lists, and delta-aware `prefetch_reconcile`/`prefetch_query`/`_prefetch_previous_reply`.

### 5. Plugin Hot-Path, K36 Prefilter, K59 `memory_rev`, Suffix-Delta Client & iOS Low-Memory Cache (`W1-2` + `W2-1`)
- **`adapters/pocketrisu-plugin/src/host.ts`**: parallelize `risuHost.settings()` (11 → 1 IPC), `risuHost.currentChat()` (3 → 2 IPC), and `createRisuHud.position()` (2 → 1 IPC) with `Promise.all` (keeping `risuChatSwitch.currentChatId()` and `registerHooks()` strictly serial).
- **`adapters/pocketrisu-plugin/src/canon.ts` & `core.ts`**: O(1) scope index in `canonTexts()`; exact early-exit + 0%-false-negative trigram Bloom + prompt line set in `heldKeys()`; per-chat exact canon snapshot cache skipping `canonTexts`/`canonHash`/`canonManifestId` on unchanged turns; overlap `host.lorebook()` safely after `offChats`/`hasPacket`/`turn >= 0` guards.
- **`adapters/pocketrisu-plugin/src/manifest.ts`**: replace raw `content`/`data` retention in `Cached.snapshot` with compact 128-bit 4-lane fingerprint + exact `length` (hard-capping single-chat RAM from ~120 MB → < 2 MB while preserving `CACHED_CHARS_LIMIT` multi-chat eviction semantics).
- **`adapters/pocketrisu-plugin/src/core.ts` & `types.ts`**:
  - Capability-gated Suffix-Delta client (`syncedHeads` LRU, enabled only when server returns `head_length: number`) with automatic 1-retry fallback to full manifest on `need_full_manifest` or HTTP `422`.
  - K59 `memory_rev` passive learning (`/v1/output`, `/reconcile`, `/bodies`, `/retrieve`, `/coverage`) + capability-gated lightweight active revalidation (`GET /v1/conversations/{id}/memory-rev` when `entry.memoryRev != null` and `(entry.afterOutput || age >= 10_000 ms)`), keeping H2 retries and legacy sidecars 0-extra-HTTP.
  - `onOutput` releases `arg.chat` immediately; `outputSync` checks O(1) guards before reverse-scanning `messages` and never triggers `host.card` clones.

---

## Out of scope

- Any packet policy version (`packet-v22`), `clean-v4` promotion, or recall scoring/budget change (Phase 76).
- Trace X-Ray, standalone browser editing console, or settings UI redesign (Phase 77).
- Hierarchical arc summaries (`migration 0047`, Phase 78).
- Stage 8 PocketRisu host patches (Post-1.0, Master Plan decision 8).
- Any new runtime Python or npm dependency, or any paid LLM/embedding call.

---

## Verification Plan

1. **New Phase 75 sidecar test suite (`apps/sidecar/tests/test_phase75_scale.py`)**:
   - Migration `0046` index creation & idempotency + all 11 historical upgrade fixtures (`test_upgrade.py`).
   - `vectors.py` 2-stage late join parity (including `replies_only`, `disabled`/`allBefore`, `isComment`, `known_at`, multi-chunk tie-breaking, missing `revision_text` edge case).
   - `facts.memory_view` cache hit/miss, mutation isolation (`with_participants`, `repair_view`), uncommitted transaction bypass (`has_xid`), `what_if` bypass, invalidation on append fast-path / extraction / `discarded_at` / `owner_repair` / `entity_link` / `canon_manifest` / `normtext` / `archive.restore`, and `cause_links` parity (normal + `turn=None` + non-monotonic synthetic cases).
   - Worker LLM vs Embed lane isolation (slow LLM job does not block `embed` lane; idle embed lane makes 0 claims), permanent 4xx (`400`/`401`/`403`/`404`/`422`) immediate `'dead'` + `/retry-failed` revival, transient `408`/`429`/`503`/`500` retries, `Retry-After` numeric + HTTP-date + `retry-after-ms` + clamping.
   - Suffix-Delta sync: noop, pure append, H14 tail truncation, K3 reroll/swipe/tail edit, midstate bit-identical `manifest_hash`, `need_full_manifest` on base mismatch, HTTP 422 validation on malformed/mixed payloads, delta-aware `sem_query` prefetch, and `memory_rev` bump detection across repairs/links/carry/jobs/config + `GET /v1/conversations/{id}/memory-rev`.
   - `test_compose_env.py` parity for `NMOS_WORKER_EMBED_CONCURRENCY`.
2. **New Phase 75 plugin test suite (`adapters/pocketrisu-plugin/test/phase75-perf.test.ts`)**:
   - `host.ts` concurrent `Promise.all` IPC dispatch (`settings()` 11 concurrent, `currentChat()` 2 concurrent).
   - `canon.ts` 200-entry prefilter exhaustive parity + unchanged-turn snapshot cache + single-field invalidation.
   - `manifest.ts` single giant chat low-memory fingerprint cache (1-char edit detection, zero raw string retention, existing eviction tests intact).
   - `core.ts` Suffix-Delta client (capability-gated, noop/append/truncate/fallback 1-retry on `need_full_manifest` & 422), K59 `memory_rev` passive + active revalidation (H2 retry = 0 extra calls), `outputSync` no `host.card` clone.
3. **Full zero-call gates**:
   - Plugin: `npm run typecheck && npm test && npm run build` + `test_plugin_build.py` + `panel-html-contract`.
   - Sidecar (`NMOS_TEST_REQUIRE_DB=1`): full `uv run pytest -q` suite including `test_upgrade.py`, `test_compose_env.py`, `test_docs_consistency.py`, `test_phase75_scale.py`.
   - `tools/check_release.py v0.7.0` exit 0.
   - Scoped `AGENTS.md §14` high-risk self-review over full Phase 75 diff.

---

## Verification

All checks ran locally on 2026-11-30 with **zero paid LLM/embedding calls** and **zero new runtime dependencies**:

- **Plugin (`adapters/pocketrisu-plugin/`)**:
  - `npm run typecheck`: **0 errors** (`strict: true`, `noUncheckedIndexedAccess: true`).
  - `npm test`: **46/46 files, 615/615 tests passed** (`6.21s`), including 14 new Phase 75 tests in `test/phase75-perf.test.ts` covering parallel IPC (`host.ts`), K36 O(1) scope index & 262,144-bit trigram Bloom prefilter + exact canon snapshot cache (`canon.ts`, `core.ts`), iOS low-memory 128-bit manifest fingerprint cache (`manifest.ts`), capability-gated Suffix-Delta sync + 1-retry fallback on `need_full_manifest`/HTTP 422, K59 `memory_rev` passive/active revalidation (0 extra HTTP on H2 retries), and `onOutput`/`outputSync` zero-card-clone cleanup.
  - `npm run build`: rebuilt `dist/nmos-pocketrisu.js` (**`nmos-build:dfa09e86aa28`**); `test_plugin_build.py` (2/2) and `test_panel_html_contract.py` (1/1) pass.
- **Sidecar (`apps/sidecar/`, `NMOS_TEST_REQUIRE_DB=1`)**:
  - New Phase 75 scale/resilience test suite (`tests/test_phase75_scale.py`): **10/10 passed** (`2.67s`) covering all 6 migration `0046` indexes + transactional idempotency, `vectors.py` 2-stage late join exact parity, `facts.memory_view` watermark LRU cache / mutation isolation / MVCC `has_xid` rollback / invalidation across all write paths, `cause_links` turn-bucketing exact parity, RFC 9110 `Retry-After` + 4xx permanent-vs-transient backoff, disjoint LLM/Embed worker lanes & stale-lock scoping, open-prefix SHA-256 midstate bit-identity, full Suffix-Delta lifecycle + 422 validation, delta-aware `sem_query` DB prefetch, and `memory_rev` invalidation across all mutation sources.
  - Full sidecar pytest suite (`uv run pytest -q`): **3,821 passed / 9 failed** (`876.84s`), catching 2 edge-case bugs:
    1. `api.py:265` called `.items()` on `recall.pins_by_card` (which is a `tuple[tuple[str, tuple[str, ...]], ...]`, causing 8 failures across `test_status_shape.py`, `test_tier2_status_key_compat.py`, and `test_tier4_card_binding.py`).
    2. `ledger.py:_MEMORY_REV_SQL` counted finished provisional early `extract`/`embed` jobs in `jobs_sig` (causing 1 failure in `test_tier4_output_trigger.py` where an unaccepted early extraction must not alter what a request sees); fixed with an O(1) `LIMIT 8` walk on `job_conversation_finished` skipping still-provisional revisions (`sr.id IS NULL OR sr.lifecycle = 'accepted'`).
  - Post-fix targeted reruns:
    - All 4 affected files + Phase 73–75/build/contract/docs/compose suites (`test_status_shape.py`, `test_tier2_status_key_compat.py`, `test_tier4_card_binding.py`, `test_tier4_output_trigger.py`, `test_phase75_scale.py`, `test_phase74_refactor.py`, `test_phase73_wave0.py`, `test_plugin_build.py`, `test_panel_html_contract.py`, `test_docs_consistency.py`, `test_compose_env.py`): **145 passed / 0 failed** (`29.54s`).
    - Historical upgrade suite (`test_upgrade.py`, all 11 historical DB fixtures through migration `0046`): **11 passed / 0 failed** (`21.25s`).
    - Core ledger/sync/prefetch/extraction/coverage/entities suite (`test_sidecar_integration.py`, `test_prefetch.py`, `test_reconcile_fixtures.py`, `test_extraction.py`, `test_phase60_coverage.py`, `test_entities.py`, `test_phase75_scale.py`): **98 passed / 0 failed** (`26.63s`).
  - `tools/check_release.py v0.7.0`: exit **0** (0 doc/migration drift).
- **Scoped `AGENTS.md §14` High-Risk Self-Review**:
  - Reviewed full Phase 75 diff across migration `0046_scale_indexes.sql`, sidecar (`vectors.py`, `facts.py`, `entities.py`, `archive.py`, `llm.py`, `extraction.py`, `worker.py`, `canonical.py`, `models.py`, `ledger.py`, `api.py`, `routes/{sync,conversations,health}.py`, `config.py`, compose files), and plugin (`host.ts`, `canon.ts`, `manifest.ts`, `core.ts`, `types.ts`).
  - Caught & fixed 3 real issues during testing + review:
    1. `facts.py` `memory_view` cache key omitted `entities.RESOLVER_VERSION` (caught by `test_entities.py::test_a_resolver_change_rebuilds_links_without_model_calls_or_jobs`) and added `ext_disc_max` to `_MEMORY_VIEW_WATERMARK_SQL`.
    2. `api.py` `config_rev` normalized `recall.pins_by_card` for both `tuple` and `Mapping`.
    3. `ledger.py` `_MEMORY_REV_SQL` excluded still-provisional early `extract`/`embed` jobs with an O(1) `LIMIT 8` indexed query (fixing the f-string `{{36}}` UUID regex escape).
  - Verified zero new runtime dependencies, zero added `innerHTML`/`outerHTML`/`insertAdjacentHTML`/`eval`, `encodeURIComponent` on plugin URL params, zero `CONCURRENTLY` in `migrations/0046_scale_indexes.sql`, and all 5 high-risk guarantees above.
