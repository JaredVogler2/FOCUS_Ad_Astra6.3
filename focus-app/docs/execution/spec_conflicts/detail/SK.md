# SK — differences that later judges and readers mentioned in their notes but had not recorded (second completeness pass)

Checked: read completely. Findings recorded: 5 (confirmed 4, confirmed in part 1, refuted 0, not yet second-read 0).

**What was read:** Second completeness pass, over the closing notes of the readers and judges that finished after the first pass was started (60 results, cut into four chunks 07-10). Each note was read for differences its writer mentioned but did not record, or left to another unit; each such mention was looked up in the ledger index and, when not found there, checked in the specification files and recorded only if both quotes stood. 62 mentions: 48 were already in the ledger under another unit, 11 were not differences when checked against the files, and 5 were real and missing and are the entries SK-01 to SK-05 (one mention was partly recorded and partly new and is counted on both sides).

**Not covered:** Notes of judges and third readers that finished after this pass was started; they are read in a last pass before the report is rendered.

<a id="sk-01"></a>
## SK-01 — Prompt 20's A96 test requires FIRST_PASS_OVER_BUDGET on the 51-aircraft template fleet at the 30 s fixture budget, while prompt 30's first-build reference gives the whole 51-aircraft executable run as 12.8 s, below the 15 s first-pass share (0.5 x 30 s), so on reference hardware the flag would not be set

*behavior — two parts of the build would not fit together (names, fields, codes, formats)*

- **A** [`prompts/20_PRESHIFT_PIPELINE.md:316`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L316): `` with the 30 s fixture budget on the 51-aircraft template fleet the flag `FIRST_PASS_OVER_BUDGET` appears in the status report ``
- **B** [`prompts/30_SIMULATION_SCALE_PERFORMANCE.md:106`](../../../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L106): `Xeon 2.1 GHz): 51 aircraft 12.8 s / 15.8 s (EXEC/FORECAST after exact optimizations)`
  - also (B) [`prompts/30_SIMULATION_SCALE_PERFORMANCE.md:299`](../../../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L299): `` `FIRST_PASS_OVER_BUDGET` set exactly when the first pass exceeds the policy share ``
  - also (B) [`prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md:264`](../../../../../prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md#L264): `` tiny budget → `FIRST_PASS_OVER_BUDGET` flag ``
- **What depends on it:** The stage-20 test test_search_split_reported asserts a fixed outcome (flag present) that depends on machine speed; with the documented first-build timing (whole EXEC run 12.8 s, so first_pass_ms <= 12.8 s < 15 s) the flag is absent and the test fails, or an implementer slows or rigs the first pass / lowers the budget to make it appear.
- **Recomputed:** share x budget = 0.5 x 30 s = 15 s; reference whole-run time on the 51-aircraft fleet 12.8 s (EXEC) / 15.8 s (FORECAST), so the executable first pass cannot exceed 15 s on reference hardware
- **If the wrong side is built:** The stage-20 test fails on reference hardware, or the implementer rigs the first pass or lowers the budget to force the flag.
- **Recommended reading:** reading B (prompts/30_SIMULATION_SCALE_PERFORMANCE.md). Same rank (prompts); prompt 30 owns the benchmark timings and the template/production fleet split, and prompts 15, 17 and 30 and page 02 line 283 all state the flag as conditional on first_pass_ms > share x budget; prompt 20 line 316 alone confuses the template fleet with the production-shaped fleet.
- **Smallest correction:** prompts/20_PRESHIFT_PIPELINE.md line 316: 'with the 30 s fixture budget on the 51-aircraft template fleet the flag `FIRST_PASS_OVER_BUDGET` appears in the status report' -> '`FIRST_PASS_OVER_BUDGET` appears in the status report exactly when `first_pass_ms` exceeds `optimizer.first_pass_budget_share` x budget (forced in the test with a tiny budget)'
- **Second reader:** Prompt 30 Rule 4 (lines 71-74) says the flag is expected at the 30 s fixture budget only on the production-shaped 50-aircraft fleet (first-pass median 143 s, line 121; registry 03 line 418). Prompt 20 line 316 transfers that expectation to the 51-aircraft TEMPLATE fleet (prompt 30 §6.1), whose whole EXEC run is 12.8 s on reference hardware (line 106) and where the search finds improvements at 51 aircraft (line 215). 0.5 x 30 s = 15 s > 12.8 s, so the flag is absent and the test fails. Prompts 15 line 396, 17 line 264 and 30 line 299 state the flag conditionally.
- related: P30-07

<a id="sk-02"></a>
## SK-02 — Prompt 27's Objective-panel test assumes the demo EXECUTABLE plan has cost_steering = full, but the fixture page leaves line 1306's support tasks unscheduled in EXECUTABLE and page 05 makes any aircraft with an unplaceable required job cost-unknown, so the executable plan can be at most partial

*behavior — changes a dollar figure; a gate or test cannot pass as written*

- **A** [`prompts/27_OPERATIONAL_DASHBOARDS.md:310`](../../../../../prompts/27_OPERATIONAL_DASHBOARDS.md#L310): `` GIVEN the demo plans (executable `cost_steering = full` ``
- **B** [`docs/reference/14_SYNTHETIC_FIXTURES.md:91`](../../../../../docs/reference/14_SYNTHETIC_FIXTURES.md#L91): `EXECUTABLE leaves them unscheduled with a reason (A64)`
  - also (B) [`docs/reference/05_ECONOMIC_OBJECTIVE.md:36`](../../../../../docs/reference/05_ECONOMIC_OBJECTIVE.md#L36): `` One unplaceable required job → finish **unknown** → cost unknown (`COMPLETION_UNKNOWN`) ``
  - also (B) [`prompts/14_ECONOMIC_OBJECTIVE.md:448`](../../../../../prompts/14_ECONOMIC_OBJECTIVE.md#L448): `` `cost_steering` is `full` when every aircraft is cost-known ``
  - also (B) [`docs/reference/05_ECONOMIC_OBJECTIVE.md:159`](../../../../../docs/reference/05_ECONOMIC_OBJECTIVE.md#L159): `Many aircraft legitimately have an unknown finish in it.`
- **What depends on it:** Whether the stage-27 test fixture asserts the Objective & Readiness panel for an executable plan reported as full (which the objective code of stage 14 cannot produce for the demo fleet, because aircraft 1306 has unscheduled support jobs in EXECUTABLE and so a COMPLETION_UNKNOWN cost) or for a partial one; the test as written cannot pass against a correct stage 14.
- **If the wrong side is built:** The A166 dashboard test fails against a correct objective, or an implementer bends cost_steering (e.g. ignoring unplaceable jobs in the finish) to report full, misstating which aircraft have a known late-delivery cost.
- **Recommended reading:** reading B (docs/reference/14_SYNTHETIC_FIXTURES.md). Pages 05 (objective owner) and 14 (fixture owner), rank 5, outrank prompt 27 (rank 7); prompt 14 which builds cost_steering agrees.
- **Smallest correction:** prompts/27_OPERATIONAL_DASHBOARDS.md line 310: 'GIVEN the demo plans (executable `cost_steering = full`, a forecast' -> 'GIVEN the demo plans (executable `cost_steering = partial` (line 1306 support unscheduled), a forecast'
- **Second reader:** Page 14 line 91: line 1306 MHE/PSC/TST support is unscheduled in EXECUTABLE; page 05 line 36: finish counts every open job including unplaceable ones, one unplaceable required job -> COMPLETION_UNKNOWN; page 05 line 159: many aircraft legitimately have an unknown finish in EXECUTABLE; prompt 14 line 448: full only when every aircraft is cost-known. Page 14 line 23, prompt 14 lines 450-451 and fixtures/economics/README line 54 claim full only for the demo FORECAST; catalog A166 (line 274) does not require executable full. So the executable demo plan is at most partial and prompt 27 line 310 cannot hold against a correct stage 14.
- related: P11-21, P27-02

<a id="sk-03"></a>
## SK-03 — Page 10 names the worker handler for the `schedule` command focus.engine.max.optimizer.orchestrator:worker_schedule, but prompt 15, which builds orchestrator.py and says schedule commands run as worker runs, lists no worker_schedule among the module's deliverables, and no other prompt delivers it

*behavior — two parts of the build would not fit together (names, fields, codes, formats); something referred to is not there*

- **A** [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:148`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L148): `` `focus.engine.max.optimizer.orchestrator:worker_schedule` ``
- **B** [`prompts/15_WHOLE_FLEET_SCHEDULER.md:108`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L108): `` `orchestrator.py` — `MaxOptimizer`, `Evaluation`, `MaxRun`, `StageMetric`, `build_candidate`, `receipt` ``
  - also (A) [`prompts/15_WHOLE_FLEET_SCHEDULER.md:354`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L354): `` `schedule`/`scenario` commands run as worker runs ``
- **What depends on it:** Whether a WorkerRun of kind `schedule` enqueued by POST /schedule-runs (prompt 26) has a registered handler: an implementer following prompt 15's deliverable list builds no worker_schedule entry point, so the worker's kind-to-handler dispatch (prompt 20 run_once) has nothing to call and ad-hoc schedule runs stay queued or fail.
- **If the wrong side is built:** WorkerRun kind `schedule` enqueued by POST /schedule-runs has no registered handler; ad-hoc schedule runs stay queued or fail, or each later stage invents its own entry point under a different name.
- **Recommended reading:** reading A (docs/reference/10_PIPELINE_AND_OPERATIONS.md). Page 10 (rank 5, owns workers and commands) states the handler and its module; prompt 15 (rank 7) builds that module and itself says schedule commands run as worker runs, so its deliverable list is incomplete.
- **Smallest correction:** prompts/15_WHOLE_FLEET_SCHEDULER.md line 108: '`build_candidate`, `receipt` (it imports' -> '`build_candidate`, `receipt`, `worker_schedule(services, run)` (WorkerRun kind `schedule`, page 10 §5; budget and cancel checkpoints) (it imports'
- **Second reader:** worker_schedule appears only in page 10 line 148; prompt 15 lines 108-110 (orchestrator.py deliverables) and line 354 (schedule commands run as worker runs) name no worker entry point; prompt 20 §6.5 (lines 226-232) defines a generic run_once that dispatches to handlers without naming them; prompt 26 line 178 only lists kinds and roles. No prompt delivers the handler page 10 names. (Related: page 10 line 149 names worker_scenario while prompt 29 line 59 delivers run_scenario(services, run) - same pattern, not in this packet.)
- related: P29-17, X-MOD-25, Y03-20

<a id="sk-04"></a>
## SK-04 — Prompt 31's case register lists evidence kind S (disposable SQL Server) for A17, A65 and A85, but neither the owning prompts' tests tables nor sql/tests carry an SQL Server test for those cases

*editorial — two parts of the build would not fit together (names, fields, codes, formats); confirmed in part*

- **A** [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:200`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L200): `| A17 | 09 | U, S | LG-06 |`
- **B** [`prompts/09_DURATIONS_AND_CREW_DEMAND.md`](../../../../../prompts/09_DURATIONS_AND_CREW_DEMAND.md): *(not there — an SQL Server test tagged A17: grep of A17 in prompt 09 finds only pure tests (lines 463-465); its only SQL Server 2022 test (line 470, test_sql_parity_view_matches_exact_statistics) is tagged A221; grep of A17 in sql/tests/*.sql finds nothing)*
  - also (A) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:248`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L248): `| A65 | 29 | I, S | — |`
  - also (A) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:268`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L268): `| A85 | 22 | I, S | — |`
  - also (B) [`prompts/22_SCORING_AND_ROLLUPS.md:376`](../../../../../prompts/22_SCORING_AND_ROLLUPS.md#L376): `` | `test_evaluation_sql_round_trip` | On a disposable SQL Server 2022: append, replay, HEAD_MOVED race, job record mismatch refused and rolled back | A86 | ``
  - also (NEITHER) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:176`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L176): `` **S** disposable SQL Server 2022 (`-m sql`) ``
- **What depends on it:** case_register.json generated from the table claims SQL Server evidence for A17, A65 and A85 that no test produces; a release reviewer reading the register would believe those cases were proven on the engine (prompt 29 has no SQL test at all for A65; prompt 22's only SQL test is tagged A86). judge() does not check evidence kinds, so acceptance verdicts do not change.
- **If the wrong side is built:** case_register.json claims SQL Server proof for A17 and A85 that no test produces; a reviewer is misled, or the stage-31 implementer writes ad-hoc SQL tests outside the owning stages.
- **Recommended reading:** reading B (prompts/09_DURATIONS_AND_CREW_DEMAND.md). Same rank (prompts); the owning prompts (09, 22) build the tests and contain no SQL Server test for these cases; the register should describe the proofs that exist. Nothing higher settles it; judge() does not read evidence kinds.
- **Smallest correction:** prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md line 200 '| A17 | 09 | U, S | LG-06 |' -> '| A17 | 09 | U | LG-06 |'; line 268 '| A85 | 22 | I, S | — |' -> '| A85 | 22 | I | — |' (A65 row stays; optionally its stage '29' -> '20, 29').
- **Second reader:** A17 and A85 stand: prompt 09's only SQL Server test (line 470) is tagged A221, its A17 tests (463-468) are unit tests; prompt 22's only SQL test (line 376) is tagged A86; sql/tests has no A17/A85. A65 is refuted: prompts/20_PRESHIFT_PIPELINE.md line 323, `tests/sql/test_pipeline_grants.py::test_pipeline_role_cannot_insert_snapshot`, an SQL Server test tagged A65, A89, so S evidence for A65 exists (in stage 20 rather than 29). Also the basis overstates prompt 31 line 179-180: that rule applies only to cases added after the prompt, not to rows in the table.

<a id="sk-05"></a>
## SK-05 — Prompt 31's case register omits evidence kind S for A62, A92, A99, A229, A230 and A232, although the owning prompts' tests tables carry SQL Server 2022 tests for exactly those cases

*editorial — two parts of the build would not fit together (names, fields, codes, formats)*

- **A** [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:275`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L275): `| A92 | 24, 28 | I, W | OPT-05 |`
- **B** [`prompts/24_GRIDIRON_DOMAIN_AND_RATINGS.md:341`](../../../../../prompts/24_GRIDIRON_DOMAIN_AND_RATINGS.md#L341): `` | `test_roster_rules_sql` | On SQL Server: borrowing, missing membership receipt, not opted in, overlap → 52011–52015; replay is a no-op | A92 | ``
  - also (B) [`sql/tests/10_gridiron_test.sql:1`](../../../../../sql/tests/10_gridiron_test.sql#L1): `A92–A94`
  - also (A) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:245`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L245): `| A62 | 23 | U, I | — |`
  - also (B) [`prompts/23_RECOGNITION_AND_PROGRESSION.md:328`](../../../../../prompts/23_RECOGNITION_AND_PROGRESSION.md#L328): `On SQL Server 2022: the same dedupe key twice → one row`
  - also (A) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:282`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L282): `| A99 | 21 | I | LG-07 |`
  - also (B) [`prompts/21_OBSERVATIONS_AND_EXCUSALS.md:316`](../../../../../prompts/21_OBSERVATIONS_AND_EXCUSALS.md#L316): `(SQL on a disposable SQL Server 2022)`
  - also (A) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:347`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L347): `| A229 | 11 | U | — |`
- **What depends on it:** case_register.json generated from the table under-states how these cases are proven: the SQL Server receipts the owning stages produce for A62, A92, A99 and A229-A232 are not listed as evidence, so a reviewer would not expect or check them; judge() does not check evidence kinds, so verdicts do not change.
- **If the wrong side is built:** The register under-states how A62, A92, A99, A229, A230 and A232 are proven; reviewers would not expect or check the SQL Server receipts.
- **Recommended reading:** reading B (prompts/24_GRIDIRON_DOMAIN_AND_RATINGS.md). Same rank (prompts); the owning prompts (11, 21, 23, 24) build the tests and tag them with these cases; the register should list the evidence kinds they produce. judge() does not read evidence kinds, so no verdict changes.
- **Smallest correction:** prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md: line 245 '| A62 | 23 | U, I | — |' -> '| A62 | 23 | U, I, S | — |'; line 275 '| I, W |' -> '| I, S, W |'; line 282 '| A99 | 21 | I | LG-07 |' -> '| A99 | 21 | I, S | LG-07 |'; lines 347, 348, 350 '| U |' -> '| U, S |'.
- **Second reader:** SQL Server tests tagged with these cases exist in the owning prompts: A62 prompt 23 line 328; A92 prompt 24 line 341 and sql/tests/10_gridiron_test.sql line 1 (A92-A94); A99 prompt 21 line 316; A229-A232 prompt 11 line 679 (sqlserver). The register gives U,I / I,W / I / U, while its own A231 row (line 349) carries U, S from the same line-679 test, showing the omission is inconsistent rather than a choice. Prompt 31 lines 179-180 apply the owning-prompt rule only to later cases, so the table is the stated register and under-states the proofs.
- related: P24-13
