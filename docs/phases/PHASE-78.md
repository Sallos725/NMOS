# Phase 78 — Hierarchical Arc Summaries (`scene → arc → story`, `W2-4`, K35 & K30, Migration `0047`)

Status: **approved** (owner approved `v0.8.0` Master Plan D1/D2/D4/D9 and Phase 78 kickoff after Phase 77 PR #360 on 2026-11-30).  
Risk level: **High** (additive migration `0047_summary_arc.sql`, `scene → arc → story` hierarchy, read-time & write-time sentence-level secret masking against K30 blackouts, branch inheritance, archive round-trip, and ADR 0027 historical replay compatibility; **0 paid LLM/embedding calls in CI/verification, 0 generation-key changes, 0 unsolicited backfill calls on upgrade**).

---

## 1. Scope & Goals

Final implementation phase of the `v0.8.0` campaign (`feat/phase78-hierarchical-arc-summaries`, stacked on Phase 77 PR #360), closing **K35** (unbounded quadratic `story_prompt` input growth on 1,000+ turn chats) and **K30** (whole-`<Story>` blackouts when a single sentence touches a kept secret in front of an excluded character):

1. **Additive Migration `0047_summary_arc.sql`**:
   - Widens `summary_level_check` on `summary.level` from `('scene', 'story')` to `('scene', 'arc', 'story')`.
   - Zero table rewrites, zero column renames, zero data backfill; reuses `summary_window` unique partial index and Phase 75's `summary_conversation_level_window` scale index.
2. **Immutable Hierarchical Arc Rollups (`scene → arc → story`, K35)**:
   - Every `ARC_SIZE = 5` consecutive complete scenes (`40` turns) roll up once into an immutable `level = 'arc'` summary (`ARC_CHARS = 1800`, `ARC_PROMPT`, `members = [scene_id_0..4]`, `window_key = members_key(members)`).
   - Chats with `< ARC_SIZE` (1–4) scenes keep the exact flat `scene → story` path (zero extra calls, 100% legacy behavior).
   - Chats with `>= ARC_SIZE` (5+) scenes schedule missing/stale `arc` rollups before building `story` from `[arc_0, ..., arc_{m-1}, *tail_scenes]` (`0..4` trailing scenes), storing `coverage = {"scenes": N, "arcs": M, "tail_scenes": T, "secrets": [...]}` and hard-capping `story_prompt` input at `STORY_INPUT_CHARS = 24_000` (preserving the earliest arc, newest arcs, and all trailing scenes in full) so 1,000–5,000+ turn chats stay bounded.
   - **Zero-waste upgrade**: `summaries.VERSION`, `REVISION = 1`, `SCENE_PROMPT`, `STORY_PROMPT`, and `summarizer()` generation keys remain **byte-identical** — upgrading existing chats queues **0 unsolicited scene rewrites**; legacy flat `story` rows continue serving seamlessly until new scenes or explicit `extract-history` / `schedule_stale` advance them.
   - **Invariant 7 (Immediate Masking)**: `_CURRENT`, `_arcs()`, and `_story()` validate arc `members` against exact current scene IDs and story `members` against `current_scene_ids ∪ current_arc_ids` (ordered by covered scene count `coalesce((coverage->>'scenes')::int, cardinality(members)) DESC`). Editing/deleting a turn inside scene 2 masks scene 2, arc 0, and story immediately while arcs 1+ stay untouched and cached.
3. **Sentence-Level Secret Masking & Prompt Guard (K30)**:
   - Pure `split_sentences(text)` and `mask_leaks(text, secrets, present)` in `summaries.py`:
     - Fast-path return when `leaks(text, secrets, present)` is empty.
     - Filters out leaking sentences AND iteratively re-checks the rejoined text against `leaks(cleaned, secrets, present)` until **guaranteed zero residual leak** (catching cross-sentence fragments).
     - Falls back to full hold (`""`, emitting `secret_gate` in `hidden_entries`) when 0 safe sentences remain or when `unlisted(row, secrets)` is non-empty (late secret never bypasses full hold).
   - **Write-time sanitization**: `process()` (`arc` and `story`) sanitizes each input scene/arc with `mask_leaks(..., everyone)` before building `arc_prompt` / `story_prompt`, falling back to `"(left out: it repeats a secret)"` only when 0 safe sentences remain.
   - **Read-time serving**: `packet_lines(..., mask_sentences=v22)` applies sentence masking under `packet-v22` (and offers a matching `arc` fallback in `<Story>` when no individual `scene` matches `SCENE_MIN`), while leaving `packet-v8`..`packet-v21` byte-identical for ADR 0027 historical replay.
4. **Full Lifecycle Integration (Branch, Archive, Usage/HUD, Inspector, Views, `extract-history`)**:
   - `branch.py:_plan_summaries()`: inherits complete `arc` summaries inside the branch prefix with remapped scene IDs and `window_key`, and inherits `story` summaries whose `members` lie in `copied_scenes ∪ copied_arcs`.
   - `usage.py:work()`: tracks `arc` + hierarchical `story` window keys for `pending`/`failed` HUD job counts.
   - `summaries.schedule()`, `schedule_story()`, `schedule_stale()`, `process()`: explicit `"scene"` / `"arc"` / `"story"` dispatch; `extract-history` automatically queues missing/stale arcs before `story`.
   - `inspector.py` & `views.py`: report true covered scene count `story["coverage"].get("scenes", len(story["members"]))` (preventing `"scenes 1–2 of 10"` miscounts), render an optional Arcs section ONLY when `arcs` is non-empty (keeping all Phase 60 / Tier 3 / `panel-html-contract` goldens 100% byte-identical), and recognize `arc` prefix in `views.plain()`.
   - `archive.py`: export/restore round-trips `level = 'arc'` rows and upgrades `<= 0046` archives cleanly through `0047`.

---

## 2. Non-Negotiable Invariants & Verification Plan

- **Zero paid LLM/embedding calls in automated verification** (all tests use deterministic stubs + local PG16).
- **Zero generation-key changes**: all 7 pin/golden suites (`test_tier3_revision_marker.py`, `test_phase60_pins.py`, `test_phase61_pins.py`, `test_tier3_extract_v21.py`, `test_phase62_long_replies.py`, `test_phase60_views_unchanged.py`, `test_tier3_inspector_ontology.py`) remain 100% green.
- **Secret isolation invariant**: whenever `mask_leaks(text, secrets, present)` returns non-empty `cleaned`, `leaks(cleaned, secrets, present) == []` is strictly guaranteed; `unlisted` summaries are ALWAYS held whole; `narrator` mode omits `<Story>` completely; `summaries.leaks()` public signature and behavior for all non-summary callers (`retrieval/gating.py`, `cast_section.py`, `epistemic.py`) stay untouched.
- **Upgrade, archive, branch & replay**: `test_upgrade.py` (`v0.3.0`..`v0.6.0` through `0047`), `test_archive.py`, `test_tier4_branch_inherit.py`, `test_summaries.py`, `test_phase78_arc_summaries.py`, `test_docs_consistency.py`, `tools/check_release.py v0.7.0`.

---

## 3. Out of Scope

- Paid real-model smoke or live deployment to `6113` / `6003` (requires explicit owner go-ahead after Phase 78 checkpoint & CI).
- `W3-1` (`extract-v22`), `W3-2` (Stage 8 host bridge), `W3-3` (Generic LLM Memory) — Post-0.8 / Post-1.0.

---

## 4. Verification

All checks ran locally with **0 paid LLM/embedding calls** against local PG16 (`127.0.0.1:5436`, 2026-11-30):

- **Phase 78 dedicated suite (`apps/sidecar/tests/test_phase78_arc_summaries.py`)**: **12 passed / 0 failed** (`6.04s`) covering `0047_summary_arc.sql` check constraint, `summarizer()` generation-key stability (`summarize-v3`, `REVISION=1`), `< ARC_SIZE` flat path preservation, hierarchical `scene → arc → story` rollup + immutable arc reuse + Inspector true covered scene count + Views arcs fold & `plain()`, Invariant 7 immediate masking on edit inside arc 0 (keeping arc 1 untouched), K35 `story_prompt` hard cap at 150 scenes (30 arcs) & 500 scenes (100 arcs), K30 KO/EN/JA `split_sentences()` & iterative `mask_leaks()` (including cross-sentence valueless-object split leaks), end-to-end `packet-v22` sentence masking vs `packet-v21` full hold vs `unlisted` always-hold vs `narrator` omission, write-time `_sanitize_inputs()`, `<Summary kind="arc">` recall fallback, legacy flat-to-arc upgrade + ADR 0027 historical replay, and branch inheritance + archive export/restore round-trip.
- **Full sidecar test suite (`NMOS_TEST_REQUIRE_DB=1 uv run pytest -q`)**: **3,868 passed / 0 failed** (`895.77s`), including all 7 pin/golden suites, `test_upgrade.py`, `test_archive.py`, `test_restore.py`, `test_tier4_branch_inherit.py`, `test_summaries.py`, `test_hidden_ledger.py`, `test_panel_html_contract.py`, `test_docs_consistency.py`, `test_plugin_build.py`, `test_compose_env.py`, and Phases 73–78.
- **Plugin suite (`adapters/pocketrisu-plugin`, unchanged build `4fa071a15a77`)**: `tsc --noEmit` 0 errors, `vitest` **47 files / 623 passed / 0 failed** (`6.88s`).
- **Release & docs drift gate (`python3 tools/check_release.py v0.7.0`)**: exit 0 (0 drift, continuous `migrations/0001`–`0047`).
- **Scoped `§14` high-risk self-review**: inspected full diff across `migrations/0047_summary_arc.sql` and all 8 modified sidecar modules; caught and fixed 3 edge cases before full-suite verification:
  1. Preserved `summaries.held` monkeypatch compatibility in `packet_lines()` (`not mask_sentences or held is not _ORIG_HELD`, caught by `test_hidden_ledger.py`).
  2. Added `NO_CALL` short-circuit in `process()` for `level == "arc"` when all 5 member scenes have empty text (`< MIN_CONTENT_CHARS`).
  3. Upgraded `_SENT_SPLIT` to fixed-width quote-preserving KO/EN/JA boundaries (handling spaceless Japanese/Chinese `。！？` and preserving closing quotes `"`/`」`/`』`).
- **Stacked PR stack status**: PR #356 (Phase 73), PR #357 (Phase 74), PR #358 (Phase 75), PR #359 (Phase 76), and PR #360 (Phase 77) are **all CI green** (`ci/plugin` ✓, `ci/sidecar` ✓).
