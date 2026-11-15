# Prompt 06 — Source runs, supplemental feeds, admission and planning snapshots

> Stage 06 of 31 · Needs: 05 (registry, readers, time policy, census, discovery) · Produces:
> `focus/data/acquisition.py`, `focus/data/freshness.py`, `focus/data/readiness.py`, `focus/data/snapshot_builder.py`,
> `focus/data/projections.py`, `focus/economics/rate_file.py`, `tools/build_economics_rows.py`, the SQL implementations of
> `SourceRunRepository` and `SnapshotRepository` used end to end, CLI `acquire` and `rates build|load|verify|show`,
> `sql/tests/20_snapshot_projection_test.sql`, tests · Requirement IDs: C12, C25, C40, C46, C58 (coverage-gap plumbing),
> C59 · Acceptance cases: A05, A06, A07, A48 (lineage groundwork), A73 (row builder), A201, A202, A204, A206, A207, A211,
> A212 (capture side)

## 1. Why this stage matters

A plan is only as trustworthy as the data cut it was made from. This stage turns many independent reads into **one
atomic, replayable, auditable source run** and, from it, one **immutable planning snapshot** that every later stage reads
— the scheduler, the validator, publication, dashboards and scoring. The first build failed here in ways that looked
like scheduling bugs: a timed-out shortage read came back as an empty list, so a run was admitted with "no shortages";
the optimizer re-queried control-station windows at solve time and planned against a different load than the one it
validated; team inference was read from the previous head instead of the run being captured; landing receipts existed
for only six feeds and the last row silently won; the source head moved before the dashboard projections were written, so
users saw half a snapshot; and the snapshot "display parts" took 162 seconds of a 20-minute window.

The rebuild's contract is simple and strict: everything one plan needs is captured in the same run (including
`cs_windows`); a failure is a failure, never an empty set; an empty set counts only when someone certified it; every
captured byte is stored, hashed and re-read before admission; missing optional data becomes a named gap whose effect is
applied entity by entity, never a smaller fleet; the snapshot and its SQL projections are written in one transaction and
verified before the head moves. The owner's rate file also enters the system here, through a loader that never invents a
rate.

## 2. Read first (exact files and sections in this repository)

- `docs/reference/09_DATA_SOURCES.md` — §2 (all), §3, §5 (staging contract), §6 (economics chain and rate-file loader),
  §8 (gap catalog), §10 (DC-01, DC-05, DC-08, DC-13, DC-16, DC-20), §11.
- `docs/sql/04_focus_source_runs.md` (`focus.SourceRun`, `SourceDataset`, `SourceHead`, `ReadinessGap`, `Snapshot`),
  `sql/programmability/02_source_runs.sql` (`usp_BeginSourceRun`, `usp_CompleteSourceRun`, `usp_RejectSourceRun`,
  `usp_PromoteSourceHead`, `vSourceHead`) and `sql/tests/01_source_runs_test.sql`.
- `docs/sql/02_landing_supplemental_feeds.md` (receipts, batches, revisions).
- `docs/sql/05_focus_snapshot_work.md`, `docs/sql/06_focus_snapshot_workforce.md`, `docs/sql/07_focus_snapshot_economics.md`
  (the projection tables this stage's framework writes; their owning stages fill their columns).
- `docs/reference/10_PIPELINE_AND_OPERATIONS.md` §2 (steps 0 `stage_sources` and 1 `acquire_admit`), §3 (window start
  = data cut), §6 (CLI conventions, `acquire`, `rates`).
- `docs/reference/05_ECONOMIC_OBJECTIVE.md` §3 and `fixtures/economics/README.md` (rate table rules).
- `docs/reference/03_POLICY_REGISTRY.md` — `admission.*`, `economics.rate_source`, `economics.rate_column`,
  `due.grace_days` (the delivery due; never the recognition key `gate.proxy_grace_days`), `shift.timezone`.
- `docs/reference/04_DECISIONS_AND_LESSONS.md` — D-28 (window), D-30 (objective status and gaps), D-31 (rates, due),
  D-32 (all WIP), DEC-35 (unpriced aircraft).
- `docs/reference/13_ACCEPTANCE_CATALOG.md` — C12, C25, C40, C46, C58, C59; A05, A06, A07, A48, A73.

## 3. Inputs you can rely on (from earlier stages)

- Stage 05: `REGISTRY`, `required_datasets()`, `SqlDatasetReader`, `FixtureDatasetReader`, `CaptureResult` (status,
  canonical rows, `query_sha`, `schema_sha`, `content_sha`, receipt, conversions), `TimezonePolicy`, `read_scope_receipt`,
  `build_census`, `reconcile`, `discover`, the replica loader for test databases.
- Stage 04: `SqlConnectionFactory`, bulk insert helpers (`fast_executemany` ≤ 10,000 rows per batch or `OPENJSON`),
  payload helpers (`gzip.compress(data, mtime=0)`), the `SourceRunRepository` protocol (`begin`, `put_dataset`,
  `put_gaps`, `complete`, `reject`, `promote`, `head`), error mapping of THROW codes to typed exceptions, both stores.
- Stage 02: `transport_id`, canonical JSON, SHA-256, exact money and minute helpers. Stage 01: policy with authority
  labels and its `PolicyId`. Stage 03: settings (`FOCUS_MODE`, `FOCUS_STAGE_RECEIPT`, `FOCUS_STAGE_COMMAND`), the
  operation registry for CLI commands.

## 4. Deliverables (modules, functions, tables, CLI commands — exact names)

| Module / file | Contents |
| --- | --- |
| `focus/data/acquisition.py` | `AcquireRequest` (mode, scope, cutoff_utc, idempotency_key, stage_receipt_path, scenario, code_ref), `AcquireResult` (run_id, status ∈ {`COMPLETE`, `REJECTED`}, outcome ∈ {`PROMOTED`, `ALREADY_ADMITTED`, `SUPERSEDED`, `REJECTED`, `NOT_PROMOTED`}, replayed, snapshot_id, head_moved, head_version, reject_code, reject_detail, gaps_summary); `acquire_admit(request, deps) -> AcquireResult`; `read_stage_receipt(path) -> StageReceipt`; `begin_or_replay(request, repo) -> RunHandle`; `capture_all(handle, readers, registry) -> dict[str, CaptureResult]`; `readback(handle, repo) -> dict[str, CaptureResult]`; `run_rejection(handle, captures, census) -> Rejection \| None`; `register_derived_dataset(name, producer)` |
| `focus/data/freshness.py` | `row_clock(spec, capture, tz) -> datetime \| None`; `dataset_freshness(spec, capture, cutoff, policy, tz) -> Freshness` (max clock UTC, hours, gap); `capture_skew_minutes(captures) -> Decimal`; `freshness_gaps(captures, cutoff, policy, tz) -> list[Gap]` |
| `focus/data/readiness.py` | `Gap` (code, scope, effect, dataset, decision_ref, line, entity_key, detail); `GAP_CATALOG: Mapping[str, GapSpec]` (exactly §8 of the reference); `DispositionBook` (`add(job, disposition, reason)`, `flag_executable_only(job, reason)`, `flag_conditional(job, reason)`, `final(job)`), precedence `VERIFIED_COMPLETE > EXCLUDED > QUARANTINED > BLOCKED > ADMITTED`; `propagate(book, hard_edges, topo_order)`; `open_decision_gaps(policy, mode) -> list[Gap]`; `sequence(gaps) -> list[ReadinessGapRow]` |
| `focus/data/snapshot_builder.py` | `AdmissionContext` (run, captures, census, policy, tz, cutoff, mode, book, gaps, sections); `AdmissionStep` protocol (`name`, `order: int`, `requires: tuple[str, ...]`, `apply(ctx) -> StepResult`); `StepResult` (section, facts, gaps, projection hints); `register_step(step)`; `admit(ctx) -> Admission`; `build_snapshot(admission) -> Snapshot` (canonical payload, `SNP-<sha256>`); `rebuild_from_run(run_id, repo, policy, code_ref) -> Snapshot` |
| `focus/data/projections.py` | `ProjectionWriter` (table, key_columns, column_providers); `register_projection(table, key_columns)`, `register_columns(table, provider)` (a provider returns `{key: {column: value}}` from the snapshot); `projection_rows(snapshot) -> dict[str, list[dict]]` (only complete tables); `projection_manifest(rows) -> ProjectionManifest` (per table: rows, SHA-256 in key order, deferred tables); `write_snapshot_and_projections(conn, snapshot, rows, manifest)`; `verify_projections(conn, snapshot_id, manifest) -> None` |
| `focus/data/repositories.py` (extend) | `SourceRunRepository` + `read_run(run_id)`, `read_datasets(run_id) -> list[StoredDataset]`, `read_gaps(run_id)`; `SnapshotRepository` (`insert_with_projections`, `get`, `for_run`, `projection_counts`) in the fixture and SQL stores |
| `focus/economics/rate_file.py` | `load_rate_table(path) -> RateTable`; `load_customer_map(path) -> CustomerOperatorMap`; `load_aircraft(path) -> list[AircraftKey]`; `scenario_row(scenario_key, effective_from, owner) -> ScenarioRow`; `penalty_terms(rate_table, customer_operator_map) -> list[TermRow]`; `unpriced_pairs(aircraft, rate_table, customer_operator_map) -> list[UnpricedAircraft]`; `RateFileError(problems)` — names and signatures are shared with prompt 14, which uses this module |
| `tools/build_economics_rows.py` | Thin wrapper that calls `python -m focus.cli rates build` with the same flags and exit codes |
| `focus/economics/rate_table_store.py` | `RateTableStore` (SQL and fixture implementations): `load(rate_bytes, customer_bytes, parsed, scope, key, decision, effective_from, owner) -> LoadResult(rate_table_id, replayed)` through `focus.usp_LoadEconomicRateTable`; `activate(scope, rate_table_id, expected_version, decision) -> int` through `focus.usp_ActivateEconomicRateTable`; `active(scope)`; `stored_bytes(rate_table_id)`; `coverage(scope)` from `focus.vActiveCustomerModelRate` |
| CLI `python -m focus.cli rates load\|verify\|show` | `load --rates CSV --customers CSV --scope K --key K --decision D [--effective-from TS] [--owner S] [--activate --expected-version N]` (role `focus_rate_loader`; exit 0 stored or replayed, 1 invalid input or refused); `verify --rate-table RTB-…` (re-parses the stored bytes; exit 0 match, 1 difference); `show [--customer C] [--model 787-10]` |
| CLI `python -m focus.cli acquire` | `--mode fixture\|live`, `--scenario`, `--cutoff RFC3339`, `--stage-receipt PATH` (live, required), `--idempotency-key`; prints run id, status, outcome, replayed, snapshot id, head moved, gaps summary; exit 0 COMPLETE (promoted, already admitted or superseded), 1 REJECTED or step failure (head unchanged), 2 invalid input, 3 unavailable |
| CLI `python -m focus.cli rates build` | `--rates CSV --customers CSV` (alias `--customer-codes`) `--aircraft CSV --out DIR --scenario-key K --effective-from TS --owner SUBJECT [--term-version N]`; exit 0 all priced, 2 any unpriced (rows still written), 1 input error (nothing written) |
| `sql/tests/20_snapshot_projection_test.sql` | Engine test: snapshot immutability (51153), projection FK to the snapshot, gaps and datasets sealed after COMPLETE (51150/51110), head forward-only, projection row counts equal a manifest |

## 5. Rules (normative)

1. **MUST** make each acquisition one source run identified by `RUN-<sha256(canonical(scope_key, idempotency_key))>`
   (`varchar(80)`), created only through `focus.usp_BeginSourceRun`; replaying the key returns the same run (`@Replayed =
   1`), and a replay whose stored cutoff, mode or policy differs from the request raises `IDEMPOTENCY_CONFLICT` without
   writing anything (DC-20, A07).
2. **MUST** in live mode take the cutoff from the stage receipt's `extraction_instant_utc`; a missing receipt →
   `STAGE_RECEIPT_MISSING`; a `--cutoff` or any dataset extraction instant that differs → `CUTOFF_MISMATCH`; live
   acquisition refuses a code ref that is not a protected ref (`UNPROTECTED_CODE_REF`) before any run row is created
   (D-28; `10_PIPELINE_AND_OPERATIONS.md` §3).
3. **MUST** validate the timezone policy before capturing anything; an invalid zone name begins and immediately rejects
   the run with `SOURCE_TIMEZONE_POLICY_INVALID` — zero datasets, head unchanged (DC-01, A204).
4. **MUST** capture every registered planning dataset in the same run, `cs_windows` included; no later stage re-queries
   a source; the snapshot records the `SourceDatasetId` and `ContentSha` of every dataset it used (C12, A06).
5. **MUST** record a failed or timed-out read as `FAILED` with its inner code, never as rows or as empty; certify an empty
   dataset only with a certification (§2.1 of the reference); reject the run when a required dataset is `FAILED`
   (`MANDATORY_DATASET_FAILED`) or `EMPTY_UNCERTIFIED` (`MANDATORY_DATASET_EMPTY`) (A05, A202).
6. **MUST** persist each capture immediately as one `focus.SourceDataset` row (canonical JSON Lines, gzip `mtime=0`,
   receipt, hashes, row clock, zone, freshness) while the run is CAPTURING, then **re-read and re-hash every stored
   dataset** before admission; any difference rejects the run (`DATASET_READBACK_MISSING`, `DATASET_READBACK_INVALID`,
   `DATASET_FOREIGN_RUN`, `DATASET_HASH_MISMATCH`). Admission reads only the re-read bytes (A06, A48).
7. **MUST** read each landing feed's receipt and rows in one SNAPSHOT-isolation transaction (stage 05), store the producer
   receipt in `SourceDataset.CompleteReceipt`, and derive the status from it (`RECEIPT_MISSING`, `RECEIPT_INCOMPLETE`,
   `RECEIPT_ROWCOUNT_MISMATCH`, `CERTIFIED_EMPTY`, `EMPTY_UNCERTIFIED`) (A201, A202, C69 groundwork).
8. **MUST** compute derived datasets inside the CAPTURING run: `team_inference` is produced by the SQL procedure stage 07
   registers (`focus.usp_InferMechanicTeams`) from this run's `clock_observations`, then captured like any dataset: the
   procedure returns its rows as a result set plus `@RowsWritten` and `@ResultSha`, and the worker stores exactly those
   rows as the dataset after checking their count and readback digest against `@RowsWritten` and `@ResultSha` (`DATASET_HASH_MISMATCH` → capture FAILED; prompt 07 §6).
   Until a producer is registered the dataset is `NOT_PROBED` with gap `DATASET_NOT_PROBED` (C07).
9. **MUST** keep admission pure and deterministic: the same stored datasets, policy and code produce the same snapshot
   bytes. This stage owns the census step, freshness, capture skew, open-decision gaps, the disposition book, hard-edge
   propagation and reconciliation; stages 07–14 and 16 register their steps (`workforce` 07, `qualifications` 08,
   `durations` 09, `calendars_cs` 10, `graph_parts` 11, `quality` 12, `economics` 14, `incumbent` 16) and their
   projection columns.
10. **MUST** raise `SOURCE_STALE` / `SOURCE_CLOCK_UNKNOWN` per dataset and `CAPTURE_SKEW` per run exactly as §2.4 of the
    reference (effect `BLOCKS_EXECUTABLE`, enforced later by the validator) and store each dataset's newest clock,
    zone and age in `SourceDataset` (`SourceMaxLoadUtc`, `SourceTimezone`, `FreshnessHours`) and the run's skew in
    `SourceRun.MaxCaptureSkewMinutes`.
11. **MUST** turn a missing or failed optional dataset into its gap and withhold exactly the facts that dataset supplies,
    entity by entity, through dispositions; the census never shrinks (C46).
12. **MUST NOT** reject a run because an economics value cannot be parsed: the row is `SOURCE_ROW_INVALID` and the
    economics step (stage 14) marks every aircraft it could affect `ECON_ROW_INVALID` (DC-08, A206).
13. **MUST** reject the run, before completing it, on the first applicable code of §6.3 and leave the head unchanged; a
    data problem never leaves a run CAPTURING.
14. **MUST** write all `ReadinessGap` rows (one per gap occurrence; job-level reasons with scope `JOB`) while the run is
    CAPTURING and complete the run only through `focus.usp_CompleteSourceRun` with the canonical manifest, which includes
    the snapshot `ContentSha` and the projection manifest SHA computed in memory (§6.7) (C59).
15. **MUST** insert the immutable snapshot (`SNP-<sha256(canonical payload)>`, `ProjectionManifestSha` set at insert)
    and every complete projection table's rows **in one transaction** with bulk paths, verify row counts and per-table
    SHA-256 by reading back, and only then call `focus.usp_PromoteSourceHead` (A07).
16. **MUST** move the head only forward in cutoff time with the optimistic version; a newer head is not an error
    (outcome `SUPERSEDED`); a FIXTURE run never becomes the head of a live scope (`FIXTURE_RUN_NOT_PROMOTABLE`).
17. **MUST** make every replay safe (§6.11): a COMPLETE run is resumed by rebuilding its snapshot from the stored datasets
    and proving the same `ContentSha` (`SNAPSHOT_REBUILD_MISMATCH` otherwise; no head move); a CAPTURING run re-captures
    and reuses identical stored datasets, and a changed one rejects the run `CAPTURE_RESUME_MISMATCH` (A07).
18. **MUST** build economics rows only from the owner's rate file column `economics.rate_column`, through the explicit
    exact-match customer list, as `ASSUMED` terms; list every unpriced aircraft and exit 2 while any exists; never
    borrow, average or interpolate a rate (C40, DEC-35, A73, A207, DC-16).
19. **MUST NOT** write `WEB_APP` in production: the rate loader writes files for the company economics import (test
    databases load them with the replica loader).
20. **SHOULD** finish `acquire_admit` within the step budget of `10_PIPELINE_AND_OPERATIONS.md` §3 (≤ 240 s at 50
    aircraft); record capture, readback, admission, snapshot and projection seconds in the manifest.

## 6. Algorithms and data flow

### 6.1 `acquire_admit`

```python
def acquire_admit(req, deps):
    if req.mode == "LIVE":
        require_protected_ref(req.code_ref)                              # UNPROTECTED_CODE_REF, no run row
        stage = read_stage_receipt(req.stage_receipt_path)              # None → reject after begin
        cutoff = stage.extraction_instant_utc if stage else req.cutoff_utc
    else:
        stage, cutoff = None, req.cutoff_utc or scenario_default_cutoff(req.scenario)
    handle = begin_or_replay(req, cutoff, deps.repo)                    # usp_BeginSourceRun (+ replay checks, rule 1)
    if handle.replayed and handle.status != "CAPTURING":
        return resume(handle, deps)                                     # §6.11
    try:
        tz = TimezonePolicy.from_settings(deps.settings.tz_map, deps.policy.site_zone, scenario_zone(req))
    except SourceTimezonePolicyInvalid as e:
        return reject(handle, "SOURCE_TIMEZONE_POLICY_INVALID", e.detail)
    if req.mode == "LIVE" and stage is None and deps.policy["admission.live_requires_stage_receipt"]:
        return reject(handle, "STAGE_RECEIPT_MISSING", "")
    if req.mode == "LIVE" and (mismatch := cutoff_mismatch(req, stage)):
        return reject(handle, "CUTOFF_MISMATCH", mismatch)
    captures = capture_all(handle, deps.readers, REGISTRY, stage, tz)    # each persisted on capture (rule 6)
    stored = readback(handle, deps.repo)                                # re-read + re-hash
    if (r := run_rejection(handle, stored, stage)):                     # §6.3 order
        return reject(handle, r.code, r.detail)
    ctx = AdmissionContext(run=handle, captures=stored, policy=deps.policy, tz=tz, cutoff=cutoff, mode=req.mode)
    admission = admit(ctx)                                              # census + registered steps + propagation
    if not admission.reconciliation.ok:
        return reject(handle, "CENSUS_NOT_RECONCILED", admission.reconciliation.detail)
    snapshot = build_snapshot(admission)
    rows = projection_rows(snapshot); manifest = projection_manifest(rows)
    deps.repo.put_gaps(handle.run_id, sequence(admission.gaps))
    deps.repo.complete(handle.run_id, run_manifest(handle, stored, admission, snapshot, manifest),
                       capture_skew_minutes(stored))                    # usp_CompleteSourceRun
    deps.snapshots.insert_with_projections(snapshot, rows, manifest)    # one transaction, bulk
    verify_projections(deps.conn, snapshot.id, manifest)                # read back counts + SHA-256
    return promote(handle, snapshot, deps)                              # usp_PromoteSourceHead, §6.10
```

### 6.2 Capture order and derived datasets

1. `master_task_list` (the census; a failure here is reported but capture continues so the rejection lists everything).
2. Every other SOURCE dataset in registry order (`cs_windows` and `cday_op_plan` check the receipt's `active_loads`),
   including the FOCUS-owned `econ_rate_table` and `econ_customer_operator` read from `focus.vActiveEconomicRate` /
   `focus.vActiveCustomerOperator` for the run's scope (the stored owner rate table; both must name one `RateTableId`).
3. Landing planning feeds (one SNAPSHOT-isolation transaction each).
4. Derived datasets in dependency order: `team_inference` runs its registered producer
   (`EXEC focus.usp_InferMechanicTeams @SourceRunId, @CutoffLocalDate, @WindowDays, @AlgorithmVersion, @RowsWritten OUTPUT,
   @ResultSha OUTPUT` — `@CutoffLocalDate` = the cut's site-local date, `@WindowDays` = `workforce.inference_window_days`)
   after `clock_observations` is stored; it reads the returned result set (the source worker needs only EXECUTE; the
   rows are also kept in `focus.TeamInference`, sealed with the run, and read later through `focus.vTeamInferenceAtHead`).

Capture continues after a failed dataset unless the store itself is unavailable (`SQL_UNAVAILABLE`: stop, reject the run
if it exists, exit 3). Observation feeds are **not** captured here; the evaluator's observation run reads them (prompt 21).

### 6.3 Run rejection checks (first match wins)

| Order | Check | Code |
| ---: | --- | --- |
| 1 | timezone map invalid (before capture) | `SOURCE_TIMEZONE_POLICY_INVALID` |
| 2 | live without stage receipt / cutoff differs | `STAGE_RECEIPT_MISSING` / `CUTOFF_MISMATCH` |
| 3 | replayed CAPTURING run whose recapture differs from a stored dataset | `CAPTURE_RESUME_MISMATCH` |
| 4 | a required dataset `FAILED` | `MANDATORY_DATASET_FAILED` (detail `<dataset>: <inner code>: <message>`) |
| 5 | a required dataset `EMPTY_UNCERTIFIED` | `MANDATORY_DATASET_EMPTY` |
| 6 | `master_task_list` neither `ROWS` nor `CERTIFIED_EMPTY` | `CENSUS_UNAVAILABLE` |
| 7 | a stored dataset missing / unreadable / of another run / re-hashing differently | `DATASET_READBACK_MISSING` / `DATASET_READBACK_INVALID` / `DATASET_FOREIGN_RUN` / `DATASET_HASH_MISMATCH` |
| 8 | a key column of a required dataset unparseable | `SOURCE_VALUE_INVALID` (dataset, ordinal, column) |
| 9 | a `cs_windows` row whose `LOAD_ID` differs from the receipt's active load for its line | `CS_GENERATION_MISMATCH` |
| 10 | census reconciliation fails after admission | `CENSUS_NOT_RECONCILED` |
| backstop | `usp_CompleteSourceRun` throws 51106 / 51107 | reject with `MANDATORY_DATASET_NOT_CAPTURED` / `CS_WINDOWS_NOT_IN_RUN` (a bug: the Python checks above must catch it first) |

### 6.4 Admission

```python
def admit(ctx):
    scope, scope_gaps = read_scope_receipt(ctx.captures["scope_receipt"], ctx.settings)
    ctx.census = build_census(ctx.captures["master_task_list"], scope, ctx.policy)        # stage 05
    ctx.book = DispositionBook.from_census(ctx.census)        # census dispositions and flags (05 §6.5)
    ctx.gaps += scope_gaps + dataset_status_gaps(ctx.captures)        # DATASET_FAILED / _EMPTY_UNCERTIFIED / _NOT_PROBED
    ctx.gaps += row_invalid_gaps(ctx.captures)                        # SOURCE_ROW_INVALID, one per row and column
    ctx.gaps += freshness_gaps(ctx.captures, ctx.cutoff, ctx.policy, ctx.tz) + skew_gap(ctx.captures, ctx.policy)
    ctx.gaps += open_decision_gaps(ctx.policy, ctx.mode)              # OD-xx in live mode
    for step in sorted(REGISTERED_STEPS, key=lambda s: s.order):       # workforce(07) qualifications(08) 09 10 pools(07) 11 12 14 16 — prompt 11 §6.1
        result = step.apply(ctx)                                       # adds facts, dispositions, gaps
        ctx.sections[result.section] = result.facts; ctx.gaps += result.gaps
    if "graph" in ctx.sections:
        propagate(ctx.book, ctx.sections["graph"].hard_edges, ctx.sections["graph"].topo_order)
    ctx.gaps += job_reason_gaps(ctx.book)                              # scope JOB rows for blocking/withholding reasons
    return Admission(ctx, reconciliation=reconcile(ctx.census, ctx.book))
```

The registered steps run in the snapshot build order of prompt 11 §6.1: census (05/06) → workforce (07) →
qualifications (08) → durations and remaining work (09) → calendars, shifts and CS facts (10) → pools (07, after the
shifts) → `build_parts` → `build_topology` → `attach_part_releases` (11) → phase expansion and QA checks (12) →
`materialize` (11, called by 12) → `propagate` (11) → economics (14) → incumbent (16) → dispositions finalized,
payload hashed, projections written (here). `projection_rows(snapshot)` composes the registered writers and never
builds rows itself: the twelve S05 tables come only from `focus/data/work_projection.py` (prompt 12 §4.4,
`S05_INSERT_ORDER`), S06 from `focus/data/workforce_projection.py` (prompt 07) and
`focus/data/eligibility_projection.py` (prompt 08), S07 from the economics projection writer of prompt 14.

A dataset-level gap never blocks a job by itself: the step that needs the dataset applies the effect to exactly the
entities whose facts are missing (no `rework_classification` → only open IS_REWORK jobs `REWORK_CLASS_UNKNOWN`; no
`work_progress` → only IN WORK jobs `REMAINING_UNKNOWN`). Propagation walks hard edges in topological order: a
quarantined, excluded or blocked predecessor blocks its successor (`PREDECESSOR_NOT_SCHEDULABLE: <job>`); an
executable-only predecessor makes the successor executable-only (`PREDECESSOR_NOT_EXECUTABLE: <job>`).

### 6.5 Freshness and skew (worked example)

```
row clock UTC  = max(converted row clock)  (WEB_APP: LOAD_TIMESTAMP / SNAPSHOT_TS / LOAD_TS; landing: CoveredThroughUtc)
age_hours      = (cutoff − row clock) / 3600, exact; stored rounded half-even to decimal(9,2)
SOURCE_STALE   if age_hours > admission.max_source_age_hours[dataset]
skew_minutes   = (max CapturedAtUtc − min CapturedAtUtc) over non-FAILED datasets; CAPTURE_SKEW if > 30
```

Example: cut 2026-10-26T10:00:00Z; `etracs_active` newest `LOAD_TIMESTAMP` 2026-10-25T05:45:00 in zone
`America/New_York` → 09:45Z → age 24.25 h ≤ 36 → fresh; `work_progress` `CoveredThroughUtc` 2026-10-25T14:00Z →
20.00 h > 18 → `SOURCE_STALE` (DATASET, `BLOCKS_EXECUTABLE`). Datasets without a clock (economics,
`inspection_standards`) are not checked; empty datasets are left to their status gap.

### 6.6 Gap rows

`sequence(gaps)` sorts by (scope rank RUN, DATASET, POLICY, LINE, AIRCRAFT, TEAM, PERSON, JOB; code; dataset; line;
entity key; detail) and numbers `GapSeq` from 1, so a replay writes identical rows. `Detail` never contains personal data
(person names); persons are referenced by key. `DecisionRef` carries `OD-nn` for open-decision gaps.

### 6.7 The run manifest (canonical JSON, stored in `SourceRun.ManifestPayload`, SHA in `ManifestSha`)

```json
{"schema_version": 1, "run_id": "RUN-…", "scope_key": "SITE=DEMO;PROGRAM=787", "mode": "FIXTURE",
 "cutoff_utc": "2026-10-26T10:00:00Z", "policy_id": "POL-…", "code_ref": "…", "stage_receipt_sha": null,
 "datasets": [{"name": "master_task_list", "object": "WEB_APP.FOCUS_MASTER_TASK_LIST", "dataset_id": "DS-…",
   "status": "ROWS", "rows": 19, "query_sha": "…", "schema_sha": "…", "content_sha": "…", "captured_at_utc": "…",
   "source_max_load_utc": "…", "timezone": "America/New_York", "freshness_hours": "4.25"}],
 "conversions": {"master_task_list": {"SHIFT_FORWARD": 0, "FIRST_OCCURRENCE": 0}},
 "census": {"lines": 6, "rows": 19, "duplicate_rows": 0, "dispositions": {"ADMITTED": 17, "BLOCKED": 1, "VERIFIED_COMPLETE": 1}},
 "gaps": {"DATASET_NOT_PROBED": 1}, "max_capture_skew_minutes": "0.40",
 "snapshot": {"content_sha": "…", "projection_manifest_sha": "…"},
 "timings_seconds": {"capture": 0.0, "readback": 0.0, "admission": 0.0, "snapshot": 0.0}}
```

The manifest is hashed exactly as written, timings included. Replays compare the snapshot `content_sha` (deterministic),
never the manifest, and a resumed COMPLETE run never calls `usp_CompleteSourceRun` again (a second completion with a
different `ManifestSha` raises 51104).

### 6.8 The snapshot payload

```json
{"schema_version": 1, "namespace": "FIXTURE", "source_run_id": "RUN-…", "policy_id": "POL-…", "cutoff_utc": "…",
 "site": "DEMO", "program": "787",
 "datasets": {"cs_windows": {"dataset_id": "DS-…", "content_sha": "…", "status": "ROWS"}, "...": {}},
 "census": {"lines": [1301, 1302, 1303, 1304, 1305, 1306], "jobs": [{"job_id": "JOB-…", "line": 1301, "soi": "A1",
   "disposition": "ADMITTED", "reasons": [], "executable_only": [], "conditional": []}]},
 "sections": {"workforce": {}, "qualifications": {}, "durations": {}, "calendars": {}, "cs_facts": {}, "graph": {},
   "parts": {}, "quality": {}, "economics": {}, "incumbent": {}},
 "gaps_summary": {"DATASET_NOT_PROBED": 1}}
```

Keys sorted, lists in deterministic order (lines ascending, jobs by key bytes). `SnapshotId = "SNP-" +
sha256(canonical payload bytes)`; `Snapshot.ContentSha` = the same digest; `PayloadGzip` = `gzip(payload, mtime=0)`. The
census counts on `focus.Snapshot` (`CensusAircraft`, `CensusJobs`, `AdmittedJobs`, `BlockedJobs`, `QuarantinedJobs`,
`ExcludedJobs`) must satisfy `CK_Snapshot_Census`; VERIFIED_COMPLETE jobs are counted in `AdmittedJobs` (they are the
anchors successors depend on), so the fixture snapshot stores 18 admitted, 1 blocked, 0 quarantined, 0 excluded. Sections a stage has not registered yet are absent, not empty-with-defaults.

### 6.9 Projections: framework, transaction, verification

- Each S05–S07 table is registered once (`register_projection(table, key_columns)`); each owning stage registers the
  columns it provides (`register_columns`). A table is written only when **every NOT NULL column** has a provider; until
  then the manifest lists it under `deferred_tables` (stage 31 requires none deferred). Stage 06 itself provides the
  census and disposition columns of `focus.SnapshotAircraft` and `focus.SnapshotJob`; stage 10 completes the calendar
  and due columns of `SnapshotAircraft`, stage 12 the QA columns of `SnapshotJob`, stage 14 registers
  `focus.SnapshotAircraftEconomics` and `focus.SnapshotEconomicsSummary`, and so on (each prompt names its columns).
- Manifest: for every written table `{table, rows, sha256}` where `sha256` is over canonical rows (projection column
  order) sorted by the key columns' bytes; `ProjectionManifestSha = sha256(canonical manifest)`.
- Write: `BEGIN TRAN; INSERT focus.Snapshot (…, ProjectionManifestSha); bulk INSERT each table in dependency order
  (fast_executemany batches ≤ 10,000 rows, or INSERT … SELECT FROM OPENJSON(@batch)); COMMIT` with `XACT_ABORT ON`.
  A failure rolls everything back; the run stays COMPLETE and not head; the step fails (exit 1) and a replay resumes.
- Verify: `SELECT COUNT(*)` per table and recompute each SHA-256 from rows read back in key order; any difference →
  `PROJECTION_READBACK_MISMATCH` (no head move, alert). SCENARIO-namespace snapshots are never projected.

Worked example: the fixture snapshot with only stage 06 registered writes no S05–S07 table (all deferred: `FinalQaRequired`
needs stage 12, `CalendarStatus` stage 10) and the projection manifest records the deferral; the framework tests use
registered test providers to write, verify and roll back real rows on SQL Server.

### 6.10 Promotion

```python
def promote(handle, snapshot, deps):
    if handle.mode == "FIXTURE" and deps.settings.mode == "live": return result("NOT_PROMOTED", "FIXTURE_RUN_NOT_PROMOTABLE")
    head = deps.repo.head(handle.scope_key)                             # vSourceHead
    if head and head.run_id == handle.run_id: return result("ALREADY_ADMITTED")
    if head and head.cutoff_utc > handle.cutoff_utc: return result("SUPERSEDED")
    try:
        v = deps.repo.promote(handle.scope_key, handle.run_id, expected_version=head.version if head else 0)
    except SourceHeadVersionConflict:                                   # 51112: someone else promoted meanwhile
        head = deps.repo.head(handle.scope_key)
        if head.cutoff_utc > handle.cutoff_utc: return result("SUPERSEDED")
        v = deps.repo.promote(handle.scope_key, handle.run_id, expected_version=head.version)   # one retry
    return result("PROMOTED", head_version=v)
```

### 6.11 Replay and resume matrix

| Found for (scope, key) | Action | Result |
| --- | --- | --- |
| nothing | full acquisition | as computed |
| `REJECTED` | return the stored rejection; write nothing | `REJECTED`, replayed |
| `CAPTURING` (earlier attempt died) | re-capture; `put_dataset` inserts missing rows and reuses a stored row only when its `ContentSha` equals the new capture; `put_gaps` reuses an identical stored gap set; any difference → `CAPTURE_RESUME_MISMATCH` | as computed / `REJECTED` |
| `COMPLETE`, no snapshot | readback → `rebuild_from_run` → `content_sha` must equal the manifest's → insert with projections → verify → promote | `PROMOTED` / `SNAPSHOT_REBUILD_MISMATCH` |
| `COMPLETE`, snapshot present, not head | verify projections (rebuild rows only if purged by retention) → promote | `PROMOTED` / `SUPERSEDED` |
| `COMPLETE` and head | nothing | `ALREADY_ADMITTED` |

### 6.12 Rate-file loader (`rates build`)

```python
def rates_build(args):
    problems, rate_table = [], load_rate_table(args.rates)        # by column name; economics.rate_column only
    customer_map = load_customer_map(args.customers)               # exact-match list, conflicts → problems
    aircraft = load_aircraft(args.aircraft)                        # LineNumber, CustomerCode, MinorModel
    problems += rate_table.problems + customer_map.problems + validate_aircraft(aircraft)
    if problems: print_json(status="invalid_input", problems=problems); return 1        # nothing written
    scenario = scenario_row(args.scenario_key, args.effective_from, args.owner)
    terms = penalty_terms(rate_table, customer_map)                # CUSTOMER_MODEL rows, ASSUMED, USD
    unpriced = unpriced_pairs(aircraft, rate_table, customer_map)  # CUSTOMER_CODE_NOT_MAPPED / UNPRICED_OPERATOR_MODEL
    write_atomically(args.out, scenario, terms, unpriced, receipt(args, rate_table, customer_map, terms, unpriced))
    print_json(status="unpriced" if unpriced else "ok", terms=len(terms), unpriced=[u.as_dict() for u in unpriced])
    return 2 if unpriced else 0
```

Read rules, problem codes and output columns: §6.2 of the reference (`RATE_FILE_COLUMN_MISSING`, `RATE_MODEL_INVALID`,
`RATE_VALUE_INVALID`, `RATE_CONFLICT`, `CUSTOMER_MAP_CONFLICT`, `CUSTOMER_CODE_INVALID`). `TermId` and
`ScenarioRevisionId` are UUIDv5 values under one fixed namespace UUID recorded in the code, so reruns are byte-identical.
Columns the company import sets (`CreatedByKey`, `CreatedByKeyLength`, `CreatedAtUtc`, computed byte/length columns,
`SelectorKey`) are not written by the loader; `SelectorLength` = length of `CustomerCode`.

**Storing the table in SQL Server (`rates load`, `rates verify`; A211).** The rate table is also stored in SQL Server so
the objective function's rates are provably the owner's file (reference §6.2 "Storing the table in SQL Server"):

```python
def rates_load(args):
    rate_bytes, customer_bytes = read_bytes(args.rates), read_bytes(args.customers)
    rate_table, customer_map = parse_rate_table(rate_bytes), parse_customer_map(customer_bytes)   # same rules as build
    if rate_table.problems or customer_map.problems: print_json(status="invalid_input", ...); return 1
    canonical = canonical_json({"scope_key": args.scope, "rates": rate_table.rows, "customers": customer_map.rows})
    result = store.load(rate_bytes, customer_bytes, rate_table, customer_map, scope=args.scope, key=args.key,
                        decision=args.decision, effective_from=args.effective_from, owner=args.owner,
                        canonical_sha=sha256(canonical))                     # usp_LoadEconomicRateTable (bytes as base64)
    version = store.activate(args.scope, result.rate_table_id, args.expected_version, args.decision) if args.activate else None
    print_json(status="replayed" if result.replayed else "stored", rate_table_id=result.rate_table_id, version=version,
               rates=len(rate_table.rows), operators=rate_table.operator_count, customers=len(customer_map.rows))
    return 0

def rates_verify(args):                                   # the stored bytes must reproduce the stored rows exactly
    stored = store.stored_bytes(args.rate_table)          # DECOMPRESS(PayloadGzip), DECOMPRESS(CustomerPayloadGzip)
    reparsed = parse_rate_table(stored.rate_bytes), parse_customer_map(stored.customer_bytes)
    return 0 if rows_equal(reparsed, store.rows(args.rate_table)) and canonical_sha(...) == stored.canonical_sha else 1
```

`canonical_json` sorts keys, uses no spaces and UTF-8 without ASCII escaping; rates sorted by (operator UTF-8 bytes,
minor model), customers by code bytes; ordinals excluded, so the same rates always give the same `RateTableId`.
`tools/economics_seed.py` implements the same rules for the repository files and writes `sql/seed/01_airline_economic_proxy.sql`
(the verification seed); a test asserts both produce the same `RateTableId` for the same files.

Worked example with the repository fixtures: 12 customer codes → **26** `CUSTOMER_MODEL` rows (AA 787-8/-9; AC, BA, NH,
UA 787-8/-9/-10; BR, EY, KE 787-9/-10; JL, QR 787-8/-9; SQ 787-10; TK 787-9), rates from $46,167.96 (JL 787-8) to
$84,372.07 (BA 787-10). An aircraft list with a Qatar Airways (`QR`) 787-10 and a Turkish Airlines (`TK`) 787-10 lists
both as `UNPRICED_OPERATOR_MODEL` and exits 2; an aircraft with customer `XX` lists `CUSTOMER_CODE_NOT_MAPPED`. A second
`British Airways,787-10` row with 84372.07 collapses; with 84000.00 it is `RATE_CONFLICT` and nothing is written.

## 7. SQL Server objects

| Object | Use | Dictionary |
| --- | --- | --- |
| `focus.usp_BeginSourceRun`, `usp_CompleteSourceRun`, `usp_RejectSourceRun`, `usp_PromoteSourceHead`, `focus.vSourceHead` | run lifecycle and head (errors 51101–51113) | `sql/programmability/02_source_runs.sql` |
| `focus.SourceRun` (lease_state), `focus.SourceDataset` and `focus.ReadinessGap` (sealed with the run; triggers 51110 / 51150), `focus.SourceHead` (versioned head) | run, datasets, gaps, head | `docs/sql/04_focus_source_runs.md` |
| `focus.Snapshot` (immutable; trigger 51153) | the planning snapshot | `docs/sql/04_focus_source_runs.md` |
| `focus.Snapshot*` projection tables (S05–S07, mutable projections) | bulk-written in the snapshot transaction | `docs/sql/05_…`, `06_…`, `07_focus_snapshot_economics.md` |
| `focus.TeamInference` + `focus.usp_InferMechanicTeams` | derived dataset (registered by stage 07) | `docs/sql/06_focus_snapshot_workforce.md` |
| `WEB_APP.*`, `focus_stage.*` incl. `ProducerReceipt` | read only (stage 05 readers) | `docs/sql/01_…`, `02_…` |
| `focus.Policy` | the `PolicyId` a run is admitted under (FK) | `docs/sql/03_focus_control.md` |

Role `focus_source_worker` (schema/roles.yaml) executes the four procedures and inserts datasets, gaps, snapshots and
projections; it cannot update or delete them. Gap `Scope` values are `RUN`, `DATASET`, `POLICY`, `LINE`, `AIRCRAFT`,
`TEAM`, `PERSON`, `JOB` and `Effect` values `BLOCKS_RUN`, `BLOCKS_EXECUTABLE`, `BLOCKS_ALL_PLANS`, `CONDITIONAL`, `INFO`
(`CK_ReadinessGap_Scope`, `CK_ReadinessGap_Effect`).

## 8. Failure behavior and reason codes

| Code | Kind | Effect |
| --- | --- | --- |
| `UNPROTECTED_CODE_REF` | precondition (live) | no run created; exit 1 |
| `SOURCE_LOCK_UNAVAILABLE` (51101), `SQL_UNAVAILABLE` | unavailable | exit 3; nothing changed |
| `IDEMPOTENCY_CONFLICT` (51102 or replay check) | invalid input | exit 2; nothing written |
| `SOURCE_TIMEZONE_POLICY_INVALID`, `STAGE_RECEIPT_MISSING`, `CUTOFF_MISMATCH`, `CAPTURE_RESUME_MISMATCH`, `MANDATORY_DATASET_FAILED`, `MANDATORY_DATASET_EMPTY`, `CENSUS_UNAVAILABLE`, `DATASET_READBACK_MISSING`, `DATASET_READBACK_INVALID`, `DATASET_FOREIGN_RUN`, `DATASET_HASH_MISMATCH`, `SOURCE_VALUE_INVALID`, `CS_GENERATION_MISMATCH`, `CENSUS_NOT_RECONCILED`, `MANDATORY_DATASET_NOT_CAPTURED`, `CS_WINDOWS_NOT_IN_RUN` | run rejection (`SourceRun.RejectReasonCode`) | REJECTED; head unchanged; exit 1 |
| `SNAPSHOT_REBUILD_MISMATCH`, `PROJECTION_READBACK_MISMATCH`, `SOURCE_HEAD_LOCK_UNAVAILABLE` (51109) | step failure after COMPLETE | run COMPLETE, not head; alert; exit 1; replay resumes |
| `SUPERSEDED`, `ALREADY_ADMITTED`, `FIXTURE_RUN_NOT_PROMOTABLE` | outcomes | exit 0 (`NOT_PROMOTED` for the fixture refusal) |
| Every code of §8 of the reference | readiness gaps | rows of `focus.ReadinessGap`; effects through dispositions |
| `RATE_FILE_COLUMN_MISSING`, `RATE_MODEL_INVALID`, `RATE_VALUE_INVALID`, `RATE_CONFLICT`, `CUSTOMER_MAP_CONFLICT`, `CUSTOMER_CODE_INVALID` | rate loader input | exit 1, nothing written |
| `CUSTOMER_CODE_NOT_MAPPED`, `UNPRICED_OPERATOR_MODEL` | rate loader result | listed; exit 2 |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_mandatory_failure_never_becomes_head` | GIVEN a head H1 and a run where `flow_budget` times out mid-capture while `part_events` is certified empty WHEN acquired THEN REJECTED `MANDATORY_DATASET_FAILED` naming `flow_budget: SOURCE_QUERY_FAILED`, `part_events` stored as `CERTIFIED_EMPTY`, head still H1, no snapshot | A05 |
| `test_certified_empty_differs_from_unavailable` | GIVEN optional `inspection_holds` certified empty in run 1 and missing receipt in run 2 THEN run 1 status `CERTIFIED_EMPTY` (no `DATASET_*` gap) and run 2 `FAILED`/`RECEIPT_MISSING` with gap `DATASET_FAILED`; IP-required jobs blocked in both, for different stated reasons | A05, A202 |
| `test_receipt_driven_statuses` | GIVEN receipts: none; `Complete = 0`; complete + `CertifiedEmpty`; complete, no rows, no cert; EVENT with `CoveredThroughUtc` ≥ cut and no visible row; SNAPSHOT rows ≠ `RowsPublished` THEN `FAILED/RECEIPT_MISSING`, `FAILED/RECEIPT_INCOMPLETE`, `CERTIFIED_EMPTY`, `EMPTY_UNCERTIFIED`, `CERTIFIED_EMPTY`, `FAILED/RECEIPT_ROWCOUNT_MISMATCH` | A202 |
| `test_batch_isolation_during_capture` | GIVEN two connections: the producer inserts batch B2 and flips `CurrentBatchId` while the capture transaction of B1 is open (SQL Server) THEN the stored dataset has exactly B1's rows and B1's receipt; the next run sees B2 | A201 |
| `test_cs_windows_same_run_and_generation` | GIVEN a `cs_windows` dataset row belonging to another run (forged `SourceRunId` in the payload) / a row whose `LOAD_ID` differs from the receipt's active load THEN `DATASET_FOREIGN_RUN` / `CS_GENERATION_MISMATCH`; editing the manifest's declared hash does not cure it (readback re-hashes the bytes) | A06 |
| `test_completion_requires_cs_windows_in_run_sql` | GIVEN a run whose Python checks are bypassed WHEN `usp_CompleteSourceRun` is called without `cs_windows` THEN 51107 and the run is rejected `CS_WINDOWS_NOT_IN_RUN` | A06, C12 |
| `test_crash_before_head_then_replay` | GIVEN a crash injected after `usp_CompleteSourceRun` and before promotion WHEN the same idempotency key is replayed THEN one COMPLETE run, one snapshot (same id), projections verified, head moved once, no duplicate dataset or gap rows | A07 |
| `test_crash_during_capture_then_replay` | GIVEN a crash after 10 datasets were stored WHEN replayed with unchanged sources THEN stored rows are reused and the run completes; WHEN replayed after a source changed THEN REJECTED `CAPTURE_RESUME_MISMATCH` and no head move | A07 |
| `test_invalid_zone_rejects_before_capture` | GIVEN `FOCUS_SOURCE_TIMEZONE_MAP_JSON={"cs_windows": "America/NewYork"}` WHEN acquired THEN the run is REJECTED `SOURCE_TIMEZONE_POLICY_INVALID` with zero `SourceDataset` rows; head unchanged | A204 |
| `test_economics_value_does_not_reject_run` | GIVEN an `econ_term` row whose `DailyRate` text is `"12,5"` in the fixture file WHEN acquired THEN the run is COMPLETE, gap `SOURCE_ROW_INVALID` names `econ_term`, ordinal and `DailyRate`; (stage 14 extends this test: only aircraft that term could price are `ECON_ROW_INVALID`) | A206 |
| `test_freshness_and_skew` | GIVEN the §6.5 example and captures spread over 31 minutes THEN `work_progress` `SOURCE_STALE` 20.00 h, `etracs_active` fresh 24.25 h, run gap `CAPTURE_SKEW` with 31.00, values stored in `SourceDataset`/`SourceRun` | C25 (freshness groundwork) |
| `test_missing_optional_dataset_shrinks_nothing` | GIVEN `rework_classification` NOT_PROBED THEN census unchanged, only open IS_REWORK jobs blocked `REWORK_CLASS_UNKNOWN`, gaps `DATASET_NOT_PROBED` + `OD-08` (live) | C46 |
| `test_gap_rows_deterministic_and_sealed` | GIVEN the same stored datasets admitted twice THEN identical `GapSeq` order and rows; after COMPLETE an INSERT into `focus.ReadinessGap` for that run fails with 51150 | C59 |
| `test_snapshot_deterministic_and_immutable` | GIVEN two admissions of the same run THEN the same `SnapshotId` and bytes; `UPDATE focus.Snapshot` fails with 51153 | A07, C60 |
| `test_projection_transaction_and_verify` | GIVEN test column providers for two tables WHEN a bulk insert fails mid-way THEN neither the snapshot nor any projection row exists; WHEN it succeeds and one row is then altered THEN `verify_projections` raises `PROJECTION_READBACK_MISMATCH` and the head does not move | A07 |
| `test_head_forward_only_and_superseded` | GIVEN head at cut T2 WHEN a COMPLETE run at T1 < T2 promotes THEN outcome `SUPERSEDED`, head unchanged; a version conflict retries once | A07 |
| `test_fixture_run_never_live_head` | GIVEN `FOCUS_MODE=live` WHEN a FIXTURE run completes THEN outcome `NOT_PROMOTED` / `FIXTURE_RUN_NOT_PROMOTABLE` | C70 |
| `test_lineage_recorded_for_validator` | GIVEN an admitted snapshot THEN it lists every dataset's `SourceDatasetId` and `ContentSha` (incl. `cs_windows`); altering a stored dataset after COMPLETE fails (51110) | A48 |
| `test_rate_loader_fixture_rows` | GIVEN the repository's rate table and customer list WHEN built THEN 26 ASSUMED `CUSTOMER_MODEL` rows with the §6.12 rates, deterministic UUIDs, byte-identical on rerun | C40 |
| `test_rates_load_stores_exact_bytes_and_replays` (sqlserver) | GIVEN the repository files WHEN `rates load --activate` runs twice THEN one revision `RTB-…` (94 rates, 63 operators, 12 customers), the second call `replayed`, `rates verify` exit 0, and the id equals the one in `sql/seed/01_airline_economic_proxy.sql` | A211 |
| `test_capture_includes_active_rate_table` (sqlserver) | GIVEN an activated revision WHEN `acquire` runs THEN datasets `econ_rate_table` (94 rows) and `econ_customer_operator` (12 rows) are stored with one `RateTableId`; with no active revision both are empty and admission marks CUSTOMER_MODEL lines `RATE_TABLE_UNAVAILABLE` | A212 |
| `test_rate_loader_unpriced_listed_never_filled` | GIVEN aircraft QR 787-10 and TK 787-10 THEN both `UNPRICED_OPERATOR_MODEL`, exit 2, no term row for either pair, no rate from 787-9 or another airline | A73 |
| `test_rate_loader_conflicts_whitespace_case` | GIVEN a duplicate BA 787-10 row with a different rate THEN `RATE_CONFLICT`, exit 1, nothing written; GIVEN `" British Airways "` in the customer list THEN it matches; GIVEN `british airways` THEN no match → that customer's aircraft `UNPRICED_OPERATOR_MODEL` | A207 |
| `test_rate_loader_column_by_name` | GIVEN the rate file with its columns reordered and an extra column THEN identical output; GIVEN the rate column missing THEN `RATE_FILE_COLUMN_MISSING` exit 1 | C40 |
| `test_fixture_acquisition_end_to_end` | GIVEN `manufacturing_demo` at 2026-10-26T10:00:00Z WHEN `acquire --mode fixture` runs twice THEN COMPLETE + PROMOTED, then replayed + ALREADY_ADMITTED with the same run and snapshot ids; census 6 lines / 19 rows reconciled | A03, A07 |

SQL-backed tests are marked `sqlserver` and run in CI job `sql-verify`; `sql/tests/20_snapshot_projection_test.sql`
runs inside `tools/verify_sql_server.sh`.

## 10. Lessons from the first build (what went wrong and what to do instead)

- **"No rows" from a failed read** admitted a run with no shortages and planned parts as available. Failures are
  `FAILED`; only certified emptiness is empty.
- **Control-station windows re-queried at solve time** (a different load from the validated one). Same-run capture,
  lineage recorded, completion refused without `cs_windows` in the run.
- **Team inference read from the previous head.** Derived datasets are computed inside the run being captured.
- **Head before projections.** Dashboards showed a new head with old or missing rows. One transaction, verify, then head.
- **162 seconds of display parts** inside the window. Bulk projection rows written once per snapshot; the web never
  loads a snapshot payload.
- **Receipts for six feeds and last-row-wins.** Every landing feed has a receipt; SNAPSHOT feeds read one batch, EVENT
  feeds the latest revision visible at the cut; conflicts are named, never resolved by row order.
- **An unparseable economics value stopped every plan.** It now marks only the aircraft it could price.
- **Two run-id formats** (DC-20) broke joins between Python and SQL. One deterministic format.
- **A rate borrowed from a neighbor.** Unpriced aircraft are listed every run until the owner supplies a row (DEC-35).

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_acquisition.py tests/unit/test_freshness.py tests/unit/test_readiness.py \
  tests/unit/test_snapshot_builder.py tests/unit/test_projections.py tests/unit/test_rate_file.py
tools/verify_sql_server.sh                                                  # includes sql/tests/20_snapshot_projection_test.sql
python -m pytest -q -m sqlserver tests/integration/test_source_run_sql.py tests/integration/test_snapshot_projection_sql.py
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z --idempotency-key gate-06
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z --idempotency-key gate-06
python -m focus.cli rates build --rates fixtures/economics/airline_economic_proxy.csv \
  --customers fixtures/economics/customer_operator_map.csv --aircraft tests/data/aircraft_with_unpriced.csv \
  --out out/econ --scenario-key AIRLINE-PROXY-2026-11 --effective-from 2026-11-11T00:00:00Z --owner fixture-owner ; echo "exit=$?"
```

Expected: tests green; the SQL verify run prints PASS for every test file; the first `acquire` prints `COMPLETE`,
`PROMOTED`, a `SNP-…` id and the gaps summary, the second prints `replayed: true`, `ALREADY_ADMITTED` and the same ids;
`rates build` writes 26 term rows, lists QR 787-10 and TK 787-10 and prints `exit=2`; `rates load --activate` stores
the table (`stored`, then `replayed` on a second call) and `rates verify` prints `match`. Save to `evidence/06/`: the
command transcript, the run manifest JSON, the gap table (code, scope, effect, count), the rejection outputs of the
A05/A06/A204 tests, the projection manifest (written and deferred tables), timings per step, the rate loader outputs and
case results A05, A06, A07, A48, A73, A201, A202, A204, A206, A207 (expected vs observed). Update
`docs/execution/STATUS.json` stage 06 to `fixture_verified` only when every item holds; live acquisition stays `not_run`
until a stage receipt from the company loader exists.

## 12. Do not

- Do not let any later stage query a source; everything comes from the snapshot of an admitted run.
- Do not treat a failure, a timeout or a missing receipt as an empty dataset.
- Do not move the head before the snapshot and its projections are committed and verified, and never backwards.
- Do not update or delete `SourceDataset`, `ReadinessGap` or `Snapshot` rows; replays reuse identical rows or reject.
- Do not fill a missing fact with a default, an average, a median, another line's value or zero.
- Do not reject a run for an optional dataset, an economics value or a single bad row; reject only per §6.3.
- Do not resolve economics terms or compute costs here (stage 14), and do not mirror term resolution in SQL (DC-05).
- Do not write `WEB_APP` from the rate loader or any FOCUS code in production.
- Do not put personal names in gap details, manifests or logs.

## 13. Hand-off to the next stage

Stages 07–14 and 16 register an `AdmissionStep` (their section of the snapshot, their dispositions and gaps) and their
projection columns with this framework, and read facts only from admitted captures in the `AdmissionContext`. Stage 07
registers the `team_inference` derived-dataset producer. Stage 14 extends `focus/economics/rate_file.py` usage, writes
the S07 projections and extends `test_economics_value_does_not_reject_run`. Stage 18 re-derives facts from the snapshot
and checks lineage (`SourceDatasetId`, `ContentSha`, same-run `cs_windows`, freshness and skew gaps). Stage 20 runs
`acquire_admit` as pipeline step 1 with the pipeline key as idempotency key and reports the run's gaps largest first.
