# X-FIX — fixtures and test data across stages

Checked: read in part. Findings recorded: 15 (confirmed 13, confirmed in part 1, refuted 1, not yet second-read 0).

**What was read:** Census script tools/census/X-FIX.py (585 occurrences, 69 distinct things, 30 candidate groups) over seeds, cuts, scope keys, fixture/fleet names, fixture builders and their stages, policy bundles, person ids, admission/census counts, job-to-line facts, aircraft line facts, team sizes. All 30 groups read: 8 groups gave findings, 23 dropped (gridiron fixtures owned by 12_GRIDIRON; scoring-lab fleets fleet10a..25h are labelled experiments; 17 vs 18 admitted explained by prompt 06; economics_seed/build_fleet/fixture_gridiron/build_economics_rows correctly attributed; 1301 example consistent). Manually checked against 14_SYNTHETIC_FIXTURES.md: rates of the six demo lines against airline_economic_proxy.csv, due instants (DST), unpriced 90 of 509 orders, duration statistics (prompt 09), calendar facts (prompt 10), caps arithmetic, pools table (prompt 07, ref 07 §11.6), cert expiry variant against the inclusive rule, plan-of-record times (A82), policy bundle fixture values, gridiron demo seed.

**Not covered:** Line-by-line comparison of 14_SYNTHETIC_FIXTURES.md §4 certification holdings table with prompt 08/ref 07 cases, §5 job facts with prompts 11/12 examples (only spot-checked: 50501/ROOT5/CHILD5, NC3), §7 commitment deltas and the ten-job / 1,000-minute goal fixtures against prompts 16 and 22.

<a id="x-fix-01"></a>
## X-FIX-01 — Prompt 03 defaults the scope key to DEMO-787; the registry, the fixture page, the SQL seed and tests use SITE=DEMO;PROGRAM=787

*behavior — changes what is stored, kept or may be altered; final judgment: stands*

Every stored record is filed under a scope label for the site and program. One build instruction sets the demonstration's default label to 'DEMO-787'; the settings list, the demonstration data page and the database seed and tests all use 'SITE=DEMO;PROGRAM=787'. Built from the instruction, the demonstration would file its runs and plans under a label that the seeded airline rate table and the expected record identifiers do not use, so rates would not be found and identifiers would not match.

- **A** [`prompts/03_RUNTIME_HOST_AND_SECURITY.md:90`](../../../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#L90): `` | `FOCUS_SCOPE_KEY` / `FOCUS_SITE` / `FOCUS_PROGRAM` | `DEMO-787` / `DEMO` / `787` | Scope key of heads; site prefix of shift ids `SITE:YYYY-MM-DD:S1`. | ``
- **B** [`docs/reference/14_SYNTHETIC_FIXTURES.md:15`](../../../../../docs/reference/14_SYNTHETIC_FIXTURES.md#L15): `` | Scope key | `SITE=DEMO;PROGRAM=787` | ``
  - also (B) [`docs/reference/03_POLICY_REGISTRY.md:452`](../../../../../docs/reference/03_POLICY_REGISTRY.md#L452): `` | `FOCUS_SCOPE_KEY / FOCUS_SITE / FOCUS_PROGRAM` | SITE=DEMO;PROGRAM=787 / DEMO / 787 | ``
  - also (B) [`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:272`](../../../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#L272): `"scope_key": "SITE=DEMO;PROGRAM=787", "mode": "FIXTURE",`
- **What depends on it:** Stage 03 would default the runtime scope key to DEMO-787; heads (SourceHead/PlanHead), RUN-<sha256(scope_key, idempotency_key)> run ids and every ScopeKey column would then carry DEMO-787 while stage 06's receipt example, the fixture page and the registry use SITE=DEMO;PROGRAM=787, so run ids, head lookups and the golden receipt differ.
- **If the wrong side is built:** With DEMO-787 as default, run ids (derived from the scope key), SourceHead/PlanHead lookups and every ScopeKey column differ from the receipts and golden values, and the demo rate table seeded for SITE=DEMO;PROGRAM=787 is not active for the running scope, so the demo forecast cannot be priced.
- **Recommended reading:** reading B (docs/reference/14_SYNTHETIC_FIXTURES.md). The installed seed and tests (rank 3) and two reference pages (rank 5: settings registry section 7, fixture page section 1) agree and outrank prompt 03 (rank 7).
- **Smallest correction:** prompts/03_RUNTIME_HOST_AND_SECURITY.md line 90: '| `DEMO-787` / `DEMO` / `787` |' -> '| `SITE=DEMO;PROGRAM=787` / `DEMO` / `787` |'
- **Second reader:** Same object (the default runtime scope key of the fixture/demo scope). prompts/03 line 90 defaults FOCUS_SCOPE_KEY to DEMO-787; docs/reference/03_POLICY_REGISTRY.md line 452 (the settings registry) and 14_SYNTHETIC_FIXTURES.md line 15 give SITE=DEMO;PROGRAM=787, and prompt 06 line 272 uses it in the receipt example. Nothing in 04 section 9 resolves it. (sql/tests/09 line 195 uses business_unit DEMO-787, a different payload field, not the scope key.)
- **Final judgment:** Same object: the default value of FOCUS_SCOPE_KEY, the scope key of the demonstration. Prompt 03 line 90 defaults it to `DEMO-787`; the settings registry (03_POLICY_REGISTRY.md line 452) and the fixture page (14_SYNTHETIC_FIXTURES.md line 15) give `SITE=DEMO;PROGRAM=787`, as do prompt 06 line 272, the installed seed (sql/seed/01_airline_economic_proxy.sql lines 228-239, which activates the demo rate table for that scope) and every sql/tests file (01, 02, 05, 06, 09, 11, 12). The only other `DEMO-787` in the specification is a business_unit payload value in sql/tests/09 line 195, a different field. Nothing in 04 section 9 addresses it. This is the scope-key leg of the already ruled P01-14.
- related: P01-14, X-FIX-02

<a id="x-fix-02"></a>
## X-FIX-02 — The fixture gate commands of stages 21-23 pass '--scope DEMO', but the demo scope key is 'SITE=DEMO;PROGRAM=787'

*behavior — two parts of the build would not fit together (names, fields, codes, formats); final judgment: stands*

The demonstration data is stored under one scope name, written out in full as site DEMO, program 787. The check commands at the end of the evidence, scoring and recognition stages use the short word DEMO instead. Run as written they would find no plans and no evidence, or would store the demonstration scores under a second name where the dashboards do not look. Only the demonstration checks are affected.

- **A** [`prompts/22_SCORING_AND_ROLLUPS.md:419`](../../../../../prompts/22_SCORING_AND_ROLLUPS.md#L419): `python -m focus.cli evaluate --scope DEMO --as-of 2026-10-26T20:00:00Z`
- **B** [`docs/reference/14_SYNTHETIC_FIXTURES.md:15`](../../../../../docs/reference/14_SYNTHETIC_FIXTURES.md#L15): `` | Scope key | `SITE=DEMO;PROGRAM=787` | ``
  - also (A) [`prompts/21_OBSERVATIONS_AND_EXCUSALS.md:352`](../../../../../prompts/21_OBSERVATIONS_AND_EXCUSALS.md#L352): `python -m focus.cli collect-observations --scope DEMO --as-of 2026-10-26T20:00:00Z --mode fixture`
  - also (A) [`prompts/23_RECOGNITION_AND_PROGRESSION.md:349`](../../../../../prompts/23_RECOGNITION_AND_PROGRESSION.md#L349): `python -m focus.cli recognition --scope DEMO --week 2026-W44`
  - also (B) [`prompts/22_SCORING_AND_ROLLUPS.md:85`](../../../../../prompts/22_SCORING_AND_ROLLUPS.md#L85): `evaluation_id: str; scope_key: str; series_key: str;`
- **What depends on it:** The evaluate / collect-observations / recognition commands key evaluations, observations and RecognitionEvent rows by ScopeKey; with --scope DEMO they either find no plans or snapshots (which are stored under SITE=DEMO;PROGRAM=787) or write score rows under a second scope key, so the gate's expected scores and recognitions do not appear.
- **If the wrong side is built:** The stage 21-23 gates show no scores or recognitions (nothing is stored under 'DEMO'), or the builder adds an unspecified alias, or evaluation ids and rows are written under a second scope key.
- **Recommended reading:** reading B (docs/reference/14_SYNTHETIC_FIXTURES.md). Rank 5 over rank 7: 14_SYNTHETIC_FIXTURES.md line 15 and the registry page section 7 fix the scope key; the prompts' own command signatures take a scope key. Only the gate command lines use the site label.
- **Smallest correction:** prompts/21_OBSERVATIONS_AND_EXCUSALS.md lines 352-353, prompts/22_SCORING_AND_ROLLUPS.md lines 419-421, prompts/23_RECOGNITION_AND_PROGRESSION.md line 349: `--scope DEMO` -> `--scope 'SITE=DEMO;PROGRAM=787'`.
- **Second reader:** The CLI signatures (prompt 21 line 58, prompt 22 line 48, prompt 23 line 57) take --scope K, and prompt 22 line 85 keys evaluations by scope_key; the gates (21 lines 352-353, 22 lines 419-421, 23 line 349) pass --scope DEMO, which is not the scope key SITE=DEMO;PROGRAM=787 of 14_SYNTHETIC_FIXTURES.md line 15 / registry line 452. No page defines DEMO as an accepted alias of the scope key (the policy-bundle field scope=DEMO of prompt 01 line 206 is a different field).
- **Final judgment:** The three stages define their commands with a scope key argument (`--scope K`: prompts/21 line 58, prompts/22 line 48, prompts/23 line 57) and key their rows by scope key (prompts/22 line 85). Their acceptance gates pass `--scope DEMO` (prompts/21 lines 352-353, prompts/22 lines 419-421, prompts/23 line 349). The demo scope key is `SITE=DEMO;PROGRAM=787` (docs/reference/14_SYNTHETIC_FIXTURES.md line 15; docs/reference/03_POLICY_REGISTRY.md section 7, FOCUS_SCOPE_KEY default). I searched prompts and reference pages for a short form or alias of the scope argument: none; no other gate passes a scope at all. DEMO is the site label, not the key. X-FIX-01 (prompt 03's default `DEMO-787`) is a third spelling of the same key but a different pair of passages, so it is not merged here. Matter is a command argument, not a scoring rule.
- related: X-FIX-01

<a id="x-fix-05"></a>
## X-FIX-05 — Scale-fleet generator: prompt 17 says stage 01 builds it, prompt 30 says stage 06; neither stage lists it

***owner decision**; behavior — two parts of the build would not fit together (names, fields, codes, formats); final judgment: stands*

The benchmark fleets of 51 to 300 invented aircraft come from a small generator. One later stage says the first set-up stage delivers that generator; another says the data-snapshot stage delivers it, and neither of those two stages actually lists it. Nothing changes in the plant. The effect is on the build: the scheduler stage's size tests need those fleets, and no stage is clearly responsible for supplying them.

- **A** [`prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md:74`](../../../../../prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md#L74): `# --shape template (default) uses the stage-01 fixture generator; production needs stage 30's build_production_fixture`
- **B** [`prompts/30_SIMULATION_SCALE_PERFORMANCE.md:97`](../../../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L97): `` `build_scale_fixture(n)` (stage 06) for n = 51, 100, 150, 300: a 14-operation template per aircraft; ``
  - also (B) [`prompts/30_SIMULATION_SCALE_PERFORMANCE.md:39`](../../../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L39): `` the fixture generators of stage 06 (`build_scale_fixture(n)`) ``
- **What depends on it:** Which stage must deliver the generator, and therefore which module stage 15/17/20 benchmarks import, differs; neither prompt 01 nor prompt 06 lists it (see the MISSING finding).
- **If the wrong side is built:** With no owner of the generator, stages 15, 17, 18 and 20 each have tests on the 51-aircraft fleet with no agreed input; stages may write their own incompatible generators, so benchmark results stop being comparable across stages.
- **Recommended reading:** neither as written. Prompts 17 and 30 are of equal rank (7); the prompts of the two named stages (01, 06) do not build it; pages 14 and 02 (rank 5) name no stage. Nothing higher settles it.
- **Question for the owner:** Which build stage should deliver the generator of the invented 51/100/150/300-aircraft benchmark fleets: (a) stage 06, the stage that builds source runs and planning snapshots, as the performance stage already assumes, or (b) stage 01, the set-up stage, as the search-budget stage assumes?
- **Until decided, the build would:** (a): stage 06 delivers `build_scale_fixture(n)` under the name prompt 30 already uses; prompt 17's comment is read as pointing to it. This changes two files (prompt 17 line 74, prompt 06 deliverables) and stage 06 is the first stage that has the dataset contracts the generator must emit.
- **Smallest correction:** Alternative (a): prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md line 74: 'uses the stage-01 fixture generator' -> 'uses stage 06's `build_scale_fixture(n)`'; prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md section 4 deliverables: add a row for `build_scale_fixture(n)` (the template fleets of docs/reference/14_SYNTHETIC_FIXTURES.md section 8). Alternative (b): prompts/30_SIMULATION_SCALE_PERFORMANCE.md lines 39 and 97: 'stage 06' -> 'stage 01'; prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md deliverables: add the same row.
- **Second reader:** prompts/17 line 74 attributes the template generator to stage 01; prompts/30 lines 39 and 97 attribute build_scale_fixture(n) to stage 06. Neither prompt 01 nor prompt 06 has it in deliverables (prompt 01 only copies fixtures/policies and fixtures/economics; prompt 06 §4 lines 61-75 lists no generator). The scale fleet is first needed by stage 15 (prompt 15 line 399 test_a70_benchmark_51_100_150_300).
- **Final judgment:** Checked prompt 17 line 74 ('the stage-01 fixture generator'), prompt 30 lines 39 and 97 ('the fixture generators of stage 06 (`build_scale_fixture(n)`)'), the deliverables of prompts 01 and 06 (no generator in either; grep for build_scale_fixture finds only prompt 30), docs/reference/14_SYNTHETIC_FIXTURES.md section 8 (defines the fleets, names no stage or module) and the module map in docs/reference/02_ARCHITECTURE.md (no entry). Stage 15 already needs the fleets (test_a70_benchmark_51_100_150_300). Two prompts of the same rank name different builders, the named builders are silent and no page of higher rank names one, so an implementer cannot choose without guessing. It concerns only which stage delivers a demonstration-data generator.
- related: P01-24, P30-09, X-FIX-06

<a id="x-fix-06"></a>
## X-FIX-06 — Stages 15-20 test on the 51-aircraft template fleet that prompt 30 says stage 06 generates, but prompt 06 lists no such generator

*behavior — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands; something referred to is not there*

Several stages run their speed and correctness tests on a synthetic 51-aircraft fleet, and the performance stage says stage 06 builds the generator for it. Stage 06's instructions do not include that generator, so the tests in stages 15, 18 and 20 have nothing to run on until stage 30, or a stage writes its own throwaway version. Only synthetic test data is affected.

- **A** [`prompts/30_SIMULATION_SCALE_PERFORMANCE.md:97`](../../../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L97): `` `build_scale_fixture(n)` (stage 06) for n = 51, 100, 150, 300: a 14-operation template per aircraft; ``
- **B** [`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md`](../../../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md): *(not there — grep -n -i 'scale\|build_scale_fixture\|template fleet\|generator' over prompts/06 and prompts/01 finds no fixture generator in their deliverables, rules or tests)*
  - also (A) [`prompts/15_WHOLE_FLEET_SCHEDULER.md:396`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L396): `on the 51-aircraft benchmark the first pass`
  - also (A) [`prompts/20_PRESHIFT_PIPELINE.md:316`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L316): `with the 30 s fixture budget on the 51-aircraft template fleet`
- **What depends on it:** Stages 15, 17, 18 and 20 have tests on the 51-aircraft template fleet that no earlier stage is told to generate; an implementer either writes an ad-hoc generator in stage 15 or cannot pass those tests until stage 30.
- **If the wrong side is built:** Stages 15, 17, 18 and 20 cannot run their template-fleet tests, or an ad-hoc generator with its own fleet shape is written and later replaced, invalidating earlier benchmark evidence.
- **Recommended reading:** reading A (prompts/30_SIMULATION_SCALE_PERFORMANCE.md). Prompt 30 (with 14 §8, which defines the fleets) is the only place that names the producer; the producer's prompt must gain the deliverable. Equal rank, but the consumer stages (15, 18, 20) require it before stage 30, so stage 06 is the consistent choice.
- **Smallest correction:** prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md §4 deliverables: add '| `focus/data/scale_fixture.py` | `build_scale_fixture(n, seed) -> FixtureSources` (14_SYNTHETIC_FIXTURES.md §8; prompt 30 §6.1 shape) |' (and prompts/17 line 74 'stage-01 fixture generator' -> 'stage-06 build_scale_fixture', see P30-04).
- **Second reader:** prompts/30 line 97 says build_scale_fixture(n) is a stage-06 deliverable; prompts/06 §4 (lines 61-75) has no such module, and prompt 01 none either. Stage 15 (line 396, 399), 18 (line 272) and 20 (line 316) test on the 51-aircraft template fleet. One place says the thing exists in a stage and that stage's deliverables lack it.
- **Third reader:** Same check as P30-04: prompt 30 line 97 (and 39) attribute build_scale_fixture(n) to stage 06; prompt 06 §4 lines 61-75 and prompt 01 have no generator; stages 15 (lines 396, 399), 18 and 20 (line 316) test on the 51-aircraft template fleet. One place says the thing exists in a stage whose deliverables lack it. The stage can be settled from the files (stage 06, as prompt 30 says, before the first consumer), so no owner question is needed.
- related: P06-17, P07-06, P15-25, P30-04, P30-09, X-FIX-05

<a id="x-fix-07"></a>
## X-FIX-07 — Stage 05 loads, reads and census-checks fixtures/inputs/manufacturing_demo/<dataset>.json and expects 6 lines and 19 rows, but no stage is told to generate those source fixture files from 14_SYNTHETIC_FIXTURES.md.

*behavior — two parts of the build would not fit together (names, fields, codes, formats); something referred to is not there*

- **A** [`prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md:387`](../../../../../prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md#L387): `python -m focus.cli census --dry-run --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z`
- **B** [`prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md`](../../../../../prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md): *(not there — grep -rn 'fixtures/inputs' over prompts/ and docs/reference/: prompt 05 line 64 only loads fixtures/inputs/<scenario>/*.json (load_source_replica.py) and line 295 gives the file format; prompt 21 line 57 delivers only observations/<feed>.json; no prompt deliverables table writes or generates the source dataset files of the manufacturing_demo scenario)*
  - also (NEITHER) [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:192`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L192): `` | `demo-bootstrap` | `--scenario manufacturing_demo`, `--reset` | fixture | deterministic inputs verified/written; incumbents imported | ``
  - also (A) [`docs/reference/09_DATA_SOURCES.md:176`](../../../../../docs/reference/09_DATA_SOURCES.md#L176): `` Fixture files: `fixtures/inputs/manufacturing_demo/<dataset>.json` (feeds: `…/observations/<feed>.json`), see ``
- **What depends on it:** The stage 05 and 06 gates (census 6 lines / 19 rows, acquire COMPLETE + PROMOTED, replica load) need the scenario's input files, which no stage builds; an implementer hand-writes them in stage 05 (with seed/cut choices of their own) or the gates cannot pass. The ref 10 demo-bootstrap that writes the inputs is itself in no stage.
- **If the wrong side is built:** Stage 05/06 gates cannot pass, or the implementer hand-writes inputs with unverified choices that later stages' expected values depend on.
- **Recommended reading:** reading A (prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md). 14_SYNTHETIC_FIXTURES.md (rank 5) defines the values; prompt 21's pattern shows that fixture input files are deliverables; stage 05 is the first consumer.
- **Smallest correction:** prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md §4: add row `tools/build_fixture_inputs.py` | writes fixtures/inputs/manufacturing_demo/<dataset>.json deterministically from 14_SYNTHETIC_FIXTURES.md (seed 2601027, cut 2026-10-26T10:00:00Z); `--check` exits 1 on a difference; later stages extend it.
- **Second reader:** Prompt 05 line 64 only loads fixtures/inputs/<scenario>/*.json and §6.8 (lines 293-301) only describes their format; the repository holds fixtures/economics and fixtures/policies only; prompt 01 copies those two; prompt 21 line 57 delivers only the observation feed files. 10_PIPELINE_AND_OPERATIONS.md line 192 says demo-bootstrap writes deterministic inputs, but no stage delivers demo-bootstrap (X-FIX-08). The stage 05 gate (lines 384-391) needs the scenario files.
- related: P08-14

<a id="x-fix-12"></a>
## X-FIX-12 — Prompt 05 sends the implementer to 14_SYNTHETIC_FIXTURES.md for the scenario's file layout and receipts, but that page contains neither (they are in prompt 05 §6.8).

*editorial — no effect on what is built; a reference points at nothing*

- **A** [`prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md:39`](../../../../../prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md#L39): `` - `docs/reference/14_SYNTHETIC_FIXTURES.md` — the `manufacturing_demo` scenario (file layout, receipts, expected census). ``
- **B** [`docs/reference/14_SYNTHETIC_FIXTURES.md`](../../../../../docs/reference/14_SYNTHETIC_FIXTURES.md): *(not there — read the whole page (167 lines): no fixtures/inputs path, file layout or receipt format; the layout is in prompts/05 §6.8 line 295)*
- **What depends on it:** Nothing observable; a reader looking for the layout on the page finds nothing.
- **If the wrong side is built:** A reader looking for the file layout on the page finds nothing.
- **Recommended reading:** reading B (docs/reference/14_SYNTHETIC_FIXTURES.md). The layout lives in prompt 05 §6.8; the reading-list entry is stale.
- **Smallest correction:** prompts/05 line 39: `(file layout, receipts, expected census)` -> `(scenario values and expected census; file layout and receipts are §6.8 below)`
- **Second reader:** 14_SYNTHETIC_FIXTURES.md (167 lines, read whole) has no fixtures/inputs path, file layout or receipt format; it has scenario values and an expected admission count (lines 93-94). The layout is in prompts/05 §6.8 lines 293-301. Nothing observable changes.
- related: P05-20, P09-10, P12-15, R14-10, X-FIX2-04

<a id="x-fix-14"></a>
## X-FIX-14 — Scoring page's A82 example and one bullet say 'accepted' where the plan-of-record rule (R-15, A82) and the page's own algorithm use finalize time

*editorial — changes a score, a grade or a ranking; confirmed in part; third reading: stands in part*

The rule is that each shift is judged against the last plan that was fully finalized (made available on the floor) before the shift started. The scoring page's worked example and one bullet still speak of plans 'accepted' at those times. The page's own procedure and the acceptance tests use finalize time, and the example's results come out the same. Read literally, though, a plan accepted at 05:58 but finalized at 06:02 could wrongly become the morning shift's basis for goals and scores.

- **A** [`docs/reference/08_SCORING_AND_PERFORMANCE.md:64-65`](../../../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L64): `**Example (A82).** Plans accepted 05:55, 14:40 and 22:50 on one day (S1 06:00, S2 14:30, S3 23:00): S1 → 05:55; S2 → 05:55 (14:40 is a proposal for S2); S3 → 22:50.`
- **B** [`docs/reference/04_DECISIONS_AND_LESSONS.md:336`](../../../../../docs/reference/04_DECISIONS_AND_LESSONS.md#L336): `A shift's plan of record (D-26) is chosen by **finalize** time`
  - also (B) [`docs/reference/14_SYNTHETIC_FIXTURES.md:112-113`](../../../../../docs/reference/14_SYNTHETIC_FIXTURES.md#L112): `- Plans finalized at 05:55, 14:40 and 22:50 local on 2026-10-26 for the plan-of-record cases (A82), plus one plan accepted at 05:58 and finalized at 06:02 (not S1's plan of record) and one accepted pl …`
  - also (B) [`prompts/21_OBSERVATIONS_AND_EXCUSALS.md:294`](../../../../../prompts/21_OBSERVATIONS_AND_EXCUSALS.md#L294): `Plans finalized 05:55, 14:40, 22:50 → S1 judged on 05:55`
  - also (A) [`docs/reference/08_SCORING_AND_PERFORMANCE.md:60`](../../../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L60): `A plan accepted after its shift starts is only a proposal for that shift.`
- **What depends on it:** With acceptance time, the plan accepted 05:58 and finalized 06:02 (fixture) would be S1's plan of record and frozen goals would come from it; with finalize time it is not. Team goals and scores for S1 differ for that fixture case.
- **If the wrong side is built:** A reader who takes the example literally could key the plan of record on acceptance. The 05:58/06:02 fixture plan would then become S1's plan of record.
- **Recommended reading:** reading B (docs/reference/04_DECISIONS_AND_LESSONS.md). R-15 in 04_DECISIONS_AND_LESSONS.md (rank 1) chooses by finalize time. The page's own algorithm, A82 (rank 6) and prompt 21 already follow it.
- **Smallest correction:** docs/reference/08_SCORING_AND_PERFORMANCE.md line 64: 'Plans accepted 05:55, 14:40 and 22:50' -> 'Plans finalized 05:55, 14:40 and 22:50'; line 51: 'Plans accepted later than the plan of record' -> 'Plans finalized later than the plan of record'
- **Second reader:** Stands for the A82 example wording only: 08 page lines 64-65 say 'Plans accepted 05:55, 14:40 and 22:50' while R-15 (04 line 336), A82 (13 line 191) and the fixture page (14 lines 112-113) say finalized. But the same page's normative algorithm (08 lines 44-48) already selects by finalized_at_utc, and the example's outcomes are identical under both readings; line 60 is a first-build lesson bullet (simulation finding), not the rule. So nothing an implementer builds changes if they follow the page's own algorithm; the stale word should still be fixed.
- **Third reader:** Part that stands: the A82 example at 08 lines 64-65 says 'Plans accepted 05:55, 14:40 and 22:50', and line 51 says 'Plans accepted later than the plan of record'. R-15 (04 line 336), A82 (13 line 191) and the fixtures (14 lines 112-113) use finalize times. Part refuted: the same page's own algorithm (08 lines 43-48) already selects the plan of record by finalized_at_utc, and the example's outcomes are the same under either reading. Line 60 is a lesson from a simulation, not the rule. WB-03 reports the same example wording against the same R-15 and A82 rule.
- related: P19-12, P20-08, P21-14, WB-03

## Reports folded into another entry

- X-FIX-03 — The fixture page says every generated fixture value derives from one seed 2601027, but prompts 30 and 17 generate and label the scale/simulator fleets with seed 20261026. → see [SJ-03](SJ.md#sj-03)
- X-FIX-04 — build_production_fixture lives in focus/data/fullscale_fixture.py on the fixture page but in focus/data/production_fixture.py in prompt 30 (which puts build_fleet in fullscale_fixture.py). → see [P30-03](P30.md#p30-03)
- X-FIX-08 — The demo-bootstrap and demo-run commands are used from stage 20 on and are the fixture flow the fixture page relies on, but no stage's deliverables build them. → see [P26-11](P26.md#p26-11)
- X-FIX-09 — The fixture PROD-A shift-3 roster has 3 people (cap 2) on the fixture page but 4 people (cap 3) in prompt 07's expected fixture pools. → see [P07-01](P07.md#p07-01)
- X-FIX-10 — The fixture page makes fixture BEMS ids 7-digit numeric strings 9000001... (to exercise the varchar/bigint/int mismatch rules), but prompts 07/08 and pages 07/11 use person ids DEMO-A1-03, DEMO-A1-08  → see [R11a-11](R11a.md#r11a-11)
- X-FIX-13 — The fixture certification variant 'one holding expires 2026-10-26 (expires during shift-2 work)' contradicts the inclusive site-local expiry rule, under which an expiry date covers the whole S2 shift  → see [P08-03](P08.md#p08-03)
- X-FIX-15 — The fixture page gives sourced in-process QA holds to one aircraft in ten of the scale fleets, but prompt 30's build_scale_fixture template puts IP holds on J04 and J09 of every aircraft. → see [P30-09](P30.md#p30-09)

## Did not stand (not counted)

- X-FIX-11 — Prompt 07's fixture gate acquires the demo at cutoff 2026-10-26T09:40:00Z while the fixture page fixes the scenario's data cut at 2026-10-26T10:00:00Z and says the cut comes only from that page.. *Why it does not stand:* Not the same moment. 14_SYNTHETIC_FIXTURES.md line 12 fixes the scenario's data cut and line 166 forbids wall-clock reads inside fixture GENERATION; neither forbids acquiring the fixture at another cutoff, which the acquire CLI allows (prompt 06 line 72, --cutoff) and fixture readers handle by hiding rows after the cut (prompt 05 §6.8 line 299). prompts/07 line 464 makes 09:40Z the deliberate A250 cut (open S3 of 2026-10-25 is a pool), and the stage-07 gate (line 567) lists A250 among its results; the gate checks pools and inference, not the scenario census. The gate is self-consistent and no fixture value changes.
