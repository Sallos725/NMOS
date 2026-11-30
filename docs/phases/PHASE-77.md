# Phase 77 — Trace X-Ray, Full Browser Edit Console & RP Curation UX (`W1-2` UX + `W2-3` + Browser Edit)

Status: **approved** (owner approved `v0.8.0` Master Plan D6/D9 and Phase 77 kickoff on 2026-11-30 after PR #358 fix & PR #359 creation).  
Risk level: **Medium** (UI + standalone browser authenticated mutation console via `Authorization: Bearer` + per-request CSP nonces; **0 DB migrations, 0 paid LLM/embedding calls, 0 recall/generation/golden changes**).

---

## 1. Scope & Goals

Delivers the complete `v0.8.0` observability, browser management, and RP curation UX layer on branch `feat/phase77-xray-browser-console-ux` (stacked on Phase 76 PR #359):

1. **Panel Trace X-Ray, Recent 20 Switcher & 1-Click Zero-Cost `/replay` Diff (`W2-3`)**:
   - Sidecar: enrich `readmodel.traces()` (`GET /v1/conversations/{id}/traces?limit=20`) with `policy`, `budget_tokens`, `placed_count`, and `dropped_count`; extend `GET /v1/trace/{id}/replay` with optional `budget` (`0..20000`) and `normalizer` (`clean-v4` | `clean-v3`) query params (zero reranker/LLM calls).
   - Plugin: new Layer-1 module `ui-traces.ts` wired into Diagnostics (`X-Ray` sub-view) providing a recent-20 request switcher, "Placed vs Excluded" ("전달됨 vs 제외 사유") ledger with plain-language reason pills (`budget`, `repeats`, `below_floor`, `resting`, `state_cap`, `story_cap`, `cast_cap`, `withheld`), token/latency/intent/2-Hop/rerank header metrics, and 1-click zero-cost `/replay` policy/normalizer/budget diff (`+` added / `-` removed / token delta).
2. **Settings 2-Tier Collapse, `This Chat` Scope Lock, Reranker Test & Combined Timeout Guard (`W2-3`)**:
   - Sidecar: add `runtime.test_rerank()` and `kind="rerank"` support to `POST /v1/config/test` (with host-bound `rerank_api_key` withholding in `key_for()`); expose active `policy` and `normalizer` on `GET /v1/health` and active `packet_policy` on `GET /v1/config`.
   - Plugin: collapse expert/secondary controls inside Settings cards into `<details class="adv-fold">` tiers while keeping all form inputs mounted for dirty tracking; lock chat-specific cards in `showChatPage()` when inspecting a non-host chat (`This Chat` scope lock banner with explicit 1-click unlock); add Reranker connection Test button (`POST /v1/config/test`, `kind: 'rerank'`) and live `embed_timeout_ms + rerank_timeout_ms` combined timeout guard against `deadline_ms` (`form.ts:combinedTimeoutTooLong`).
3. **Explorer Filter Persistence, Search Debounce, Truncation Badge & Home Version-Mismatch / Active Policy Badge (`W1-2` UX)**:
   - Sidecar: render plain `<span class="v-tag k-warn v-trunc">{shown}/{total}</span>` badges inside Explorer section headers whenever an Explorer list exceeds its render cap (`facts[:300]`, `pairs[:100]`, `threads[:100]`, `epistemic[:100]`, `items[:100]`, `entities[:150]`, `canon[:200]`) with zero new tags or attributes.
   - Plugin: persist Explorer filters (`cat`, `query`, `who`, `canon`) per conversation across reloads/repairs; debounce search input (`140 ms`, immediate flush on clear/`Enter`); surface plugin version-mismatch warning + matching-plugin download button and active engine badge (`packet-v22 · clean-v4`) on Dashboard Home (`refreshHomeQuick`); update `carry.policy_note` for `packet-v22` default.
4. **`fact_add` Entity Autocomplete & Past Turn Selection (`W2-3`)**:
   - Sidecar: add optional `turn: int | None` query filter to `GET /v1/conversations/{id}/messages` AND optional `turn`-based anchor resolution on `RepairRequest(kind="fact_add", turn=N)` when `item` is omitted (preserving exact existing `item=<host_logical_id>` semantics).
   - Plugin: populate type-filtered `<datalist>` autocomplete options from `/v1/conversations/{id}/entities` for `subject`, `object`, and `hidden_from`, plus a past-turn jump control (`turn` input + load button) in `factAddCard`.
5. **Standalone Browser `/views/*` Full Edit Console (`D6`)**:
   - Sidecar (`views.py`, `routes/views.py`, `api.py`): keep all `embed=True` fragments and `/inspector/*` goldens **100% byte-identical**. On standalone browser `/views/*` (`embed=False` only):
     - Emit per-request cryptographic CSP nonce (`secrets.token_urlsafe(18)`) on `<style nonce="...">` and `<script nonce="...">` with header `Content-Security-Policy: default-src 'none'; img-src data:; style-src 'nonce-…'; script-src 'nonce-…'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'` (zero `'unsafe-inline'`) and `Cache-Control: no-store`.
     - Render interactive edit drawers, `entity_note` controls, `fact_add`, and Attention bulk checkboxes in standalone `/views/*` hydrated by a static DOM-only console script (`CONSOLE_JS`).
     - Auth compatibility with Phase 73 `?token=` GET/HEAD-only: `CONSOLE_JS` captures `?token=` into an **in-memory closure variable only** (never `localStorage`/`sessionStorage`/`window`/DOM), strips `?token=` from the URL bar via `history.replaceState`, sends `Authorization: Bearer <token>` on all `fetch('/v1/...')` requests, and offers an inline `<input type="password">` unlock bar on HTTP 401.

---

## 2. Non-Negotiable Invariants & Security Verification Plan

- **Zero DB migrations, zero paid LLM/embedding calls, zero new runtime dependencies** (Python or npm).
- **Golden & Contract Preservation**:
  - `embed=True` panel fragments (`views.memory`, `views.person`, `views.explore`, `views.attention`, `views.hub`) remain byte-identical on non-truncated fixtures (`test_phase60_views_unchanged.py`, `test_panel_html_contract.py`).
  - `/inspector/c/{cid}` standalone golden remains byte-identical (`test_phase60_views_unchanged.py`).
  - Plugin 3-layer zero-cycle UI DAG (`ui-dom`/`ui-styles` L0 → `ui-*.ts` incl. `ui-traces.ts` L1 → `ui.ts` L2) and all 7 public exports of `ui.ts` remain intact.
- **Security Verification Checklist (`mandatory-secure-web-skills`)**:
  - Zero `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write` in standalone browser `views.py` JS and plugin UI modules.
  - Zero `localStorage` / `sessionStorage` storage of auth Bearer tokens (in-memory closure + `history.replaceState` strip only).
  - Zero native `alert()`, `confirm()`, `prompt()` calls.
  - `?token=` remains strictly rejected (`401`) on `POST`/`PUT`/`DELETE`; standalone browser console mutates exclusively via `Authorization: Bearer`.
  - Per-request CSP nonces + `connect-src 'self'` + `frame-ancestors 'none'` + `Cache-Control: no-store` on `/views/*`.
  - Host-bound `rerank_api_key` withholding verified on `POST /v1/config/test` (`kind="rerank"`).
  - Parameterized SQL only in `readmodel.py` and `routes/conversations.py`.

---

## 3. Out of Scope

- Phase 78 hierarchical arc summaries (`scene → arc → story`, migration `0047`).
- Live deployment to `6113` / `6003` or any paid LLM/embedding calls.

---

## 4. Verification

All checks ran zero-call against local PG16 (`NMOS_TEST_REQUIRE_DB=1`) on `feat/phase77-xray-browser-console-ux` (2026-11-30):
- **Plugin (`adapters/pocketrisu-plugin`)**:
  - `npm run typecheck` (`tsc --noEmit`): **0 errors**.
  - `npm test` (`vitest run`): **47 test files / 623 passed / 0 failed** (`6.75s`, incl. `test/phase77-ui.test.ts` 8/8, `test/panel-html-contract.test.ts` 4/4, updated `test/carry.test.ts` & `test/dom.test.ts`).
  - `npm run build`: succeeded — plugin build hash **`4fa071a15a77`** (`adapters/pocketrisu-plugin/dist/nmos-pocketrisu.js`).
- **Sidecar (`apps/sidecar`)**:
  - Expanded 18-suite verification (`test_phase77_xray_console.py`, `test_phase73_wave0.py`, `test_phase74_refactor.py`, `test_views.py`, `test_memorymap.py`, `test_phase60_views_unchanged.py`, `test_phase69_views.py`, `test_phase70_entity_notes.py`, `test_panel_html_contract.py`, `test_config_api.py`, `test_repairs.py`, `test_plugin_build.py`, `test_docs_consistency.py`, `test_compose_env.py`, `test_packet_ledger.py`, `test_sidecar_integration.py`, `test_phase60_rerank*.py`, `test_inspector.py`): **415 passed / 0 failed** (`86.30s`).
  - `embed=True` panel fragments and standalone `/inspector/c/{cid}` goldens verified 100% byte-identical (`test_phase60_views_unchanged.py`, `test_panel_html_contract.py`).
  - `python3 tools/check_release.py v0.7.0`: exit **0** (0 drift).
- **Security & `§14` Self-Review**:
  - Caught & fixed 3 edge cases before commit: (1) `routes/config.py` `kind="rerank"` payload alignment supporting both short (`url`/`model`/`api_key`/`timeout_ms`/`format`) and plugin-prefixed (`rerank_*`) keys plus explicit `None` guard on `format`; (2) `views.py` standalone browser console `encodeURIComponent(cid)` / `encodeURIComponent(item)` URL path encoding; (3) `views._svg` replaced inline `style="font-size:..."` with `data-fs` + CSSOM for zero inline `style="..."` attributes under strict `style-src 'nonce-...'`.
  - Static security audit confirmed **zero** `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `localStorage`, `sessionStorage`, `alert(`, `confirm(`, `prompt(`, or `'unsafe-inline'` across all Phase 77 browser & plugin files; `?token=` stays rejected (`401`) on `POST`/`PUT`/`DELETE`; per-request CSP nonces + `connect-src 'self'` + `Cache-Control: no-store` verified on all 8 `/views/*` routes; host-bound `rerank_api_key` withholding verified.
