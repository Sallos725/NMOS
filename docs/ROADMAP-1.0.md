# NMOS Roadmap to 1.0

> Owner decision, 2026-09-27: NMOS is not called stable until stages 4–8 of the original roadmap
> (`docs/reference/ultimate_narrative_memory_architecture.md` §84) are done. Narrowed on 2026-10-01 (**R7**, below):
> 1.0 needs stages 4–7; Stage 8 and Stage 6's transition rules and conflict queue move after 1.0. Each stage is one release;
> 1.0.0 follows the last one. **This document is a draft**: the order and each stage's done criteria
> wait for the owner decisions marked **R1…**; stage 4 has a draft design (`docs/proposals/STAGE-4-KNOWLEDGE.md`). A stage still needs its
> own `docs/phases/PHASE-N.md`, approved by the owner, before implementation (`AGENTS.md` §2).

## Where NMOS stands

| Original stage | Content (§84) | State on 2026-10-11 (`v0.4.0` released 2026-10-10) |
|---|---|---|
| 0 — Host adapter spike | plugin, injection, no fork | done |
| 1 — Source ledger | immutable revisions, reconcile, worldlines | done |
| 2 — Minimal compiler | entities, events, assertions, provenance, fact versions | done |
| 3 — Retrieval core | SQL, lexical, vector, RRF, packet, traces | done |
| 4 — Epistemic engine | observer model, knowledge projection, principal ACL, false beliefs, private thoughts | done, released in `v0.2.0` (Phase 10; K11 rewritten to what remains) |
| 5 — Narrative engine | causal links, open threads, scenes, episodes, arcs, dynamic character state | done, released in `v0.2.0` (Phases 11–12) |
| 6 — Verification and repair | transition verifier, conflict queue, inspector, entity merge/split, canon locking | done as narrowed by R7, released in `v0.3.0` (Phases 13, 14, 16, 20); transition rules and conflict queue after 1.0 (R7) |
| 7 — Forensic recall | raw-history search, evidence traversal, exact quotes | done, released in `v0.4.0` (Phases 33–36; packet ledger and as-of replay from Phase 9) |
| 8 — PocketRisu bridge | partial chat reads, mutation events | not started; after 1.0 (R7) |

Stages 0–3 are the foundation and are done. Stages 4–7 are done (Stage 6 met its criteria on 2026-10-01, Stage 7 was
released in `v0.4.0` on 2026-10-10); what remains before 1.0 is the gate below (R7).
Phase 15 (a packet that fills its budget, `docs/phases/PHASE-15.md`) is not a stage of this roadmap: it is P1 of
`docs/proposals/PUBLIC-RELEASE-AND-BENCHMARK.md`, approved 2026-09-29, and was done after Phase 14 and before Phase 16
(complete 2026-09-29). Phase 17 (the cost of NMOS's own model calls and fallbacks told apart in the HUD,
`docs/phases/PHASE-17.md`, approved 2026-09-29, complete 2026-09-30) is not a stage either: C4 and C5 of
`docs/proposals/IDEA-SURVEY-2026-09-29.md`. Phase 18 (keyword lexical recall and excerpts that fill their length,
`docs/phases/PHASE-18.md`, approved and complete 2026-09-30) is not a stage either: it follows Phase 17, before Stage 7. Phase 19 (one extractor
generation with a shorter context, synthetic prompt examples and evidence in the turn, `docs/phases/PHASE-19.md`,
approved 2026-09-30, complete 2026-10-01) is not a stage either: it ships the changes queued for the next extractor generation, before Stage 7.

## Versions

| Version | When |
|---|---|
| `0.1.x` | the feature set of the betas; `v0.1.0-beta.21` was the last, and only urgent fixes followed |
| `0.2.0` … `0.4.0` | one per stage, in the order of R1, when that stage meets its done criteria (`0.3.0` Stage 6, `0.4.0` Stage 7). `v0.2.0` (2026-09-28) was cut early at the owner's request: it carries Stages 4 and 5 together, plus the Stage 6 work then on `main` |
| `0.5.0` | R8: the owner's features pulled in before 1.0 (Phases 45, 47, 48, 50, 51 and the panel's UI/UX overhaul), with one extractor generation (`extract-v17`) |
| `0.6.0` | R8, amended 2026-11-07: the owner's requests after `0.5.0` (Phases 53–56), no migration or generation |
| `0.7.0` | Phases 57–71 (#333–#351): UI/UX overhaul, direct editing & `entity_note` (`0045`), orphan cleanup, carry/branch inheritance, opt-in `packet-v20`/`v21` & `extract-v18`–`v21`, defaults unchanged |
| `0.8.0` | Phases 73–78 and follow-up fixes (#356–#368): Wave 0 perf/security hardening, modular refactor, scale/resilience (`0046`), `packet-v22` + `clean-v4` default promotion, Trace X-Ray & standalone browser edit console, hierarchical arc summaries (`0047`, K35/K30) |
| `1.0.0` | the 1.0 gate below, on `0.8.0`'s build once two quiet weeks pass (`2026-12-09` → earliest `2026-12-23`) |

Every version before 1.0.0 is a GitHub pre-release. Between versions the owner runs `:edge` (a build of
every `main` merge; `AGENTS.md` §13). Each stage ships at most one new extractor generation.

**R1 — order.** Decided 2026-09-27: **Stage 4 first** (Phase 10); the order after it is decided when it is done. The owner then chose Stage 5 (2026-09-28) and Stage 6 (2026-09-28); on 2026-10-01 **Stage 7 before Stage 8** (forensic recall first). The earlier recommendation was 5 → 6 → 4 → 7 → 8:
- 5 first: knowledge (stage 4) is acquired through events someone observed or was told, which stage 5 adds.
- 6 before 4: per-character filtering is only as good as the state it filters; repair tools let the
  owner fix that state by hand.
- 4 before 7: the original design exposes deeper recall only once visibility is enforced server-side
  (Track B, B6).
- 8 is independent of the others (a host patch) and can move earlier if host latency (K1, K3) matters
  more than features.

**R7 — scope of 1.0.** Decided 2026-10-01 (owner). The roadmap had no visible end: its finish line was the whole
original design, and most recent phases (15, 17, 18, 19) were outside it. So:
- **Stage 8 leaves the 1.0 scope.** It needs a deep PocketRisu patch that production would have to run; it is recorded
  under "After 1.0", not built. R6 is moot until then.
- **Stage 6 ends with Phase 20.** Transition rules and the conflict queue move after 1.0; the owner's repair in the
  panel (Phase 13) and the "Needs attention" list stand in for them (an accepted trade-off).
- **Until 1.0, a new phase is a Stage 7 item.** Urgent fixes (`AGENTS.md` §13) are the exception. Other ideas,
  including C10 of `docs/proposals/IDEA-SURVEY-2026-09-29.md` (memory of chats deleted in the host; host evidence
  H22 recorded), wait under "After 1.0" unless the owner pulls one in by name.
- **Pulled in by name (2026-10-01): NMOS without Docker** (AGE-29, Phase 23). PocketRisu's portable-package users
  cannot run the Docker install, so a 1.0 they cannot attach misses part of the host's users. Phase 23 covers the four
  portable targets; Termux follows separately (its Q2) and is not a 1.0 condition (owner, 2026-10-01): it waits under
  "After 1.0". Phase 23 is complete after the owner's Windows and Mac checks (2026-10-02), not released yet.
- **Pulled in by name (2026-10-05): memory on a time axis in the Inspector** (AGE-39, Phase 32). The owner first set
  it for after 1.0, then pulled it in after reviewing a mockup. It is read-only rendering in the browser Inspector
  and, behind a plugin flag, the panel, with no packet or schema change.
- **Pulled in by name (2026-10-08): the bundle's data outside the bundle** (Phase 37). A correction found on a user's
  report of memory lost in an update: Windows and Linux bundles kept the database in the folder an update replaces. It
  is of the urgent kind (`AGENTS.md` §13, data loss), and the owner approved it to ship in `0.4.0` rather than as a
  patch release. Complete 2026-10-08.
- **Pulled in by name (2026-10-08): restore from the panel** (Phase 38). It completes Phase 16, a Stage 6 item, after
  Stage 6 ended with Phase 20 (above): the export had reached the panel, while the restore stayed a command that a
  bundle could not run. In `0.4.0`; complete 2026-10-08.
- **Pulled in by name (2026-10-08): status windows NMOS holds** (AGE-43, Phase 39). NMOS has read status windows since
  Phase 1 but could not read the common one-line bar; the owner chose the parser over a documented limit, then its
  history, the flags for changes the story did not make, and the anchor, all in `0.4.0`.

**R8 — `0.5.0` before `1.0.0`.** Decided 2026-10-23 (owner, AGE-90). The owner wants the features below in hand before
1.0, and 1.0 to mark a release that has been quiet as built:
- **`0.5.0` carries, pulled in by name:** Phase 50 (a note for the author's note, AGE-88), the panel's UI/UX overhaul
  (its spec to come), Phase 51 (how long a thread lasts, AGE-89) with Phase 45 (speakers, held on 2026-10-13 until the
  next extractor generation) as one generation `extract-v17`, Phase 47 ("not a character") and Phase 48 (replies only,
  AGE-87). Each still follows its own spec: approval to implement is given by this decision (owner, 2026-10-23), and
  every paid measurement is estimated and approved first (`AGENTS.md`).
- **The two quiet weeks are counted again on `0.5.0`'s build.** The count started on 2026-10-13 on the candidate
  `6d3f2f7` stands as a record that the candidate was quiet; `0.5.0` adds a generation and migrations, heavy changes
  that restart the count. If the two weeks on `0.5.0` pass and the gate's other conditions hold for that build (the
  evaluation against `0.1.x`, the upgrades, the known issues), the same build is tagged `1.0.0`.
- **Amended (owner, 2026-11-07): `0.6.0` before `1.0.0`, and the count restarts on it.** Phases 53–56, the owner's
  requests after `0.5.0`, ship as `0.6.0`. Production left `0.5.0`'s build on 2026-11-02 to run them, which ended that
  count. The two weeks are counted on `0.6.0`'s build from the day production runs it; if they and the gate's other
  conditions hold for it, the same build is tagged `1.0.0`.
- **Amended (owner, 2026-11-17): Phase 57 runs before `1.0.0`, and the count restarts on its build.** The owner put
  Phase 57 (canon read once per input, a model change that carries on, Needs attention in bulk; migrations `0033` and
  `0034`) on production on 2026-11-17, four days before the `0.6.0` count could end, knowing it restarts the count. The
  two weeks are counted on that build (`main` at `c394033`) from that day; if they and the gate's other conditions hold,
  the same build is tagged `1.0.0`.
- **Amended (owner, 2026-10-25): `extract-v17` ships selectable, not the default.** Its copy measurements passed
  (PHASE-45 and PHASE-51 step 3, $75.08), but the full live gate it needs to become the default is a paid run the
  owner will not fund now; `extract-v16` stays the default in `0.5.0` and `1.0.0`, and making `extract-v17` the default
  (with its live gate) comes after 1.0.0. So `0.5.0` changes no extractor generation for anyone who does not choose it.
- **One extractor generation in `0.5.0`** (`extract-v17`, Phases 45 and 51), as "each stage ships at most one" above;
  Phase 48's replies-only variant is built on it and changes no chat that does not turn it on. **Amended (owner,
  2026-10-24):** `0.5.0` carries Phase 48's step 2 (the flag and recall, no extractor variant); its step 3 waits for a
  real full-impersonation chat to measure (K51).

The road left is the 1.0 gate below, on `0.6.0`'s build (R8, amended 2026-11-07). Stage 7 shipped in `v0.4.0` (2026-10-10), and
`v0.3.0` and `v0.4.0` carry Phase 23's four bundles.

## Measuring progress (M0, before the first stage)

A stage is "done" by measurement, not by features merged. Before the first stage:

- **An RP evaluation on real chats**: questions with known answers taken from the owner's chats (current
  and past state, promises, relationships, speech level, secrets), scored on the packet NMOS builds.
  It uses the offline replay that exists (`tools/replay_packets.py`, recorded packet ledgers) and is read-only
  against production data.
- **The deterministic baseline** (`docs/perf/eval-baseline.md`) extended per stage with that stage's
  categories.
- **R2 — a public long-term memory benchmark** (LongMemEval, `ultimate…` §99). Recommended: run it
  as a report, without a target, so that NMOS's core can be compared with other memory systems and the
  generic direction after 1.0 starts from a number.

Each stage records its numbers in `docs/perf/`. No category may get worse than the previous release.

## Stage 5 — Narrative engine

*Original §24–26, §31–37; Track B, B3 remainder.* Has: promise threads, event salience and cap, typed
participants, `relationship` / `feels_toward` / `addresses` versioned per direction.

Scope (draft):
- open threads beyond promises: goal, unanswered question or mystery, threat, debt, missing item,
  unfinished task (**R3**: all of them or a first subset);
- evidence-backed links between events: fulfills, resolves, breaks, reveals, contradicts, explicit
  cause. No inferred causality;
- one relationship history per pair, with direction and symmetry rules and a link between
  `relationship` and `feels_toward` (closes K24);
- scenes, episodes and arcs as rebuildable summaries (§36–37), so the packet can speak for the whole
  chat, not only for the facts retrieval found;
- per-character current state: goals, condition, mood (§32);
- **R4**: partial and relative story time ("three days later", §22) in this stage or after 1.0.

Done when:
- the evaluation has cases for each thread type (opened, resolved, deleted), causal questions ("why is
  Hana angry at Kaito?") answered from linked events, relationships now and before, and old events
  kept out when irrelevant;
- the real-model tier passes on at least two extraction models;
- on the owner's longest chat, replayed offline, an early event is placed when it becomes relevant
  and summaries cover the chat within the budget;
- K24 is closed.

**Done (2026-09-28, Phases 11–12; released in `v0.2.0`).** Thread kinds opened, ended, deleted and edited back in the memory
evaluation (53 of 53), stated causes linked, relationships per pair with what they replaced (K24's direction case
closed; a feeling recorded apart from a relationship stays by the owner's decision, PHASE-11 Q5); the real-model tier
on `gemma4` and `deepseek` for `extract-v13` and for summaries; on the owner's longest chat, replayed offline, answers
outside the prompt window 2 → 5 of 12 with the story covering every scene within the default budget
(`docs/perf/extract-v13.md`, `docs/perf/summaries.md`). Open: goals the story never closes in words (K23, Stage 6).

## Stage 6 — Verification and repair

*Original §20, §66–67; Track B, B2 remainder, B4, B7.* Has: item whereabouts, `destroyed`, conflicts,
Inspector, owner entity links. Part 1 on `main` (Phase 13, ADR 0044): owner repair (close or reopen a thread, retract or
correct a fact, a secret found out or kept, split two names) in the panel, audited and surviving rebuilds, and a
"Needs attention" list per chat; K8 and K23 rewritten to what remains (`docs/perf/repair.md`). Part 2, Phase 14
(approved 2026-09-28, complete 2026-09-29): canon as sources. Then Phase 15, the packet that fills its
budget (approved and complete 2026-09-29, `docs/phases/PHASE-15.md`; not a Stage 6 item), and Phase 16: export and
restore (approved and complete 2026-09-29, `docs/phases/PHASE-16.md`, ADR 0050, `docs/perf/archive.md`).
Phase 20 (approved and complete 2026-10-01, `docs/phases/PHASE-20.md`, `docs/perf/join-preview.md`): a name join, split or undo shown before it is made, and an
undo that re-extracts the turns a join covered (C7 of the idea survey). Open beyond them: transition rules, not yet
assigned to a phase.

Scope (draft):
- ~~transition rules for status and identity and for relationships, with pending, conflicting and
  rejected outcomes~~ — after 1.0 (R7);
- ~~a conflict queue in the Inspector~~ — after 1.0 (R7);
- owner repair, stored as audited source entries so it survives every rebuild: correct or retract a
  fact, split a wrong alias (K8), close or reopen a promise (K23), edit aliases;
- canon as sources: character card, lorebook, persona, author's note, with authority, canon lock, and
  card-against-story conflicts shown (each source type needs host evidence first);
- export and restore of the ledger, repairs and settings (§89).

Done when:
- K8 and K23 are closed; closed 2026-10-01 by owner decision: the owner's repair in the panel is the fix,
  and NMOS finding a split name or an ended thread by itself is not planned (reading the context for it costs
  too much per turn);
- every repair survives a rebuild and a new extractor generation, or, when the generation no longer states its item,
  is listed under "Needs attention" (reworded 2026-10-01 by the owner after Phase 26's review);
- export, restore into a fresh install and replay give the same packets;
- each canon source has recorded host evidence and a conflict fixture.

**Done (2026-10-01; ships in `0.3.0`).** K8 and K23 closed by owner decision; every kind of repair survives a rebuild and
a new generation in the deterministic cases, and on the production copy re-extracted with `extract-v15` 40 of the
owner's 68 repairs apply with none missed where its item is still quoted, the other 28 listed and their items gone for
good (the owner's review, `docs/phases/PHASE-26.md`); export, restore and replay give the same packets
(`docs/perf/archive.md`); each canon source has host evidence and a conflict fixture.

## Stage 4 — Epistemic engine

*Original §27–30; Track B, B5.* Has: `public` / `limited` / unknown marks with free-text `known_by`
and `hidden_from` (ADR 0007), the packet telling the model how to use them, the Phase 9 leak report.

The fixed limit (§30, K11): one generation writes every character, so a secret the packet holds can reach any
of them. A pilot on the owner's chat with two response models (`docs/perf/stage4-leak-pilot.md`) found the
limit matters less than the data: once a fact says whom it is kept from, the packet keeps it unsaid and the
holder still remembers it; withholding content stops leaks only by making the holder forget. Draft design:
`docs/proposals/STAGE-4-KNOWLEDGE.md` (owner answers 2026-09-27); spec `docs/phases/PHASE-10.md`.

Scope (draft):
- the extraction separates *present* from *kept from*, and a secret ends when the story shows the hidden
  character learning it (next extractor generation);
- the packet marks private facts with their holders and whom they are kept from (the pilot's A), by default;
- a strict mode per chat (intersection: only what everyone present knows), off by default;
- first-person chats keep only what the narrator knows (a per-chat setting).

Done when (draft):
- on a case set from real chats, replayed offline with the owner's response models, no leak where a fact marks
  whom it is kept from, and the holder remembers the secret whenever the scene calls for it;
- a secret the story reveals is no longer marked hidden in later packets;
- strict mode and first person have cases of their own;
- K11 is rewritten to what remains (host-sent text, one generation for every character).

Tentative owner decision (2026-09-27): a holder's own slip, such as a child blurting a secret, is direction,
not a failure.

**Done (2026-09-27, Phase 10; released in `v0.2.0`).** Every done criterion is met: `docs/perf/secrets-eval.md` (48 replies of
the owner's response models on real scenes without a leak; holders remember), `docs/perf/extract-v12.md` (a
revealed secret ends), the strict and narrator cases in the memory evaluation, and K11 rewritten.

## Stage 7 — Forensic recall

*Original §44–55, §78; Track B, B6.* Has: packet ledger, as-of replay, echo, abstention.

**Phases** (decided 2026-10-07, PHASE-33 Q0): Phase 33 (approved 2026-10-07, complete 2026-10-08) carries the quote route, the
turns extraction has not reached, the Inspector's source-turn page and the overuse baseline; Phase 34 carries the
candidate labels and the overuse penalty. `0.4.0` follows Phase 34.

**Done (2026-10-10, released in `v0.4.0`).** Phases 33–36 carry the quote route, candidate labels with the overuse
penalty, excerpt anchors and which named facts are required; `packet-v18` is the default. The historical Phase 33
replay (`docs/perf/phase33-replay.md`) put the source turn and words in 21 of 24 exact-quote cases (`packet-v12`: 4),
kept the other bench sets and added 102 ms at p95 at 10,000 messages; the release's final replay was 291/314 recall
and 21/24 quotes (`STATUS.md`). The owner dropped Phase 33's reduced live run (2026-10-08, Q10 d). Phase 34's
`hidden` label is recorded in redacted gate diagnostics and shown in the Inspector, without changing the
model-facing packet (AGE-64, `docs/audits/0.4.0-2026-10-09.md`). Fresh host-answer scoring is not part of these
criteria and remains open under the 1.0 gate.


Scope (draft):
- fast, normal and forensic recall paths;
- an exact-quote path that prefers raw text;
- labels for candidates (required, supportive, risky, hidden) and a penalty for overused memory;
- evidence traversal in the Inspector;
- no read-only MCP. **R5**, decided 2026-10-01 (owner): MCP leaves the 1.0 scope (recorded, not built). The
  packet already carries memory into the prompt and forensic recall is reached through the panel, so a tool the
  response model calls adds nothing the stage needs.
  Measured on 2026-10-12 (`docs/phases/PHASE-44.md` step 1, `docs/perf/phase44-zero-call.md`, zero model calls):
  a tool asking the probe verbatim answers 4 of the 27 replay misses, each equally answered by a larger default
  budget; R5 stands.

Done when:
- an exact-quote case set ("what did Hana say the first night?") is answered with the source turn;
- overuse is measured by echo before and after.

## Stage 8 — PocketRisu bridge (after 1.0)

*Original §80–82.* Nothing exists yet. **Out of the 1.0 scope (R7, 2026-10-01).** The draft below is kept for after 1.0.

Scope (draft):
- a PocketRisu patch: partial chat reads (`getChatManifest`), mutation events, canon mutation events;
- NMOS detects the bridge and uses it, and behaves as today without it.

Done when:
- on the isolated test instance, K1 (5k/10k/15k), K3 and K16 are measured with and without the bridge;
- without the bridge nothing changes;
- the patch is offered upstream (acceptance is not required).

**R6**: whether the owner's production PocketRisu runs the patched build.

## The 1.0 gate

- stages 4–7 meet their done criteria (Stage 6 as narrowed by R7);
- Phase 23 is complete: a release carries a bundle for each PocketRisu portable target;
- no evaluation category is worse than in `0.1.x`;
- an upgrade from a `v0.1.0-beta.21` database and from each `0.x.0` works (`tests/test_upgrade.py`);
- two weeks on the owner's production with no heavy change, on `0.7.0`'s build (and `0.8.0` once shipped per the owner's `v0.8.0` campaign decision 1), from the day production runs it (R8,
  amended 2026-11-07 and 2026-11-29; earlier counts on `6d3f2f7`, `0.5.0`, `0.6.0`, and Phases 57–70 are kept as records);
- every open known issue is a host limit or an accepted trade-off.

**Standing on 2026-12-11** (Linear AGE-13 tracks the evidence):
- stages 4–7: met; Stage 7 released in `v0.4.0`; `v0.7.0` tagged 2026-11-27 (`migrations/0001`–`0045`); `v0.8.0` prepared 2026-12-11 (`migrations/0001`–`0047`, Phases 73–78 + PRs #362–#368, `packet-v22` + `clean-v4` defaults).
- Phase 23: met; `v0.3.0`–`v0.8.0` carry the four portable bundles.
- evaluation against `0.1.x`: run on 2026-10-13 on the candidate `bdae2eb`, zero calls, 338 probes ×3
  (`docs/perf/phase46-related-fill.md`): `packet-v1` 273, `packet-v18` 315, every category equal or better except
  `irrelevant` (20 → 16, the budget fill). `packet-v19` (Phase 46) gives 319 with no category worse, and Phase 76's
  3-round zero-call replay gate (`docs/perf/phase76-v22-clean-v4-gate.md`) verified `packet-v22 + clean-v4` with 0
  regressions (`memeval` 53/53, `age76` 13/14, Frontier RP 16/16): met.
- upgrades: met; fixtures from `v0.1.0-beta.7`, `.16`, `.21`, `v0.2.0`, `v0.3.0`, `v0.4.0`, `v0.5.0`, `v0.6.0` and
  `v0.7.0` pass to the latest migration (`migrations/0001`–`0047`, `0047` additive `summary.level = 'arc'` in Phase 78;
  `0046` additive scale indexes in Phase 75; `0045` since Phase 70).
- two quiet weeks: **started 2026-12-09 18:39 KST** on the owner's active daily install (6113, `exp-v080-fbf5594`,
  code-identical to `main` `4766589`, followed by 6003 `exp-v080-4766589` at `2026-12-09 21:23 KST`; migrations
  `0046`–`0047`, `packet-v22` + `clean-v4` defaults; followed by the non-behavior `v0.8.0` version tag), **earliest
  end `2026-12-23 18:39 KST`**. A heavy change (a packet policy, an extraction generation, a migration) restarts the
  count. The earlier counts, kept as records, follow.
- the `v0.7.0` / Phase 70 count: started 2026-11-26 11:16 KST on production's Phase 70 build (`exp-p70-fe70443`,
  migration `0045`; followed by non-migration deploys `exp-p71-64db910` and `v0.7.0`); ran 13 quiet days until ended on
  2026-12-09 by the `v0.8.0` deploy (`0046`–`0047`, `packet-v22` + `clean-v4` defaults).
- the Phase 61 count: started 2026-11-24 10:35 KST on production's Phase 61 build with its amendments
  (`exp-phase61-9d2a80d`, migration `0039`); ended 2026-11-25 by Phase 64 (`0040`) and Phase 65–67 (`0041`–`0044`).
- the Phase 60 count: started 2026-11-23 22:34 KST on production's Phase 60 build (`exp-phase60-4a8cac1`); ended on
  2026-11-24 by the owner's choice to deploy Phase 61 (four hours).
- the Phase 58 count: started 2026-11-18 15:36 KST on production's Phase 58 build (`trial-phase58-c357c4c`, branch of
  #339; `extract-v18` selected; R8, owner 2026-11-18: Phase 58 in `1.0.0`); ended on 2026-11-23 by the owner's choice
  to try Phase 60 on production (five days quiet).
- the Phase 57 count: started 2026-11-17 22:05 KST on production's `:edge` image of `main` at `c394033`; ended on
  2026-11-18 by the owner's choice to run Phase 58 (under a day).
- the `0.6.0` count: started 2026-11-07 17:09 KST on production's published `0.6.0` image; ended on 2026-11-17 by the
  owner's choice to run Phase 57 (ten days quiet).
- the first count: **started 2026-10-13 14:47 KST** on the 1.0 candidate `main` at `6d3f2f7`, earliest end
  2026-10-27. The owner counts them on the trial install (6113), where the owner has played every day since 2026-10-08;
  production (6003) had no request after 2026-10-02 (owner, 2026-10-13, option a). It runs with the build's defaults
  (`packet-v19`, `extract-v16`), the owner's models (Gemini 3.8 Flash, `voyage-4-large`) and no experiment switch;
  the experiment schema was removed so an archive of it restores into an official build (checked on a copy). A
  heavy change (a packet policy, an extraction generation, a migration) restarts the count.
- known issues: classified by the owner on 2026-10-12 (AGE-82, `docs/KNOWN-ISSUES.md`, K1–K50) and updated on
  2026-12-11 for `v0.8.0` (K51–K59 and Phase 73–78 mitigations for K30, K35, K45, K46, K54, K59). Every open row is a
  host limit or an accepted trade-off; K8 and K23 moved to Resolved.

## After 1.0

Moved here by R7 (2026-10-01), in no order: Stage 8 (PocketRisu bridge); Stage 6's transition rules and conflict
queue; ~~C10 of the idea survey (memory of chats deleted in the host)~~ *(shipped in Phase 68 / `v0.7.0`)*; NMOS without Docker on Termux (Android), after
Phase 23's four portable targets (owner, 2026-10-01); `extract-v16`'s role-ending and alias rules measured on
stories not used in development and in other languages, and adjusted (they were built on Korean, mostly one story;
ADR 0064; owner, 2026-10-03, NMO-34).

The owner's longer aim is long-term memory for LLMs in general, not only role-play. The parts of NMOS
that already carry over are the immutable ledger with rebuildable memory, provenance, hybrid recall
with abstention, the budgeted and recorded packet, and fail-open. What does not is the PocketRisu adapter
and the narrative predicate registry. A generic direction (a host-independent entry such as an
OpenAI-compatible proxy, a generic fact schema, the R2 benchmark as its measure) is decided after 1.0.
