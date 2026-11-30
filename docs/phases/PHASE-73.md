# Phase 73 — Wave 0 Performance Regressions, Recall/UX Bugs, Concurrency & Security Hardening, and CI Acceleration (`v0.8.0` Campaign)

Status: **implemented & locally verified** on `feat/phase73-wave0-fixes-and-ci`, 2026-11-30 (approved 2026-11-29 under `v0.8.0` Master Plan decisions 1–9; zero DB migrations, zero paid LLM calls, zero generation-key changes, zero quiet-weeks reset; ready for PR/owner review before Phase 74).

**High risk** (`AGENTS.md §14`): touches request-path retrieval & secret-gating semantics (`packet-v21`), concurrent runtime configuration swaps & upload state transitions (`api.py`), authentication (`?token=` method restriction), host header validation (`host_allowed` IPv6 parsing), HTTP response security headers, archive decompression DoS caps (`archive.py`), and HTTP/DB connection pooling (`llm.py`, `rerank.py`, `calls.py`).
- **Guarantees at risk**:
  1. **No stale or cross-request torn config reads** during `PUT /v1/config` and background archive restore (`RuntimeSnapshot` atomic swap, post-commit publish).
  2. **Secret isolation (Invariant 6 / D44 / D45 / D94)** in `packet-v21` `forgot_lines` and `gone_lines` with aliased/derived names.
  3. **Authentication, host-check, and decompression boundaries**: `?token=` restricted to `GET`/`HEAD` only (never mutations), strict IPv6 literal validation in `host_allowed`, security response headers without breaking PocketRisu plugin fetches or standalone browser pages, and bounded member/manifest/uncompressed/line limits in `archive.py`.
  4. **Fail-open request path and strict total deadlines**: pooled HTTP Keep-Alive clients (`llm.py`, `rerank.py`) and pooled `calls.write()` connections (`calls.py`) preserve exact total deadlines (including trickling responses and stuck DNS) and never fail a request or job.
  5. **Zero unintended regression to frozen policies, goldens, or generation keys**: `packet-v19`/`v20`, `extract-v16`–`v21`, `clean-v3`/`v4`, embedded view goldens, and all active generation keys remain unchanged.

---

## Why

A 360° static and source-verified audit (`nmos_upgrade_audit_report.md`) after `v0.7.0` + Phase 72 surfaced high-ROI regressions, latent bugs, security/concurrency gaps, and CI test bottlenecks that must be resolved before the `v0.8.0` refactor (Phase 74) and scale/recall upgrades (Phases 75–78):

1. **Request-path performance regressions (`W0-1`, `W0-2`)**:
   - `coverage.read()` unconditionally ran `summaries.current()` (including unused `_story()` and full-window SHA-256 + full scene text loading + repeated `summaries.held()` trigram scans) on every `trim_old_turns=false` request, and `trim_old_turns=true` ran `memory_view()` 2–3× per request.
   - `Embedder.embed()` and `rerank._post()` instantiated a fresh `asyncio.run()` + `httpx.AsyncClient` on every request (0% TCP/TLS reuse, compounding K34 vector drops); `ChatModel` and `Embedder.embed_metered()` used unpooled `httpx.post()`; `calls.write()` opened a fresh `psycopg.connect()` per model call; `POST /v1/sync/bodies` queried `card_of()` N times per batch; rerank calls lacked remaining-deadline clamping (`budget_ms`); `prefetch_query` skipped `/v1/sync/reconcile` when no bodies were missing.
2. **Latent `packet-v21` defects (`W0-3`)**:
   - `quotes.query_words(query)` omitted `v21=v21` under `packet-v21`.
   - `forgot_lines` and `gone_lines` computed `scene.names(cast, r)` without `aliases`, risking secret leakage when a kept-from character is named by an alias.
   - `tools/replay_sequence.py` did not collapse/exclude consecutive duplicate `upto_position` rerolls under `packet-v21`, diverging from live `overuse.recent(dedupe_positions=True)`.
   - `facts.fact_text()` emitted stray values on valueless predicates (`located_in`, `possesses`, `member_of`) even under `packet-v21+`.
3. **Plugin & standalone browser UX defects (`W0-4`)**:
   - Escape key in `ui.ts` queried nonexistent `.rp-form` instead of `.rpform` / `.rp-note-form`, closing the entire panel instead of canceling inline edit forms.
   - H15 sandboxed iframe rejects `navigator.clipboard.writeText`; `notes.copyText()` lacked `document.execCommand('copy')` fallback, and Notes Studio per-section copy used a detached `<textarea>`.
   - `restoreLegacyActions()` omitted `factAddButton`, losing Raw Inspector's "Add fact" button after visiting Settings → This Chat.
   - Mobile `@media (max-width: 720px)` `.bar` (`bottom: 58px` without `safe-area-inset-bottom`) and `.nmos-top-btn` collided with `.nmos-bottomnav` and `.bar`.
   - Settings → This Chat `switchSlot` displayed/toggled the host's currently open chat even when inspecting another chat via the Chat Switcher, and lacked a stale-async guard.
   - `graph.ts` + `views.py` (`touch-action: none` + unconditional single-finger pan) trapped vertical touch scrolling on mobile.
   - Standalone `/views/*` browser pages omitted `token` propagation (`full_page`, `tokens.browser_bar`, and internal `/views/*` + `/inspector/*` links -> 401 when `NMOS_AUTH_TOKEN` is set) and rendered empty `_edit_drawer` controls in read-only browser mode.
4. **Concurrency, compose env parity, and security hygiene (`W0-5`)**:
   - `api.py` mutated closure dict `rt` before DB commit in `PUT /v1/config`, ran `startup_steps()` unlocked in the background restore thread, accessed `held_seen` without a lock, and updated upload `state`/`detail`/`result` non-atomically.
   - `docker-compose.yml` and `deploy/docker-compose.yml` omitted 9 `config.py` `NMOS_*` variables (`NMOS_NORMALIZER`, `NMOS_EXTRACT_ON_OUTPUT`, `NMOS_LLM_TIMEOUT_S`, `NMOS_RECALL_TOP_K`, `NMOS_FACTS_LIMIT`, `NMOS_EVENTS_LIMIT`, `NMOS_THREADS_LIMIT`, `NMOS_LARGE_DIVERGENCE_RATIO`, `NMOS_APPEND_FAST_PATH`), and `test_compose_env.py` only checked `README.md`/`.env.example` instead of `Settings`.
   - `?token=` authorized mutating `POST`/`PUT`/`DELETE` routes; `host_allowed` accepted `[evil.com]` as IPv6; HTTP responses lacked security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Content-Security-Policy`); `archive.py` lacked member-count, bounded manifest read, total uncompressed byte, and JSONL line-length caps.
5. **CI & cross-language contract gaps (`W1-4`)**:
   - `conftest.py` re-ran all 45 SQL migrations from scratch for every test (~1,000+ DBs/run).
   - Several tests used blind `time.sleep` waits (up to 2.5s) instead of `threading.Event` synchronization.
   - `docs/ROADMAP-1.0.md` drifted behind migration `0045` / Phase 70 / Phase 68, and `check_release.drift()` did not validate latest migration pointers continuously.
   - No cross-language contract test pinned sidecar embedded HTML against plugin `safeFragment()`, allowing 4 live mismatches (`<pre>`, `<strong>`, `#s-takes_part`/`#s-found_out` underscore IDs, `aria-hidden`).

---

## What it does

### W0-1 — Eliminate `coverage.read()` Regression & Duplicate `memory_view`
- **`summaries.py` & `coverage.py`**:
  - Add `include_story: bool = True` to `summaries.current()`; `coverage.read()` passes `include_story=False` (or uses lightweight scene-only fetch) so `_story()` never executes for coverage checks.
  - Add thread-safe bounded cache for immutable scene `held(summary, secrets, present)` outcomes keyed by `(summary_id, secrets_fingerprint)` so repeated requests with unchanged summaries and secrets skip redundant trigram scans while immediately invalidating on any new summary row or changed secret set.
- **`retrieval.py`**:
  - Read `carried, carry_record = read_carry(conn, conv.id, options.policy)` once per `retrieve()`.
  - Share a single `memory_view` across `trim_req` coverage check, initial `gather()`, and empty-packet retry `gather()` via an optional `precomputed_view` parameter, eliminating 2–3× redundant `memory_view` evaluations when `trim_old_turns=true`.

### W0-2 — HTTP Keep-Alive Pooling (K34), `calls.write()` Pooling, `card_of` N+1 & Request Guards
- **`llm.py` & `rerank.py`**:
  - Use a shared thread-safe `httpx.Client` pool for `ChatModel` and `Embedder.embed_metered()` (preserving test monkeypatches on `llm.httpx.post` via identity check).
  - Use a shared daemon event-loop thread + persistent `httpx.AsyncClient` pool for `Embedder.embed()` and `rerank._post()` (when `client is None`), preserving exact `asyncio.timeout(timeout_s)` total-exchange deadlines (trickling bodies & stuck DNS) and `llm.httpx.AsyncClient.post` monkeypatch compatibility while enabling full HTTP/1.1 TCP/TLS Keep-Alive reuse.
- **`calls.py`**:
  - Pool autocommit log connections per DSN (`ConnectionPool(min_size=0, max_size=4, timeout=TIMEOUT_S, max_idle=60.0)`) with bounded pool registry, automatic retry once on stale/closed pooled connection, and `close_pools()` cleanup; retains strict `TIMEOUT_S` bounds and fail-open behavior (D91).
- **`api.py` (`bodies`, `reconcile`) & `models.py` / `retrieval.py` / `core.ts`**:
  - Compute `card_of(conn, conv.id)` once per `POST /v1/sync/bodies` batch and pass `card=card` to `write_state()`, eliminating N+1 queries.
  - Add optional `budget_ms: int | None = Field(default=None, ge=50, le=30000)` to `RetrieveRequest`; plugin passes remaining deadline ms; `retrieval.py` skips or tightens the reranker timeout when remaining budget is tight so reranking never blows past the plugin deadline.
  - Extend `prefetch_query` to also prefetch from stored revisions on `POST /v1/sync/reconcile` when `body.trigger == "request"` and `missing_revisions` is empty (reroll / swipe-back / cache-miss paths).

### W0-3 — Fix `packet-v21` Latent Bugs & Sequential Replay Parity
- **`quotes.py` & `retrieval.py`**:
  - Add `v21: bool = False` to `quotes.query_words(query, *, v21=False)` and pass `v21=v21` from `retrieval.py`.
  - Pass `aliases` into `forgot_lines(...)`, `pin_gone(...)`, and `gone_lines(...)` so `scene.names(cast, r, aliases)` catches secrets kept from aliased/derived character names.
- **`facts.py` & `retrieval.py`**:
  - Add `strip_valueless: bool = False` to `fact_text(f, *, strip_valueless=False)` so `packet-v21+` (`entry_v21`, `claim_v21`) suppresses stray `value` text on valueless predicates (`not takes_value(pred, READ_REGISTRY)`) while keeping `packet-v20` and older goldens byte-identical.
- **`tools/replay_sequence.py`**:
  - Under `V21_POLICIES`, collapse consecutive duplicate `upto_position` entries and exclude the current trace's `upto_position` when constructing `recent`, matching live `overuse.recent(dedupe_positions=True, exclude_position=upto)`.

### W0-4 — Fix Plugin & Standalone Browser UX Defects
- **Plugin (`adapters/pocketrisu-plugin/src/{ui,notes,graph}.ts`)**:
  - Escape handler cancels active `.rpform button:not(.primary)` and `.rp-note-form button:not(.primary)` (and open `factAddCard`) before falling through to close the panel.
  - `notes.copyText()` adds H15-compatible `document.execCommand('copy')` fallback when `navigator.clipboard.writeText` rejects/is absent; `ui.ts` Notes Studio per-section copy mounts a visually hidden temporary `<textarea>` inside `document.body`, selects and copies it, then removes it.
  - `restoreLegacyActions()` restores `factAddButton` alongside the other legacy buttons.
  - Mobile `@media (max-width: 720px)`: lift `.bar` above `.nmos-bottomnav` using `calc(68px + env(safe-area-inset-bottom))` (and `.nmos-toast` above bottom nav), and lift `.nmos-top-btn` when `.bar` is visible (`has-bar` / sticky clearance) while keeping `.nmos-top-btn` positioned cleanly above `.nmos-bottomnav`.
  - Settings → This Chat `switchSlot`: guard against cross-chat mis-toggling when `activeChatId !== hostConversationId` (show contextual note instead of toggling the wrong host chat), guard async completion against `actionConversation === cid`, and refresh `showChatPage()` after toggling inside Chat Settings.
  - `graph.ts` & `views.py`: change `svg.g-panel` from `touch-action: none` to `touch-action: pan-y` and allow single-finger vertical scroll on `pointerType === 'touch'` (pan on mouse/pen or 2-finger pinch/drag on touch, preserving tap-to-select and double-tap-to-open).
- **Standalone browser views (`views.py`, `tokens.py`, `inspector.py`, `api.py`)**:
  - Add optional `token: str | None = None` to `views.full_page(...)` and propagate `token` (and `lang`) from all 8 `/views/*` routes in `api.py` into `tokens.browser_bar(...)` and internal `/views/*` + `/inspector/*` links inside standalone browser pages (plus fix `inspector.py` index `/views/chats` link to keep `token`), without altering `/v1/views/*` JSON fragments or `token=None` goldens.
  - Add `embed: bool = True` to `views.explore()`, `views.attention()`, and `views.person()` (default `True` preserving all panel routes & goldens); standalone `/views/*` routes pass `embed=False`, omitting empty `.v-edit` repair drawers and empty `.v-card-acts` / `span.rp` shells in read-only browser mode.

### W0-5 — Concurrency, Compose Env Parity & Security Hygiene Hardening
- **`api.py` (`RuntimeSnapshot`, locking, upload atomicity)**:
  - Introduce frozen `RuntimeSnapshot` dataclass swapped atomically under `config_lock`; handlers capture one snapshot per request (eliminating torn reads across `rt` keys).
  - In `PUT /v1/config`, pass `cfg=prepared` to `activate(...)` and publish the new `RuntimeSnapshot` **only after** `with pool.connection() as conn:` commits cleanly.
  - Guard `startup_steps()` config read/publish with `config_lock` + `runtime.lock_config(conn)` (without holding `config_lock` during slow `normtext.backfill`/`sync_rules` I/O).
  - Protect `held_seen` with a dedicated `threading.Lock` and bounded LRU eviction (`OrderedDict`), clearing it on canon generation change.
  - Update upload `state`/`detail`/`result` under `spool.lock` (setting `detail`/`result` before `state` transition) so concurrent pollers never observe partial state.
- **`api.py` (Security headers, `?token=` GET-only, strict IPv6 `host_allowed`)**:
  - Restrict `?token=` query-parameter auth in `auth()` strictly to `request.method in ("GET", "HEAD")` (`Authorization: Bearer` required for all `POST`/`PUT`/`DELETE` mutations; invalid `Authorization` header never bypassed by `?token=`).
  - Validate IPv6 literals in `host_allowed()` with `ipaddress.IPv6Address` and numeric port bounds (`1..65535`); bound `refused` host-log set to 1,000 entries.
  - Add response security headers middleware: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Content-Security-Policy` (strict `default-src 'none'; frame-ancestors 'none'` on API responses; self-contained policy allowing inline styles/scripts + `data:` favicon + `form-action 'self'` on HTML pages `/views/*`, `/inspector/*`, `/dashboard`).
- **`archive.py` (Decompression & line-length DoS caps)**:
  - Reject archives with `len(infolist()) > len(TABLES) + 1` before reading entries.
  - Read `manifest.json` with bounded `mf.read(MANIFEST_MAX + 1)` instead of trusting ZIP header `file_size`.
  - Enforce cumulative uncompressed byte cap (`MAX_UNCOMPRESSED_BYTES`, default 4 GiB, overridable for tests) in both `check_archive` and `_rows()`, reject `bool` in manifest integer fields, and read JSONL lines with bounded `fh.readline(MAX_LINE_BYTES + 1)` (`MAX_LINE_BYTES = 64 MiB`).
- **`docker-compose.yml`, `deploy/docker-compose.yml`, `.env.example`, `config.py`, `test_compose_env.py`**:
  - Pass all missing `Settings` `NMOS_*` env vars through `x-nmos-env` in both compose files (with safe empty-string defaults in `config.py` so `${VAR:-}` never crashes `int()`/`float()`).
  - Update `test_compose_env.py` to assert parity directly against `Settings` fields in `config.py` (with explicit allowlist for `NMOS_INSTALL` and `NMOS_DEBUG_DELAY_MS`).

### W1-4 — CI Acceleration, Deterministic Tests, Docs Drift & Cross-Language HTML Contract
- **`apps/sidecar/tests/conftest.py` & `test_memory_eval.py`**:
  - Add session-scoped `_migrated_template` fixture creating one migrated template DB per test session/worker and cloning per-test DBs via PG16 default `CREATE DATABASE ... TEMPLATE ...` (`WAL_LOG`, benchmarked at ~56 ms vs ~93 ms for `FILE_COPY` checkpoints vs ~790 ms for re-running 45 migrations; keeping `database_url` unmigrated for the 13 migration/upgrade tests).
- **Deterministic test waits**:
  - Replace blind long sleeps (`test_panel_restore.py` 2.0s + 0.5s, `test_prefetch.py` 6×50ms, `test_query_embedding.py:86`, `test_tier1_extraction_bugs.py:427`, `test_phase60_rerank_client.py:225/317`) with `threading.Event`s and thread joins.
- **Docs drift (`docs/ROADMAP-1.0.md`, `tools/check_release.py`, `test_docs_consistency.py`)**:
  - Update `docs/ROADMAP-1.0.md` to reflect migration `0045`, Phase 64–70 deploys (`earliest end 2026-12-10`), `v0.7.0`, and C10 completed in Phase 68.
  - Add latest-migration pointer check (`migrations/0001–{latest}` in `docs/STATUS.md` and `docs/ROADMAP-1.0.md`) to `check_release.drift()` so CI catches migration doc drift on every PR.
- **Zero-dependency Cross-Language HTML / `safeFragment` contract**:
  - Fix the 4 live sidecar ↔ plugin sanitizer mismatches discovered by recon (`inspector.py` `<pre>`/`<strong>` and `s-takes_part`/`s-found_out` vs `inspector.ts` `TAGS`/`SECTION`/`aria-hidden`).
  - Commit `fixtures/unit/panel-html-contract-v1.json` + Python test (`apps/sidecar/tests/test_panel_html_contract.py`) + Vitest test (`adapters/pocketrisu-plugin/test/panel-html-contract.test.ts`) verifying zero dropped tags and zero stripped attributes across every embedded view/inspector/timeline surface.

---

## Out of scope

- Any database schema migration (`migrations/0046+` belongs to Phase 75).
- Any packet policy version change or default policy/normalizer/extractor promotion (Phase 76).
- Any structural refactor of `packet.py` `PolicySpec`, `retrieval.py` package split, `api.py` router split, or `ui.ts` module split (Phase 74).
- Standalone browser editing/write console (`Authorization: Bearer` interactive mutations in `/views/*` belong to Phase 77).
- Any paid LLM or embedding API calls.

---

## Security & Verification Plan

1. **Auth & Transport Boundaries**:
   - Verify `?token=` works on `GET`/`HEAD` (`/inspector`, `/views/*`, `/v1/health`) and returns `401` on `POST`/`PUT`/`DELETE` (`/v1/config`, `/v1/conversations/{id}/delete`, `/v1/sync/reconcile`, `/v1/conversations/{id}/repairs`).
   - Verify invalid `Authorization` header is never overridden by valid `?token=`.
   - Verify `host_allowed()` rejects `[evil.com]`, `[evil.com]:8790`, `[::1]junk`, `[127.0.0.1]`, `[::1]:99999`, `localhost:evil`, and accepts `[::1]`, `[::1]:8790`, `[2001:db8::1]`, `127.0.0.1:8790`, `localhost`.
   - Verify security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Content-Security-Policy`) are present on API and HTML responses without breaking CORS or browser navigation.
2. **File/Archive Handling**:
   - Verify `archive.check_archive` rejects >21 ZIP members, oversized spoofed `manifest.json`, uncompressed size exceeding cap, `bool` manifest counts, and JSONL lines exceeding `MAX_LINE_BYTES`.
3. **XSS & DOM Safety**:
   - Zero `innerHTML`/`outerHTML`/`insertAdjacentHTML`/`document.write`/`eval` added in TS or Python HTML/JS.
   - Cross-language `panel-html-contract-v1.json` proves every embedded sidecar fragment passes `safeFragment()` with zero stripped elements or attributes.
   - All `views.STYLE` rules stay strictly `.nmos`-scoped with zero `@import` or `url(`.
4. **Concurrency & Secret Isolation**:
   - Verify `PUT /v1/config` rolls back cleanly on DB failure without exposing uncommitted state to concurrent readers.
   - Verify `packet-v21` `forgot_lines` and `gone_lines` block/redact secrets when the kept-from character is matched via an alias.
5. **Golden & Generation-Key Invariance**:
   - All Phase 60 golden files (`test_phase60_views_unchanged.py`), existing packet replay tests, and active generation-key tests remain 100% green.
6. **Zero-Call Full Test Gates**:
   - Plugin: `npm test`, `npm run typecheck`, `npm run build`.
   - Sidecar (`NMOS_TEST_REQUIRE_DB=1`): full `uv run pytest` suite including new Phase 73 tests, `test_compose_env.py`, `test_docs_consistency.py`, `test_plugin_build.py`, `test_panel_html_contract.py`, `test_upgrade.py`.
   - Scoped high-risk self-review (`AGENTS.md §14`) over full `git diff origin/main...HEAD`.

---

## Verification

All checks run zero-call on `feat/phase73-wave0-fixes-and-ci` against local PostgreSQL 16 (`NMOS_TEST_REQUIRE_DB=1`), 2026-11-30:

- **Full sidecar suite (`NMOS_TEST_REQUIRE_DB=1 uv run pytest -q`)**: **3,814 passed / 0 failed** in `806.88s` (`0:13:26`), including all 37 new Wave 0 / security / concurrency / pooling / recall / browser-views tests in `apps/sidecar/tests/test_phase73_wave0.py`, `test_panel_html_contract.py`, `test_compose_env.py`, `test_phase60_views_unchanged.py`, `test_upgrade.py`, `test_docs_consistency.py`, and `test_plugin_build.py`.
- **Post-self-review targeted sidecar rerun (`test_phase73_wave0.py`, `test_summaries.py`, `test_phase60_coverage.py`, `test_tier1_canon_state_coverage.py`, `test_phase60_views_unchanged.py`, `test_panel_html_contract.py`, `test_plugin_build.py`, `test_docs_consistency.py`, `test_compose_env.py`)**: **121 passed / 0 failed** in `29.31s`.
- **Plugin suite + typecheck + build (`npm test && npm run typecheck && npm run build`)**: **45 test files / 601 passed / 0 failed** (`6.30s`, including 6 new UX tests in `adapters/pocketrisu-plugin/test/phase73-ui.test.ts` and `adapters/pocketrisu-plugin/test/panel-html-contract.test.ts`), `tsc --noEmit` 0 errors, built `adapters/pocketrisu-plugin/dist/nmos-pocketrisu.js` (**build `ee18b12c221c`**).
- **Cross-language HTML/`safeFragment` contract**: 18 live embedded fragments in `fixtures/unit/panel-html-contract-v1.json` verified across Python & Vitest with **0 dropped elements and 0 stripped attributes** (all 4 mismatches — `<pre>`, `<strong>`, `#s-takes_part`/`#s-found_out`, `aria-hidden` — aligned).
- **Release & docs drift check (`uv run python ../../tools/check_release.py v0.7.0`)**: exit 0 (0 drift errors, including continuous `migrations/0001–0045` check across `docs/STATUS.md` and `docs/ROADMAP-1.0.md`).
- **Scoped high-risk self-review (`AGENTS.md §14`)**: reviewed full diff across `api.py`, `archive.py`, `calls.py`, `config.py`, `coverage.py`, `facts.py`, `inspector.py`, `llm.py`, `models.py`, `quotes.py`, `rerank.py`, `retrieval.py`, `summaries.py`, `uploads.py`, `views.py`, `tools/replay_sequence.py`, `docker-compose.yml`, `deploy/docker-compose.yml`, and all 5 modified plugin `.ts` files. Confirmed zero new runtime dependencies, zero added `innerHTML`/`outerHTML`/`document.write`/`eval`, fail-open pooling & strict total deadlines, atomic `RuntimeSnapshot` post-commit publish, `?token=` GET/HEAD-only enforcement, strict IPv6 `host_allowed`, security response headers, archive DoS caps, and `packet-v21` alias secret isolation. Self-review caught and fixed 4 edge cases before commit:
  1. `summaries.py:_secrets_fp`: included `subject` and `predicate` in the `_HELD_CACHE` key so valueless secret identity changes always invalidate cached `held()` results (verified by new unit assertion in `test_phase73_wave0.py`).
  2. `views.py:_secret_status`: stripped `<span class="rp"[^>]*></span>` in standalone read-only browser mode (`embed=False`).
  3. `llm.py:_ensure_async_pool` / `_async_post`: cancelled & awaited pending tasks before closing the shared daemon event loop on `close_http_pools()` teardown, eliminating `RuntimeError: Event loop is closed` log noise.
  4. `ui.ts` Escape handler: directly closed `factAddCard` whenever visible (`style.display !== 'none'`) even when loading/error states omit a cancel button.

**Open**: PR creation / owner review, live PocketRisu desktop + mobile smoke check (re-import build `ee18b12c221c`), and owner go-ahead for Phase 74 (`W1-1`–`W1-3`).
