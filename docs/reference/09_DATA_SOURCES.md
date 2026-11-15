# 09 — Data sources: every input, column by column

> **Status: normative.** Prompts 05 and 06 implement this page; every later stage reads facts only through the
> datasets defined here. Column types are the verified source contracts (`schema/tables/01_source_web_app.yaml`,
> generated dictionary `docs/sql/01_source_web_app.md`) and the landing-feed contracts
> (`schema/tables/02_landing_supplemental_feeds.yaml`, dictionary `docs/sql/02_landing_supplemental_feeds.md`).
> Eligibility semantics of the certification and workforce datasets are in
> [`07_CERTIFICATION_AND_ELIGIBILITY.md`](07_CERTIFICATION_AND_ELIGIBILITY.md); scoring semantics of the observation
> feeds are in [`08_SCORING_AND_PERFORMANCE.md`](08_SCORING_AND_PERFORMANCE.md); the economic objective is in
> [`05_ECONOMIC_OBJECTIVE.md`](05_ECONOMIC_OBJECTIVE.md). This page settles what is captured, how it is admitted, what
> a gap means and how every conflict found in the first build is resolved (§10).

## 1. How FOCUS gets its data

FOCUS reads three layers, all inside one atomic **source run** per data cut (prompt 06):

| Layer | Schema | Owner | Datasets | How FOCUS reads it |
| --- | --- | --- | --- | --- |
| Verified source tables | `WEB_APP` (and optional `IE787` reference) | Company feeds | 28 `SOURCE` datasets | One explicit, allowlisted, read-only projection per dataset (`queries/source_inputs/<dataset>.sql`), no `SELECT *`, no `TOP`, every row. |
| Supplemental landing feeds | `focus_stage` | Company producers (`focus_observation_producer`) | 15 `LANDING` planning datasets + 8 observation feeds | Producer receipt (`focus_stage.ProducerReceipt`) + rows; SNAPSHOT feeds by current batch, EVENT feeds as of the cut (§5). |
| Derived in-run dataset | `focus` | FOCUS source worker | 1 `DERIVED` dataset (`team_inference`) | Computed in SQL inside the CAPTURING run from `focus_stage.ClockObservation`, read back and hashed (prompt 07). |

**Counts.** 44 planning datasets (28 SOURCE + 15 LANDING + 1 DERIVED) and 8 observation feeds. The first build's
canonical projections carried 388 planning columns and 96 feed columns; the rebuild keeps every one of them with the
same name and order and **appends** producer identity columns to six event-style landing feeds (key, revision, void
flag, observed time, local zone — 14 columns, marked "new" in §4), so a landing row is traceable and correctable.

**Required for a run** (a failure or uncertified empty rejects the run): `master_task_list`, `pnet_dag`,
`neo_graph_rework`, `flow_budget`, `buyoff_plan`, `inspection_standards`, `cday_op_plan`, `cs_windows`,
`etracs_active`, `soi_cert_requirements`, `mechanic_certs` (11). Every other dataset is optional: its absence is a
readiness gap whose effect is applied entity by entity (§2.7), never a smaller fleet.

**Capabilities** tag what a dataset can support: `inventory` (census), `forecast`, `executable`, `economics`,
`duration`, `performance`, `projection` (display only). An EXECUTABLE plan may rely only on facts whose dataset is
captured and admitted for `executable`; a FORECAST plan may additionally use labeled conditional facts.

## 2. Global rules (apply to every dataset)

### 2.1 Capture statuses

| Status | WEB_APP dataset (live) | Landing feed (live) | Fixture file |
| --- | --- | --- | --- |
| `ROWS` | the projection returned ≥ 1 row | receipt `Complete = 1` and ≥ 1 visible row | ≥ 1 visible row |
| `CERTIFIED_EMPTY` | only when the stage receipt (§5.1) lists the dataset `PUBLISHED` with `rows = 0`; a bare empty result is never certified | receipt `Complete = 1`, no visible row, and `CertifiedEmpty = 1` (EVENT feeds: or `CoveredThroughUtc` ≥ the cut) | file receipt `certified_empty = true`, or all rows are after the cut |
| `EMPTY_UNCERTIFIED` | the projection returned 0 rows | receipt complete, no visible row, no certification | no rows, no certification |
| `FAILED` | the query raised (`SOURCE_QUERY_FAILED` wrapping `SQL_NOT_CONFIGURED`, `NOT_READ_ONLY`, `OBJECT_NOT_ALLOWLISTED`, driver errors) or the columns differ (`SCHEMA_DRIFT`) | no receipt row (`RECEIPT_MISSING`), `Complete = 0` (`RECEIPT_INCOMPLETE`), rows read ≠ `RowsPublished` (`RECEIPT_ROWCOUNT_MISMATCH`), drift | `DATASET_MISSING`, `DATASET_INVALID`, `SCHEMA_DRIFT`, `RECEIPT_INCOMPLETE`, `NAIVE_DATETIME`/`BAD_DATETIME` in a `_UTC` cutoff column |
| `NOT_PROBED` | — | the feed has no registered reader in this deployment | — |

Only `ROWS` and `CERTIFIED_EMPTY` count as captured. A timeout or a missing table is `FAILED`, never an empty
result (A05). Every dataset's status, counts and hashes are recorded in `focus.SourceDataset` (`ReceiptStatus`,
`RowsCaptured`, `QuerySha`, `SchemaSha`, `ContentSha`).

### 2.2 Run outcomes

A run is `CAPTURING` until it is `COMPLETE` (admitted; may become the head) or `REJECTED` (`focus.SourceRun.RejectReasonCode`).
A data problem never leaves a run `CAPTURING`.

| Rejection code | Trigger |
| --- | --- |
| `SOURCE_TIMEZONE_POLICY_INVALID` | an unknown IANA zone name in the timezone map, detected when the run starts, before any capture |
| `MANDATORY_DATASET_FAILED` | a required dataset's capture `FAILED` (detail `<inner code>: <message>`) |
| `MANDATORY_DATASET_EMPTY` | a required dataset is `EMPTY_UNCERTIFIED` |
| `CENSUS_UNAVAILABLE` | `master_task_list` has no rows and is not `CERTIFIED_EMPTY` |
| `CENSUS_NOT_RECONCILED` | census rows ≠ dispositions + (n − 1) per duplicate key |
| `SOURCE_VALUE_INVALID` | an identity/key column of a required dataset cannot be parsed, so the census or a line's facts cannot be keyed (e.g. master `LINE_NUMBER`, cs_windows `LINE_NUMBER`/`CONTROL_STATION`/`LOAD_ID`) — detail names dataset, ordinal and column |
| `DATASET_READBACK_MISSING` / `DATASET_READBACK_INVALID` / `DATASET_FOREIGN_RUN` / `DATASET_HASH_MISMATCH` | a stored dataset is not durable / unreadable / belongs to another run / re-hashes differently |
| `CS_GENERATION_MISMATCH` | a cs_windows row's `LOAD_ID` differs from the active load declared for its line in the dataset receipt |
| `IDEMPOTENCY_CONFLICT` | the idempotency key was already used with a different cutoff, mode or policy (the replayed run row differs from the request) |
| `STAGE_RECEIPT_MISSING` | live mode, policy `admission.live_requires_stage_receipt = true`, and no readable stage receipt (§5.1) |
| `CUTOFF_MISMATCH` | the requested cutoff differs from the stage receipt's extraction instant, or a staged dataset's extraction instant differs from it (§5.1) |
| `CAPTURE_RESUME_MISMATCH` | a replay of an interrupted (CAPTURING) run re-captured a dataset or gap set that differs from the one already stored (prompt 06 §6.11) |
| `MANDATORY_DATASET_NOT_CAPTURED` / `CS_WINDOWS_NOT_IN_RUN` | database backstops thrown by `focus.usp_CompleteSourceRun` (51106 / 51107); the checks above must catch these first |

### 2.3 Identity and exact matching

- **Jobs:** `JobKey(site, program, LINE_NUMBER, SOI)` where SOI is the dataset's job column (`SHOP_ORDER_IDENTIFIER`,
  `SOI`, `SOI_ID`, `JOB_NUMBER`, `CHILD_SOI`, `USED_ON`, `JOB_SOI`). Text is kept byte for byte: no trim, no case fold,
  no prefix or suffix rule (D-07). The same SOI on two lines is two jobs (A04). Transport id `JOB-<sha256(canonical
  key)>`; a collision is a hard error.
- **People:** `PersonKey(native_id, namespace)`; native id = `BEMS_ID` text in WEB_APP tables, `PersonKey` in landing
  feeds; namespace `BEMS` live, `fixture-demo` in fixtures. A numeric `BEMS_ID` (bigint/int columns) is converted to its
  decimal text without leading zeros; a key that only matches after re-padding is a mismatch, reported, never forced.
- **SQL comparisons that select rows must agree with Python's exact comparison.** SQL Server's `=`/`<>` ignore
  trailing spaces and, under a case-insensitive collation, case. Any SQL predicate on text compares bytes:
  `CAST(col AS varbinary(n)) = CAST(N'…' AS varbinary(n))` (DC-17 in §10).
- **Site and program** come from settings `FOCUS_SITE`/`FOCUS_PROGRAM`, overridable by the run-level `scope_receipt`
  row (changing them changes every job and shift id).

### 2.4 Time

- **Instants.** Columns named `…_UTC` or `…Utc` are UTC by name: a naive driver value is read as UTC; an explicit offset
  is honored. Other datetime columns are naive wall times converted by the dataset's zone from
  `FOCUS_SOURCE_TIMEZONE_MAP_JSON` (a JSON object `dataset → IANA zone`, `"*"` = default). Owner decision 2026-10-31:
  the database holds UTC, the application shows local time — live runs set `{"*": "UTC"}`. Fixture runs use the file
  receipts' `source_timezone` (`America/New_York`) unless the map overrides it.
- **Calendar dates.** Every date-only column (`CALENDAR_DATE`, `PRODUCTION_DAY`, `CS_OP_LOAD`, `CS_OP_UNLOAD`,
  `ETRAC_ECD`, certificate dates, `EffectiveFromDate`, `FromDate`/`ToDate`, `ShiftDate`) is a **site-local calendar
  date** in the site zone (policy `shift.timezone` = `America/New_York`), whatever the dataset's datetime zone. "Local
  midnight of date d" and "the end of date d" (= next local midnight) are computed in the site zone and converted to UTC.
  This one rule fixes the CS earliest floor, the part ECD floor, the delivery due instant and certificate validity
  consistently (DC-03 in §10).
- **DST.** A nonexistent local time resolves to the first valid instant after the gap (policy
  `shift.nonexistent_local_time = SHIFT_FORWARD`, probing up to 240 minutes, else `DST_GAP_UNRESOLVED`); an ambiguous
  time takes the first occurrence (`shift.ambiguous_local_time = FIRST_OCCURRENCE`). Every resolution is counted per
  dataset and rule in the run manifest (`conversions: {dataset: {SHIFT_FORWARD: n, FIRST_OCCURRENCE: m}}`).
- **Zone policy errors.** An unknown zone name rejects the run at start (`SOURCE_TIMEZONE_POLICY_INVALID`). A dataset
  that needs a zone and has none raises gap `SOURCE_TIMEZONE_POLICY_MISSING`; for `master_task_list`, `cday_op_plan` and
  `cs_windows` its effect is `BLOCKS_ALL_PLANS`, and every row time that needed conversion is unusable (its job is
  quarantined with that code).
- **Freshness.** `age_hours = (cutoff − newest row clock) / 3600`. Row clock = the first of `LOAD_TIMESTAMP`,
  `SNAPSHOT_TS`, `LOAD_TS` in the projection (WEB_APP) or `ProducerReceipt.CoveredThroughUtc` (landing). Limits come from
  policy `admission.max_source_age_hours` (fixture_default until live cadences are agreed):

  | Limit (h) | Datasets |
  | ---: | --- |
  | 18 | `attendance_shift`, `availability_exceptions`, `holding_events`, `work_progress`, `part_events`, `carry_in` |
  | 36 | `master_task_list`, `pnet_dag`, `flow_budget`, `buyoff_plan`, `inspection_counts`, `etracs_active`, `etracs_history`, `actual_labor`, `labor_shift`, `person_team_map`, `shift_roster`, `ot_authorizations`, `rework_classification`, `clock_observations` |
  | 48 | `neo_graph_rework`, `soi_cert_requirements`, `mechanic_certs`, `requirement_census`, `requirement_alternatives`, `inspection_holds` |
  | 168 | `cert_course_map`, `dept_team_skill_ref`, `people_directory`, `duration_episodes`, `scope_receipt` |
  | 240 | `cday_op_plan`, `cs_windows` |

  `age > limit` → gap `SOURCE_STALE`; no readable clock (or a naive clock with no zone) → `SOURCE_CLOCK_UNKNOWN`. Both
  are `BLOCKS_EXECUTABLE` and enforced by the validator (E_LINEAGE). Economics datasets and `inspection_standards` have no
  row clock and are not freshness-checked. Datasets with no rows are left to their capture-status gap.
- **Capture skew.** `max(CapturedAtUtc) − min(CapturedAtUtc)` over non-FAILED datasets > policy
  `admission.max_capture_skew_minutes` (30, fixture_default) → gap `CAPTURE_SKEW` (scope `RUN`, `BLOCKS_EXECUTABLE`,
  enforced). It measures FOCUS's capture times; producers must publish atomically (§5).
- **As-of visibility.** A row of a dataset with a cutoff column (`attendance_shift.LOAD_TIMESTAMP`;
  `ObservedAtUtc` of every EVENT landing feed; `WorkProgress.AsOfUtc`) is visible only when that value ≤ the run cutoff.
  The reader applies the filter in SQL (`WHERE … <= @CutoffUtc`).

### 2.5 Values

- **Strict types.** `bit` columns accept only a SQL `bit` / JSON boolean (text such as `"0"` or `"false"` is
  `BAD_BOOLEAN`, never truthy; DC-18). Integers accept only integers (no `bool`, no float text); decimals are read exactly
  (`Decimal(str(value))`, never float); dates `YYYY-MM-DD`; timestamps RFC 3339 or driver datetimes.
- **Row-level problems quarantine the row, not the run.** A value that cannot be parsed into its column's type makes the
  row unusable: it is recorded as gap `SOURCE_ROW_INVALID` (scope `DATASET`, detail dataset/ordinal/column/code) and the
  facts it would have supplied become unknown with the precise code named in §4 (e.g. a job with an unparseable
  `FIRST_AVAILABLE` is quarantined `BAD_SOURCE_DATETIME`; an unparseable `ETRAC_ECD` makes the shortage `UNKNOWN_ECD`;
  an unparseable economics value makes every aircraft it could affect `ECON_ROW_INVALID`). The run is rejected only
  when a key column of a required dataset is unparseable (`SOURCE_VALUE_INVALID`, §2.2). Nothing is ever defaulted.

### 2.6 Reader guard and projections

- Every live read goes through `focus/data/sql.py`: statements must match `^\s*(?:--[^\n]*\n\s*)*(SELECT|WITH)\b` and
  contain none of `INSERT UPDATE DELETE MERGE DROP ALTER CREATE TRUNCATE EXEC EXECUTE GRANT REVOKE` (`NOT_READ_ONLY`);
  every object must be in `schema/object_allowlist.json` (`OBJECT_NOT_ALLOWLISTED`); values are bound parameters; rows
  are fetched in batches of 5,000; login and query timeouts are bounded (`FOCUS_SQL_READ_TIMEOUT_SECONDS`).
- A capture must return exactly the projection's columns in order (`SCHEMA_DRIFT` otherwise). Source columns FOCUS does
  not project are listed under "not projected" in §4 and are never read.
- Landing reads run inside one transaction at `SNAPSHOT` isolation (database option `ALLOW_SNAPSHOT_ISOLATION ON`) so
  a producer's batch switch cannot interleave with the capture of its receipt and rows.

### 2.7 Dispositions, gaps and effects

- **One disposition per census row-key**, by precedence `VERIFIED_COMPLETE` > `EXCLUDED` > `QUARANTINED` > `BLOCKED` >
  `ADMITTED`, plus the per-plan flags `executable_only` (withheld from EXECUTABLE plans, kept in FORECAST) and
  `conditional` (a FORECAST placement rests on conditional facts). Hard-edge propagation in topological order: a
  quarantined/excluded/blocked predecessor blocks its successor (`PREDECESSOR_NOT_SCHEDULABLE: <job>`); an
  executable-only predecessor makes the successor executable-only (`PREDECESSOR_NOT_EXECUTABLE: <job>`).
- **Readiness gaps** are rows of `focus.ReadinessGap` (`GapCode`, `Scope` ∈ DATASET, RUN, POLICY, LINE, JOB, PERSON,
  TEAM, AIRCRAFT; `Effect` ∈ `BLOCKS_RUN`, `BLOCKS_EXECUTABLE`, `BLOCKS_ALL_PLANS`, `CONDITIONAL`, `INFO`). `Effect` is
  the **maximum** effect a gap can have; admission applies it entity by entity through dispositions (a missing optional
  dataset withholds exactly the facts it would have supplied — e.g. no `rework_classification` blocks only open
  IS_REWORK jobs). The validator enforces the run-level freshness gaps (`SOURCE_STALE`, `SOURCE_CLOCK_UNKNOWN`,
  `CAPTURE_SKEW`) and every job disposition. The first build's `BLOCKS_ALL` is `BLOCKS_ALL_PLANS` here and its
  `CONDITIONAL_FORECAST` is `CONDITIONAL`.
- **Open owner decisions** in live mode each raise a gap named by the decision id (`OD-02` … `OD-19`, scope `POLICY`,
  effect `BLOCKS_EXECUTABLE`) with the specific live effect listed in `04_DECISIONS_AND_LESSONS.md`; only OD-05
  (`CS_DATE_SEMANTICS_UNCONFIRMED` on every job, executable-only) and OD-07 (`CONCURRENCY_SEMANTICS_UNRESOLVED`) change
  admission directly.

## 3. Dataset index

Fixture files: `fixtures/inputs/manufacturing_demo/<dataset>.json` (feeds: `…/observations/<feed>.json`), see
`14_SYNTHETIC_FIXTURES.md`. "Req" = required for a run. Freshness in hours (§2.4).

| # | Dataset | Layer | Source object | Grain / key | Req | Capabilities | Cutoff | Fresh | Read by |
| ---: | --- | --- | --- | --- | --- | --- | --- | ---: | --- |
| 1 | `master_task_list` | SOURCE | `WEB_APP.FOCUS_MASTER_TASK_LIST` | (SOI, line) | yes | inventory | — | 36 | data/scope, snapshot_builder |
| 2 | `scope_receipt` | LANDING snapshot | `focus_stage.ScopeReceipt` | run row + one row per line | no | inventory | — | 168 | data/scope |
| 3 | `pnet_dag` | SOURCE | `WEB_APP.FOCUS_PNET_DAG` | template edge (no PK) | yes | forecast, executable | — | 36 | data/graph |
| 4 | `neo_graph_rework` | SOURCE | `WEB_APP.NEO_GRAPH_REWORK` | (line, child SOI) | yes | forecast, executable | — | 48 | data/graph |
| 5 | `rework_classification` | LANDING snapshot | `focus_stage.ReworkClassification` | (line, child SOI) | no | forecast, executable | — | 36 | data/graph, data/durations |
| 6 | `flow_budget` | SOURCE | `WEB_APP.FOCUS_FLOW_BUDGET` | (job, line) | yes | forecast, executable | — | 36 | data/durations |
| 7 | `work_progress` | LANDING snapshot | `focus_stage.WorkProgress` | (line, SOI) | no | forecast, executable | AsOfUtc | 18 | data/durations, data/graph |
| 8 | `cday_op_plan` | SOURCE | `WEB_APP.FOCUS_CDAY_OP_PLAN` (`IS_ACTIVE=1`) | (line, date, load) | yes | forecast, executable | — | 240 | focus/calendar |
| 9 | `cs_windows` | SOURCE | `WEB_APP.FOCUS_CS_WINDOWS` (`IS_ACTIVE=1`) | (line, station, load) | yes | forecast, executable | — | 240 | data/cs_windows |
| 10 | `buyoff_plan` | SOURCE | `WEB_APP.FOCUS_BUYOFF_PLAN` | (SOI, line) | yes | forecast, executable | — | 36 | data/inspections |
| 11 | `inspection_counts` | SOURCE | `WEB_APP.FOCUS_INSPECTION_COUNTS` | (SOI, line) (no PK) | no | forecast | — | 36 | data/inspections (cross-check) |
| 12 | `inspection_standards` | SOURCE | `WEB_APP.FOCUS_INSPECTION_STANDARDS` | inspection type | yes | forecast, executable | — | — | data/inspections |
| 13 | `inspection_holds` | LANDING snapshot | `focus_stage.InspectionHold` | (line, SOI, sequence) | no | forecast, executable | — | 48 | data/inspections |
| 14 | `etracs_active` | SOURCE | `WEB_APP.FOCUS_ETRACS_ACTIVE` | record id | yes | forecast, executable | — | 36 | data/parts |
| 15 | `etracs_history` | SOURCE | `WEB_APP.FOCUS_ETRACS_HISTORY` | record id | no | — (freshness only) | — | 36 | freshness |
| 16 | `part_events` | LANDING event | `focus_stage.PartEvent` | (key, revision) | no | executable | ObservedAtUtc | 18 | data/parts |
| 17 | `clock_observations` | LANDING event | `focus_stage.ClockObservation` | (event key, revision) | no | duration | ObservedAtUtc | 36 | team inference, duration builders |
| 18 | `duration_episodes` | LANDING event | `focus_stage.DurationEpisode` | (episode, revision) | no | duration | ObservedAtUtc | 168 | data/duration_gauge |
| 19 | `actual_labor` | SOURCE | `WEB_APP.FOCUS_ACTUAL_LABOR` | (SOI, line) | no | — (freshness only) | — | 36 | freshness |
| 20 | `labor_shift` | SOURCE | `WEB_APP.FOCUS_LABOR_SHIFT` | (day, shift, line, SOI, person) | no | — (freshness only) | — | 36 | freshness |
| 21 | `econ_mapping_revision` | SOURCE | `WEB_APP.FOCUS_SOL_TESTING2_MappingRevision` | revision id | no | economics | — | — | economics/repository |
| 22 | `econ_aircraft_mapping` | SOURCE | `…_AircraftMapping` | (revision, line) | no | economics | — | — | economics/repository |
| 23 | `econ_scenario` | SOURCE | `…_EconomicsScenario` | scenario revision id | no | economics | — | — | economics/repository |
| 24 | `econ_contract_assignment` | SOURCE | `…_ContractAssignment` | assignment id | no | economics | — | — | economics/repository |
| 25 | `econ_term` | SOURCE | `…_EconomicsTerm` | term id | no | economics | — | — | economics/repository |
| 26 | `econ_original_sale_basis` | SOURCE | `…_OriginalSaleBasis` | basis id | no | economics | — | — | economics/repository |
| 27 | `econ_liability_checkpoint` | SOURCE | `…_LiabilityCheckpoint` | checkpoint id | no | economics | — | — | economics/repository |
| 27a | `econ_rate_table` | SOURCE (FOCUS-owned) | `focus.vActiveEconomicRate` (the stored owner rate table, active revision) | (operator, minor model) | no | economics | — | — | economics/repository (rate-table cross-check) |
| 27b | `econ_customer_operator` | SOURCE (FOCUS-owned) | `focus.vActiveCustomerOperator` | customer code | no | economics | — | — | economics/repository (rate-table cross-check) |
| 28 | `soi_cert_requirements` | SOURCE | `WEB_APP.NEO_SOI_CERT_REQUIREMENTS` | (SOI, line, cert) (no PK) | yes | forecast, executable | — | 48 | data/qualifications |
| 29 | `cert_course_map` | SOURCE | `WEB_APP.NEO_CERT_COURSE_MAP` | (process, cert) | no | forecast | — | 168 | explanations only |
| 30 | `mechanic_certs` | SOURCE | `WEB_APP.FOCUS_MECHANIC_CERTS` | (person, cert, date) (no PK) | yes | forecast, executable | — | 48 | data/qualifications |
| 31 | `cert_eligibility_matrix` | SOURCE | `WEB_APP.FOCUS_CERT_ELIGIBILITY` | (job, line, person) (no PK) | no | projection | — | — | display notes only |
| 32 | `mech_team_inferred` | SOURCE | `WEB_APP.FOCUS_MECH_TEAM_INFERRED` | (person, team) | no | forecast | — | — | legacy evidence only |
| 33 | `dept_team_skill_ref` | SOURCE | `WEB_APP.FOCUS_DEPT_TEAM_SKILL_REF` | department | no | forecast | — | 168 | team inference fallback |
| 34 | `person_team_map` | SOURCE | `WEB_APP.FOCUS_PERSON_TEAM_MAP` | (person, effective from) | no | executable | — | 36 | data/workforce, data/org |
| 35 | `attendance_shift` | SOURCE | `WEB_APP.FOCUS_ATTENDANCE_SHIFT` | (day, shift, person) | no | executable | LOAD_TIMESTAMP | 18 | data/workforce |
| 36 | `team_inference` | DERIVED | `focus.TeamInference` (computed in-run by `focus.usp_InferMechanicTeams`) | (run, person) | no | forecast | — | — | data/workforce |
| 37 | `shift_roster` | LANDING snapshot | `focus_stage.ShiftRoster` | (person, shift, effective from) | no | executable | — | 36 | data/workforce |
| 38 | `availability_exceptions` | LANDING event | `focus_stage.AvailabilityException` | (key, revision) | no | executable | ObservedAtUtc | 18 | data/workforce |
| 39 | `ot_authorizations` | LANDING snapshot | `focus_stage.OvertimeAuthorization` | (team, shift, from date) | no | executable | — | 36 | data/workforce |
| 40 | `requirement_census` | LANDING snapshot | `focus_stage.RequirementCensus` | (line, SOI) | no | executable | — | 48 | data/qualifications |
| 41 | `requirement_alternatives` | LANDING snapshot | `focus_stage.RequirementAlternative` | (line, SOI, group, cert) | no | executable | — | 48 | data/qualifications |
| 42 | `holding_events` | LANDING event | `focus_stage.HoldingEvent` | (key, revision) | no | executable | ObservedAtUtc | 18 | data/qualifications |
| 43 | `carry_in` | LANDING snapshot | `focus_stage.CarryIn` | carry-in key | no | executable | — | 18 | data/workforce, engine/ledger |
| 44 | `people_directory` | LANDING snapshot | `focus_stage.PeopleDirectory` | person | no | inventory | — | 168 | web (scoped display) |
| F1 | `lifecycle_events` | LANDING event (feed) | `focus_stage.LifecycleEvent` | (event key, revision) | eval | performance | ObservedAtUtc | — | performance/actuals |
| F2 | `actual_intervals` | LANDING event (feed) | `focus_stage.ActualInterval` | (event key, revision) | eval | performance | ObservedAtUtc | — | performance/actuals |
| F3 | `defect_evidence` | LANDING event (feed) | `focus_stage.DefectEvidence` | event key | — | performance | ObservedAtUtc | — | performance/disruption |
| F4 | `goal_amendments` | LANDING event (feed) | `focus_stage.GoalAmendment` | amendment key | eval | performance | ObservedAtUtc | — | performance/amendments |
| F5 | `disruption_claims` | LANDING event (feed) | `focus_stage.DisruptionClaim` | claim key | eval | performance | ObservedAtUtc | — | performance/disruption |
| F6 | `excusal_decisions` | LANDING event (feed) | `focus_stage.ExcusalDecision` | decision key | eval | performance | ObservedAtUtc | — | performance/disruption |
| F7 | `attendance_evidence` | LANDING event (feed) | `focus_stage.AttendanceEvidence` | event key | — | performance | ObservedAtUtc | — | performance/disruption |
| F8 | `holding_evidence` | LANDING event (feed) | `focus_stage.HoldingEvidence` | event key | — | performance | ObservedAtUtc | — | performance/disruption |

"eval" = required for an official team-shift evaluation (coverage rule in `08_SCORING_AND_PERFORMANCE.md`), not for a
source run. Observation feeds are collected by the evaluator's observation run, not by the planning source run.

## 4. Per-dataset contracts

Each WEB_APP dataset lists its exact projection (the checked-in reference query, generated from the dataset registry by
`tools/write_source_queries.py`), every projected column with its verified type, and the admission rule. Landing
datasets list the reader query pattern; their column types are in `docs/sql/02_landing_supplemental_feeds.md`.
"→ X" means "the effect is X" (a disposition, a gap or a fact state). Codes are stable identifiers; detail text may vary.

### 4.1 Work scope

#### `master_task_list` (SOURCE, required, inventory, fresh 36 h)

```sql
WITH WipLines AS (
  SELECT DISTINCT LINE_NUMBER FROM WEB_APP.FOCUS_MASTER_TASK_LIST
  WHERE CAST(SHOP_ORDER_STATUS AS varbinary(40)) <> CAST('COMPLETE' AS varbinary(40))   -- exact bytes (DC-17)
)
SELECT m.SHOP_ORDER_IDENTIFIER, m.SHOP_ORDER_DESCRIPTION, m.LINE_NUMBER, m.SHOP_ORDER_STATUS, m.TEAM,
       m.CURRENT_CONTROL_STATION, m.MINOR_MODEL_IDENT, m.CUSTOMER_CODE, m.PARENT_SOI, m.SUPERINTENDENT,
       m.FIRST_AVAILABLE, m.ACT_START, m.ACT_COMP, m.LOAD_TIMESTAMP, m.PLANNING_SYSTEM_NAME, m.IS_REWORK, m.RECORD_KEY
FROM WEB_APP.FOCUS_MASTER_TASK_LIST AS m JOIN WipLines AS w ON w.LINE_NUMBER = m.LINE_NUMBER
ORDER BY m.LINE_NUMBER, m.SHOP_ORDER_IDENTIFIER;
```

Every row of every line with any non-COMPLETE row, COMPLETE anchors included. No row or line cap anywhere
(policy `scope.fixed_line_cap = null`, `scope.default_basis = ALL_WIP`, user_requirement; D-32). Server cursor or
batched fetch is allowed; all pages belong to one capture.

| Column | Type | Rule |
| --- | --- | --- |
| `SHOP_ORDER_IDENTIFIER` | varchar(30) NOT NULL | SOI; half of the job key, byte for byte. |
| `SHOP_ORDER_DESCRIPTION` | varchar(500) NULL | Display text (job lists, shift book, My Day). |
| `LINE_NUMBER` | int NOT NULL | Aircraft line (one aircraft); key column — unparseable → run `SOURCE_VALUE_INVALID`. Calendars, CS windows, edges and rework links match within the line. |
| `SHOP_ORDER_STATUS` | varchar(20) NOT NULL | Exact lookup in policy `scope.status_classes` (open_decision OD-13): `COMPLETE` → TERMINAL_COMPLETE; `AVAILABLE`, `PLANNED`, `IDLE` → OPEN; `IN WORK` → IN_PROGRESS; `PREVIEW`, `FORECASTED` → OPEN_FORECAST_ONLY (→ executable-only `STATUS_FORECAST_ONLY`); `ON HOLD`, `REVISIONHOLD` → blocked `STATUS_ON_HOLD`; `FAILPREVIEW` → blocked `STATUS_SOURCE_FAILED`; `UNRELEASED` → blocked `STATUS_UNRELEASED`; any other text (including `Complete`, `COMPLETE ` with a trailing space) → quarantined `UNKNOWN_STATUS`. Raw counts per line are kept. |
| `TEAM` | varchar(30) NULL | Owning team; NULL → blocked `TEAM_UNKNOWN`. A team in `support.virtual_teams` (`MHE`, `PSC`, `TST`) with no real executable pool → executable-only `SUPPORT_RESOURCE_UNAVAILABLE` and FORECAST uses the labeled virtual support pool (C35). |
| `CURRENT_CONTROL_STATION` | varchar(10) NULL | Station text; must be all ASCII digits (`CS_STATION_UNPARSEABLE` otherwise, blocks the job); the station number is its integer value and the raw text is kept for lineage. Leading zeros (`0744`) resolve to station 744 and the validator compares by integer (the first build compared by printed text and failed every such plan). |
| `MINOR_MODEL_IDENT` | varchar(10) NULL | Template-edge effectivity and exact rework-statistics group; the first non-null value on a line is the line's census model. Never compared with the economics `MinorModel` (economics keys come only from the aircraft mapping). |
| `CUSTOMER_CODE` | varchar(10) NULL | Display only; economics customer comes only from `econ_aircraft_mapping`. |
| `PARENT_SOI` | varchar(30) NULL | Parent job on the same line (`parent_of` chain); used by part gating (job + every ancestor) and rework root checks. A parent not on the line ends the chain. |
| `SUPERINTENDENT` | varchar(50) NULL | Kept with the run; team-shift superintendent attribution comes from `person_team_map` (D-25). |
| `FIRST_AVAILABLE` | datetime2(0) NULL | Earliest start (wall time in the dataset zone → UTC, ceiling to the minute); validator V4 `BEFORE_JOB_EARLIEST`. Unparseable → job quarantined `BAD_SOURCE_DATETIME`; no zone → `SOURCE_TIMEZONE_POLICY_MISSING`. |
| `ACT_START` | datetime2(0) NULL | Actual start (history). `IN WORK` without it → INFO note. An in-progress job started while a hard FS/SS predecessor is incomplete → INFO `SEQUENCE_VIOLATION` + `IN_PROGRESS_CONTINUATION_HOLD` (FF/SF → `IN_PROGRESS_CLOSURE_HOLD`); the incoming edge is never voided (C38). |
| `ACT_COMP` | datetime2(0) NULL | Actual completion; a COMPLETE anchor satisfies successors at `min(ceil_minute(ACT_COMP), cutoff)` (cutoff when NULL). |
| `LOAD_TIMESTAMP` | datetime2(3) NOT NULL | Freshness row clock. |
| `PLANNING_SYSTEM_NAME` | varchar(50) NULL | Copied to the job; no rule reads it. |
| `IS_REWORK` | bit NULL | Strict boolean. An open, known-status job with `IS_REWORK = 1` and no `rework_classification` row → blocked `REWORK_CLASS_UNKNOWN` (OD-08). |
| `RECORD_KEY` | int NULL | Kept with the run. |

**Key and duplicates.** Key `(int(LINE_NUMBER), SOI)`. A repeated key: ONE job record is built that carries the key,
the row count and quarantine `DUPLICATE_SOURCE_KEY` — and **no field values from any of the duplicate rows** (the first
build silently kept the first row's values). Reconciliation counts n − 1 extra rows. **Empty:** without certification →
run rejected `CENSUS_UNAVAILABLE`. **Pitfalls for producers:** return every row of every open line including COMPLETE;
send real `ACT_COMP`; keep SOIs identical across datasets; give every `IN WORK` job a `work_progress` row (else
`REMAINING_UNKNOWN`). **Live (2026-10-27):** 192,525 catalog rows; 150 distinct lines with non-COMPLETE work.

#### `scope_receipt` (LANDING snapshot, optional, inventory)

Reader: `SELECT s.Site AS SITE, s.Program AS PROGRAM, s.ScopeBasis AS SCOPE_BASIS, s.LineNumber AS LINE_NUMBER,
s.Admission AS ADMISSION, s.Reason AS REASON, s.EvidenceRef AS EVIDENCE_REF FROM focus_stage.ScopeReceipt AS s JOIN
focus_stage.ProducerReceipt AS r ON r.Feed = 'scope_receipt' AND r.CurrentBatchId = s.BatchId ORDER BY s.RowOrdinal;`

The run-level row (`LINE_NUMBER` NULL) may set `SITE`, `PROGRAM` (each replaces the setting when non-empty) and
`SCOPE_BASIS` (a label). Line rows with `ADMISSION = 'EXCLUDE'` exclude every job of the line (`SCOPE_EXCLUDED:
<REASON>`; the jobs stay in the census). `ADMIT`/NULL → no effect; other text → gap `SCOPE_ADMISSION_UNKNOWN` (INFO, row
ignored); a line not in the census → INFO note. No receipt or no rows → `ScopeConfig(default site, default program,
ALL_WIP, no exclusions)`; live `NOT_PROBED` → gap `DATASET_NOT_PROBED`, nothing narrowed. A narrower scope is never
derived from an economics mapping or a list of aircraft.

### 4.2 Precedence and rework

#### `pnet_dag` (SOURCE, required, fresh 36 h)

```sql
SELECT PREDECESSOR_SOI, SUCCESSOR_SOI, RELATIONSHIP_TYPE, IS_HARD, PRED_MINOR_MODEL, SUC_MINOR_MODEL,
       ORIGINAL_PRED_JOBNUMBER, ORIGINAL_SUC_JOBNUMBER, OFFSET_MINUTES, LOAD_TIMESTAMP
FROM WEB_APP.FOCUS_PNET_DAG;                      -- not projected: NOTE varchar(200)
```

| Column | Type | Rule |
| --- | --- | --- |
| `PREDECESSOR_SOI` | varchar(30) NOT NULL | Exact match to census SOIs per line. A line carrying the successor but not the predecessor gets the edge bridged to the nearest carried ancestors (summed lag, hard only if every bridged edge is hard); a missing task is never "done". |
| `SUCCESSOR_SOI` | varchar(30) NOT NULL | Exact match; a line not carrying it gets no edge. |
| `RELATIONSHIP_TYPE` | varchar(30) NULL | Policy `edges.relationship_map`: `FINISH <= START` → FS, `START <= START` → SS, `FINISH <= FINISH` → FF, `START <= FINISH` → SF, `CONCURRENT`, `NON-CONCURRENT`. NULL/unmapped on a hard edge → successor quarantined `EDGE_TYPE_UNSUPPORTED`; on an advisory edge → INFO note. |
| `IS_HARD` | char(1) NULL | `Y` → HARD, `N` → ADVISORY (policy `edges.hard_flag_map`; `edges.advisory_mandatory = false`). Other/NULL → successor quarantined `EDGE_HARDNESS_UNKNOWN`. |
| `PRED_MINOR_MODEL` | varchar(10) NULL | Effectivity: when known and different from the predecessor job's model, the edge does not apply on that line; NULL matches any model. |
| `SUC_MINOR_MODEL` | varchar(10) NULL | Same, successor side. |
| `ORIGINAL_PRED_JOBNUMBER` | varchar(50) NULL | Kept only. |
| `ORIGINAL_SUC_JOBNUMBER` | varchar(50) NULL | Kept only. |
| `OFFSET_MINUTES` | int NULL | Signed lag in minutes (negative kept; NULL = 0). Unparseable → the edge is unknown → successor quarantined `EDGE_LAG_INVALID`. |
| `LOAD_TIMESTAMP` | datetime2(3) NOT NULL | Freshness row clock (refresh even when the template is unchanged). |

**Equations** (enforced by V2 on hard edges): FS `pred.finish + lag ≤ succ.start`; SS `pred.start + lag ≤ succ.start`;
FF `pred.finish + lag ≤ succ.finish`; SF `pred.start + lag ≤ succ.finish`. Job start = first WORK phase; job finish =
the RELEASE (AND) milestone. CONCURRENT/NON-CONCURRENT link start phases under policy modes
`edges.concurrent_mode = REQUIRED_OVERLAP` and `edges.nonconcurrent_mode = NO_OVERLAP` (open_decision OD-07); in live
mode a HARD concurrency edge quarantines both jobs `CONCURRENCY_SEMANTICS_UNRESOLVED`. **Instantiation order per edge:**
successor on line → model effectivity → self edge (`CYCLE_SELF_EDGE`, quarantine) → hardness → type → duplicate →
concurrency → edge. **Duplicates:** rows identical on (pred job, succ job, type, lag) form one edge; if any of them is
HARD the edge is HARD and an INFO note `EDGE_HARDNESS_DUPLICATE` is recorded (the first build kept whichever row came
first, so an advisory row could erase a hard one). Hard edges feed cycle detection (Tarjan SCC): every job in a hard
cycle is quarantined `CYCLE` — no edge is ever deleted. **Empty** without certification → run rejected. **Live:**
~294,941 rows; FINISH<=START 290,118, FINISH<=FINISH 1,929, START<=START 1,747, START<=FINISH 5, CONCURRENT 581,
NON-CONCURRENT 561; IS_HARD Y 96,690 / N 198,251.

#### `neo_graph_rework` (SOURCE, required, fresh 48 h)

```sql
SELECT LINE_NUMBER, PARENT_SOI, CHILD_SOI, CHILD_STATUS, SNAPSHOT_TS
FROM WEB_APP.NEO_GRAPH_REWORK;                    -- not projected: CHILD_DESCRIPTION varchar(200)
```

| Column | Type | Rule |
| --- | --- | --- |
| `LINE_NUMBER` | int NOT NULL | Child, parent and root are on this line; no cross-line links. |
| `PARENT_SOI` | varchar(30) NOT NULL | Root when the classification gives no `ROOT_SOI`; if both exist and differ, the classification root must be in the parent's `PARENT_SOI` chain (else `REWORK_LINK_CONFLICT`). |
| `CHILD_SOI` | varchar(30) NOT NULL | Rework job; must be in the census (else INFO note). |
| `CHILD_STATUS` | varchar(30) NULL | Mapped through `scope.status_classes`; only TERMINAL_COMPLETE means complete. Disagreement with the census status → root executable-only `REWORK_STATUS_CONFLICT`. |
| `SNAPSHOT_TS` | datetime NULL | Freshness row clock (legacy `datetime`, ~3.33 ms precision). |

**Link resolution:** root = classification `ROOT_SOI` if non-empty, else `PARENT_SOI`; root not on line →
`REWORK_ROOT_UNRESOLVED`; child in the root's chain or a cyclic chain → `REWORK_CYCLE`; either quarantines child and
root. For an open child with a resolved root: root verified complete → INFO `ROOT_CLOSURE_REOPENED` and child.finish →
start of each hard successor of the root (basis `REWORK_REOPENED_ROOT`); root IN_PROGRESS → policy
`rework.started_root_hold` (`CONTINUATION`: child.finish → root.start; `CLOSURE`: child.finish → root.finish); otherwise
child.finish → root.start, FS lag 0, hard (basis `REWORK_INJECTED`). Each open child adds its own edge (distinct
repairs keep their multiplicity). Key `(LINE_NUMBER, CHILD_SOI)` — the source PK makes duplicates impossible.

#### `rework_classification` (LANDING snapshot, optional, fresh 36 h)

Reader projects `LINE_NUMBER, CHILD_SOI, REWORK_CLASS, ROOT_SOI, DEFECT_ORIGIN_TEAM, EVIDENCE_REF` from
`focus_stage.ReworkClassification` (current batch). `REWORK_CLASS` ∈ {NC, PU, CI} selects the policy statistic duration
(prompt 09); any other value → `REWORK_CLASS_UNKNOWN` (never silently a flow job). `ROOT_SOI` is preferred over
`PARENT_SOI`. `DEFECT_ORIGIN_TEAM` is kept on the job and the link (post-shift REWORK_INJECTION origin evidence; never
filled from the executing team). A row applies even when `IS_REWORK` is 0/NULL. Missing/`NOT_PROBED` → every open
IS_REWORK job blocked `REWORK_CLASS_UNKNOWN` (gaps `DATASET_NOT_PROBED`, `OD-08`).

### 4.3 Durations, progress and labor

#### `flow_budget` (SOURCE, required, fresh 36 h)

```sql
SELECT JOB_NUMBER, LINE_NUMBER, CRITICAL_FLOW_MINUTES, TOTAL_MECHANICS, PRIMARY_MECHANIC_COUNT,
       PRIMARY_MECHANIC_DURATION, ASSIST_COUNT, ASSIST_LABOR_MINUTES, TOTAL_LABOR_MINUTES, DURATION_SOURCE, LOAD_TIMESTAMP
FROM WEB_APP.FOCUS_FLOW_BUDGET;     -- not projected: MINOR_MODEL_IDENT, CUSTOMER_CODE, SUPERINTENDENT, TEAM
```

| Column | Type | Rule |
| --- | --- | --- |
| `JOB_NUMBER` | varchar(30) NOT NULL | SOI; exact match with the master job on the same line (a near match is `STANDARD_MISSING`). |
| `LINE_NUMBER` | int NOT NULL | Key half (standards are keyed by job AND line). |
| `CRITICAL_FLOW_MINUTES` | int NULL | Elapsed (not person) minutes; the duration of an open job that is neither IN_PROGRESS nor NC/PU/CI rework. NULL or ≤ 0 → blocked `STANDARD_INVALID`. |
| `TOTAL_MECHANICS` | int NULL | Simultaneous crew demand (OD-01, owner 2026-10-31; policy `duration.total_mechanics_semantics = SIMULTANEOUS`). Every work phase needs this many distinct qualified people at once. NULL/0/negative → blocked `FLOW_CREW_INVALID` (never defaulted or clamped to 1). |
| `PRIMARY_MECHANIC_COUNT` | int NULL | Conflict comparison only; never the crew demand. |
| `PRIMARY_MECHANIC_DURATION` | int NULL | Conflict comparison only. |
| `ASSIST_COUNT` | int NULL | Conflict comparison only. |
| `ASSIST_LABOR_MINUTES` | int NULL | Conflict comparison only. |
| `TOTAL_LABOR_MINUTES` | int NULL | Standard person effort only if policy `duration.standard_effort_basis = TOTAL_LABOR_MINUTES` (default `ELAPSED_TIMES_CREW`); then NULL/0 → `STANDARD_EFFORT_UNAVAILABLE`. |
| `DURATION_SOURCE` | varchar(30) NULL | Conflict comparison only. |
| `LOAD_TIMESTAMP` | datetime2(3) NOT NULL | Freshness row clock; part of the estimate's source hash. |

**Duplicates:** key `(LINE_NUMBER, JOB_NUMBER)` is the source PK, so repeats cannot occur in a conforming source; if a
staging copy without the PK repeats a key, identical repeats collapse and differing repeats → blocked `FLOW_CONFLICT`
(never "last row wins"). **Duration resolution** (prompt 09): IN_PROGRESS → `work_progress` remaining minutes; NC/PU/CI
→ policy statistic of comparable elapsed episodes (`DURATION_UNAVAILABLE` if none); otherwise `CRITICAL_FLOW_MINUTES`.
Crew always comes from this table, so every open job (rework and in-progress included) needs a row. **Live:** 8,721
rows; 984 invalid/null/nonpositive `TOTAL_MECHANICS` → blocked jobs.

#### `work_progress` (LANDING snapshot, optional, cutoff `AsOfUtc`, fresh 18 h)

Projects `LINE_NUMBER, SOI, PERFORMED_ELAPSED_MINUTES, REMAINING_ELAPSED_MINUTES, AS_OF_UTC, EVIDENCE_REF` from
`focus_stage.WorkProgress` (current batch, `AsOfUtc <= @CutoffUtc`). Applies only to IN WORK jobs: remaining minutes
(> 0, else `REMAINING_NONPOSITIVE`) replace the flow/rework duration; hold positions are measured on performed +
remaining; a located IP hold at or before the performed minutes → executable-only `IP_HOLD_STATUS_UNKNOWN`. A row for a
job that is not IN WORK → INFO `WORK_PROGRESS_NOT_IN_WORK` and the row is ignored. Missing → every IN WORK job blocked
`REMAINING_UNKNOWN`. Highest implementation priority among landing feeds.

#### `clock_observations` (LANDING event, optional, duration)

Projects `SOURCE_EVENT_KEY, LINE_NUMBER, NATIVE_SOI, PERSON_KEY, EPISODE_KEY, TEAM, REWORK_CLASS, START_UTC, END_UTC,
SOURCE_REVISION, IS_VOIDED` + `OBSERVED_AT_UTC` (new) from `focus_stage.ClockObservation` where
`ObservedAtUtc <= @CutoffUtc`, latest revision per `SourceEventKey` (whole-number revisions outrank text, then larger
wins — the T-SQL equivalent is `ORDER BY TRY_CONVERT(bigint, SourceRevision) DESC, SourceRevision COLLATE
Latin1_General_BIN2 DESC`). A voided latest revision is excluded from every use. Feeds the SQL team inference (prompt 07)
and the episode builder (prompt 09); never the planner directly. **Union method:** sort by start; an interval starting at
or before the island's running maximum end joins it; gaps are kept; nothing is capped or dropped; active elapsed = union
of all owners; person effort = Σ each owner's own union; cycle = first-on → last-off.

#### `duration_episodes` (LANDING event, optional, duration, fresh 168 h)

Projects `EPISODE_KEY, REWORK_CLASS, TEAM, MODEL, ELAPSED_MINUTES, PERSON_EFFORT_MINUTES, CYCLE_MINUTES, STATUS, CREW,
COMPLETED_AT_UTC, SOURCE` + `SOURCE_REVISION`, `OBSERVED_AT_UTC` (new) from `focus_stage.DurationEpisode`, visible and
latest revision per episode — **one episode counts once** (the first build counted duplicates twice). Admission
exclusions, in order: `ELAPSED_INVALID`, `STATUS_<VALUE>` (only `verified_complete` is admitted), `ELAPSED_NONPOSITIVE`,
`COMPLETED_AT_MISSING`. Groups: exact `(class, team, MODEL=m, CREW=c)` → `(class, team)` → `(class)` (policy
`duration.group_fallback`). Statistics P50/P55/mean/P75/P90 by continuous percentile on exact fractions; usable when
admitted ≥ `duration.minimum_fixture_sample` (30) and not stale (> `duration.stale_after_days` 365); the selected
statistic `duration.default_statistic = P75`, ceiling to the minute. Unusable → blocked `DURATION_UNAVAILABLE` (no flat
default). Details in prompt 09.

#### `actual_labor` and `labor_shift` (SOURCE, optional, freshness only)

```sql
SELECT SHOP_ORDER_IDENTIFIER, LINE_NUMBER, SHOP_ORDER_STATUS, LABOR_RECORDS, ACTUAL_MINUTES_BURNED, ACTUAL_HOURS_BURNED,
       LOAD_TIMESTAMP FROM WEB_APP.FOCUS_ACTUAL_LABOR;
SELECT PRODUCTION_DAY, SHIFT_NUMBER, LINE_NUMBER, SOI, BEMS_ID, MINUTES, FIRST_ON_ET, LAST_OFF_ET, LOAD_TIMESTAMP
FROM WEB_APP.FOCUS_LABOR_SHIFT;
```

`ACTUAL_MINUTES_BURNED` decimal(18,2) and `MINUTES` decimal(9,2) are aggregate **person effort**, not elapsed time, and
carry no intervals: they never feed the union method or the P75 (OD-02). `FIRST_ON_ET`/`LAST_OFF_ET` datetime2(0) have
no established meaning or zone. Only the row clock is read (a stale load fails EXECUTABLE plans through E_LINEAGE). Live
(2026-10-27): actual_labor ~143,862 rows; labor_shift empty.

### 4.4 Calendars and control stations

#### `cday_op_plan` (SOURCE, required, fresh 240 h)

```sql
SELECT LINE_NUMBER, LINE, CALENDAR_DATE, POSITION, DAY_STATUS, LAST_MODIFIED_DT, LOAD_ID, LOAD_TS, IS_ACTIVE
FROM WEB_APP.FOCUS_CDAY_OP_PLAN WHERE IS_ACTIVE = 1;
```

| Column | Type | Rule |
| --- | --- | --- |
| `LINE_NUMBER` | int NOT NULL | Calendars are admitted only for census lines; each line uses only its own rows. |
| `LINE` | nvarchar(10) NULL | Kept only. |
| `CALENDAR_DATE` | date NOT NULL | Site-local date. The admitted generation's first and last dates are hard bounds; missing dates inside are holes. Compared with each shift's local start date (shift 3 belongs to the date it starts, 23:00). |
| `POSITION` | nvarchar(10) NULL | Kept per day; used only by the CS offset mode (anchor = first day whose position equals the CS reference position). |
| `DAY_STATUS` | nvarchar(15) NULL | `WORKING` (eligible), `WEEKEND`/`NONWORKING` (ineligible) per policies `calendar.working_statuses`/`nonworking_statuses`; any other value or NULL → the date is UNKNOWN (unusable). |
| `LAST_MODIFIED_DT` | date NOT NULL | Kept only. |
| `LOAD_ID` | int NOT NULL | Generation; one active generation per line (`calendar.generation_selector = SINGLE_ACTIVE_LOAD`) else `CALENDAR_GENERATION_CONFLICT`; part of the calendar revision hash. |
| `LOAD_TS` | datetime2(0) NOT NULL | Freshness row clock (dataset zone). |
| `IS_ACTIVE` | bit NOT NULL | Strict boolean (the query already filters active rows). |

**Gaps:** `CALENDAR_MISSING` and `CALENDAR_GENERATION_CONFLICT` (LINE, `BLOCKS_ALL_PLANS`; every job on the line blocked
with that reason); `CALENDAR_HOLES` and `CALENDAR_DAY_CONFLICT` (LINE, INFO; the dates are unusable);
`GENERATION_SELECTED_BY_POLICY` (INFO, only with selector `MAX_LOAD_ID`); no admitted calendar on any line →
`HORIZON_UNKNOWN` (RUN, `BLOCKS_ALL_PLANS`). **Coverage (D-30, C58):** `CALENDAR_NO_DAYS_LEFT` (LINE,
`BLOCKS_ALL_PLANS`: no eligible shift ends after the cut) and `CALENDAR_ENDS_BEFORE_DUE` (LINE, INFO: the latest eligible
shift end including its OT window is at or before the line's due instant — late finishes cannot be planned, so lateness is
never costed). FOCUS never adds a day: no weekday fallback, no extension (`optimizer.horizon = CALENDAR_BOUNDS`).
**Live:** 87,417 rows; active WORKING 5,079 / WEEKEND 2,409 / NONWORKING 1,305; generation selection per line required.

#### `cs_windows` (SOURCE, required, mandatory same-run, fresh 240 h)

```sql
SELECT MBU, CONTROL_STATION, LINE_NUMBER, LOAD_REF_POS, LOAD_OFFSET, CS_OP_LOAD, UNLOAD_REF_POS, UNLOAD_OFFSET,
       CS_OP_UNLOAD, LAST_MODIFIED_DT, LOAD_ID, LOAD_TS, IS_ACTIVE
FROM WEB_APP.FOCUS_CS_WINDOWS WHERE IS_ACTIVE = 1;
```

Captured in the SAME source run as every other dataset; the optimizer never re-queries control-station windows. The
dataset receipt declares the active `LOAD_ID` per line; a row with another load → run rejected `CS_GENERATION_MISMATCH`.

| Column | Type | Rule |
| --- | --- | --- |
| `MBU` | nvarchar(15) NULL | Kept; part of the duplicate-row signature. |
| `CONTROL_STATION` | int NOT NULL | Station number (key column). Station `744` (policy `due.proxy_station`) is looked up on every census line for the due instant. |
| `LINE_NUMBER` | int NOT NULL | Key column; never filled from another line, station or the calendar. |
| `LOAD_REF_POS` | nvarchar(5) NULL | Offset mode only (anchor = first `cday_op_plan` day with that `POSITION`, else `CS_ANCHOR_UNRESOLVED`); always kept and compared by the validator (`CS_RAW_FIELD_MISMATCH`). |
| `LOAD_OFFSET` | int NULL | Signed days (basis `cs.offset_day_basis` WORKDAY/CALENDAR_DAY; NULL policy → `CS_CONVERSION_POLICY_MISSING`); sign kept. |
| `CS_OP_LOAD` | date NULL | Resolved station load date (policy `cs.date_mode = RESOLVED`, open_decision OD-05): earliest permitted start = site-local midnight starting that date (V4 `BEFORE_CS_EARLIEST`). NULL → station gap `CS_EARLIEST_MISSING` (blocks the station's jobs; does not erase the due — DC-10). |
| `UNLOAD_REF_POS` | nvarchar(5) NULL | Offset mode only; kept and checked. |
| `UNLOAD_OFFSET` | int NULL | Offset mode only; kept and checked. |
| `CS_OP_UNLOAD` | date NULL | Station gate date (recognition pressure, never a deadline: `cs.hard_latest = NONE`). For station 744: due proxy = this date + `due.grace_days` (2, OD-06/D-31; never the recognition key `gate.proxy_grace_days`), added once; due instant = the END of the due proxy date in the site zone (next local midnight). NULL → no gate and no due (`DUE_UNKNOWN`). |
| `LAST_MODIFIED_DT` | date NOT NULL | Kept; unparseable → row `SOURCE_ROW_INVALID`. |
| `LOAD_ID` | int NOT NULL | Generation (key column). Two active loads for (line, station) → `CS_LOAD_CONFLICT` (never MAX); the validator requires an active raw row with the fact's load (`CS_RAW_ROW_MISSING`). |
| `LOAD_TS` | datetime2(0) NOT NULL | Freshness row clock. |
| `IS_ACTIVE` | bit NOT NULL | Strict boolean; inactive rows never fill a gap. |

**Fact building** for every needed (line, station) — the station of every non-complete census job plus (line, 744) for
every census line: policy problem first (`CS_CONVERSION_POLICY_MISSING`); station text not digits →
`CS_STATION_UNPARSEABLE`; no active row → `CS_WINDOW_GAP`; > 1 load → `CS_LOAD_CONFLICT`; duplicate active rows
differing on any of (CS_OP_LOAD, CS_OP_UNLOAD, offsets, reference positions, MBU) → `CS_ROW_CONFLICT`; earliest
unresolved → `CS_ANCHOR_UNRESOLVED`/`CS_EARLIEST_MISSING`. The due proxy depends only on an unambiguous admitted unload
date for (line, 744). A non-admitted fact blocks the station's jobs while `cs.required_for_scheduling = true`; in live
mode every job is executable-only `CS_DATE_SEMANTICS_UNCONFIRMED` while OD-05 is open. **Live:** 40,840 rows.

### 4.5 Quality: buyoffs, inspections and hold points

The phase model these datasets feed (WORK segments split at IP holds → IP_QA phases → one FINAL_QA → parallel
OTHER_BUYOFF branches → zero-work RELEASE (AND) milestone) is built in prompt 12; this section fixes what is captured.

#### `buyoff_plan` (SOURCE, required, fresh 36 h)

```sql
SELECT SHOP_ORDER_IDENTIFIER, LINE_NUMBER, SHOP_ORDER_STATUS, MANUFACTURING_INSP, QUALITY_INSP, CC_INSP,
       ODAUNITMEMBER_INSP, PARTNER_QT_INSP, FINAL_QUALITY_INSP, IN_PROCESS_QUALITY_INSP, LOAD_TIMESTAMP
FROM WEB_APP.FOCUS_BUYOFF_PLAN;
```

| Column | Type | Rule |
| --- | --- | --- |
| `SHOP_ORDER_IDENTIFIER` | varchar(30) NOT NULL | Exact match with the census job on the same line; a row for no census job → INFO `BUYOFF_JOB_NOT_IN_CENSUS` (counted per line). |
| `LINE_NUMBER` | int NOT NULL | Key half. |
| `SHOP_ORDER_STATUS` | varchar(20) NULL | Kept only (status authority is the master list). |
| `MANUFACTURING_INSP`, `QUALITY_INSP`, `CC_INSP`, `ODAUNITMEMBER_INSP`, `PARTNER_QT_INSP` | int NULL each | Count > 0 → one OTHER_BUYOFF branch of kind `MANUFACTURING` / `QUALITY` / `CC` / `ODAUNITMEMBER` / `PARTNER_QT`. NULL or 0 → not required. Negative → job blocked `BUYOFF_COUNT_INVALID` (the first build read it as 0). |
| `FINAL_QUALITY_INSP` | int NULL | > 0 → exactly one FINAL_QA phase of `qa.final_minutes` (45 min, user_requirement) whatever the count. |
| `IN_PROCESS_QUALITY_INSP` | int NULL | > 0 → in-process inspection required: sourced holds (`inspection_holds`) totalling exactly `qa.total_ip_minutes` (45, user_requirement) are needed, else the job is blocked in every plan (`IP_HOLD_UNKNOWN_LOCATION`, `IP_HOLD_ALLOCATION_MISMATCH`, `IP_HOLD_DUPLICATE_POSITION`, `IP_HOLD_POSITION_INVALID`). Count ≠ number of holds → INFO note. |
| `LOAD_TIMESTAMP` | datetime2(3) NOT NULL | Freshness row clock. |

Key `(LINE_NUMBER, SHOP_ORDER_IDENTIFIER)` is the source PK; a staging copy with differing repeats → job blocked
`BUYOFF_CONFLICT` (identical repeats collapse). A census job without a row has no QA phases and records INFO
`BUYOFF_ROW_MISSING` (counted per line) so the omission is visible. Successors of a job blocked here get
`PREDECESSOR_NOT_SCHEDULABLE`.

#### `inspection_counts` (SOURCE, optional, cross-check only, fresh 36 h)

```sql
SELECT SHOP_ORDER_IDENTIFIER, LINE_NUMBER, MANUFACTURING_INSPECTIONS, QUALITY_INSPECTIONS, FINAL_QUALITY_INSPECTIONS,
       IN_PROCESS_QUALITY_INSPECTIONS, CC_INSPECTIONS, ODAUNITMEMBER_INSPECTIONS, PARTNER_QT_INSPECTIONS, LOAD_TIMESTAMP
FROM WEB_APP.FOCUS_INSPECTION_COUNTS;
```

`SHOP_ORDER_IDENTIFIER` varchar(50) NOT NULL (wider than buyoff's 30 — a longer SOI can never match a job),
`LINE_NUMBER` int NOT NULL, seven count columns int NOT NULL, `LOAD_TIMESTAMP` datetime2(3) NOT NULL. No PK. Only
`FINAL_QUALITY_INSPECTIONS` and `IN_PROCESS_QUALITY_INSPECTIONS` are compared with the buyoff plan; a difference, or two
rows for one job that differ, → INFO `INSPECTION_COUNT_MISMATCH` per job (stored as a snapshot note, never a block).
It never creates a phase and never locates a hold.

#### `inspection_standards` (SOURCE, required, no row clock)

```sql
SELECT INSPECTION_TYPE, DURATION_MINUTES, SCHEDULING_RELATIONSHIP, DESCRIPTION FROM WEB_APP.FOCUS_INSPECTION_STANDARDS;
```

| Column | Type | Rule |
| --- | --- | --- |
| `INSPECTION_TYPE` | varchar(30) NOT NULL (PK) | Exact text; must equal a buyoff kind for `PARALLEL_BRANCH` rows. |
| `DURATION_MINUTES` | int NOT NULL | Length of that OTHER_BUYOFF branch (> 0, else `BUYOFF_STANDARD_INVALID`, job blocked). |
| `SCHEDULING_RELATIONSHIP` | varchar(20) NOT NULL | Only exact `PARALLEL_BRANCH` rows are read; `AFTER_WORK_FS` (final) and `TOTAL_ACROSS_HOLDS` (IP) rows are kept for display — their minutes come from policy (45/45). |
| `DESCRIPTION` | varchar(200) NULL | Display. |

A buyoff kind with no `PARALLEL_BRANCH` row uses policy `qa.other_buyoff_minutes` (20 min, fixture_default) and records
INFO `BUYOFF_STANDARD_DEFAULTED: <kind>` (the first build applied the default silently, so a misspelled type was never
noticed).

#### `inspection_holds` (LANDING snapshot, optional, fresh 48 h)

Projects `LINE_NUMBER, SOI, SEQUENCE, AFTER_WORK_MINUTES, INSPECTOR_MINUTES, EVIDENCE_REF` from
`focus_stage.InspectionHold` (current batch). `AFTER_WORK_MINUTES` = production minutes from job start before the hold
(0 < position < performed + remaining, else `IP_HOLD_POSITION_INVALID`); `INSPECTOR_MINUTES` = the IP_QA phase length;
the job's holds must sum to exactly 45 (`IP_HOLD_ALLOCATION_MISMATCH`, checked first); two holds at one position →
`IP_HOLD_DUPLICATE_POSITION`; a hold at or before the performed minutes of an IN WORK job → executable-only
`IP_HOLD_STATUS_UNKNOWN`. Holds for a job whose buyoff plan requires no IP are not applied (INFO note). Live
`NOT_PROBED` → gaps `DATASET_NOT_PROBED` and `OD-03`; every IP-required job is then blocked in every plan.

### 4.6 Parts

#### `etracs_active` (SOURCE, required, fresh 36 h)

```sql
SELECT RECORD_ID, LINE_NUMBER, MINOR_MODEL_IDENT, USED_ON, ETRAC_ECD, TEAM, REASON_CODE, ETRAC_CREATED_DT, ITEM_NUMBER,
       LOAD_TIMESTAMP
FROM WEB_APP.FOCUS_ETRACS_ACTIVE;   -- not projected: ITEM_DESCRIPTION, BUS_PARTNER_NAME, BUS_PARTNER_CODE, LEAD_TIME_FLOW_DAYS
```

| Column | Type | Rule |
| --- | --- | --- |
| `RECORD_ID` | int NOT NULL (PK) | Shortage id; release id `R:PART:<RECORD_ID>`; joins `part_events`. |
| `LINE_NUMBER` | int NOT NULL | Line; an unresolved shortage affects every open job on it. |
| `MINOR_MODEL_IDENT` | varchar(10) NULL | Kept. |
| `USED_ON` | varchar(50) NULL | Used-on job SOI, compared exactly (no trim) with census `(line, SOI)`. NULL or whitespace-only → shortage `UNRESOLVED_USED_ON`; no match → `UNRESOLVED_USED_ON` with detail `USED_ON_NOT_IN_CENSUS`. Either → every non-complete job on the line executable-only `MATERIAL_SCOPE_UNRESOLVED` + conditional (policy `parts.unresolved_used_on`). |
| `ETRAC_ECD` | date NULL | Expected completion date: a **forecast, never a receipt**. Site-local date (§2.4). Forecast floor without receipt/ETA = end of that local date (`parts.date_only_floor = END_OF_LOCAL_DATE`): shortage CONDITIONAL, reason `DATE_ONLY_ECD_FLOOR`; floor ≤ cutoff adds `PAST_ECD_NOT_RECEIPT`. NULL with no receipt → `UNKNOWN_ECD`. Unparseable → row `SOURCE_ROW_INVALID`, shortage `UNKNOWN_ECD`. |
| `TEAM` | varchar(50) NULL | Display. |
| `REASON_CODE` | varchar(10) NULL | Display. |
| `ETRAC_CREATED_DT` | date NULL | Display. |
| `ITEM_NUMBER` | varchar(50) NULL | Release label "Part <ITEM_NUMBER or RECORD_ID> for <job>". |
| `LOAD_TIMESTAMP` | datetime2(3) NOT NULL | Freshness row clock. |

**Release semantics (prompt 11).** A linked shortage creates a zero-work PART milestone gating the start of the used-on
job and every ancestor through `PARENT_SOI` (cyclic chain → `ROOT_CHAIN_CYCLE`). Job effect by shortage state (V9,
resolution DC-04 in §10): `UNKNOWN_ECD` → blocked in **every** plan (`PART_RELEASE_UNKNOWN`); `REOPENED` → executable-only;
forecast floor (ECD or ETA) without receipt → executable-only `PART_NOT_RECEIVED` + conditional; confirmed receipt → no
reason, ready at the receipt minute. **Empty:** without certification → run rejected (keep null-ECD and blank-USED_ON
rows; they are information). **Live:** 450 active shortages with NULL ECD; 1,484 with blank `USED_ON`.

#### `etracs_history` (SOURCE, optional, freshness only, fresh 36 h)

```sql
SELECT RECORD_ID, LINE_NUMBER, USED_ON, PARENT_SOI, PRIMARY_JOB, ETRAC_ECD, ACTUAL_CLOSURE_DATE, LOAD_TIMESTAMP
FROM WEB_APP.FOCUS_ETRACS_HISTORY;
```

`RECORD_ID` int NOT NULL (PK), `LINE_NUMBER` int NOT NULL, `USED_ON`/`PARENT_SOI`/`PRIMARY_JOB` varchar(50) NULL,
`ETRAC_ECD`/`ACTUAL_CLOSURE_DATE` date NULL, `LOAD_TIMESTAMP` datetime2(3) NOT NULL. No rule reads the rows; a closure
date is **not** a receipt for a current shortage. Only the row clock is checked.

#### `part_events` (LANDING event, optional, executable, fresh 18 h)

Projects `RECORD_ID, EVENT, EFFECTIVE_AT_UTC, OBSERVED_AT_UTC, EVIDENCE_REF` + `PART_EVENT_KEY`, `SOURCE_REVISION`,
`IS_VOIDED` (new) from `focus_stage.PartEvent`, `ObservedAtUtc <= @CutoffUtc`, latest revision per key, voided excluded.
`RECEIVED`/`DELETED` confirm (receipt minute = ceil(`EffectiveAtUtc`); `DELETED` adds `SHORTAGE_DELETED`); `REOPENED`
after a receipt revokes it; `ETA` sets a timed conditional floor (latest effective wins; `TIMED_ETA`). Events are applied in
(`EffectiveAtUtc`, `EventKind`, key) order. An event for an unknown `RECORD_ID` → INFO `PART_EVENT_RECORD_UNKNOWN`.
A future-effective RECEIVED is a confirmed release at that future minute. Dispatch re-checks receipts at action time.

### 4.7 Economics (seven SOURCE datasets, optional, capability `economics`)

Common rules: no row clock and no freshness limit (only `CAPTURE_SKEW` applies); `…Utc` columns UTC by name; effective
window `[EffectiveFromUtc, EffectiveToUtc)` tested once at the run cutoff (NULL end = open); money `decimal(19,4)` read
exactly (`Fraction(Decimal(text)) × 100` = cents); text keys compared byte for byte. A value that cannot be parsed makes
**every aircraft it could affect** `ECON_ROW_INVALID` (DC-08 in §10) — the run is never rejected for an economics value.
Missing or uncertified-empty economics datasets → gaps `DATASET_FAILED`/`DATASET_EMPTY_UNCERTIFIED`; every aircraft then
carries its precise reason (§6). Live gap `OD-12` (rates are planning values, not contractual liability) while open.
Columns marked † are source computed/actor columns FOCUS never projects.

| Dataset · object | Projection (in order) | Rules |
| --- | --- | --- |
| `econ_mapping_revision` · `FOCUS_SOL_TESTING2_MappingRevision` | `MappingRevisionId` uniqueidentifier, `SourceName` varchar(128), `SourcePredicate` nvarchar(500), `QuerySha256` char(64), `ContentSha256` char(64), `RowCount` int, `ImportedAtUtc` datetime2(3), `CoverageJson` nvarchar(4000), `IsCurrent` bit (all NOT NULL; † `ImportedByKey`, `ImportedByKeyLength`) | Exactly one `IsCurrent = 1` row: 0 → `NO_CURRENT_MAPPING_REVISION`, ≥ 2 → `MULTIPLE_CURRENT_MAPPING_REVISIONS` (every line unknown). `RowCount` ≠ mapping rows of that revision → INFO `MAPPING_ROWCOUNT_MISMATCH`. `ContentSha256` identifies the aircraft-mapping import (each S07 row records its `MappingRevisionId`); the rate build is identified by the stored rate-table revision (`SnapshotEconomicsSummary.RateTableId` / `RateTableSha` = the rate file's SHA-256). Never newest-by-date, never `TOP 1`. |
| `econ_aircraft_mapping` · `…_AircraftMapping` | `MappingRevisionId`, `LineNumber` int, `CustomerCode` varchar(7), `MinorModel` tinyint, `SourceStart`/`SourceEnd` datetimeoffset(6) NULL, `RevisionDate`/`ShopCompleteDate` date NULL, `AssemblyLocation` char(1) NULL, `SourceContentSha256` char(64), `ImportedAtUtc` († `CustomerBytes`, `CustomerLength`) | Rows of the current revision only, keyed by line. No row → `AIRCRAFT_NOT_MAPPED` and no term search at all. `CustomerCode`/`MinorModel` are the **only** economics keys (never the master `CUSTOMER_CODE`/`MINOR_MODEL_IDENT`). Two rows for one line in the revision → `ECON_ROW_INVALID` for that line. `ShopCompleteDate` is never a due date. |
| `econ_scenario` · `…_EconomicsScenario` | `ScenarioRevisionId`, `ScenarioKey` varchar(64), `ScenarioRevision` int, `Provenance` varchar(24), `Methodology` nvarchar(1000), `OwnerSubject` nvarchar(128), `EffectiveFromUtc`, `EffectiveToUtc` NULL, `Currency` char(3), `CapFraction` decimal(5,4), `PriorityWeight` decimal(6,5), `CreatedAtUtc`, `IsActive` bit († key bytes/length, creator key) | Exactly one active and effective row: else `NO_SINGLE_ACTIVE_SCENARIO` / `MULTIPLE_ACTIVE_SCENARIOS` on every line. `CapFraction` is never applied: non-zero → INFO reason `CAP_FIELD_NOT_APPLIED` on each priced line. `ScenarioRevision` is never a tie-breaker. |
| `econ_contract_assignment` · `…_ContractAssignment` | `AssignmentId`, `LineNumber`, `MappingRevisionId`, `ScenarioRevisionId`, `ContractKey` varchar(128), `Provenance`, `EffectiveFromUtc`, `EffectiveToUtc` NULL, `OwnerSubject`, `ApprovedBy` NULL, `SourceReference` nvarchar(512), `CreatedAtUtc`, `IsActive` († key bytes/length, creator key) | Active, effective, in the chosen scenario. > 1 per line → `CONTRACT_ASSIGNMENT_CONFLICT` (no term at all for that aircraft). None → the CONTRACT selector is skipped. |
| `econ_term` · `…_EconomicsTerm` | `TermId`, `ScenarioRevisionId`, `SelectorType` varchar(24), `SelectorLength` smallint, `CustomerCode` varchar(7), `MinorModel` tinyint, `LineNumber` int NULL, `ContractKey` varchar(128) NULL, `OriginalSalePrice` decimal(19,4), `DailyRate` decimal(19,4), `Currency` char(3), `EffectiveFromUtc`, `EffectiveToUtc` NULL, `Provenance` varchar(24), `Methodology`, `SourceReference`, `OwnerSubject`, `ApprovedBy` NULL, `TermVersion` bigint, `CreatedAtUtc` († `SelectorKey`, computed bytes/lengths, creator key) | Selectors `AIRCRAFT_OVERRIDE` (LineNumber = line), `CONTRACT` (ContractKey = assignment key), `CUSTOMER_MODEL` (CustomerCode and MinorModel equal the mapping, LineNumber and ContractKey NULL); any other selector type never matches. Precedence override > contract > customer model; highest `TermVersion` within the winning selector; a duplicate version among its matches → `TERM_VERSION_CONFLICT` (no fallback to a lower selector). `DailyRate` negative → `DAILY_RATE_INVALID` (UNSUPPORTED); 0 → known zero. Currency ∉ `economics.supported_currencies` → `UNSUPPORTED_CURRENCY`. Authority: `ACTUAL` needs Provenance ACTUAL + non-empty `ApprovedBy` + exactly one sale basis naming the term; `ASSUMED` → `ASSUMED_PLANNING_TERM`; else `TERM_AUTHORITY_UNPROVEN`. |
| `econ_original_sale_basis` · `…_OriginalSaleBasis` | `OriginalBasisId`, `LineNumber`, `ContractKey`, `ScenarioRevisionId`, `AssignmentId`, `OriginalSalePrice`, `Currency`, `Provenance`, `TermId`, `SourceReference`, `CreatedAtUtc` († key bytes/length, creator key) | Counted per (line, chosen `TermId`) for ACTUAL authority; price is display only (in no cost). |
| `econ_liability_checkpoint` · `…_LiabilityCheckpoint` | `CheckpointId`, `OriginalBasisId`, `SequenceNumber` bigint, `AsOfUtc`, `ElapsedLateDays` decimal(18,6), `AssessedAmount` decimal(19,4), `CumulativeAccounted` decimal(19,4), `AssessmentCoverage` varchar(32), `AssessmentReference` nvarchar(512) NULL, `CheckpointKind` varchar(16), `CreatedAtUtc` († actor key) | Highest `SequenceNumber` with `CreatedAtUtc ≤ cutoff` for the line's basis: `CumulativeAccounted × 100` = booked liability floor (a floor, never added on top). Tie at the highest sequence → `CHECKPOINT_SEQUENCE_CONFLICT` (no floor assumed). |
| `econ_rate_table` · `focus.vActiveEconomicRate` (FOCUS-owned) | `ScopeKey`, `RateTableId` varchar(80), `HeadVersion` bigint, `RateTableKey`, `FileSha` char(64), `EffectiveFromUtc`, `OperatorName` nvarchar(128), `MinorModel` tinyint, `MinorModelText` varchar(8), `DailyRateText` varchar(40), `DailyRate` decimal(19,4), `SourceRowOrdinal` — `WHERE ScopeKey = @scope` | The owner's rate table as stored in SQL Server (`focus.EconomicRateTable` / `EconomicRate`, loaded by `rates load` or the seed, activated by the owner's decision). Captured every run like any dataset. No rows (nothing activated for the scope) → every CUSTOMER_MODEL line `RATE_TABLE_UNAVAILABLE`. Names compared byte for byte. |
| `econ_customer_operator` · `focus.vActiveCustomerOperator` (FOCUS-owned) | `ScopeKey`, `RateTableId`, `CustomerCode` varchar(7), `OperatorName` nvarchar(128), `SourceRowOrdinal` — `WHERE ScopeKey = @scope` | The explicit customer list stored with that revision. Must name the same `RateTableId` as `econ_rate_table` in the same run (else every CUSTOMER_MODEL line `RATE_TABLE_UNAVAILABLE`). |

### 4.8 Certifications and workforce

Semantics (requirement bundles, holdings, whole-interval coverage, pools, attendance, crews) are normative in
[`07_CERTIFICATION_AND_ELIGIBILITY.md`](07_CERTIFICATION_AND_ELIGIBILITY.md) and built in prompts 07–08. Capture rules:

| Dataset | Projection (exact order) and verified types | Capture and admission rules |
| --- | --- | --- |
| `soi_cert_requirements` (SOURCE, required, 48 h) | `SOI_ID` varchar(30) NOT NULL, `LINE_NUMBER` int NOT NULL, `CRITICAL_PROCESS_NAME` varchar(200) NULL, `CERT_CODE` varchar(100) NOT NULL, `CERT_TYPE` varchar(20) NULL, `REQ_CERT` char(1) NULL, `SNAPSHOT_TS` datetime NULL — `FROM WEB_APP.NEO_SOI_CERT_REQUIREMENTS` | No PK: every row is kept and counted; a requirement is the set of distinct codes per (line, SOI) in first-appearance order. `REQ_CERT` exactly `'Y'` or NULL → positive; any other value (`'N'`, `'y'`, `''`, `' '`) → row dropped with note `REQ_CERT_NOT_Y` (counted). `CRITICAL_PROCESS_NAME` never forms OR groups. A job with no positive row and no affirmative census → `REQUIREMENTS_UNKNOWN` (blocked in every plan). Live: 300,115 rows. |
| `cert_course_map` (SOURCE, optional, 168 h) | `CRITICAL_PROCESS_NAME` varchar(200) NOT NULL, `CERT_CODE` varchar(100) NOT NULL, `CERT_TYPE` varchar(20) NULL, `BAC_SPEC` varchar(50) NULL, `BAC_VERB` varchar(150) NULL, `SNAPSHOT_TS` datetime NULL — `FROM WEB_APP.NEO_CERT_COURSE_MAP` | Explanations only; creates no requirement and no alternative. |
| `mechanic_certs` (SOURCE, required, 48 h) | `BEMS_ID` varchar(10) NOT NULL, `CERT_CODE` varchar(20) NULL, `STATUS` varchar(10) NULL, `LAST_CERT_DATE` varchar(10) NULL, `CERT_EXP_DATE` varchar(10) NULL, `SNAPSHOT_TS` datetime NULL — `FROM WEB_APP.FOCUS_MECHANIC_CERTS` | No PK: every row is a candidate holding. Dates are **text** parsed strictly (slash, ISO or compact forms; anything else → holding invalid, never guessed), site-local dates: valid from local midnight of `LAST_CERT_DATE` to the end of `CERT_EXP_DATE` (inclusive). Unknown person → note `HOLDING_PERSON_UNKNOWN`; blank code → `HOLDING_CERT_BLANK`. `CERT_CODE` is 20 characters here and 100 in requirements: a longer required code can never be held (INFO `CERT_CODE_TOO_LONG_TO_HOLD`). Live: 88,093 rows. |
| `cert_eligibility_matrix` (SOURCE, optional, projection only) | `TEAM`, `JOB_SOI`, `LINE_NUMBER`, `BEMS_ID` (bigint), `SHIFT`, `ELIGIBLE`, `PCT_CERTS_HELD`, `CERTS_REQUIRED`, `CERTS_HELD`, `SUBSTITUTION`, `LOAD_TIMESTAMP` — `FROM WEB_APP.FOCUS_CERT_ELIGIBILITY` (not projected: `DESCRIPTION`, `MINOR_MODEL`, `CONTROL_STATION`, `MECHANIC`, `MISSING_CERTS`, `MISSING_TRAININGS`, `LINE_RANGE`) | A company-computed comparison. **Never** decides eligibility, pools or crews; disagreements with FOCUS's own eligibility are reported as notes (`ELIGIBILITY_MATRIX_DISAGREES`). |
| `mech_team_inferred` (SOURCE, optional) | `BEMS_ID` bigint NOT NULL, `INFERRED_TEAM` varchar(30) NOT NULL, `SOURCE` varchar(15) NOT NULL, `LABOR_RECORDS` int NOT NULL, `LOAD_TIMESTAMP` datetime2(3) NOT NULL | Legacy inference, kept for side-by-side review only; FOCUS's own SQL inference (`team_inference`) replaces it (C07). |
| `dept_team_skill_ref` (SOURCE, optional, 168 h) | `ACCTG_DEPT_CD` varchar(10) NOT NULL, `PRIMARY_TEAM` varchar(30) NULL, `DOMINANT_SKILL` varchar(5) NULL, `LABOR_RECORDS` int NULL, `LOAD_TIMESTAMP` datetime2(3) NOT NULL | Department → primary team fallback used by `focus.usp_InferMechanicTeams` (basis `DEPT_FALLBACK`). |
| `person_team_map` (SOURCE, optional, executable, 36 h) | `BEMS_ID` varchar(10), `ROLE` varchar(10), `TEAM` varchar(40) NULL, `SUPERINTENDENT` varchar(50) NULL, `IN_SCOPE` bit, `BASIS` varchar(30), `EFFECTIVE_FROM` datetime2(0), `EFFECTIVE_TO` datetime2(0) NULL, `RUN_ID` varchar(40) NULL, `EVIDENCE_COUNT` int, `LOOKBACK_DAYS` smallint, `LOAD_TIMESTAMP` datetime2(3) (not projected: `QA_AREA`, `TOP_SHARE`, `SECOND_TEAM`, `LAST_EVIDENCE_DATE`, `FLAGS`) | Effective assignment `[EFFECTIVE_FROM, EFFECTIVE_TO)` (dataset zone). `IN_SCOPE` strict boolean. NULL `TEAM` → `TEAM_UNKNOWN` for that person (never `""`). Overlapping in-scope rows differing in team or role → `ASSIGNMENT_CONFLICT`. `SUPERINTENDENT` feeds the org chart (D-25). Live: 0 rows → gap `OD-10`, no live executable crew. |
| `attendance_shift` (SOURCE, optional, executable, cutoff `LOAD_TIMESTAMP`, 18 h) | `PRODUCTION_DAY` date, `SHIFT_NUMBER` tinyint, `BEMS_ID` varchar(10), `PRESENT` bit, `HOURS` decimal(5,2) NULL, `SOURCE` varchar(20), `LOAD_TIMESTAMP` datetime2(3) | Key = source PK (day, shift, person). `PRESENT` strict boolean: 1 → `ATTENDANCE_CONFIRMED`, 0 → `ABSENT`. A missing row is not an absence. No rows for the production day → `ATTENDANCE_FEED_EMPTY` (`BLOCKS_EXECUTABLE`). Visible only when `LOAD_TIMESTAMP ≤ cutoff`. Live: 0 rows. |
| `team_inference` (DERIVED, forecast) | `focus.TeamInference` columns for the run (see `docs/sql/06_focus_snapshot_workforce.md`) | Computed by `focus.usp_InferMechanicTeams` **inside the CAPTURING run** from this run's `clock_observations`, then read back and hashed like any dataset (the first build read the previous head's inference). Nominal forecast evidence only. |
| `shift_roster` (LANDING snapshot, executable, 36 h) | `PERSON_KEY, TEAM, ROLE, SITE, SHIFT_NUMBER, EFFECTIVE_FROM, EFFECTIVE_TO, BASIS, EVIDENCE_REF` from `focus_stage.ShiftRoster` | `SHIFT_NUMBER` ∈ 1, 2, 3 (else `ROSTER_SHIFT_UNDEFINED`). Dates site-local, `EFFECTIVE_TO` exclusive. NULL `TEAM` → `ROSTER_TEAM_MISSING` (the first build created a team named "None"). Overlaps → `ROSTER_CONFLICT`; team ≠ assignment at a shift start → `ROSTER_ASSIGNMENT_MISMATCH`. `SITE` kept only. |
| `availability_exceptions` (LANDING event, executable, 18 h) | `PERSON_KEY, PRODUCTION_DAY, SHIFT_NUMBER, KIND, START_LOCAL, END_LOCAL, OBSERVED_AT_UTC, EVIDENCE_REF` + `EXCEPTION_KEY`, `SOURCE_REVISION`, `LOCAL_TIME_ZONE`, `IS_VOIDED` (new) from `focus_stage.AvailabilityException` | Latest revision per key, visible at the cut, voided excluded. `KIND = 'LEAVE'` (exact) removes the person from that shift's pool (times ignored). Any other kind with both local times (end > start, zone `LOCAL_TIME_ZONE`, NULL = site zone) is locked OTHER duty in the ledger; without both times → INFO `AVAILABILITY_EXCEPTION_UNUSABLE` (the first build dropped it silently). |
| `ot_authorizations` (LANDING snapshot, executable, 36 h) | `TEAM, SHIFT_NUMBER, DATE_FROM, DATE_TO, MINUTES, AUTHORITY, EVIDENCE_REF` from `focus_stage.OvertimeAuthorization` | Per team and shift; `DATE_TO` inclusive; minutes capped at `shift.maximum_ot_minutes` (60, user_requirement); overlapping rows take the maximum, never a sum; no row → no overtime (never assumed). Live `NOT_PROBED` → gap `OD-04`. |
| `requirement_census` (LANDING snapshot, executable, 48 h) | `SOI_ID, LINE_NUMBER, STATUS, APPLICABILITY, EVIDENCE_REF` from `focus_stage.RequirementCensus` | Exact, case-sensitive. Only `AFFIRMATIVELY_NONE` (with evidence) has an effect: an affirmative empty bundle. `REQUIRED`/`UNKNOWN` never invent codes. |
| `requirement_alternatives` (LANDING snapshot, executable, 48 h) | `SOI_ID, LINE_NUMBER, GROUP_ID, CERT_CODE, APPROVAL_REF` from `focus_stage.RequirementAlternative` | Rows sharing `GROUP_ID` for one job form one approved OR group (groups ordered by `GROUP_ID` bytes; a repeated code in a group counts once). A row without `APPROVAL_REF` → INFO `ALTERNATIVE_UNAPPROVED` (ignored). |
| `holding_events` (LANDING event, executable, 18 h) | `BEMS_ID, CERT_CODE, EVENT, EFFECTIVE_AT_UTC, OBSERVED_AT_UTC, EVIDENCE_REF` + `HOLDING_EVENT_KEY`, `SOURCE_REVISION`, `IS_VOIDED` (new) from `focus_stage.HoldingEvent` | `REVOKED`/`REINSTATED` apply from `EFFECTIVE_AT_UTC`; any other event → INFO `HOLDING_EVENT_UNKNOWN` (ignored). The only revocation source (the cert table has no revocation date). |

### 4.9 Ledger carry-in and people directory

| Dataset | Projection | Rules |
| --- | --- | --- |
| `carry_in` (LANDING snapshot, executable, 18 h) | `PERSON_KEY, KIND, START_UTC, END_UTC, LINE_NUMBER, SOI, EVIDENCE_REF` + `CARRY_IN_KEY` (new) from `focus_stage.CarryIn` | Duty a person is already committed to across the cut (locked in the duty ledger, prompt 13). `KIND` ∈ WORK, TRAVEL, TOOL, OTHER, WAIT; another value is booked as OTHER with INFO `CARRY_IN_KIND_UNKNOWN`. Unknown person → INFO `CARRY_IN_PERSON_UNKNOWN` (row skipped). `CARRY_IN_KEY` is the producer's stable key (the first build had none, so a corrected row duplicated the interval). An interval ending at or before the cut is ignored. Missing → INFO `CARRY_IN_UNAVAILABLE` (people start the shift free — labeled). |
| `people_directory` (LANDING snapshot, inventory, 168 h) | `PERSON_KEY, DISPLAY_NAME, ORIGIN` from `focus_stage.PeopleDirectory` | Display names for scoped views only; never written to logs, gaps or receipts (personal data). Missing → people shown by key. |

## 5. The staging contract (what the company provides)

### 5.1 The staging loader and its receipt

The company's loader (outside FOCUS) publishes the official data into `WEB_APP` and `focus_stage` **as of one instant**,
then FOCUS acquires. Interface (settings `FOCUS_STAGE_COMMAND`, `FOCUS_STAGE_RECEIPT`):

```bash
$FOCUS_STAGE_COMMAND --part all|sources|observations --as-of 2026-10-26T10:00:00Z --receipt /path/stage.json
```

| Exit | Meaning | FOCUS behavior |
| ---: | --- | --- |
| 0 | every dataset published | acquire with `--cutoff` = the receipt's `extraction_instant_utc` |
| 1 | a required dataset failed; **nothing** was published | `acquire_admit` is BLOCKED; the head stays |
| 2 | an optional dataset failed; the rest was published | acquire; the failed dataset is captured as it is (its status and gap follow) |
| 3 | loader not configured | `STAGE_COMMAND_MISSING`; live acquisition does not start |

Stage receipt (canonical JSON, kept in the run manifest): `{"extraction_instant_utc": "...", "loader_version": "...",
"datasets": [{"dataset": "master_task_list", "target": "WEB_APP.FOCUS_MASTER_TASK_LIST", "status": "PUBLISHED" |
"FAILED" | "SKIPPED", "rows": 192525, "min_row_clock_utc": "...", "max_row_clock_utc": "...",
"extraction_instant_utc": "...", "duration_seconds": 41.2, "mapping_version": "...", "active_loads": {"<line>":
<LOAD_ID>}}]}` (`active_loads` only for `cs_windows` and `cday_op_plan`). In live mode
(`admission.live_requires_stage_receipt = true`): no readable receipt → run rejected `STAGE_RECEIPT_MISSING`; a cutoff
or dataset extraction instant different from the receipt's → `CUTOFF_MISMATCH`; a WEB_APP dataset with 0 rows is
`CERTIFIED_EMPTY` only when its receipt entry says `PUBLISHED` with `rows = 0`; a receipt row count different from the
captured count → capture `FAILED` (`RECEIPT_ROWCOUNT_MISMATCH`).

### 5.2 Rules for WEB_APP tables

1. Publish atomically: load into a shadow table, verify counts, then swap (`ALTER SCHEMA … TRANSFER` or `sp_rename`
   inside one transaction) so FOCUS never reads a half-loaded table.
2. Keep the verified contracts exactly (`docs/sql/01_source_web_app.md`): names, types, lengths, nullability. A change
   is drift (`SCHEMA_DRIFT`): agree it with the FOCUS owners first and update `schema/tables/01_source_web_app.yaml`.
3. Row clocks (`LOAD_TIMESTAMP`, `SNAPSHOT_TS`, `LOAD_TS`) are the extraction instant, in UTC (owner decision
   2026-10-31); refresh them on every load even when content is unchanged.
4. The census is complete: every row of every line that has any non-COMPLETE row, COMPLETE rows included; never a
   top-N, a customer subset or a date window.
5. Text keys are identical across datasets byte for byte (SOI, line, BEMS id, cert code). No padding or case changes.

### 5.3 Rules for `focus_stage` landing feeds

| Protocol | SNAPSHOT feeds | EVENT feeds |
| --- | --- | --- |
| Feeds | `scope_receipt`, `shift_roster`, `ot_authorizations`, `requirement_census`, `requirement_alternatives`, `rework_classification`, `inspection_holds`, `work_progress`, `carry_in`, `people_directory` | `availability_exceptions`, `holding_events`, `part_events`, `clock_observations`, `duration_episodes` and the 8 observation feeds |
| Write | INSERT all rows of a new `BatchId`, then in one transaction UPDATE `ProducerReceipt` (`CurrentBatchId`, `RowsPublished`, `Complete = 1`, `CoveredThroughUtc`, `UpstreamRevision`, `MappingVersion`, `UpdatedAtUtc`) | INSERT new rows only (append-only); a correction is a new `SourceRevision` of the same key; a retraction is a revision with `IsVoided = 1`; then UPDATE the receipt (`CoveredThroughUtc` = the instant through which the feed is complete) |
| FOCUS reads | rows of `CurrentBatchId` only | rows with `ObservedAtUtc ≤ cutoff`, latest revision per key (whole-number revisions outrank text, then the larger), voided latest excluded |
| Empty | `Complete = 1`, `CertifiedEmpty = 1`, `CurrentBatchId` NULL | `Complete = 1` and (`CertifiedEmpty = 1` or `CoveredThroughUtc ≥ cutoff`) with no visible row |
| Clean-up | the producer deletes batches older than the current and previous one | never (retention per `docs/sql/02_landing_supplemental_feeds.md`) |

FOCUS reads a feed's receipt and rows in **one** transaction at SNAPSHOT isolation (§2.6). Landing tables enforce
structure (types, keys, CHECKs); FOCUS admission enforces domains and cross-dataset rules with the stable codes of §4.
Producer clocks are UTC (`…Utc`); local wall times appear only in `AvailabilityException` with an explicit zone column.

### 5.4 Feed priority (what to build first) and readiness checklist

Priority by planning impact (each item removes a live blocker): 1 `work_progress` (every IN WORK job is
`REMAINING_UNKNOWN` without it); 2 `person_team_map` rows + `attendance_shift` + `shift_roster` (no live executable crew
without them; OD-10); 3 `inspection_holds` (OD-03; every IP job blocked); 4 `rework_classification` (OD-08); 5
`ot_authorizations` (OD-04); 6 `requirement_census` + `requirement_alternatives`; 7 `part_events` (no part is ever
received otherwise); 8 `holding_events`; 9 `availability_exceptions`; 10 `carry_in`; 11 `clock_observations` +
`duration_episodes` (team inference and rework statistics); 12 `scope_receipt`; 13 `people_directory`; then the
observation feeds for evaluation (`lifecycle_events`, `actual_intervals` first).

A feed is **READY** when: (1) its source system and owner are named in the company's mapping register; (2) its mapping
version is written to `ProducerReceipt.MappingVersion`; (3) a dry run reconciles row counts with the upstream system;
(4) receipts publish atomically as above; (5) `python -m focus.cli source-discover --read-only` reports `MATCH` for its
table; (6) one admitted fixture-shaped run shows status `ROWS` (or `CERTIFIED_EMPTY`) and no `SOURCE_ROW_INVALID` for it.

## 6. Economics: from the owner's rate file to the S07 projection

### 6.1 The chain

```
fixtures/economics/airline_economic_proxy.csv  (owner's table, D-31)
  + customer_operator_map.csv (explicit CustomerCode,RateCustomer list)
  + aircraft list (LineNumber, CustomerCode, MinorModel of the current aircraft mapping)
      │  python -m focus.cli rates build   (tools/build_economics_rows.py)
      ▼
economics_scenario.csv + economics_term.csv (ASSUMED rows) + unpriced.csv + build_receipt.json
      │  company economics import (test databases: the replica loader)
      ▼
WEB_APP.FOCUS_SOL_TESTING2_* (7 tables)  ──captured in the SAME source run as cs_windows──▶  build_economics(snapshot)
                                                                                                   ▲  cross-check: every
the same two CSV files  ──python -m focus.cli rates load --activate (seed: sql/seed/01_…)──▶       │  CUSTOMER_MODEL rate
focus.EconomicRateTable + EconomicRate + EconomicCustomerOperator (SQL Server, exact bytes + SHA-256)  │  must equal the
      │  active revision (focus.EconomicRateTableHead) captured as econ_rate_table / econ_customer_operator ─┘  stored rate
      ▼
snapshot economics facts  ──▶  focus.SnapshotAircraftEconomics + focus.SnapshotEconomicsSummary (S07)
```

### 6.2 The rate-file loader (`focus/economics/rate_file.py`, `tools/build_economics_rows.py`)

```bash
python -m focus.cli rates build --rates fixtures/economics/airline_economic_proxy.csv \
  --customers fixtures/economics/customer_operator_map.csv --aircraft aircraft.csv --out out/econ \
  --scenario-key AIRLINE-PROXY-2026-11 --effective-from 2026-11-11T00:00:00Z --owner "<owner subject>"
```

Read rules (all exact, nothing guessed):

1. CSV files are UTF-8 (a leading BOM is removed) with a header row; columns are found **by name**. The rate file needs
   `operator`, `minor_model` and the policy column `economics.rate_column` (`daily_airline_economic_proxy_usd`); no
   other column is read. The customer list needs `CustomerCode`, `RateCustomer`; the aircraft list `LineNumber`,
   `CustomerCode`, `MinorModel`. A missing column → `RATE_FILE_COLUMN_MISSING` (exit 1). `--customer-codes` is
   accepted as an alias of `--customers`.
2. Names are compared after removing leading and trailing whitespace only; case and accents count (`Aeroméxico` ≠
   `Aeromexico`). No fuzzy matching, no abbreviations.
3. `minor_model` must be exactly `787-8`, `787-9` or `787-10` → MinorModel 8, 9, 10 (else `RATE_MODEL_INVALID`).
4. The rate is decimal text, > 0, at most 4 decimal places (`DailyRate decimal(19,4)`), parsed exactly (else
   `RATE_VALUE_INVALID`; never rounded).
5. Two rate rows for one (operator, model): equal rates collapse; different rates → `RATE_CONFLICT`. Two customer rows for
   one `CustomerCode` with different operators → `CUSTOMER_MAP_CONFLICT`. `CustomerCode` longer than 7 → `CUSTOMER_CODE_INVALID`.
6. Any problem in rules 1–5 → exit **1**, every problem listed, nothing written.

Output (written atomically to `--out`): one `economics_scenario.csv` row (Provenance `ASSUMED`, Currency `USD`,
CapFraction `0.0000`, PriorityWeight `1.00000`, IsActive 1, EffectiveFromUtc = `--effective-from`) and one
`economics_term.csv` row per (CustomerCode, MinorModel) for every customer code of the list whose operator has a rate
row for that model: SelectorType `CUSTOMER_MODEL`,
LineNumber NULL, ContractKey NULL, DailyRate = the rate text, Currency `USD`, OriginalSalePrice `0.0000`, Provenance
`ASSUMED`, ApprovedBy NULL, TermVersion 1 (or `--term-version`), Methodology `owner airline economic proxy
(daily_airline_economic_proxy_usd)`, SourceReference `airline_economic_proxy.csv sha256=<hex>; operator=<name>`. Ids are
UUIDv5 of (scenario key, customer code, minor model, version), so a rerun on the same inputs writes identical rows.
`unpriced.csv` lists every aircraft with `CUSTOMER_CODE_NOT_MAPPED` (no customer-list row) or `UNPRICED_OPERATOR_MODEL`
(no rate row for the operator and model — today Qatar Airways 787-10 and Turkish Airlines 787-10). `build_receipt.json`
holds the input SHA-256s, counts and the unpriced list. Exit **0** when every aircraft is priced, **2** when any is unpriced
(rows are still written for the priced pairs). An unpriced aircraft is never given another model's, airline's, average or
median rate (C40, DEC-35, A73); at admission it resolves to `NO_EFFECTIVE_TERM`.

**Storing the table in SQL Server (`rates load`, A211).** The same parser feeds
`python -m focus.cli rates load --rates CSV --customers CSV --scope K --key AIRLINE-PROXY-2026-11 --decision D-31
[--effective-from TS] [--owner SUBJECT] [--activate --expected-version N]` (role `focus_rate_loader`): it sends the exact
bytes of both files (base64) with their SHA-256, the parsed rows and the canonical SHA-256 (canonical JSON of
`{customers, rates, scope_key}`, ordinals excluded, `RateTableId = RTB-<sha>`) to `focus.usp_LoadEconomicRateTable`,
which hashes the bytes, validates every row (51130–51141), stores `COMPRESS`ed files and rows in one transaction and
treats an identical reload as a replay; `--activate` calls `focus.usp_ActivateEconomicRateTable` (expected version,
forward-only in effective time, history row). `rates verify --rate-table RTB-…` decompresses the stored bytes, re-parses
them and must reproduce every stored row and the canonical SHA-256 (exit 0; 1 on any difference). `rates show
[--customer QR] [--model 787-10]` prints `focus.vActiveCustomerModelRate`. The repository files are loaded into every
verification database by `sql/seed/01_airline_economic_proxy.sql`, generated by `tools/economics_seed.py` (same rules;
CI checks it is current).

### 6.3 Resolution per census aircraft (`build_economics`, prompt 14)

1. Policy check: `economics.penalty_curve = LINEAR_DAILY` (else every line `UNSUPPORTED_CURVE`); `due.basis = CS_PLANNING_PROXY`.
2. Every census line gets exactly one result (priced or not).
3. Exactly one current mapping revision (§4.7) else every line unknown with that reason.
4. Exactly one active, effective scenario, else every line unknown.
5. Exactly one mapping row for the line in the current revision → (CustomerCode, MinorModel); none → `AIRCRAFT_NOT_MAPPED`; several → `ECON_ROW_INVALID`.
6. Active effective contract assignments of the line in the scenario: > 1 → `CONTRACT_ASSIGNMENT_CONFLICT`.
7. Candidate terms of the scenario, effective at the cutoff, matched per selector (§4.7); unparseable candidate → `ECON_ROW_INVALID`.
8. Winning selector = the highest precedence with at least one match; none → `NO_EFFECTIVE_TERM`.
9. Highest `TermVersion` within it; a shared version → `TERM_VERSION_CONFLICT`.
10. Term checks: currency (`UNSUPPORTED_CURRENCY`), rate (`DAILY_RATE_INVALID`; 0 = known zero).
10a. Rate-table agreement (CUSTOMER_MODEL terms only): the line's operator is the captured `econ_customer_operator` row
    for its `CustomerCode` and the stored rate is the captured `econ_rate_table` row for (operator, minor model), both of
    the same `RateTableId`, compared byte for byte; no captured revision → `RATE_TABLE_UNAVAILABLE`; no customer row,
    no rate row or `Fraction(term.DailyRate) ≠ Fraction(stored DailyRateText)` → `RATE_TABLE_MISMATCH`. Either makes the
    line UNKNOWN — the run is never rejected and no rate is chosen between the two. A match records `RateTableId`,
    `OperatorName` and `RateTableRateText` on the S07 row (a database CHECK refuses a priced CUSTOMER_MODEL row that
    disagrees). `AIRCRAFT_OVERRIDE` and `CONTRACT` terms are contract terms (OD-12), not proxy rates, and are not compared.
11. Authority (`ACTUAL` / `ASSUMED` + `ASSUMED_PLANNING_TERM` / `UNKNOWN` + `TERM_AUTHORITY_UNPROVEN`); sale basis count;
    booked-liability floor from the latest checkpoint (`CHECKPOINT_SEQUENCE_CONFLICT` → no floor); scenario
    `CapFraction ≠ 0` → `CAP_FIELD_NOT_APPLIED`.
12. Due: the admitted (line, 744) CS fact of the **same run** → DueProxyDate = `CS_OP_UNLOAD` + `due.grace_days`
    (2), computed only by `focus/data/cs_windows.py::due_instant` (stage 10) → DueUtc = end of that site-local date (worked example: unload 2026-10-28 → due 2026-10-31T04:00:00Z). No
    admitted unload → `DUE_UNKNOWN` (a NULL `CS_OP_LOAD` never erases a due; DC-10).
13. Status KNOWN / ZERO / UNKNOWN / UNSUPPORTED with ordered reason codes → one `SnapshotAircraftEconomics` row; the
    `SnapshotEconomicsSummary` row counts rate-known, due-known, priced and past-due aircraft.

Cost (prompt 14, `05_ECONOMIC_OBJECTIVE.md` §4): `rate_cents_per_day × max(0, finish − due) minutes ÷ 1,440`, exact
Fraction, no cap (`economics.cap_policy = EXPLICIT_ONLY`), booked liability as a floor; unknown is never zero.

## 7. Observation feeds (post-plan evidence for scoring)

Collected by the evaluator's observation run (prompt 21), not by the planning source run; same EVENT protocol (§5.3);
landing column contracts in `docs/sql/02_landing_supplemental_feeds.md`; semantics in `08_SCORING_AND_PERFORMANCE.md`.

| Feed | Landing table | Key (latest revision wins) | Needed for an official evaluation | Malformed-row codes (quarantine) |
| --- | --- | --- | --- | --- |
| `lifecycle_events` | `focus_stage.LifecycleEvent` | (`SourceEventKey`, `SourceRevision`) | yes | `OBSERVED_BEFORE_RECORDED`, `UNKNOWN_PHASE`, `BAD_SEGMENTS`, `UNVERIFIED_COMPLETION` |
| `actual_intervals` | `focus_stage.ActualInterval` | (`SourceEventKey`, `SourceRevision`) | yes | `INTERVAL_ORDER`, `UNKNOWN_PHASE` |
| `defect_evidence` | `focus_stage.DefectEvidence` | `SourceEventKey` | no | `REWORK_CLASS_UNKNOWN` |
| `goal_amendments` | `focus_stage.GoalAmendment` | `AmendmentKey` | yes — every run; a certified-empty receipt when there are no amendments (a missing feed cannot be told apart from "no amendments") | `AMENDMENT_FEASIBILITY_REQUIRED` |
| `disruption_claims` | `focus_stage.DisruptionClaim` | `ClaimKey` | yes | `CLAIM_EVIDENCE_REQUIRED` |
| `excusal_decisions` | `focus_stage.ExcusalDecision` | `DecisionKey` | yes | `DECISION_AUTHORITY_REQUIRED` |
| `attendance_evidence` | `focus_stage.AttendanceEvidence` | `SourceEventKey` | no | `OBSERVED_BEFORE_RECORDED`, `ATTENDANCE_EVIDENCE_REQUIRED` |
| `holding_evidence` | `focus_stage.HoldingEvidence` | `SourceEventKey` | no | `BAD_HOLDING_EVENT` |

`EvidenceRef` columns are NULL-able in landing (DC-09): absence is recorded as an evidence gap by admission, never as an
insert failure. A feed without a certifying receipt is `EMPTY_UNCERTIFIED` / `NOT_PROBED`; the affected evaluations are
`UNKNOWN`, never zero.

## 8. Gap and reason code catalog

`Effect` is the maximum effect (§2.7). D = disposition it applies to the entity: Q quarantined, B blocked, EO
executable-only, C conditional, E excluded, — none. Job-level codes are stored on the snapshot job **and** as
`ReadinessGap` rows (scope JOB, `EntityKey` = job id), so the pipeline status can count them largest first.

| Code | Scope | Effect | D | Raised when (section) |
| --- | --- | --- | --- | --- |
| `DATASET_FAILED` | DATASET | BLOCKS_EXECUTABLE | — | optional dataset capture FAILED; the facts it supplies are unknown (§2.1) |
| `DATASET_EMPTY_UNCERTIFIED` | DATASET | BLOCKS_EXECUTABLE | — | optional dataset empty without certification (§2.1) |
| `DATASET_NOT_PROBED` | DATASET | BLOCKS_EXECUTABLE | — | no registered reader in this deployment (§2.1) |
| `SOURCE_STALE` / `SOURCE_CLOCK_UNKNOWN` | DATASET | BLOCKS_EXECUTABLE | — | freshness (§2.4); enforced by the validator (E_LINEAGE) |
| `SOURCE_TIMEZONE_POLICY_MISSING` | DATASET | BLOCKS_ALL_PLANS (master, calendar, CS) / BLOCKS_EXECUTABLE | Q | a needed zone is missing (§2.4) |
| `SOURCE_ROW_INVALID` | DATASET | INFO | per fact | a value cannot be parsed; the fact it supplies is unknown (§2.5) |
| `CAPTURE_SKEW` | RUN | BLOCKS_EXECUTABLE | — | capture spread > 30 min (§2.4) |
| `HORIZON_UNKNOWN` | RUN | BLOCKS_ALL_PLANS | B | no admitted calendar on any line (§4.4) |
| `OD-02` … `OD-19` | POLICY | BLOCKS_EXECUTABLE | per decision | an open owner decision in live mode (§2.7) |
| `CS_CONVERSION_POLICY_MISSING` | POLICY | BLOCKS_ALL_PLANS | B | CS offset mode without a day basis (§4.4) |
| `CALENDAR_MISSING`, `CALENDAR_GENERATION_CONFLICT`, `CALENDAR_NO_DAYS_LEFT` | LINE | BLOCKS_ALL_PLANS | B | calendar (§4.4) |
| `CALENDAR_HOLES`, `CALENDAR_DAY_CONFLICT`, `GENERATION_SELECTED_BY_POLICY`, `CALENDAR_ENDS_BEFORE_DUE` | LINE | INFO | — | calendar (§4.4) |
| `CS_WINDOW_GAP`, `CS_LOAD_CONFLICT`, `CS_ROW_CONFLICT`, `CS_ANCHOR_UNRESOLVED`, `CS_EARLIEST_MISSING`, `CS_STATION_UNPARSEABLE` | LINE | BLOCKS_ALL_PLANS | B | CS fact for a (line, station) not admitted (§4.4) |
| `CS_DATE_SEMANTICS_UNCONFIRMED` | JOB | BLOCKS_EXECUTABLE | EO | live mode while OD-05 is open (§4.4) |
| `MATERIAL_SCOPE_UNRESOLVED` | LINE | BLOCKS_EXECUTABLE | EO, C | shortage with blank/unknown `USED_ON` (§4.6) |
| `UNKNOWN_STATUS`, `DUPLICATE_SOURCE_KEY`, `BAD_SOURCE_DATETIME` | JOB | BLOCKS_ALL_PLANS | Q | master list (§4.1) |
| `TEAM_UNKNOWN`, `STATUS_ON_HOLD`, `STATUS_SOURCE_FAILED`, `STATUS_UNRELEASED`, `REWORK_CLASS_UNKNOWN` | JOB | BLOCKS_ALL_PLANS | B | master list / rework (§4.1, §4.2) |
| `STATUS_FORECAST_ONLY`, `SUPPORT_RESOURCE_UNAVAILABLE` | JOB | BLOCKS_EXECUTABLE | EO | master list (§4.1) |
| `SCOPE_EXCLUDED` | JOB | — | E | scope receipt (§4.1) |
| `EDGE_TYPE_UNSUPPORTED`, `EDGE_HARDNESS_UNKNOWN`, `EDGE_LAG_INVALID`, `CYCLE`, `CYCLE_SELF_EDGE`, `CONCURRENCY_SEMANTICS_UNRESOLVED` | JOB | BLOCKS_ALL_PLANS | Q | precedence (§4.2) |
| `REWORK_ROOT_UNRESOLVED`, `REWORK_CYCLE`, `REWORK_LINK_CONFLICT` | JOB | BLOCKS_ALL_PLANS | Q | rework links (§4.2) |
| `REWORK_STATUS_CONFLICT` | JOB | BLOCKS_EXECUTABLE | EO | rework (§4.2) |
| `STANDARD_MISSING`, `STANDARD_INVALID`, `STANDARD_EFFORT_UNAVAILABLE`, `FLOW_CREW_INVALID`, `FLOW_CONFLICT`, `DURATION_UNAVAILABLE`, `REMAINING_UNKNOWN`, `REMAINING_NONPOSITIVE` | JOB | BLOCKS_ALL_PLANS | B | durations and crew (§4.3) |
| `IP_HOLD_UNKNOWN_LOCATION`, `IP_HOLD_ALLOCATION_MISMATCH`, `IP_HOLD_DUPLICATE_POSITION`, `IP_HOLD_POSITION_INVALID`, `BUYOFF_COUNT_INVALID`, `BUYOFF_CONFLICT`, `BUYOFF_STANDARD_INVALID`, `QA_RECONCILIATION_INVALID` | JOB | BLOCKS_ALL_PLANS | B | quality (§4.5) |
| `IP_HOLD_STATUS_UNKNOWN` | JOB | BLOCKS_EXECUTABLE | EO | quality (§4.5) |
| `PART_RELEASE_UNKNOWN` | JOB | BLOCKS_ALL_PLANS | B | shortage `UNKNOWN_ECD` (§4.6) |
| `PART_NOT_RECEIVED`, `PART_SHORTAGE_REOPENED` | JOB | BLOCKS_EXECUTABLE | EO (+C) | parts (§4.6) |
| `REQUIREMENTS_UNKNOWN` | JOB | BLOCKS_ALL_PLANS | B | certifications (§4.8) |
| `PREDECESSOR_NOT_SCHEDULABLE` / `PREDECESSOR_NOT_EXECUTABLE` | JOB | BLOCKS_ALL_PLANS / BLOCKS_EXECUTABLE | B / EO | hard-edge propagation (§2.7) |
| `ASSIGNMENT_CONFLICT`, `ROSTER_CONFLICT`, `ROSTER_TEAM_MISSING`, `ROSTER_SHIFT_UNDEFINED`, `ROSTER_ASSIGNMENT_MISMATCH` | PERSON | BLOCKS_EXECUTABLE | — | workforce (§4.8; person not in an executable pool) |
| `ATTENDANCE_FEED_EMPTY` | TEAM | BLOCKS_EXECUTABLE | — | no attendance rows for the production day (§4.8) |
| `AIRCRAFT_NOT_MAPPED`, `NO_CURRENT_MAPPING_REVISION`, `MULTIPLE_CURRENT_MAPPING_REVISIONS`, `NO_SINGLE_ACTIVE_SCENARIO`, `MULTIPLE_ACTIVE_SCENARIOS`, `CONTRACT_ASSIGNMENT_CONFLICT`, `TERM_VERSION_CONFLICT`, `NO_EFFECTIVE_TERM`, `ECON_ROW_INVALID`, `DUE_UNKNOWN`, `UNSUPPORTED_CURRENCY`, `DAILY_RATE_INVALID`, `UNSUPPORTED_CURVE` | AIRCRAFT | INFO | — | economics (§4.7, §6.3): the aircraft's cost is unknown (objective status), never zero |
| Notes (INFO, counted): `EDGE_HARDNESS_DUPLICATE`, `ROOT_CLOSURE_REOPENED`, `SEQUENCE_VIOLATION`, `IN_PROGRESS_CONTINUATION_HOLD`, `IN_PROGRESS_CLOSURE_HOLD`, `WORK_PROGRESS_NOT_IN_WORK`, `BUYOFF_JOB_NOT_IN_CENSUS`, `BUYOFF_ROW_MISSING`, `BUYOFF_STANDARD_DEFAULTED`, `INSPECTION_COUNT_MISMATCH`, `PART_EVENT_RECORD_UNKNOWN`, `REQ_CERT_NOT_Y`, `HOLDING_PERSON_UNKNOWN`, `HOLDING_CERT_BLANK`, `HOLDING_EVENT_UNKNOWN`, `CERT_CODE_TOO_LONG_TO_HOLD`, `ALTERNATIVE_UNAPPROVED`, `ELIGIBILITY_MATRIX_DISAGREES`, `AVAILABILITY_EXCEPTION_UNUSABLE`, `CARRY_IN_PERSON_UNKNOWN`, `CARRY_IN_KIND_UNKNOWN`, `CARRY_IN_UNAVAILABLE`, `SCOPE_ADMISSION_UNKNOWN`, `MAPPING_ROWCOUNT_MISMATCH`, `CAP_FIELD_NOT_APPLIED`, `ASSUMED_PLANNING_TERM`, `TERM_AUTHORITY_UNPROVEN`, `CHECKPOINT_SEQUENCE_CONFLICT` | as raised | INFO | — | §4 |

## 9. Live observations (S04 catalog read, 2026-10-27; re-verify before relying on them)

`master_task_list` 192,525 rows, 150 lines with non-COMPLETE work · `pnet_dag` ~294,941 rows (relationship and hardness
counts in §4.2) · `flow_budget` 8,721 rows, 984 with unusable `TOTAL_MECHANICS` · `cday_op_plan` 87,417 rows ·
`cs_windows` 40,840 rows · `etracs_active`: 450 NULL ECD, 1,484 blank `USED_ON` · `soi_cert_requirements` 300,115 ·
`mechanic_certs` 88,093 · `actual_labor` ~143,862 · `labor_shift`, `person_team_map`, `attendance_shift`: 0 rows ·
every landing feed `NOT_PROBED` (no producer yet). Rate table (fixture, owner-supplied): $39,010.36–$84,372.07 per day,
a 2.16× spread over the whole table and 1.8× among pairs with open orders (DC-21).

## 10. Resolutions of the first build's data conflicts

| # | Conflict found in the first build | Resolution (normative) | Enforced in |
| --- | --- | --- | --- |
| DC-01 | An invalid zone name in the timezone map surfaced only when the first naive value was converted, mid-capture | Validated when the run starts; `SOURCE_TIMEZONE_POLICY_INVALID` rejects the run before any capture; the head is unchanged | `focus/data/sourcetime.py`, prompt 06 |
| DC-02 | DST gap/overlap handling was applied silently | `SHIFT_FORWARD` / `FIRST_OCCURRENCE` per policy, counted per dataset and rule in the manifest | §2.4 |
| DC-03 | Date-only columns were converted with each dataset's zone (UTC live), moving CS floors, part floors, due dates and cert validity by hours | Every date-only column is a site-local date (`shift.timezone`); "midnight"/"end of date" are computed in the site zone | §2.4; prompts 08, 10, 11, 14 |
| DC-04 | Parts validator V9 and admission disagreed: UNKNOWN_ECD sometimes conditional, REOPENED sometimes blocking every plan | UNKNOWN_ECD blocks every plan; REOPENED blocks executable only; a forecast floor is conditional (executable-only) | §4.6; prompts 11, 18 |
| DC-05 | A read-only SQL mirror of term resolution drifted from the Python code | No SQL re-implementation; `focus.SnapshotAircraftEconomics` (written by the one Python authority) is the SQL-visible result | §6.3, S07 |
| DC-06 | The source-replacement crosswalk claimed approval and cap checks that the code did not perform | The crosswalk lists only the checks of §4.7/§6.3; `CapFraction` is never applied (INFO) | §4.7 |
| DC-07 | The mirror's TermState vocabulary differed from the Python reasons | One vocabulary: S07 `FirstUnknownReason` / `ReasonCodes` | S07 |
| DC-08 | An unparseable economics value rejected the whole source run | `ECON_ROW_INVALID` on every aircraft the row could affect; the run completes | §2.5, §4.7 |
| DC-09 | Landing `EVIDENCE_REF NOT NULL` made producers invent references (or fail inserts) | NULL-able; admission records a missing reference as an evidence gap | §7, landing YAML |
| DC-10 | A NULL `CS_OP_LOAD` on station 744 erased the due date | The due depends only on the admitted CS744 `CS_OP_UNLOAD`; a missing load blocks the station's jobs only | §4.4, §6.3 |
| DC-11 | Open-decision live effects differed between the register and the code | `04_DECISIONS_AND_LESSONS.md` (corrected) is the one list; gaps are named by decision id | §2.7 |
| DC-12 | `LINEAR_DAILY` and `USD` were labeled fixture defaults | `economics.penalty_curve` is `owner_decision` (D-31); currency support stays a policy list | `03_POLICY_REGISTRY.md` |
| DC-13 | Money was rounded differently in Python, SQL and the UI | Exact Fractions in Python; persisted `decimal(19,6)` (or cents display `decimal(19,2)`) with ROUND_HALF_EVEN at write; SQL never computes authority | prompt 02, S07 |
| DC-14 | A duplicate master key kept the first row's values | One quarantined job (`DUPLICATE_SOURCE_KEY`) with no row values; reconciliation counts n − 1 | §4.1 |
| DC-15 | Duplicate pnet rows with different hardness kept the first row | HARD wins; INFO `EDGE_HARDNESS_DUPLICATE` | §4.2 |
| DC-16 | Rate-file duplicates: last row won in one tool, error in another; whitespace handling undocumented | One rule: equal rates collapse, different → `RATE_CONFLICT`; leading/trailing whitespace removed, case-sensitive | §6.2 |
| DC-17 | The WIP filter `SHOP_ORDER_STATUS <> 'COMPLETE'` ignored trailing spaces and case in SQL while Python compared exactly | `varbinary` comparison in SQL; `Complete` / `COMPLETE ` lines are captured and their rows quarantined `UNKNOWN_STATUS` | §2.3, §4.1 |
| DC-18 | Text booleans (`'0'`, `'false'`) read as true | Strict booleans; `BAD_BOOLEAN` | §2.5 |
| DC-19 | Docs referred to a zone column in the master list that does not exist | No zone column; zones come only from the timezone map | §2.4 |
| DC-20 | Run ids were built in two formats | `RUN-<sha256(scope|idempotency key)>`, `varchar(80)` everywhere | prompt 06, S04 |
| DC-21 | Rate spread quoted as 1.8× in one place and 2.16× in another | Both true: 1.8× among pairs with open orders, 2.16× over the whole table | §9 |

## 11. Implementation contract

| Module (prompt) | Owns |
| --- | --- |
| `focus/data/sql.py` (04, extended in 05) | read-only guard, allowlist resolution, batched fetch, SNAPSHOT-isolation landing transaction |
| `focus/data/discovery.py` (05) | contracts from `schema/tables/01_source_web_app.yaml` + `02_landing_supplemental_feeds.yaml`; catalog comparison; `focus.DiscoveryRun`/`DiscoveryFinding` |
| `focus/data/datasets.py` (05) | the dataset registry of §3 (name, layer, object, projection, key, required, capabilities, cutoff column, freshness key) and reference-query generation |
| `focus/data/scope.py` (05) | census, status classes, scope receipt, reconciliation (§4.1) |
| `focus/data/sourcetime.py` (05) | zone map validation, instants, site-local dates, DST counters (§2.4) |
| `focus/data/acquisition.py` (06) | the atomic source run, capture statuses, receipts, readback (§2.1, §2.2, §5) |
| `focus/data/freshness.py` (06) | row clocks, `SOURCE_STALE`, `SOURCE_CLOCK_UNKNOWN`, `CAPTURE_SKEW` (§2.4) |
| `focus/data/readiness.py` (06) | gap catalog (§8), effects, dispositions precedence (§2.7) |
| `focus/data/snapshot_builder.py`, `focus/data/projections.py` (06) | immutable snapshot, S05–S07 projection writers and manifest |
| `focus/data/repositories.py` (04, extended in 05–06) | `SourceRunRepository`, `DiscoveryRepository`, `SnapshotRepository` |
| `focus/economics/rate_file.py`, `tools/build_economics_rows.py` (06, used by 14) | §6.2 |
| `focus/economics/repository.py` (14) | §6.3 |
