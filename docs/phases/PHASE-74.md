# Phase 74 — Zero-Behavior Structural Refactoring (`W2-5`: `PolicySpec`, `retrieval/` Package, `api.py` Routers, `ui.ts` Modules & UI Cycle Removal)

Status: **implemented & locally verified** on `feat/phase74-modular-refactor` (stacked on Phase 73 PR #356), 2026-11-30 (owner approved `v0.8.0` Master Plan decision 5 & Phase 74 kickoff after PR #356; zero DB migrations, zero paid LLM calls, zero generation-key changes, zero behavior/policy/golden changes, zero quiet-weeks reset; ready for PR/owner review before Phase 75).

**Risk classification** (`AGENTS.md §14`): **Medium (zero-behavior structural refactor)** — touches `packet.py`, `retrieval.py`, `api.py`, `views.py`/`inspector.py`, and `ui.ts` purely structurally. Because these modules host critical request-path, security, and recall code, a full diff-scoped `§14` self-review and byte-identical golden / generation-key / replay / contract verification are mandatory before completion.
- **Invariants pinned**:
  1. **Zero behavior change across all 22 packet policies (`packet-v0`..`packet-v21`)**: exact `PolicySpec` truth-table identity, exact `vars(packet)` `*_POLICIES` / `POLICIES` / `DEFAULT_POLICY` / `NON_ASCII` / `_V8` re-exports (including object identity `api.POLICIES is packet.POLICIES`).
  2. **Zero generation-key or normalizer drift**: `clean_text` (`clean-v3`), `clean_text_v4` (`clean-v4`), and every projection/extractor/canon/summary/reveal generation key stay byte-identical.
  3. **100% monkeypatch & import compatibility**: `nmos_sidecar.retrieval` preserves all 179 exported symbols + re-exported sibling modules with live attribute sync across submodules; `nmos_sidecar.api` preserves all module-level symbols and resolves monkeypatched callables (`api.memory_view`, `api.retrieve`, `api.card_of`, `api.reparse_conversation`, `api.rebuild_state`, `api.sync_rules`, `api.Embedder`, `extraction.*`, `summaries.*`) dynamically at call time.
  4. **Zero circular imports in UI/rendering & `retrieval/`**: `views.py` / `inspector.py` / `memorymap.py` / `notes.py` / `divergence.py` share pure helpers in `ui_common.py`, eliminating the `inspector <-> memorymap` cycle and all 11 deferred imports in `views.py`.
  5. **100% plugin & HTML contract invariance**: `ui.ts` preserves all 7 public exports (`Tab`, `HudControl`, `PanelDeps`, `repairTone`, `repairIcon`, `archiveName`, `openPanel`), passes `tsc --noEmit`, all Vitest suites, `panel-html-contract`, and builds a clean `dist/nmos-pocketrisu.js` verified by `test_plugin_build.py`.

---

## Why

Before building Phases 75–78 (`W2-1` scale/resilience, `W2-2` `packet-v22`, `W2-3` Trace X-Ray & full browser console, `W2-4` hierarchical arc summaries), the `v0.8.0` audit (`nmos_upgrade_audit_report.md`, Master Plan decision 5) identified 4 high-friction monoliths that amplify regression risk whenever features change:

1. **`packet.py` (1,210 lines, 35 `*_POLICIES` frozensets)**: every new policy version (`packet-v22` in Phase 76) currently requires hand-editing 35 separate frozenset declarations plus `POLICIES`, `NON_ASCII`, `_V8`, and `_V20_MARKS` — easy to miss one set and silently break policy behavior.
2. **`retrieval.py` (3,595 lines, 179 symbols)**: mixes query embedding/prefetch, lexical/keyword SQL, forensic quote queries, stale/ended-role pruning, scene aliases/pins/notes, v21 formatting/secret gates, section builders, `gather()` (562 lines), and `retrieve()` (260 lines) in one file.
3. **`api.py` (3,202 lines, 100 routes inside one `create_app` closure)** and **`views.py` / `inspector.py` / `memorymap.py` coupling**: 100 routes share closure state inside one ~3,000-line function; `inspector.py <-> memorymap.py` forms a live circular dependency requiring deferred imports, and `views.py` carries 11 function-local deferred imports plus 28 imports from `inspector.py`.
4. **`adapters/pocketrisu-plugin/src/ui.ts` (5,280 lines)**: styles, DOM helpers, repair forms, Author's Note Studio, Carry/Pins, Orphans, Restore, per-chat cards, Inspector `enhance()`, Settings forms/groups, and the persistent shell all live inside one 4,700-line `render()` function.

---

## What it does

### 1. Declarative `PolicySpec` Registry (`apps/sidecar/src/nmos_sidecar/policies.py` + `packet.py`)
- Add pure stdlib-only leaf module `apps/sidecar/src/nmos_sidecar/policies.py` defining:
  - `@dataclass(frozen=True) class PolicySpec` capturing every policy capability (`name`, `version`, `reserving`, `non_ascii`, and all 35 boolean policy flags matching `packet-v0`..`packet-v21`).
  - `POLICY_SPECS: dict[str, PolicySpec]` and `policy_spec(policy: str) -> PolicySpec` (returning a safe fallback matching prior `NON_ASCII.get(policy, 1.5)` / `policy != "packet-v0"` / `False` flags for unregistered strings).
  - Derive `POLICIES`, `DEFAULT_POLICY`, `NON_ASCII`, `_V8`, and all 35 `*_POLICIES` `frozenset` constants directly from `POLICY_SPECS` (single source of truth).
- Re-export `PolicySpec`, `POLICY_SPECS`, `policy_spec`, `POLICIES`, `DEFAULT_POLICY`, `NON_ASCII`, `_V8`, and all 35 `*_POLICIES` in `packet.py` (with zero extra `*_POLICIES`-suffixed globals so `vars(packet)` invariants stay exact).
- Update `packet.py` (`fill`, `compile_lines`) to consult `policy_spec(policy)` directly while preserving exact behavior and all legacy exports.

### 2. `retrieval/` Package Decomposition (`apps/sidecar/src/nmos_sidecar/retrieval/`)
- Replace monolithic `apps/sidecar/src/nmos_sidecar/retrieval.py` with a strict 6-layer, zero-cycle package:
  - Layer 0: `options.py` (`RecallOptions`, `Gathered`, `Shown`, caps, `asked_keys`, `filled`, `compile_gathered`, `rested`, `below_floor`), `embedding.py` (`QueryEmbedding`, `Prefetched`, `prefetched`, `sem_query`, `query_prefix`).
  - Layer 1: `lexical.py` (lexical/keyword/particle SQL, `fuse`, `rerank_doc`, `reranked_above`, head DB helpers), `casting.py` (aliases, titles, persona threads/names, scene cast, pins, `entity_note_lines`).
  - Layer 2: `forensic.py` (quote route DB queries), `stale.py` (replaced-value & ended-role pruning), `gating.py` (v21 formatting, condition slots, guise, mode/rest, excerpt/state secret gates).
  - Layer 3: `cast_section.py` (cast groups, gone/return marks, settled & told lines), `epistemic.py` (beliefs, forgot, regression & carry/story helpers).
  - Layer 4: `pipeline.py` (`gather`).
  - Layer 5: `runner.py` (`_log`, `NULL_COVERAGE`, `retrieve`).
  - Layer 6: `__init__.py` — re-exports all 179 symbols plus sibling module references (`time`, `rerank`, `scene`, `summaries`, etc.) and binds `_RetrievalModule` (`types.ModuleType` subclass) propagating `__setattr__`/`__delattr__` to submodules so every `monkeypatch.setattr(retrieval, ...)` and `patch.object(retrieval, ...)` works transparently with zero hot-path overhead.

### 3. UI Shared Helper Extraction & Circular Import Removal (`ui_common.py`)
- Extract the self-contained 46-symbol pure UI/i18n/badge/repair/staleness helper closure (including `T`, `_t`, `FAVICON`, `_TURN_HREF`/`turn_links`/`turn_link`, `pairs`, `stale`, `fact_line_text`, repair markers, feeling badges) into `apps/sidecar/src/nmos_sidecar/ui_common.py` (zero dependency on `retrieval`, `scene`, `summaries`, `timeline`, `memorymap`, `readmodel`, `packet`, `tokens`, or `views`).
- Re-export all moved symbols from `inspector.py` for 100% test/caller compatibility.
- Hoist `from .memorymap import told_chains` to top level in `inspector.py` (breaking the `inspector <-> memorymap` cycle via `memorymap.py` importing `pairs` from `ui_common.py`).
- Decouple `views.py`, `notes.py`, and `divergence.py` from importing `inspector.py`, and hoist all 11 deferred imports in `views.py` (`memorymap`, `timeline.circles`, `ui_common`) to top level.

### 4. `api.py` `APIRouter` Split (`apps/sidecar/src/nmos_sidecar/routes/`)
- Introduce typed `AppContext` (`routes/_ctx.py`) holding runtime snapshot accessors (`snap`, `publish`, `configuration`, `activate`, `startup_steps`, `schedule_held`), locks (`config_lock`, `held_lock`, `held_seen`), `plugins`, `spool`, `auth`, `delay`, and shared cross-domain read helpers (`view_of`, `head_turn`, `carried_of`, `carry_data`, `coverage_view`, `retryable`, `repair_rows`, `state_flags`, `attention_held`, `attention_inputs`, `with_told`).
- Split all 100 routes from `create_app` into 10 domain `APIRouter` modules registered in identical route order:
  - `routes/health.py` (4 routes)
  - `routes/sync.py` (5 routes)
  - `routes/traces.py` (3 routes)
  - `routes/conversations.py` (26 routes)
  - `routes/carry.py` (4 routes)
  - `routes/repairs.py` (12 routes)
  - `routes/archive.py` (7 routes)
  - `routes/config.py` (10 routes)
  - `routes/views.py` (18 routes)
  - `routes/inspector.py` (11 routes)
- Preserve every module-level symbol on `nmos_sidecar.api` and resolve all monkeypatchable callables (`api.memory_view`, `api.retrieve`, `api.card_of`, `api.reparse_conversation`, `api.rebuild_state`, `api.sync_rules`, `api.Embedder`, plus module-qualified `extraction.*`/`summaries.*`) dynamically at call time.

### 5. `ui.ts` Incremental ES Module Split (`adapters/pocketrisu-plugin/src/ui-*.ts`)
- Extract cohesive zero-behavior ES modules beside `src/ui.ts` (bundled identically by `esbuild` into `dist/nmos-pocketrisu.js`):
  - `src/ui-styles.ts` (panel CSS)
  - `src/ui-dom.ts` (shared DOM helpers, types, constants, `repairTone`, `repairIcon`, `archiveName`)
  - `src/ui-notes.ts` (Author's Note Studio & legacy note card)
  - `src/ui-carry.ts` (`showCarry` + `showPins`)
  - `src/ui-orphans.ts` (orphan bulk cleanup card)
  - `src/ui-restore.ts` (export & chunked restore cards)
  - `src/ui-chat-cards.ts` (worker/chat/usage/mode/replies-only/status-windows cards)
  - `src/ui-repairs.ts` (preview engine, inline repair controls/forms, `buildFactAdd`, entity cards)
  - `src/ui-inspector.ts` (`enhance`, `loadGraph`, `loadTimeline`, `showMark`, `place`/`restore`)
  - `src/ui-settings.ts` (settings cards, status parser rules, dirty/load/save, model-change modal, 2-column groups)
- Keep `src/ui.ts` as a clean coordinator (~900–1,100 lines) re-exporting all 7 public symbols (`Tab`, `HudControl`, `PanelDeps`, `repairTone`, `repairIcon`, `archiveName`, `openPanel`).

---

## Out of scope

- Any new retrieval feature, policy (`packet-v22`), budget change, or default policy/normalizer promotion (Phase 76).
- Any DB migration or performance caching/indexing change (Phase 75).
- Any new UI screen, Trace X-Ray, or standalone browser editing feature (Phase 77).
- Any new runtime Python or npm dependency.
- Any paid LLM or embedding call.

---

## Verification Plan

1. **New structural invariance test suite (`apps/sidecar/tests/test_phase74_refactor.py`)**:
   - Exhaustively asserts `PolicySpec` / `POLICY_SPECS` / `policy_spec()` equivalence against all 22 policies (`packet-v0`..`packet-v21`), all 35 `*_POLICIES` frozensets, `NON_ASCII`, `_V8`, `DEFAULT_POLICY`, and unknown-policy fallback.
   - Verifies zero circular imports across `policies`, `packet`, `retrieval/*`, `ui_common`, `views`, `inspector`, `memorymap`, `notes`, `divergence`, `routes/*`, and `api` (fresh-import graph & AST check for 0 deferred imports in `views.py` and `inspector.py`).
   - Verifies `retrieval` monkeypatch propagation across submodules and `api` exact 100-route path/method inventory.
   - Verifies generation keys across all compilers (`extract-v16`..`v21`, `canon-v1`/`v2`, `summarize`, `reveal`, `embed`, `clean-v3`/`v4`) remain unchanged.
2. **Full zero-call verification gates**:
   - Plugin: `npm test`, `npm run typecheck`, `npm run build` + `test_plugin_build.py` + `panel-html-contract`.
   - Sidecar (`NMOS_TEST_REQUIRE_DB=1`): full `uv run pytest -q` suite (including all replay, golden byte-identity, views, inspector, upgrade, compose, docs consistency, and new Phase 74 invariance tests).
   - `tools/check_release.py v0.7.0` exit 0.
   - Full diff-scoped `AGENTS.md §14` self-review.

---

## Verification

All checks run zero-call on `feat/phase74-modular-refactor` (stacked on Phase 73 PR #356) against local PostgreSQL 16 (`NMOS_TEST_REQUIRE_DB=1`), 2026-11-30:

- **Full sidecar suite (`NMOS_TEST_REQUIRE_DB=1 uv run pytest -q --ignore=tests/test_plugin_build.py`)**: **3,818 passed / 0 failed** in `869.19s` (`0:14:29`), including all 6 new structural invariance tests in `apps/sidecar/tests/test_phase74_refactor.py`, all packet/replay/golden byte-identity tests (`test_phase60_views_unchanged.py`, `test_tier2_packet_v21.py`, `test_phase60_pins.py`, `test_k43_diagnosis.py`), all upgrade tests, and all Phase 73 Wave 0 tests.
- **Plugin build, contract, invariance & docs bundle (`test_plugin_build.py`, `test_panel_html_contract.py`, `test_phase74_refactor.py`, `test_docs_consistency.py`)**: **11 passed / 0 failed** in `1.64s` (**3,820 total sidecar tests passing**).
- **Plugin suite + typecheck + build (`npm run typecheck && npm test && npm run build`)**: `tsc --noEmit` 0 errors (`strict: true`, `noUncheckedIndexedAccess: true`), Vitest **45 test files / 601 passed / 0 failed** (`6.74s`), built `adapters/pocketrisu-plugin/dist/nmos-pocketrisu.js` (**build `d3078b70cda7`**).
- **Release & docs drift check (`uv run python ../../tools/check_release.py v0.7.0`)**: exit 0 (0 drift errors).
- **Structural metrics**:
  - `policies.py` (131 lines, pure stdlib leaf) + `packet.py`: single-source `PolicySpec` deriving all 35 `*_POLICIES`, `POLICIES`, `NON_ASCII`, and `_V8`.
  - `retrieval.py` (3,595 lines) → `retrieval/` 12-file 6-layer acyclic package (`159–682` lines/file) with `_RetrievalModule` live monkeypatch sync.
  - `ui_common.py` (938 lines, 48 shared pure helpers): `inspector.py` reduced from `2,430` → `1,564` lines, **0 deferred imports** across `ui_common.py`, `views.py`, `inspector.py`, `memorymap.py`, `notes.py`, and `divergence.py`, and **0 imports from `inspector.py`** in `views.py`, `memorymap.py`, `notes.py`, and `divergence.py`.
  - `api.py` (`3,202` → `541` lines) + `routes/` (`_ctx.py` + 10 domain `APIRouter` modules, `52–584` lines/file): exact 100/100 mounted `(method, path)` parity verified against Phase 73 HEAD.
  - `adapters/pocketrisu-plugin/src/ui.ts` (`5,280` → `1,135` lines) + 10 sibling `ui-*.ts` ES modules (3-layer zero-cycle DAG, byte-identical 36,741-char CSS, exact 7 public exports preserved).
- **Scoped self-review (`AGENTS.md §14`)**: verified full diff against Phase 73 base (`c780819`). Confirmed zero new runtime dependencies, zero added `innerHTML`/`outerHTML`/`insertAdjacentHTML`/`document.write`/`eval`, byte-identical CSS and embedded HTML contracts, all Phase 73 W0-4 UX fixes preserved verbatim across `ui*.ts`, dynamic `api.<fn>` resolution for all monkeypatched API callables, clean `lifespan` `spool.close()`/`pool.close()` teardown, and exact generation-key invariance across all compilers. One defect caught and fixed during extraction (`@contextmanager` decorator on `turn_links` moved from `inspector.py` onto `ui_common.py`).

**Open**: stacked PR creation / owner review and go-ahead for Phase 75 (`W1-3` + `W2-1` + `W1-2` Perf, migration `0046`).
