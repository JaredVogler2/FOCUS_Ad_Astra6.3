# FOCUS and Gridiron build plan

Read [progress](PROGRESS.md) and [stage status](STATUS.json) before each session. Follow the
[stage order](../../../prompts/README.md#the-stages) below. Start the earliest unfinished stage once
each dependency has verified fixture evidence. Stage links open the full acceptance commands in §11.
The last column highlights what to check.

See the [step-by-step scheduling plan](SCHEDULING_DELIVERY.md) for planner-facing results and the [crew assignment experiment](../../evidence/04/ASSIGNMENTS.md) for current limits. Use the [synthetic development guide](SYNTHETIC_DEVELOPMENT.md) for local test scenarios and the workplace handoff.

## Local acceptance

Write the named tests first. Run the gate, observe the [acceptance cases](../../../docs/reference/13_ACCEPTANCE_CATALOG.md)
and exercise every SQL object used on a disposable SQL Server 2022. Record paths, interfaces, commands,
exit codes, expected and observed results, artifact hashes and remaining gaps with owners in
`evidence/NN/REPORT.md`. Update status and progress. Mark `fixture_verified` only after the checks pass.
For a [conflicting check](spec_conflicts/CANNOT_PASS.md), consult the [decisions](DECISIONS.md) and
[conflict register](SPEC_CONFLICTS.md). Report unresolved conflicts with both citations and leave
the affected gate open.

| Stage | Acceptance instructions | Needs | Evidence to collect |
| --- | --- | --- | --- |
| 00 | [Orientation](../../../prompts/00_READ_FIRST.md#11-acceptance-gate) | — | Check all 32 records, dated owner requirements, reading log and 12 cited answers. |
| 01 | [Package and policy](../../../prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md#11-acceptance-gate) | 00 | Install the lock on Python 3.12. Verify imports, generated schema, three policy identities and hashes, repeatable initialization, web preflight and unit tests. |
| 02 | [Canonical domain](../../../prompts/02_CANONICAL_DOMAIN.md#11-acceptance-gate) | 01 | Check deterministic identifiers, exact amounts, daylight saving transitions and the reference digest. |
| 03 | [Runtime and security](../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#11-acceptance-gate) | 02 | Test grants, identity, CSRF and OpenAPI. Verify liveness and a 503 readiness response before acquisition. |
| 04 | [SQL persistence](../../../prompts/04_SQL_SERVER_PERSISTENCE.md#11-acceptance-gate) | 02, 03 | Rehearse migrations on disposable SQL Server 2022. Record inventory, drift, bulk throughput and grants allowed and denied. |
| 05 | [Source contracts](../../../prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md#11-acceptance-gate) | 04 | Detect introduced column drift, restore the replica and reconcile all open work without a fleet limit. |
| 06 | [Snapshots and admission](../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#11-acceptance-gate) | 05 | Replay acquisition with identical IDs, verify projections and gaps, then load and verify rates with missing pairs listed. |
| 07 | [Workforce](../../../prompts/07_WORKFORCE_AND_POOLS.md#11-acceptance-gate-commands-expected-results-evidence-to-save-statusjson-update) | 06 | Match inferred teams to the captured source digest. Check pool membership and caps, then repeat on real shift definitions in stage 10. |
| 08 | [Eligibility](../../../prompts/08_CERTIFICATIONS_AND_ELIGIBILITY.md#11-acceptance-gate-commands-expected-results-evidence-to-save-statusjson-update) | 06, 07 | Compare SQL and Python results for whole-interval certificates, alternative requirements and revocations. |
| 09 | [Duration and crew](../../../prompts/09_DURATIONS_AND_CREW_DEMAND.md#11-acceptance-gate) | 06, 08 | Match elapsed-time statistics and crew demand against fixtures. Require zero SQL parity differences. |
| 10 | [Calendars and due dates](../../../prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md#11-acceptance-gate) | 06, 09 | Test shift boundaries, holidays, missing days, station windows and per-aircraft CS744 due instants. |
| 11 | [Dependencies and parts](../../../prompts/11_PRECEDENCE_REWORK_AND_PARTS.md#11-acceptance-gate) | 06, 08–10 | Check topology, duplicates, quarantined cycles, rework and material holds against source projections. |
| 12 | [Quality phases](../../../prompts/12_QUALITY_AND_PHASES.md#11-acceptance-gate) | 08–11 | Verify inspection totals, release after all buyoffs, continuation work and snapshot row counts. |
| 13 | [Duty and capacity](../../../prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md#11-acceptance-gate) | 08–12 | Run seeded tests for travel, overlap, regular and overtime limits, activation caps and complete crews. |
| 14 | [Delivery economics](../../../prompts/14_ECONOMIC_OBJECTIVE.md#11-acceptance-gate) | 06, 10, 11, 13 | Reproduce exact penalty and comparison vectors, unknown costs, criticality and the owner's example. |
| 15 | [Fleet scheduling](../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#11-acceptance-gate) | 11–14 | Validate both plan types with the independent core. Record objective changes, search time, memory and 51-aircraft results. |
| 16 | [Commitments](../../../prompts/16_COMMITMENTS.md#11-acceptance-gate) | 13–15 | Check both defense attempts, delivery stability, cohort rejection, replay and crash recovery on SQL. |
| 17 | [Repair and search](../../../prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md#11-acceptance-gate) | 15, 16 | Show repaired and full-solve fallback results. Compare shadow runs and record the budget study for DEC-34. |
| 18 | [Independent validation](../../../prompts/18_INDEPENDENT_VALIDATOR.md#11-acceptance-gate) | 06–17 | Reconstruct every check, reject mutations across paths, prove deterministic results and time 51, 100 and 150 aircraft. |
| 19 | [Publication and dispatch](../../../prompts/19_PUBLICATION_AND_DISPATCH.md#11-acceptance-gate) | 16, 18 | Trace staged bytes through readback, validation, signing and acceptance. Verify head movement last, recovery and revocation at dispatch. |
| 20 | [Pre-shift pipeline](../../../prompts/20_PRESHIFT_PIPELINE.md#11-acceptance-gate) | 06–19 | Exercise role denials and recovery. Measure cut to accepted executable plan and dashboard data by shift start within 20 minutes. Report forecast timing separately. |
| 21 | [Observations and excusals](../../../prompts/21_OBSERVATIONS_AND_EXCUSALS.md#11-acceptance-gate) | 19, 20 | Reconcile all eight feed receipts, plan of record and reviewed claims. Prove replay and SQL parity. |
| 22 | [Team scores](../../../prompts/22_SCORING_AND_ROLLUPS.md#11-acceptance-gate) | 21 | Test one formula against the grading vectors, guardrails and pooled rollups. Rebuild the ledger twice and compare stores. |
| 23 | [Recognition](../../../prompts/23_RECOGNITION_AND_PROGRESSION.md#11-acceptance-gate) | 22 | Reproduce the same awards and progression bytes across reruns and stores while preserving canonical grades. |
| 24 | [Gridiron ratings](../../../prompts/24_GRIDIRON_DOMAIN_AND_RATINGS.md#11-acceptance-gate) | 22, 23 | Reconcile ratings to canonical evidence, test card privacy and compare FOCUS outputs with the league enabled, disabled and removed. |
| 25 | [Gridiron season](../../../prompts/25_GRIDIRON_SIMULATION_AND_LEAGUE.md#11-acceptance-gate) | 24 | Replay from a restart, match game logs and standings across stores, and verify revision history. |
| 26 | [Web and API](../../../prompts/26_WEB_SHELL_AND_API.md#11-acceptance-gate) | 19, 22 | Match the operation registry. Prove scope checks precede fetch, verify pagination and test SQL denials. |
| 27 | [Dashboards](../../../prompts/27_OPERATIONAL_DASHBOARDS.md#11-acceptance-gate) | 26 | Pass workflow, contrast and accessibility checks in both layouts at required widths. Archive screenshots. |
| 28 | [Gridiron views](../../../prompts/28_GRIDIRON_UI.md#11-acceptance-gate) | 25–27 | Test visibility, contrast and navigation in both layouts. Archive screenshots and prove zero external requests. |
| 29 | [Twin and scenarios](../../../prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md#11-acceptance-gate) | 19, 22, 27 | Reconcile twin facts, prove scenario isolation byte for byte and reject forged explanation evidence. |
| 30 | [Scale and scoring lab](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#11-acceptance-gate) | 15–22 | Validate full inventories with no skipped checks. Profile the 50-aircraft targets and larger fleets, record misses and run lab phases 0–3. |
| 31 | [Acceptance and release](../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#11-acceptance-gate) | 00–30 | Repeat the build in a clean environment, run the full SQL and fixture suites, audit dependencies and verify the review hashes. |

[P15-20](spec_conflicts/detail/P15.md#p15-20) places the independent V1–V9 core in
`focus/validation/plan.py` during stage 15. Stage 18 still owns the complete validator and mutation suite.

## Scheduler performance

Build the Python reference first. If the 50-aircraft run misses the 420-second scheduling budget including snapshot load, use Rust for the measured slow sections under stage 30 §6.5. Compare crew and slot search, canonical JSON encoding and hashing. Require identical results before enabling it. Profile the same cuts at 5 and 50 aircraft, including
crew selection, serialization, independent validation and publication. Measure from the earlier of pull or cut through first usable display against the 15-minute engineering goal. Check the 20-minute cut-to-finalize policy independently. The executable
plan must be ready by shift start.

Follow the [stage 13 ledger contract](spec_conflicts/detail/P13.md#p13-11) and record measured costs
and the [stage 30 decision](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#65-native-acceleration-decision)
in `NATIVE_DECISION.md`. Require A146 parity tests in CI. Prebuild the versioned `focus_native` wheel
for the runner. Use Python for unsupported inputs, a missing wheel or a protocol mismatch and record
the reason in the run receipt. Keep all constraints and independent checks in both paths.

## Release decision

**Local completion** requires fresh receipts for every catalog case (`PASS` or `PASS_FIXTURE`), all
C01–C70 requirements passing and coverage of every path that can change or publish a plan.
[List any shortfall](spec_conflicts/detail/P31.md#p31-02) with its owning stage and reason.
Bind each new review to the implementation, tests, schema, policies, specification commit and acceptance
results. Keep the implementer's self-check distinct from independent review. Require
`review --verify NNN` to return `matches: true` before deployment.

**Live work** requires explicit authority for the target environment, including remote pushes, shared
SQL changes, grants, keys, CI schedules and deployments. Where authority or access is missing, provide
the proposed commands, identify the responsible party and mark the live capability `blocked_live`.
Keep sensitive evidence in company storage. Reserve `live_verified` for observed live results.

**Production** follows the [cutover plan](../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#64-cutover-plan-live).
Run shadow processing without dispatch for at least two weeks. Check three runs per day and a week
within the time limit. Pilot for at least four weeks with manual first acceptance, dispatch rechecks
and no personnel use of scores. Run scoring lab phases 4–6 privately. Record owner decisions as policy
revisions, rehearse rollback and restore, and satisfy every mandatory gate before production.

## External actions and evidence

Record gate state in [STATUS.json](STATUS.json) under `gates` per
[X-TEST-20](spec_conflicts/detail/X-TEST.md#x-test-20). A mandatory gate needs `closed` with a date
and existing evidence path, or `not_applicable` with the owner's reason. Missing, `open` and
`in_progress` mandatory gates block production under [X-ACC2-05](spec_conflicts/detail/X-ACC2.md#x-acc2-05).
Optional gates apply only to the corresponding features. Keep those features off pending approval.
The [release register](../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L367) includes the
[scoring decisions](spec_conflicts/detail/P31.md#p31-01) and the
[live league decision](spec_conflicts/detail/X-ACC2.md#x-acc2-01) under the reconciled reading.

| Gate | Authority | Action and evidence needed |
| --- | --- | --- |
| LG-01 | Database administrator | Open the installer session and check target collisions. Save a dry run showing only pending migrations. |
| LG-02 | Database administrator and implementer | Install on non-production SQL Server and retain the verifier log and SQL repository test results. |
| LG-03 | Database administrator | Apply generated grants with a login per role and record allowed and denied operations. |
| LG-04 | Security | Place the key in the secret store. Record only the key ID and role checks proving signer-only access. |
| LG-05 | Operator | Rehearse publication from staging through finalization with the loader on non-production. Save timing and recovery results. |
| LG-06 | Data owners | Verify planning feeds, approved freshness limits and recorded OD-02–14 decisions or gaps. Activate and verify the D-31 rates with the table ID. |
| LG-07 | Data team | Prove all eight observation feeds supply receipts for rows or certified emptiness under OD-15. |
| LG-08 | Owner and HR or labor relations | Calibrate bands from the pilot and approve an official grading revision with an approval reference under OD-16. |
| LG-09 | Owner | Map excusal reviewers and document their scoped grants under OD-17. |
| LG-10 | Platform team | Configure identity and grants on each host. Record the grant review and A68 results. |
| LG-11 | Operator | Deploy the reviewed commit on Connect then Tanzu in the authorized environment. Save deployment, hash verification, rollback and restore logs. |
| LG-12 | Independent reviewer | Record independent review of the bound hashes in a new numbered report and verdict pair. |
| LG-13 | Operator | Protect CI environments by role, schedule in America/New_York and retain lint, first-run status and a week of timings. |
| OPT-01 | Owner | Approve the CP-SAT proposer after reviewing a shadow comparison. |
| OPT-02 | Owner and security | Approve BCAI under OD-18 with provider contract, credential reference and A66/A67 results. |
| OPT-03 | Owner | Approve read-only MCP access after reviewing persona grants and the operation catalog. |
| OPT-04 | Owner | Authorize any economic curve beyond `LINEAR_DAILY` in a policy revision. |
| OPT-05 | Owner and HR or labor relations | Approve player cards under OD-19 with a league policy revision and A92 evidence. |
| OPT-06 | Owner and HR or labor relations | Decide OD-21a/b/c from the lab report. Adopt approved changes at a period boundary and rerun acceptance. |
| OPT-07 | Owner | Confirm the live team league under OD-20 with an approved Gridiron revision, approval reference and owner authority for `gridiron.enabled`. |
