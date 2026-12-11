# AGENTS.md — NMOS Codex Operating Contract

NMOS (Narrative Memory OS) is an external long-term memory layer for PocketRisu role-play.
PocketRisu is the host. NMOS is the memory substrate. The host adapter stays thin.

This file is the operating contract for Codex and other implementation agents.

---

## 0. What to do when the owner says only "build it", "make it", or equivalent

Continue the **current phase** as far as possible without violating any stop condition.

The current phase, the latest release and what is complete are in `docs/STATUS.md` ("Current phase");
read them there, not here. Unless STATUS names a current phase, none is: hard POV isolation (D9
`character_pov`), the rest of Track B B3 and B4–B7 are not authorized. Bug fixes, correctness, docs and
CI work stay allowed. The planned order of future work is `docs/ROADMAP-1.0.md` (a draft; each stage still
needs its phase document and owner approval).

Do not start a phase without its phase document and without the evidence it requires. Work that is
not a phase feature (bug fixes, correctness, docs, CI) is allowed at any time. It must still keep the
invariants and must not pre-build the next phase.

A short or vague owner prompt does not authorize scope expansion.

---

## 1. Authority order — read every session

Read these files in this order before changing code:

1. `AGENTS.md` — workflow and implementation-agent rules.
2. `ARCHITECTURE.md` — stable architecture contract, invariants, verified facts, decisions.
3. `docs/STATUS.md` — current phase and open owner decisions.
4. `docs/phases/PHASE-N.md` — the phase spec for the code you touch (`PHASE-78.md` is the latest, approved
   2026-11-30: hierarchical arc summaries (`scene → arc → story`, `W2-4`, K35 & K30, additive migration
   `0047_summary_arc.sql`, 0 paid calls, 0 generation-key changes) — immutable 5-scene `arc` rollups, hard-capped
   `STORY_INPUT_CHARS = 24_000` `story_prompt`, Invariant 7 immediate masking across `scene`/`arc`/`story`, KO/EN/JA
   sentence-level secret masking (`mask_leaks`) under `packet-v22` + write-time `_sanitize_inputs()` (preserving
   `unlisted` full hold, `narrator` omission, and `packet-v8`..`v21` replay), `<Summary kind="arc">` recall fallback,
   branch inheritance, archive round-trip, and Inspector/Views/HUD integration; high risk; `PHASE-77.md`, approved
   2026-11-30: Trace X-Ray, standalone browser `/views/*` full edit console & RP curation UX (`W1-2` UX + `W2-3` +
   Browser Edit, 0 DB migrations, 0 paid calls) — panel Trace X-Ray ("전달됨 vs 제외 사유", recent-20 switcher,
   1-click zero-cost `/replay` diff), Settings 2-tier collapse / `This Chat` scope lock / Reranker test & combined
   timeout guard, Explorer filter persistence/debounce/truncation badge, Home version-mismatch & active policy badge,
   `fact_add` entity autocomplete & past-turn jump, and standalone browser `/views/*` edit console via per-request CSP
   nonces & in-memory `Authorization: Bearer`; medium risk; `PHASE-76.md`, approved
   2026-11-30: next-gen recall `packet-v22` & `clean-v4` / `packet-v22` default promotion gate (`W1-1` + `W2-2`,
   0 DB migrations, 0 paid calls) — K46 `EXCERPT_FLOOR` & logit rerank bar, anchor-aligned `rerank_doc`, Korean
   subject-ellipsis `sem_query`, `Fact↔Fact` dedup, Soft Decay Overuse (K45), colloquial/multilingual cues &
   `title_aliases`, intent-based dynamic budget, unified single-RTT cross-type rerank, Read-Time 2-Hop entity &
   `cause_links` graph, ADR 0027 `LEGACY_NORMALIZER` preservation, and zero-call 3-round replay gate; high risk;
   `PHASE-75.md`, approved
   2026-11-30: scale, speed & resilience engine (`W1-3` + `W2-1` + `W1-2` Perf, migration `0046_scale_indexes.sql`) —
   6 composite/partial indexes, 2-stage vector late join, `memory_view` watermark LRU cache & `cause_links` turn
   bucketing, LLM/Embed worker lane separation & 4xx/429 smart backoff, backward-compatible Suffix-Delta sync &
   `memory_rev` K59 fix, and plugin IPC/K36/iOS low-memory hot-path optimizations; high risk; `PHASE-74.md`, approved
   2026-11-30: zero-behavior structural refactoring (`W2-5` of the `v0.8.0` campaign) — declarative `PolicySpec`
   registry (`policies.py` re-exported by `packet.py`), 6-layer zero-cycle `retrieval/` sub-package with transparent
   monkeypatch sync, `ui_common.py` breaking `inspector↔memorymap` & `views` deferred imports, `api.py` 10-router
   `routes/` split with `AppContext`, and `ui.ts` ES module split; medium risk / zero behavior change; `PHASE-73.md`, approved
   2026-11-29: Wave 0 performance regressions, recall/UX bugs, concurrency & security hardening, and W1-4 CI
   acceleration for the `v0.8.0` campaign — `coverage.read()` regression & duplicate `memory_view` removal, HTTP
   Keep-Alive (K34) & `calls.write()` DB pooling, `card_of` N+1 fix, `packet-v21` fixes, plugin/browser UX & `/views/*`
   token propagation, `RuntimeSnapshot` atomic swap, compose env parity, `?token=` GET-only, IPv6 `host_allowed`,
   security headers, archive caps, Session Template DB CI speedup, and cross-language HTML/`safeFragment` contract;
   high risk; `PHASE-72.md`, approved
   2026-11-28: floating Back-to-Top button across panel & browser pages, Raw Inspector section tabs with `전체 펼치기`
   toggle, and desktop sticky Memory Explorer toolbar + browser Explorer tabs; not high risk; `PHASE-71.md`, approved
   2026-11-26: action button vs. metadata tag clarity & Raw Inspector grouping — semantic repair button tones
   (`rp-danger`/`rp-act`/`rp-undo`) with inline SVG icons, recessed passive `.chip`/`.v-tag` pills, interactive
   `수정` disclosure button with chevron, and `.rp-bar` action-row grouping inside Raw Inspector `<td>` cells;
   not high risk; `PHASE-70.md`, approved
   2026-11-26: direct editing across Memory Explorer categories (`pairs`, `epistemic`, `items`, `entities`) & Person Sheet,
   `new_subject` holder correction on `possesses`, upgraded `fact_add` with dynamic `subject_type`, and mention-triggered
   owner `entity_note` reference cards across all 5 entity types via `owner_repair` migration `0045` / ADR `0096` for
   `0.7.0`, high risk; `PHASE-69.md`, approved
   2026-11-26: UI/UX overhaul — card-based Memory Explorer elevating `자세히`, dedicated Attention & Repairs tab,
   self-sufficient Person Sheet, flattened Memory sub-tabs, real Dashboard Home without duplicate nav tiles, unified
   plain-Korean terminology; Q1–Q3 `(a)`, ships in `0.7.0` with Phase 68; not high risk; `PHASE-68.md`, approved
   2026-11-26: bulk cleanup of conversations missing from the host's active chat list — on-demand `getDatabase(['characters'])`
   scan (H22), preview with active carry-link warnings and Select-all checkboxes, two-step batch delete via ADR 0009 (high risk);
   `PHASE-65.md`, approved
   2026-11-25, a correction phase: Tier 1 fixes under every policy and Tier 2 (`packet-v21`, the author's note in the
   chat's language, status windows by more shapes), built on the Tier 1–4 branch, not merged (high risk);
   `PHASE-64.md`, approved 2026-11-24: conditional forms of address — `address_condition` on `addresses` (`public`, `private`, `situational`,
   `all`), `extract-v20` (`ADDS`, queues nothing) and `canon-v2`, per-slot folding and display across packet, notes,
   Inspector, panel and timeline (high risk); `PHASE-63.md`, **closed** 2026-11-24 after its zero-call Step 1: vector
   recall against the chat's background — mean-centered scene contrast over `pgvector` deliverable chunks, go/no-go not
   met, `docs/perf/phase63-scene-contrast.md`, nothing built; `PHASE-62.md`, approved
   2026-11-24: the cap on each message the extraction model is shown, 6,000 normalized characters, made a setting whose
   change queues nothing, and a per-chat action that reads the cut turns again (high risk); `PHASE-61.md`, approved
   2026-11-23: an extra JSON body for the extraction model's requests, a reasoning-effort dropdown that writes into
   it and a switch that sends no temperature, a change of either handled as a model change (high risk); `PHASE-60.md`, approved
   2026-11-23: memory that knows where it stands — opt-in trimming in steps, `[NMOS.memory]` placement, `packet-v20` (gone,
   back, settled, happened, told, pins), a short-message embedding and an opt-in reranker, a carry link between chats,
   `extract-v19` (high risk); `PHASE-59.md`, approved
   2026-11-21: UI/UX redesign — persistent 4-tab shell, chat switcher, unified memory workspace, dedicated Author's Note studio, 2-column settings, refined dark visual system; not high risk; `PHASE-58.md`, approved
   2026-11-18: how a feeling feels, `extract-v18`'s strength, sign and a feeling under it (high risk); `PHASE-57.md`,
   approved 2026-11-08: canon read once per input, a model change carries on, the Inspector's queue in bulk (high
   risk); `PHASE-56.md`, approved
   2026-11-05: the author's note gets a part the owner words, a custom prompt (high risk); `PHASE-55.md`, approved
   2026-11-02: the memory map, a chat's memory by source, ties and events, read-only (a screen of the sidecar's);
   `PHASE-54.md`, approved
   2026-11-02 (ships before `1.0.0`): a name written in Hangul word by word is asked about by its first word (NAME PAIRS, ADR 0064 item 6),
   step 2 on a draft PR, Q3 (b) next; `PHASE-53.md`, approved
   2026-11-01: the author's note says where the story left the setting (one checked model call; reworks Phase 50),
   steps 2–4 built; `PHASE-52.md`, approved 2026-10-23: the panel rebuilt (a hub, memory as a document, status in plain words), in `0.5.0`; `PHASE-51.md`, in `0.5.0`
   (R8): how long a thread lasts, a horizon recorded at extraction, with Phase 45 in `extract-v17`, step 2 built; `PHASE-50.md`, approved
   2026-10-23: notes for the author's note (a chronicle, what changed from the setting, address and standing), copy-paste on request, after 1.0.0; Q1–Q5 answered as recommended; `PHASE-49.md`, a draft
   of 2026-10-15: a translation plugin's markup, memory reads the original text only (`clean-v4`), **closed** 2026-10-15 (Q6: `clean-v3` stays; the original only found 4/12 Korean questions, both 12/12); `PHASE-48.md`, a draft
   of 2026-10-15: replies only, a per-chat switch that leaves the user's messages out of memory, after 1.0.0; Q1–Q6 answered; `PHASE-47.md`, in `0.5.0`
   (R8): the owner leaves a name out of the cast and relationships, `entity_exclude`, built; `PHASE-46.md`, approved
   2026-10-13: small talk keeps the configured limits, `packet-v19`, the default; `PHASE-45.md`, in `0.5.0`
   (R8): speakers recorded at extraction for the quote route, K47, in `extract-v17`, step 2 built;
   `PHASE-44.md`, a draft
   stopped at its zero-call step on 2026-10-12 (a read-only recall tool; R5 stands; not approved for implementation);
   `PHASE-43.md`, approved 2026-10-11 (status windows by their shape, per chat, told as changes; high risk); `PHASE-42.md`, approved
   2026-10-10 (source status-window clock for already recalled excerpts; bounded pre-release correction);
   `PHASE-41.md`, approved
   2026-10-09 (AGE-76: bounded Korean-particle keyword correction and synthetic checks);
   `PHASE-40.md`, approved
   2026-10-09 (AGE-18: explicit third-person persona questions; a recall correction beside Phase 39);
   `PHASE-39.md`, approved
   2026-10-08 (status windows: one-line bars, card binding, their history, `packet-v17`, flags; ADR 0071); `PHASE-38.md`, approved 2026-10-08 (restore from the panel,
   high risk); `PHASE-37.md`, approved 2026-10-08 and complete (the
   bundle's data outside the bundle, high risk); `PHASE-36.md`, approved
   2026-10-08 and complete (named facts, `packet-v16`, the default);
   `PHASE-35.md`, approved 2026-10-08 and complete, a correction phase beside Stage 7 (the excerpt anchor,
   `packet-v15`);
   `PHASE-34.md`, approved 2026-10-07 and complete 2026-10-08, Stage 7 part 2 (what a line is for, `packet-v14`, in the
   default through `packet-v16`); `PHASE-33.md`, approved
   2026-10-07 as proposed and complete 2026-10-08, Stage 7 part 1 (forensic recall); `PHASE-32.md`, approved 2026-10-05
   as an exception to R7 (memory on a time axis in the Inspector); `PHASE-31.md`, approved
   2026-10-05 (recall that knows what changed), complete with `packet-v12` the default (#264); `PHASE-30.md`, approved 2026-10-04, a correction phase under §7 item 5
   (the first-sight extraction order), complete (#260);
   `PHASE-29.md`, approved 2026-10-04, built on Phase 28's `extract-v16`, and `PHASE-28.md`, approved 2026-10-03,
   both had step 2 merged in #251; `PHASE-27.md` was
   complete 2026-10-02, run beside Phase 23 as Phases 24 and 25 were; `PHASE-26.md` was stopped before it merged;
   Phase 23 is complete after the owner's Windows and Mac checks (2026-10-02); `PHASE-0.md`…`PHASE-25.md` and
   `PHASE-27.md` still define the behavior they introduced).
5. `docs/HOST-FACTS.md` — facts established by the live PocketRisu spike.
6. Relevant ADRs in `docs/adr/`.

Reference only:

- `docs/reference/ultimate_narrative_memory_architecture.md`
- `docs/reference/initial_narrative_memory_plan.md`
- `docs/reference/CLAUDE-original.md`
- `docs/reference/CODEX-PROMPT.md`, `docs/reference/STARTER-CONTENTS.md` (historical Phase 0A handoff)

Reference documents explain intent. They are **not** permission to implement future-phase features.

If two normative documents appear to conflict:

- architecture invariants win over implementation convenience;
- the current phase defines allowed scope (an approved correction phase beside it, §7 item 5, defines its own);
- do not silently reinterpret either document;
- stop and report the conflict if it affects implementation.

---

## 2. Current phase gate

| Phase | State | Spec |
|---|---|---|
| 0A / 0B | complete (host evidence S1–S14, O3/O4 resolved) | `PHASE-0.md`, `PHASE-0-RETRO.md` |
| 1 — deterministic state | complete (beta) | `PHASE-1.md` |
| 2 — bounded extraction | complete (beta) | `PHASE-2.md` |
| 3 — hybrid recall | complete (beta) | `PHASE-3.md` |
| 4 — character knowledge, soft subset | complete (beta) | `PHASE-4.md` |
| 4 — hard POV isolation (`character_pov`) | **not authorized** | — |
| 5 — entity identity and semantic assertions (Track B, B1) | complete (2026-09-24, beta.12) | `PHASE-5.md`, ADRs 0012–0014 |
| 6 — item transitions and conflicts (Track B, B2) | complete (2026-09-24, beta.13) | `PHASE-6.md`, ADRs 0016–0017 |
| 7 — promise threads and event salience (Track B, B3) | complete (2026-09-24, beta.14) | `PHASE-7.md`, ADRs 0019–0020 |
| 8 — event participants (Track B, B3) | complete (2026-09-24, beta.15) | `PHASE-8.md`, ADR 0021 |
| 9 — accountable packets (Track B, B6 narrowed) | complete (2026-09-26, beta.19) | `PHASE-9.md`, ADR 0027 |
| 10 — knowledge and secrets (Stage 4; Track B, B5 narrowed) | complete (2026-09-27), not released | `PHASE-10.md`, ADRs 0033–0037 |
| 11 — narrative engine, part 1 (Stage 5) | complete (2026-09-28), not released; one criterion partly met (owner accepted) | `PHASE-11.md`, ADRs 0038–0040 |
| 12 — narrative engine, part 2 (Stage 5: summaries, character state) | complete (2026-09-28), not released; the latency criterion missed by 3 ms at 10,000 messages (owner accepted) | `PHASE-12.md`, ADRs 0042–0043 |
| 13 — verification and repair, part 1 (Stage 6: owner repair, needs-attention queue) | complete (2026-09-28), not released; the latency criterion missed by 2 ms (owner accepted) | `PHASE-13.md`, ADR 0044 |
| 14 — verification and repair, part 2 (Stage 6: canon sources) | complete (2026-09-29), not released; the latency criterion missed with a 200-entry lorebook read whole (owner accepted) | `PHASE-14.md`, ADRs 0045–0047 |
| 15 — a packet that fills its budget (P1 of `docs/proposals/PUBLIC-RELEASE-AND-BENCHMARK.md`) | complete (2026-09-29), not released | `PHASE-15.md`, ADR 0049 |
| 16 — export and restore (Stage 6, part 3) | complete (2026-09-29); the owner's iPhone check done 2026-10-01 (saved; host alert, K38); not released | `PHASE-16.md`, ADR 0050 |
| 17 — model-call cost and fallback outcomes (C4, C5 of `docs/proposals/IDEA-SURVEY-2026-09-29.md`) | complete (2026-09-30), not released | `PHASE-17.md`, ADR 0051 |
| 18 — recall by the words that matter (keyword lexical recall, `packet-v10` excerpts) | complete (2026-09-30), not released | `PHASE-18.md`, ADR 0052, 0053 |
| 19 — one extractor generation, `extract-v14` (shorter context, synthetic examples, evidence in the turn) | complete (2026-10-01), not released; `deepseek-v4.1-flash`'s M0 criterion missed (owner accepted, K41) | `PHASE-19.md`, ADR 0054 |
| 20 — a name join shown before it is made (C7 of `docs/proposals/IDEA-SURVEY-2026-09-29.md`; Stage 6, remaining items) | complete (2026-10-01), not released | `PHASE-20.md`, ADR 0055 |
| 21 — "at first": how it started, when the message asks (AGE-26; a correction found by measurement, not a roadmap stage) | complete (2026-10-01), not released; K42 fixed with it (ADR 0038 amendment 1) | `PHASE-21.md`, ADR 0056 |
| 22 — a re-extraction that keeps what it found: a reveal check, and the facts a re-extraction dropped (AGE-25; an urgent correction found by measurement, not a roadmap stage) | complete (2026-10-01), not released; the paid run's reveal count missed by one (owner accepted) | `PHASE-22.md`, ADR 0057 |
| 23 — NMOS without Docker: a bundle for each PocketRisu portable target (AGE-29; pulled in before 1.0 by the owner, an exception to R7) | complete (2026-10-02; owner's Windows and Mac checks), not released | `PHASE-23.md` |
| 24 — a name as the story says it: given names and romanized names (AGE-28 under AGE-24; a correction found by measurement, not a roadmap stage) | complete (2026-10-01), not released; K32 measured and left out | `PHASE-24.md`, ADR 0058 |
| 25 — `extract-v15`: a role between two people, its own fact (`role_toward`; AGE-27 under AGE-24; a correction found by measurement, not a roadmap stage) | complete (2026-10-01), not released; the paid run's output tokens 43 % above the estimate (owner accepted) | `PHASE-25.md`, ADR 0059 |
| 26 — a repair whose item is gone suggests where it belongs now (Stage 6, AGE-23; an exception to R7 granted by the owner) | stopped (2026-10-01) after step 2, not merged: no repaired error came back on the copy, so Stage 6's criterion was reworded instead | `PHASE-26.md` |
| 27 — the excerpt lands on the answer: a vector hit's span, and room for an explanation (`packet-v11`; under AGE-24, from the diagnosis of draft PR #241; a correction found by measurement, not a roadmap stage) | complete (2026-10-02), not released; Q1b decided for the keywords anchor and Q5's size bound made one-sided by the owner on the measurement (`docs/perf/answer-span.md`); `packet-v11` the default | `PHASE-27.md`, ADR 0063 |
| 28 — a role that ends, and a name said two ways: `extract-v16`'s `CURRENT ROLES` and an alias of a name and its part (under AGE-24, from the owner's live run on `e13dee7`; a correction found by measurement, not a roadmap stage) | complete (2026-10-05): step 2 merged (#251; the read-side name join measured and withdrawn); step 3: `extract-v16` the default (2026-10-04, ADR 0064 accepted); step 4, the live gate on `9947d2c` not passed for recall reasons, corrected by Phase 31, whose reduced live gate met every bar (owner, 2026-10-07: complete) | `PHASE-28.md` |
| 29 — whose name is it: a confirmation for an alias whose two names are both in the turn (NMO-35 under AGE-24; a correction found by measurement on Phase 28's S1 runs, not a roadmap stage) | complete (2026-10-04, owner 2026-10-07): step 2 merged (#251: inside `extract-v16`, off by default; ADR 0064 amendments) | `PHASE-29.md` |
| 30 — a chat seen for the first time is extracted in story order: the first-sight window oldest first, live turns behind it (NMO-36 under AGE-24; a correction found by measurement on Phase 28's S1 runs, not a roadmap stage) | complete (2026-10-04, owner 2026-10-07): #260 merged (every generation, no key or prompt change; ADR 0065, D74) | `PHASE-30.md` |
| 31 — recall that knows what changed: `packet-v12` leaves out a replaced value's excerpt and an ended role in a question about now, and anchors an excerpt on the question's one-character words on a tie (AGE-24, AGE-37 K43; a correction found by the PHASE-28 live gate, not a roadmap stage) | **approved** (2026-10-05); steps 2–3 done (#264: `packet-v12` behind the policy, ADR 0066, D75; replay `docs/perf/phase31-replay.md`); Q1 amended (owner) and replayed; the second reduced live gate met every bar (`docs/perf/phase31-live-gate.md`); **complete**, `packet-v12` the default (owner, 2026-10-05) | `PHASE-31.md` |
| 32 — memory on a time axis: a character's facts as bars over turns in the browser Inspector (AGE-39; pulled in before 1.0 by the owner, an exception to R7) | **approved** (2026-10-05; Q2, Q3, Q7 amended by the owner: the panel too in step 3, a detail column, 25 turns); step 2 done (the browser Inspector: `timeline.py`; the panel byte-identical); step 3 (the panel, high risk) in review on a draft PR stacked on #266, after the owner's try and design review; in `0.4.0` (owner, 2026-10-08); step 4: the timings at 10,000 messages measured (criterion 7 met, `docs/perf/inspector-timeline.md`), the owner's look open | `PHASE-32.md` |
| 33 — forensic recall, part 1 (Stage 7; AGE-10): the source turn, quoted (a speech-cue quote route, turns extraction has not reached, the Inspector's source-turn page, the overuse baseline) | **approved** (2026-10-07, as proposed); steps 2–4 done (baselines; `packet-v13` replayed, quotes 21/24, latency +102 ms at 10k; the source-turn page); **complete** (2026-10-08): in the default through `packet-v14`, the reduced live run dropped by the owner (Q10 d) | `PHASE-33.md`, ADR 0067 |
| 34 — forensic recall, part 2 (Stage 7; AGE-10): what a line is for (labels: required, supportive, risky; a supportive line no reply used rests; an activation threshold for supportive excerpts) | **approved** (2026-10-07, as proposed); steps 2–5 done (labels, the rest and the threshold, the Inspector's chips; the live run on the owner's chat: echo of repeated lines 0.29 → 0.39, `docs/perf/phase34-rest.md`); **complete** (2026-10-08): `packet-v14` the default (the owner, Q6), in the default through `packet-v15` and `packet-v16` since | `PHASE-34.md`, ADR 0068 |
| 35 — the excerpt lands on what was asked, not on when (`packet-v15`; AGE-10, from Phase 33's S6 diagnosis; a correction found by measurement, not a roadmap stage) | **approved** (2026-10-08, as proposed); complete: `packet-v15` the default (the owner), no live run | `PHASE-35.md`, ADR 0069 |
| 36 — a name in the message is not a question about everything (`packet-v16`; AGE-10, from Phase 34's live run; a correction found by measurement, not a roadmap stage) | **approved** (2026-10-08, as proposed; Q1 amended twice on the replay); complete: `packet-v16` the default (the owner) | `PHASE-36.md`, ADR 0070 |
| 37 — the bundle's data lives outside the bundle: a per-user folder on Windows and Linux, existing data adopted on the first start (a correction found on a user's report, not a roadmap stage; amends PHASE-23 Q3) | **approved** (2026-10-08, as proposed; Q6 amended), high risk; **complete** (2026-10-08): CI green on four targets, the owner's Windows update from a real v0.3.0 bundle passed | `PHASE-37.md`, ADR 0060 amendment 1 |
| 38 — restore from the panel, while NMOS runs: an archive uploaded in chunks, checked, then restored with the shared ids' sequences held, the startup steps after it (a correction completing Phase 16, not a roadmap stage; amends ADR 0050 amendment 1) | **approved** (2026-10-08, the phase and a live restore; Q1–Q7 answered, Q3 amended), high risk; **complete** (2026-10-08): the owner's desktop restore of the trial install into a fresh one matched the source row for row | `PHASE-38.md` |
| 39 — status windows NMOS holds: one-line status bars read field by field and bound to a card (step 2), then their history, changes without a cause and the anchor (pulled in by the owner) | **approved** (2026-10-08), in `0.4.0` (the owner); Q3–Q5 decided as proposed; steps 2–5 done; amendment 2 approved (owner, 2026-10-09): blank status draft, explicit card-bound Apply and presets implemented; local sidecar 1,518/plugin 237 tests pass; updated PR checks and host evidence tracked; high risk (migration 0029, packet) | `PHASE-39.md`, ADR 0071 |
| 40 — explicit third-person questions about the persona (AGE-18 / K32; bounded recall correction) | **approved** (owner, 2026-10-09, after reviewing the proposal and reversing deferral); implementation and zero-call replay done, in `0.4.0`; reduced live host check open; v18 default selected by owner (2026-10-09) | `PHASE-40.md` |
| 41 — Korean particle boundaries in keyword recall (AGE-76) | **approved** (owner, 2026-10-09: start the bounded correction and synthetic verification); bounded implementation and reduced actual-model verification done; replay/performance complete, native gates tracked on PR #291 and host evidence open; v18 default separately approved | `PHASE-41.md` |
| 42 — source status-window clock for recalled excerpts | **approved** (owner, 2026-10-10); bounded correction, copied-data checks and required CI done; included in v0.4.0, with publication gated by the tag workflow | `PHASE-42.md` |
| 43 — status windows by their shape, per chat, told as changes (a correction found by the Phase 41 live check; amends PHASE-39 amendment 2) | **approved** (owner, 2026-10-11, Q1–Q6 as recommended); steps 2–4 implemented and in review (#298: status as core values and changes; #299: detector, track/pin endpoints, chat-page card); high risk | `PHASE-43.md` |
| 44 — a read-only recall tool the response model can call (MCP; reopened R5 as Q0) | **draft**; Q0 (a) (owner, 2026-10-12): build after 1.0, step 1 only; step 1 run: go/no-go not met (4 of 27 misses, equal to a larger budget), so the phase stops; not approved for implementation | `PHASE-44.md`, `docs/perf/phase44-zero-call.md` |
| 45 — who said it: speakers recorded at extraction (`extract-v17`), read by the quote route (K47; AGE-86; a correction found by measurement, not a roadmap stage) | **in `0.5.0`** (R8, owner 2026-10-23: approved for implementation); Q1 (a) speakers only; step 3 measured on `extract-v16` plus speakers (2026-10-13: +1 quotes case, 0 lost); step 2 built 2026-10-24 on `claude/extract-v17` (`extract-v17` selectable, not the default; migration `0030`); Q2 Gemini 3.8 Flash, Q3 default after the live gate (owner, 2026-10-24); step 3 passed 2026-10-25 (quotes 19 → 20, S1 97 = 97, 0 lost); the live gate and default deferred to after 1.0.0 (owner, 2026-10-25: no more paid runs; v17 ships selectable); high risk (generation, migration, quote route) | `PHASE-45.md` |
| 46 — small talk keeps the configured limits: no budget-filled facts or claims for a question that names no one and shares no fact's words (`packet-v19`; a correction found by the 1.0 gate's comparison with `0.1.x`, not a roadmap stage) | **approved** (owner, 2026-10-13); measured: 0 lost, the two small-talk probes back, no category below `0.1.x` (`docs/perf/phase46-related-fill.md`); **complete**, `packet-v19` the default (owner, Q1) | `PHASE-46.md`, ADR 0075 |
| 47 — "not a character": the owner leaves a name out of the cast and the relationships (`entity_exclude` repair; tester feedback, a correction, not a roadmap stage) | **in `0.5.0`** (R8, owner 2026-10-23: approved for implementation); Q1–Q3 answered as recommended (owner, 2026-10-14; Q1: one action, two scopes); steps 2–4 built 2026-10-24 on `claude/phase47-not-a-character` (stacked on `extract-v17`; migration `0031`, ADR 0076); high risk (migration on owner input, memory selection, identity) | `PHASE-47.md` |
| 48 — replies only: a per-chat switch that leaves the user's messages out of memory (`replies_only`, for full impersonation; AGE-87; an owner request, not a roadmap stage; after 1.0.0) | **in `0.5.0`** (R8, owner 2026-10-23: approved for implementation); **draft** (2026-10-15); Q1–Q5 answered (owner, 2026-10-15; Q2 per chat, Q3 the user's message not shown); Q6 (a): older turns not served from a generation that read the user's messages, whole-history re-extraction the owner's choice; implementation design and the read-only count added (2026-10-15: 4 of 632 facts, 210 of 817 excerpts from user messages, `docs/perf/phase48-user-messages.md`); step 2 (the flag and recall) built 2026-10-24 on `claude/phase48-replies-only` (stacked on Phase 47; migration `0032`, ADR 0077); step 3 (extraction and summaries) deferred (owner, 2026-10-24): `0.5.0` carries step 2, step 3 once a real full-impersonation chat can be measured (K51); high risk (memory selection, a per-chat extractor generation variant and fallback, a migration, the off path byte-identical) | `PHASE-48.md` |
| 49 — a translation plugin's markup: memory reads the original text only and drops the button marker (`clean-v4`, a new normalizer; AGE-79; an owner request, not a roadmap stage; after 1.0.0) | **closed** (owner, 2026-10-15, Q6 (a)): `clean-v3` stays, nothing built; Q1–Q5 answered; step 2 on the trial install (the shape matches, gating unaffected; the input is Korean, the original English); Q5's recall half on a 50-turn copy: the original only found 4 of 12 Korean questions, the translation only and both (`clean-v3`) 12; recall across languages noted for after 1.0.0 | `PHASE-49.md` |
| 50 — notes for the author's note: a chronicle of the story's events, what changed from the setting, how the characters address and stand toward each other, made on request for the owner to paste (AGE-88; an owner request, not a roadmap stage; after 1.0.0) | **in `0.5.0`** (R8, owner 2026-10-23: approved for implementation); **approved** (owner, 2026-10-23: built now, tried on the test install 6131/6113 first, deployed to the install the owner uses only after the quiet weeks end); steps 2–4 **merged** 2026-10-24 (#315, `9f3dae1`) and on the test install; shape agreed (owner, 2026-10-23: copy-paste, a model-written chronicle with an assembled fallback, secrets left out by default, `<Story>` unchanged, each section on its own toggle); Q1–Q5 answered as recommended (owner, 2026-10-23: Q1 the plugin removes the blocks before the hash, the sidecar guards; Q2 one call; Q3 the extraction model; Q4 `1.1.0`; Q5 zero-call checks, then one paid sample estimated first); high risk (canon: marked blocks left out of the author's note; secrets: an ungated surface) | `PHASE-50.md` |
| 51 — how long a thread lasts: a horizon (`scene`/`arc`/`lasting`) recorded at extraction, so the Inspector's "needs a look" and the author's note keep a lifelong debt and let a same-afternoon appointment go (an owner request from Phase 50 amendment 3, not a roadmap stage; after 1.0.0, with Phase 45 in one extractor generation) | **in `0.5.0`** (R8, owner 2026-10-23: approved for implementation); Q1–Q6 answered as recommended (owner, 2026-10-23: the horizon, in `assertion.salience`, the Inspector and the note first, 10/30/never, one `extract-v17` with Phase 45, older turns as they are); step 2 and the generation's horizon built 2026-10-24 on `claude/extract-v17` (amendment 1: `salience`'s check widened in migration `0030`); step 3 measured 2026-10-25 (horizons stable in 60 of 65 matches; the owner's sample check: none disputed); the generation's gate and default after 1.0.0 with PHASE-45's; high risk (a new extractor generation, memory selection) | `PHASE-51.md` |
| 52 — the panel rebuilt: a hub of blocks, memory as one document with a person's sheet and a timeline in circles, status in plain words, settings in groups (AGE-92; an owner request, not a roadmap stage) | **in `0.5.0`** (R8); **approved** (owner, 2026-10-23: design D1–D9 decided on mockups, approach A: the sidecar renders content, the plugin the shell); steps 2–7 **merged** 2026-10-24 (#316, `82081b9`), with the owner's first-look fixes and D4 amendment 2 (the timeline as an overview bar and lines); not high risk (no data, extraction or packet change) | `PHASE-52.md` |
| 53 — the author's note says where the story left the setting: one checked model call (reworks Phase 50) | complete (2026-11-01), in `0.6.0` | `PHASE-53.md` |
| 54 — a name written in Hangul word by word is asked about by its first word (NAME PAIRS) | complete (2026-11-02), in `0.6.0`; Q3 b not met as worded (owner accepted) | `PHASE-54.md`, ADR 0064 item 6 |
| 55 — the memory map: a chat's memory by source, ties and events, with an interactive drawing in the panel; read-only | complete (2026-11-07), in `0.6.0` | `PHASE-55.md` |
| 56 — the author's note gets a part the owner words (custom prompt; high risk) | complete (2026-11-05), in `0.6.0`; the owner's own use after the tag | `PHASE-56.md` |
| 57 — pay once: canon read once per input across chats, summaries served from an earlier generation and a model change that carries on by default, the Inspector's queue applied or retracted in bulk and a conflict corrected where it is shown (an owner request, not a roadmap stage; after `1.0.0`) | **approved** (2026-11-08; Q1–Q5 answered as recommended); merged (#333, #334) and on 6113 and production since 2026-11-17 (the 1.0 quiet weeks restarted); high risk (memory selection across generations, canon copied between chats, bulk repairs, two migrations) | `PHASE-57.md` |
| 58 — how a feeling feels: `extract-v18` weighs a `feels_toward` (strength, sign, a feeling under it), shown in the panel and the Inspector only; a switch from `extract-v16` re-extracts nothing (an owner request, not a roadmap stage) | **approved** (2026-11-18; Q1–Q4 answered by the owner); built with zero-call tests (#339; ADR 0081, migration `0035`); Q5 answered (the owner's use is the live check); on 6113 and production since 2026-11-18 (quiet weeks restarted, earliest end 2026-12-02); ships in `1.0.0`; high risk (a new extractor generation, a migration, a switch that queues nothing) | `PHASE-58.md` |
| 59 — panel UI/UX overhaul: persistent 4-tab shell (top bar + mobile bottom nav) with chat switcher, elevated Home hub, unified Memory workspace with sticky TOC and sub-tabs, dedicated Author's Note Studio, 2-column Settings (this chat vs. global), slate-indigo tokens and inline SVG icons (an owner request, not a roadmap stage) | **in progress** (owner approved mockup 2026-11-21); plugin shell, sidecar views/tokens, and automated tests implemented; live PocketRisu desktop/mobile visual check open; not high risk (no DB, extraction, recall, packet, or sanitizer changes) | `PHASE-59.md` |
| 60 — memory that knows where it stands: opt-in trimming of old dialogue in steps, `[NMOS.memory]` placement and `end` before a prefill (plugin); `packet-v20` (how far memory has got, characters who are gone, a return after an absence, threads just closed, `happened`, `told`, owner pins and `@name`); a short message embedded with the reply before it and an opt-in reranker; a chat that carries another chat's memory (continue or regression); `extract-v19` (`when_happened`, `told`) whose switch queues nothing (an owner request of eight items, not a roadmap stage) | **approved** (owner, 2026-11-23, in the dispatch brief; the 1.0 quiet weeks knowingly broken for a trial on production); built (steps 1–10; sidecar 2,524 and plugin 424 tests, zero-call) and on production 6003 since 2026-11-23 22:34 KST (`exp-phase60-4a8cac1`, `extract-v19` and `packet-v20` selected; the quiet weeks restarted, earliest end 2026-12-07); the owner's trial is the live check; defaults stay `packet-v19` and `extract-v16`; high risk (a new extractor generation and its switch, a packet policy, migrations `0036`–`0038`, memory selection across chats, the request path's rerank call, the plugin's prompt edits) | `PHASE-60.md`, ADRs 0082–0087 |
| 61 — what the model request carries: a JSON object the owner adds to the extraction model's requests (`llm_extra_body`), part of the generation only when set, a change of it handled as a model change (carry on by default); a reasoning-effort dropdown in the panel that writes `reasoning.effort` into that JSON (an owner request during the Phase 60 trial, not a roadmap stage) | **approved** (owner, 2026-11-23; Q1–Q7 answered: Q4 a temperature of 0 or none sent, Q7 build now and deploy); built (sidecar 2,806 passed with one unrelated timing failure rerun clean, plugin 442; zero-call) and on production 6003 since 2026-11-24 02:41 KST (`exp-phase61-dd36134`; no migration, no generation made, nothing queued; the quiet weeks restarted, earliest end 2026-12-08); amendments 1–2 (the Status tab's "Model work" card; a log of model calls, migration `0039`, ADR 0089, high risk) on production since 2026-11-24 10:35 KST (`exp-phase61-9d2a80d`; the quiet weeks restarted again, earliest end still 2026-12-08); the settings are at their defaults until the owner uses them; high risk (generation keys and what a change queues, a rollback across the new spec fields, credentials kept out of the body) | `PHASE-61.md`, ADR 0088 |
| 62 — a long reply read to its end: the extractor's 6,000-character cap per message made a setting (`NMOS_EXTRACT_TARGET_CHARS`, default unchanged; scene summaries read with it), a change of it queuing nothing, and a per-chat action that reads the cut turns again (K13; a correction found by measurement on production, not a roadmap stage) | **approved** (owner, 2026-11-24: Q0 (a), Q1 (a), Q2 (a), Q3 (a), Q4 (b) summaries too, Q5 (a) vectors by the existing setting); steps 2–4 done 2026-11-24 (built; on a copy of production the change and the change back queued nothing and changed no row, `docs/perf/phase62-check.md`), step 5 done 2026-11-24 18:41 KST (the test install and production at 36,000 with 52 embedding chunks, the owner's go and value; the owner's use is the live check); high risk | `PHASE-62.md`, ADR 0090 |
| 63 — vector recall against the chat's background: mean-centered scene contrast over `pgvector` deliverable chunks (recall-only experiment) | **closed** (owner, 2026-11-24) after its zero-call Step 1 (`docs/perf/phase63-scene-contrast.md`, go/no-go not met: Variant A 319=319, B/C regressed 311–317, vector SQL 3.5–4.6× slower); nothing built | `PHASE-63.md`, `docs/perf/phase63-scene-contrast.md` |
| 64 — conditional forms of address: `address_condition` (`public`, `private`, `situational`, `all`) on `addresses` via `extract-v20` (`ADDS`, queues nothing on switch) and `canon-v2`, per-slot read-side folding, locks/repairs/dropped-restore/carry/archive support, active-slot guard in `replaced_marks`, and `[condition]` rendering across packet, Author's Note, Inspector, panel and timeline (an owner request, not a roadmap stage; numbered 64 as Phase 63 was allocated to scene contrast) | **approved** (owner, 2026-11-24: `default`/`public`/`private` + `situational` + `all`, canon included, build now); built with zero-call tests (PR #343, migration `0040`, ADR 0091, D93; defaults stay `extract-v16` and `packet-v19`), rehearsed on clones of 6113 and production, and on 6113 (00:24 KST) and production 6003 (00:25 KST) since 2026-11-25 (`exp-phase64-cdf2c9a`, `extract-v20` + `canon-v2`, 0 extract jobs queued; quiet weeks restarted, earliest end 2026-12-09); high risk (new extractor/canon generations, migration `0040`, fact folding and memory selection) | `PHASE-64.md`, ADR 0091 |
| 65 — Tier 1 fixes and Tier 2 of the 52-gap audit: bug fixes under every packet policy (extraction post-processing and story order, secrets, `resolve-v6` identity, canon read under the chat's names, carry and regression, status questions, the plugin's matching, placement and trimming), `packet-v21`, the author's note in the chat's language with a cross-script secret check, status windows by more shapes with stored keys unmoved (an owner-approved remediation plan, a correction, not a roadmap stage) | **approved** (owner, 2026-11-25: the plan's twelve decisions; during the run: canon reads carried forward, status keys unmoved, three paid-work items after a deploy accepted); built at `361130c` on `Sallos725/audit-conditional-address-terms` with zero-call tests, not merged, not deployed; next step: the zero-call replay of `packet-v21` beside `packet-v20` and `packet-v19` (§7 item 6) and a full suite on the final commit; `packet-v19` stays the default; high risk (memory selection under every policy, identity, canon, secrets, the worker's job order, status keys, the plugin's request path) | `PHASE-65.md`, ADRs 0092–0095 |
| 68 — cleaning up conversations missing from the host: on-demand scan of active PocketRisu chats (H22, C10/AGE-4), server-side orphan preview with active `conversation_carry` warnings and Select-all checkboxes, two-step bulk delete via `delete_conversation` (ADR 0009; no migration, generation or packet change) | **approved** (owner, 2026-11-26: Q1–Q4 as recommended `(a)`); built on `feat/phase68-orphan-delete` with zero-call tests (plugin 572, sidecar orphan/delete/upgrade suites) and high-risk self-review; live PocketRisu/6113 check and deploy open; high risk (bulk irreversible deletion, H22 Trash ambiguity, carry-link side effect) | `PHASE-68.md`, ADR 0009 |
| 69 — Memory Explorer, Focused Attention & Dashboard Home (UI/UX overhaul): promotes `자세히` into a searchable card-based Memory Explorer (`/views/c/{id}/explore`), dedicated Attention & Repairs screen (`/views/c/{id}/attention`), self-sufficient Person Sheet (pin/join/split/inline edit), flattened 5-tab Memory workspace, deduplicated Dashboard Home (`hub?compact=1`), and unified plain-Korean terminology (an owner request; no DB, generation, recall or packet change) | **approved** (owner, 2026-11-26: Q1–Q3 as recommended `(a)`, ship with Phase 68 in `0.7.0`); built on `feat/phase69-ui-ux-overhaul` (PR #348, plugin `da4e0a67fcd2`, 581 plugin + 110 sidecar view/golden/ontology/docs/build tests green, incl. dismissable Model work warning) and deployed with Phase 68 to 6113 and 6003 (0 migrations, 0 generations, 0 jobs queued); owner visual check in PocketRisu open; not high risk | `PHASE-69.md` |
| 70 — direct editing across categories and mention-triggered entity notes (`entity_note`, ADR 0096, migration `0045`): inline edit drawers across Explorer (`pairs`, `epistemic`, `items`, `entities`) and rich Person Sheet, `new_subject` holder correction on `possesses`, upgraded `fact_add` form with dynamic `subject_type`, and concise owner-authored reference notes (≤300 chars) for all 5 entity types injected on mention under `packet-v20`/`v21` (matching `PIN_POLICIES`; zero LLM calls, zero generation changes, zero tokens on unrelated turns) | **approved** (owner, 2026-11-26: Stage 1 + Stage 2 for `0.7.0`); built on `feat/phase70-entity-notes-and-edits` (PR #349 stacked on #348, plugin `b709c0279a4a`, 585 plugin + sidecar Phase 70/pins/views/upgrade/archive/branch/docs/build tests green) and deployed to 6113 (11:15 KST) and 6003 (11:16 KST) as `exp-p70-fe70443` after isolated clone rehearsals (migration `0045` applied, 0 new generations, 0 jobs queued, all row fingerprints identical); live PocketRisu check, PR merge, and `0.7.0` tag open; high risk (migration `0045`, `owner_repair`, packet selection & replay) | `PHASE-70.md`, ADR 0096 |
| 71 — action button vs. metadata tag clarity & Raw Inspector grouping (UI polish from `0.6.0` user feedback): semantic repair button tones (`rp-danger`/`rp-act`/`rp-undo`) with decorative inline SVG icons (`icons.ts`), recessed passive `.chip`/`.v-tag` pills, interactive `수정` disclosure button with chevron in `views.STYLE`, and client-side `.rp-bar` action-row grouping inside Raw Inspector `<td>` cells (zero DB/API/sanitizer/golden-HTML changes) | **approved** (owner, 2026-11-26); built on `Sallos725/fix-inspector-facts-tab` (plugin `8b0220b23b4e`, 588 plugin tests + 87 sidecar views/goldens/docs/build green) and deployed to 6003 (13:58 KST) and 6113 (13:59 KST) as `exp-p71-64db910` (0 migrations, 0 generations, 0 jobs queued, identical row fingerprints); not high risk | `PHASE-71.md` |
| 72 — Inspector section tabs, floating Back-to-Top button & sticky Memory Explorer toolbar (UI polish from `0.7.0` user feedback): fixed bottom-right `Top` button across plugin panel and standalone browser pages (`/inspector/*`, `/views/*`), single-section `.toc.insp-tabs` tabbing with `전체 펼치기`/`Show all` toggle, and desktop sticky Explorer toolbar + browser Explorer filter bar (zero DB/API/sanitizer/embed-HTML changes; browser `page()` chrome golden baseline updated with `<main>` byte-identical) | **approved** (owner, 2026-11-28: Option 3 + browser & panel, PR to `main`, no tag yet); built on `feat/phase72-inspector-tabs-and-top` (plugin `4c4e6fe3c78a`, 591 plugin tests + sidecar views/inspector/goldens/docs/build green); not high risk | `PHASE-72.md` |
| 73 — Wave 0 performance regressions, recall/UX bugs, concurrency & security hardening, and CI acceleration (`v0.8.0` campaign: `W0-1`–`W0-5`, `W1-4`): eliminates `coverage.read()` regression & duplicate `memory_view`, adds HTTP Keep-Alive (K34) & `calls.write()` DB pooling + `card_of` N+1 fix + `budget_ms` reranker guard + reconcile prefetch, fixes `packet-v21` defects (`quotes.query_words`, `forgot_lines`/`gone_lines` aliases, `fact_text` valueless guard, `replay_sequence` reroll dedupe), fixes 6 plugin/browser UX bugs & `/views/*` token propagation + read-only browser mode, hardens `RuntimeSnapshot` atomic swap/locking, compose env parity, `?token=` GET-only, IPv6 `host_allowed`, security headers & archive DoS caps, and accelerates CI via Session Template DB + deterministic waits + `ROADMAP-1.0.md` drift check + cross-language HTML/`safeFragment` contract (0 migrations, 0 paid calls) | **approved** (owner, 2026-11-29: `v0.8.0` Master Plan decisions 1–9); PR #356 open (`feat/phase73-wave0-fixes-and-ci`, `c780819`; 2026-11-30: sidecar 3,814 passed + 121 post-self-review rerun, plugin 601 passed / build `ee18b12c221c`, `check_release.py` 0 drift, §14 high-risk self-review done); high risk (concurrency, auth/security headers, archive caps, `packet-v21` secret gating, HTTP/DB pooling) | `PHASE-73.md` |
| 74 — zero-behavior structural refactoring (`v0.8.0` campaign `W2-5`): declarative `PolicySpec` registry (`policies.py` re-exported by `packet.py`), 6-layer `retrieval/` package split with dynamic monkeypatch sync, `ui_common.py` breaking `inspector↔memorymap` & `views` deferred imports, `api.py` 10-router `routes/` split with `AppContext`, and `ui.ts` ES modularization (0 migrations, 0 paid calls, 0 behavior/policy/golden/generation-key changes) | **approved** (owner, 2026-11-30: PR #356 + Phase 74 kickoff); PR #357 open (`feat/phase74-modular-refactor`, `fa62dd0`, stacked on #356; sidecar 3,818 + 2 plugin-build = 3,820 passed, plugin 601 passed / build `d3078b70cda7`, `check_release.py` 0 drift, §14 self-review done); medium risk (zero-behavior structural refactor) | `PHASE-74.md` |
| 75 — scale, speed & resilience engine (`v0.8.0` campaign `W1-3` + `W2-1` + `W1-2` Perf): additive migration `0046_scale_indexes.sql` (6 composite/partial indexes), `vectors.py` 2-stage late join, `facts.memory_view` watermark LRU cache & `cause_links` turn bucketing, worker LLM/Embed lane separation (`NMOS_WORKER_EMBED_CONCURRENCY`) & 4xx dead / 429 `Retry-After` smart backoff, backward-compatible Suffix-Delta incremental sync + `memory_rev` K59 fix, and plugin hot-path optimizations (`host.ts` parallel IPC, `canon.ts` K36 prefilter/cache, `manifest.ts` iOS low-memory fingerprint cache, `outputSync` zero-card-clone) (1 additive migration, 0 paid calls) | **approved** (owner, 2026-11-30: PR #357 + Phase 75 kickoff); PR #358 open (`feat/phase75-scale-resilience`, `2b5bf0e`, stacked on PR #357; plugin 46 files / 615 passed / build `dfa09e86aa28`; sidecar full run 3,821/3,830 + post-fix reruns 145/145 + `test_upgrade.py` 11/11 + 98/98 core sync/ledger + `check_release.py` 0 drift; §14 high-risk self-review done); high risk (migration `0046`, `memory_view` caching, vector query, dual-lane worker, delta sync, K59 revalidation) | `PHASE-75.md` |
| 76 — next-gen recall `packet-v22` & `clean-v4` / `packet-v22` default promotion gate (`v0.8.0` campaign `W1-1` + `W2-2`, D99): K46 `EXCERPT_FLOOR` & logit rerank bar, anchor-aligned `rerank_doc_v22`, Korean subject-ellipsis `sem_query`, `Fact↔Fact` dedup, Soft Decay Overuse (K45), colloquial/multilingual cues & public-only `title_aliases_v22`, intent-based dynamic budget, unified single-RTT cross-type rerank, Read-Time 2-Hop entity & `cause_links` graph, ADR 0027 `LEGACY_NORMALIZER` preservation, and zero-call 3-round replay gate promoting `packet-v22` + `clean-v4` to image defaults (`extract-v16` stays default; 0 migrations, 0 paid calls) | **approved** (owner, 2026-11-30: PR #358 + Phase 76 kickoff); PR #359 open (`feat/phase76-packet-v22-and-defaults`, stacked on PR #358 `fa0e2f0`; 3-round zero-call gate passed: `memeval` 53/53 × 8, `age76` 13/14 × 8, `v0.6.0.sql` replay clean, K45 overuse `repeat` 0.633→0.571 / `rested` 12→0, Frontier RP + `clean-v4` 16/16, 500-msg p50 54.28 ms; full sidecar 3,837/3,847 + post-§14/fix rerun 259/259 + post-rebase 46/46, `check_release.py` 0 drift; §14 high-risk self-review done); high risk (recall policy, 2-Hop secret isolation, default promotion, ADR 0027 replay) | `PHASE-76.md` |
| 77 — Trace X-Ray, standalone browser `/views/*` full edit console & RP curation UX (`v0.8.0` campaign `W1-2` UX + `W2-3` + Browser Edit): panel Trace X-Ray (placed vs excluded reasons, recent-20 switcher, 1-click zero-cost `/replay` diff), Settings 2-tier collapse / `This Chat` scope lock / Reranker connection test & combined timeout guard, Explorer filter persistence/debounce/truncation badge, Home version-mismatch & active policy/normalizer badge, `fact_add` entity autocomplete & past-turn selection, and standalone browser `/views/*` edit console via per-request CSP nonces & in-memory `Authorization: Bearer` (0 migrations, 0 paid calls) | **approved** (owner, 2026-11-30: PR #358 fix + PR #359 + Phase 77 kickoff); PR #360 open & CI green (`feat/phase77-xray-browser-console-ux`, `2740e54`, stacked on PR #359; plugin 47 files / 623 passed / build `4fa071a15a77`; sidecar 18-suite sweep 415/415 passed; `check_release.py` 0 drift; security & §14 self-review done); medium risk (UI + browser Bearer auth + CSP nonces) | `PHASE-77.md` |
| 78 — hierarchical arc summaries (`v0.8.0` campaign `W2-4`, K35 & K30, migration `0047_summary_arc.sql`): immutable 5-scene `arc` rollups (`scene → arc → story`), hard-capped `STORY_INPUT_CHARS = 24_000` `story_prompt`, Invariant 7 immediate masking across `scene`/`arc`/`story`, KO/EN/JA sentence-level secret masking (`mask_leaks`) under `packet-v22` + write-time `_sanitize_inputs()` (preserving `unlisted` full hold, `narrator` omission, and `packet-v8`..`v21` replay), `<Summary kind="arc">` fallback, branch inheritance, archive round-trip, and Inspector/Views/HUD integration (1 additive migration, 0 paid calls, 0 generation-key changes) | **approved** (owner, 2026-11-30: PR #360 + Phase 78 kickoff); built on `feat/phase78-hierarchical-arc-summaries` (stacked on PR #360; full sidecar 3,868/3,868 passed incl. `test_phase78_arc_summaries.py` 12/12; plugin unchanged at `4fa071a15a77` 47 files / 623 passed; `check_release.py` 0 drift; §14 high-risk self-review done); high risk (migration `0047`, hierarchical summaries, K30 secret masking, branch/archive/replay) | `PHASE-78.md` |
| Stage 8 (after 1.0, R7) | **not authorized** | `docs/ROADMAP-1.0.md`, `docs/proposals/TRACK-B-PHASE-5-PLUS.md` |

Before any further Phase 4/5 feature work, the stabilization issues #6–#14 had to land (D19–D21,
ADR 0006/0007, `docs/perf/scale.md`).

Real-world evidence gates are not boxes an agent may check optimistically. Host behavior comes from
`ARCHITECTURE.md §4` and `docs/HOST-FACTS.md`; performance claims come from measurements in
`docs/perf/`.

**Never fabricate fixtures, measurements, host facts, timings, or scenario results.**

If code is ready but a live host or model check has not been run, stop at the evidence boundary and
tell the owner exactly what to run. Re-running host evidence (e.g. for a new PocketRisu version)
follows the Phase 0A rules: real scenarios against the target build, recorded fixtures, corrections to
`ARCHITECTURE.md §4` where evidence contradicts it.

---

## 3. Non-negotiable architecture invariants

Treat `ARCHITECTURE.md §2` as binding. In particular:

- Raw evidence is never destroyed (only the owner may delete a whole conversation; ADR 0009).
- Derived memory must be rebuildable.
- The response model never writes canonical memory.
- Unknown/ambiguous/conflicting states are valid outcomes.
- Current and historical state must both remain answerable.
- Character knowledge is not world knowledge.
- Inactive sources may not influence the next generated packet.
- Retrieval and utilization are separate decisions.
- Storage is PostgreSQL; replacing it is not a goal (invariant 9, amended 2026-09-26).
- Every automatic semantic claim has provenance.
- The system fails open when the sidecar is unavailable or slow.
- Never knowingly inject stale semantic state.
- The plugin never mutates host chat data.

A change that weakens one of these requires an explicit owner decision.

---

## 4. Hard implementation rules

### Scope

- Stay inside the currently unlocked sub-phase.
- Anything under the current phase's **Out of scope** is forbidden, including speculative
  interfaces, migrations, empty "future" services, or convenience stubs.
- Do not implement from the long-form reference document unless the current phase explicitly asks for it.
- Do not add a PocketRisu fork or bridge patch. `ARCHITECTURE D1` is binding unless the owner decides
  otherwise.

### Host behavior

- Do not guess PocketRisu behavior.
- A host behavior is usable as fact only when it appears in:
  - `ARCHITECTURE.md §4`, or
  - `docs/HOST-FACTS.md` with evidence.
- If a needed behavior is unknown, extend the spike scenario/evidence plan rather than assuming it.
- Do not replace real host testing with unit tests or synthetic fixtures.

### Data integrity

- `source_revision.content` and `source_revision.revision_hash` are immutable once written.
- Lifecycle transitions may change lifecycle state when the active phase permits it.
- Schema changes go through new numbered SQL files in `migrations/`.
- Never edit an already-applied migration.
- Derived rows (extractions, embeddings, normalized text) carry the generation/normalizer that
  produced them (D20, D21). A change to a prompt, registry, normalizer, chunker, model or endpoint
  must produce a new generation, never overwrite or silently reuse old rows.

### Plugin

- Keep the plugin thin.
- No memory DB, ranking, semantic extraction, embedding, or long-running work in the plugin.
- No retry-with-backoff loops inside `beforeRequest`.
- Any request-path call must have a hard deadline.
- Fail open: return the host's messages unchanged on plugin failure.
- Never call `setChatToIndex`, `setCharacterToIndex`, or otherwise mutate host data.
- Treat injected memory as untrusted data, not as instructions.
- All injection logic must be idempotent because `beforeRequest` can run more than once.

### Models

- Generative LLM calls run only in the worker, never on the request path (PHASE-2).
- The request path may embed the query only, with its own short timeout and lexical fallback (PHASE-3). Since
  PHASE-60 (ADR 0084) it may also make one non-generative rerank call, only when the owner configured a reranker,
  bounded by its own timeout on the sidecar (the plugin's deadline is around the whole request; keep the embedding
  and rerank timeouts together well under it, 3 s by default), failing open to the fused order.
- Do not add model-provider abstractions early merely because the reference architecture will need them.

### Dependencies

- Do not add a new runtime Python or npm dependency without explicit owner approval.
- Standard-library-only tooling is allowed when it is strictly within current phase scope.
- Once lockfiles exist, keep them authoritative.

---

## 5. Codex task loop

For every task:

1. Read the authority files.
2. Check current phase/status in `docs/STATUS.md`.
3. Inspect `git status` and do not overwrite unrelated owner work.
4. Identify the **smallest next acceptance criterion** that is not blocked.
5. Add or update the test/fixture expectation first when feasible.
6. Implement only that slice.
7. Run the narrow test, then the current phase's full test set.
   For a material change, run the scoped review workflow (§14); cross-model review runs only when the owner asks for it.
8. Update docs if a fact, decision, command, schema, or behavior changed.
9. Update `docs/STATUS.md` truthfully.
10. Stop at any evidence or owner-decision boundary.

Do not "helpfully" implement the next phase after finishing the current slice.

---

## 6. Phase 0A spike (historical)

The Phase 0A observation spike (`adapters/pocketrisu-spike/`, `tools/spike_*`) is kept only for
re-running host observations. If it is re-run, it must still never inject memory, alter prompts,
mutate chats, or call a model. Its results go to `docs/HOST-FACTS.md` and `fixtures/host/`.

---

## 7. Starting a new phase

1. The owner authorizes the phase explicitly.
2. A `docs/phases/PHASE-N.md` exists with goal, scope, out-of-scope and acceptance criteria.
3. `docs/STATUS.md` and §0/§2 of this file name it as current.
4. Only then implement it; record evidence against each acceptance criterion.
5. **A correction phase runs beside the current phase.** A phase that is not a roadmap stage — a correction found by
   measurement under an open issue (Phases 24, 25, 27, 28 and 29 under AGE-24) — does not displace the roadmap phase that is
   current. For it, items 3 and 4 read: its §2 row says **approved** with its date and next step, `docs/STATUS.md`
   carries its paragraph under "Current phase", and its own spec's scope, steps and stop conditions gate its
   implementation; the roadmap phase stays `current` and keeps its scope. Only an approved row implements; a draft
   row does not.
6. **A spec's measurement plan names its gate by what the change touches** (owner, 2026-10-05, after Phase 31):
   - *Recall only* (packet policy, ranking, excerpts; no extraction prompt, generation or worker change): a zero-call
     replay of an earlier gate's databases first (`audit.replay`, every probe, the old policy beside the new one,
     three replays each with the majority deciding, since the lexical route is not deterministic run to run). Then
     one reduced live run of the sets the change is for, once each, to confirm on fresh extraction. A miss in the
     replay is fixed before any live call.
   - *Extraction* (a prompt, a generation key, the worker's order or concurrency): the full live gate.
   - A live gate uses the corrected harness pacing (a few seconds between messages, a bounded wait for the shown
     reply) unless a run must be comparable to an earlier one, and states which.

Do not infer owner decisions from preference or convenience.

---

## 8. Stop and ask the owner when

Stop implementation and ask when:

- a change would weaken/reinterpret an invariant;
- a new runtime dependency is required;
- an open decision in `ARCHITECTURE.md §9` must be chosen;
- live host evidence contradicts `ARCHITECTURE.md` or existing `HOST-FACTS.md`;
- a phase acceptance criterion appears impossible or incorrect;
- strong group-chat epistemic isolation would require host orchestration changes;
- a PocketRisu bridge/fork appears necessary according to measured performance/behavior.

When asking, state:

```text
Observed evidence
Current architectural rule
Why implementation is blocked
Smallest decision needed from owner
Options and trade-offs
```

Do not ask questions merely to avoid making an implementation choice already covered by the docs.

---

## 9. Working style

- Prefer small, reviewable changes.
- One reconciliation case / endpoint / migration per commit once those concepts are unlocked.
- Write fixture-driven tests before implementation when real fixtures exist.
- Keep pure logic separate from host/API code.
- Put non-obvious architectural decisions in an ADR, not a long source comment.
- Keep host-specific code inside the adapter.
- Keep domain/storage code out of HTTP handlers.
- Avoid speculative abstractions.
- Favor explicit, auditable code over cleverness.

---

## 10. Coding conventions

### Python

- Python 3.12.
- Type hints everywhere.
- Pydantic models at HTTP/API boundaries.
- psycopg 3 with explicit SQL per architecture decision.
- UTC `timestamptz`.
- UUIDv7 for NMOS-generated IDs.
- Host IDs are stored verbatim as `host_logical_id`.
- Structured logs include `trace_id`.
- Do not log full message bodies at info level.

### TypeScript / JavaScript

- Pure functions for:
  - canonicalization,
  - hashing,
  - manifest construction,
  - injection,
  - marker detection.
- Host calls isolated behind `host.ts`.
- Never use array index as durable message identity.
- PocketRisu `Message.chatId` is the host logical ID only within the verified semantics.
- Normalize Unicode NFC and CRLF→LF where the phase spec requires canonical hashing.

---

## 11. Commands

### Current code

```bash
cp .env.example .env && docker compose up -d --build           # postgres 16 + sidecar on 127.0.0.1:8790
cd apps/sidecar && uv sync && uv run pytest                     # needs compose postgres (127.0.0.1:5436); without it DB tests skip (fail with NMOS_TEST_REQUIRE_DB=1, as CI sets)
cd adapters/pocketrisu-plugin && npm install && npm test && npm run typecheck && npm run build
docker compose exec sidecar nmos-migrate                        # apply migrations
docker compose exec sidecar nmos-rebuild                        # rebuild active_membership from commits
docker compose exec sidecar nmos-rebuild --text                 # rewrite the normalized-text projection
```

Upgrade fixtures (audit A-16; a database written by an earlier release, restored and upgraded by
`tests/test_upgrade.py`). Needs the compose Postgres; runs that release's code from a temporary worktree:

```bash
cd apps/sidecar && uv run python ../../tools/make_upgrade_fixture.py v0.1.0-beta.16   # → fixtures/upgrade/
```

Scale benchmarks (#12, results in `docs/perf/scale.md`):

```bash
cd apps/sidecar && uv run python ../../tools/bench_scale.py 1000,5000,10000,25000
cd adapters/pocketrisu-plugin && node scripts/bench-manifest.mjs 1000,5000,10000,25000
```

After installing or updating the plugin in PocketRisu, reload the page (ARCHITECTURE H13).

### Phase 0A spike tooling (kept for re-running host observations)

```bash
# optional local observation collector (stdlib only)
python tools/spike_collector.py --host 0.0.0.0 --port 8765

# optional stub OpenAI-compatible model with forced failures (stdlib only)
python tools/spike_stub_llm.py --port 8766

# synthetic S14 import file
python tools/make_synthetic_chat.py --messages 1000

# summarize collected observations / before-after manifest diffs
python tools/spike_report.py fixtures/host/incoming

# inspect the spike script
cat adapters/pocketrisu-spike/nmos-host-spike.js

# the canon probe (Phase 14; shapes only, never alters the prompt; setup in fixtures/host/canon-v1.13.0-2026-09-28/)
cat adapters/pocketrisu-spike/nmos-canon-probe.js
```

The PocketRisu spike itself is loaded through PocketRisu's plugin UI.

Keep this section accurate when commands change.

---

## 12. Definition of done for any change

A change is done only when:

- it is inside current scope;
- relevant tests/checks pass;
- no fake host evidence was introduced;
- docs reflect any changed behavior or decision;
- `docs/STATUS.md` is accurate;
- no out-of-scope architecture was pre-built;
- the next blocked action is explicit.

"Code complete" and "phase complete" are different states: a phase is complete only when its
evidence-bearing acceptance criteria were actually met.

---

## 13. Release cadence

Owner decisions, 2026-09-26 and 2026-09-27. The road to 1.0 is `docs/ROADMAP-1.0.md`. `main` takes merges
as before; tags follow these rules.

| Kind | Examples | Release |
|---|---|---|
| Urgent | memory lost for every request, a security fix, data loss or corruption | a patch release (`0.N.x`) right away |
| Milestone | a roadmap stage meets its done criteria | the next minor version (`0.2.0` … `0.4.0`, then `1.0.0`) |
| Everything else | features of the stage in progress, UI, performance, docs, tests, defaults | no tag; ships with the next milestone |

- **Every `main` merge publishes `ghcr.io/sallos725/nmos-sidecar:edge`** (and `:edge-<commit sha>`) after
  CI passes, with no tag and no GitHub release. The owner runs it to try work in progress; the plugin
  for the same commit is `adapters/pocketrisu-plugin/dist/nmos-pocketrisu.js`. A migration on `main`
  reaches an `:edge` database before any release, so back up before switching production to `:edge`.
- **A patch release must not ship half a stage.** If `main` holds user-visible work of an unfinished
  stage, branch `release/0.N` from the last tag, cherry-pick the fix, and tag there.
- **At most one extractor generation per milestone.** An extractor prompt or registry change goes on the
  "Queued for the next extractor generation" list in `docs/STATUS.md` and ships with the stage. The count is
  what a release carries: a generation on `main` that no tag has shipped may be replaced by the next one
  before the release, so a release's users still re-extract once (owner decision 2026-10-01, `extract-v15`
  before `0.3.0`).
- **A bug fix that needs a migration, a new predicate, a new extractor generation, a new UI feature or a
  new ADR is feature work**: it joins the current stage's plan, or ask the owner. Keep other fixes small.
- Every release before `1.0.0` is a GitHub pre-release (`release.yml`).

---

## 14. Scoped review and optional cross-model review

Every non-trivial change gets a review before the lead reports it done. The review is a **diff-scoped
self-review by the lead**. An independent review by the other model runs only when the owner asks for one;
it is never a repository-wide second pass.

### Scope

- Start from the branch diff against the task base (normally `origin/main`):
  `git diff --name-only origin/main...HEAD` and `git diff origin/main...HEAD`.
- Review all changed code. Expand only as needed into direct callers/callees, shared interfaces/types,
  directly relevant tests, and schema/migrations when the changed path depends on them.
- Do not inspect `fixtures/model/**`, generated output such as `dist/**`, large JSON/JSONL artifacts,
  historical changelogs, or unrelated documentation unless a changed code path specifically requires it.
- Do not perform a repository-wide audit unless the owner explicitly asks for one.

### Risk classification

A change is **high risk** when it can materially affect one or more of these guarantees:

- stored data, schema, migrations, upgrades, backfills, deletion, or data-loss recovery;
- reconciliation, immutable source history, membership, canon, identity, or provenance;
- authentication, secrets, authorization, security boundaries, or sensitive logging;
- retrieval/injection semantics that change memory selection, isolation, provenance, or fail-open behavior;
- deployment compatibility where a mistake can corrupt persisted state or weaken a security boundary.

For a high-risk change, the lead's self-review names the guarantee at risk and checks it explicitly
(tests or fixtures that pin it, upgrade and fail-open paths). The report and the PR description say
**high risk** and name that guarantee, so the owner can track it outside the repository (Linear) and decide
whether a cross-model review is wanted. No cross-model review is required before reporting the change done.

For other non-trivial changes, the same scoped self-review applies without the high-risk note. Trivial edits
(for example wording, typo fixes, or test-only renames with no behavior change) may skip review; say so in
the report.

### External reviewer rules (only when the owner asks)

The owner may request one independent, read-only review through `.ai/scripts/peer-review` (how-to:
`.ai/README.md`; Claude's workflow: `.claude/skills/peer-review`). Use `architecture` for a design/invariant
question and `security` for a sensitive flow.

- The lead names the reviewer: Claude leading calls `codex`; Codex leading calls `claude`.
- Keep the external review scoped to the diff and the minimum dependency cone. On an inline run, attach
  only the authority/spec files and touched files needed to validate the property in question; never attach
  the whole tree.
- Findings are hypotheses. The lead verifies every cited line or reproduction, fixes what is confirmed,
  reruns the relevant tests, and reports what it rejected and why. An `ARCHITECTURE.md §9` decision goes
  to the owner.
- The reviewer never edits, commits, delegates, or calls the script again. One external review per change;
  never loop Codex → Claude → Codex.
- If the reviewer CLI is unavailable or authentication fails, report that fact and continue without
  silently substituting a repository-wide self-audit.

This overlay grants no exceptions: this file, `ARCHITECTURE.md`, and the current phase spec take
precedence, and a reviewer's suggestion does not authorize scope.
