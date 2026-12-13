# SQL Server schema guide

> Hand-written. The table-by-table data dictionary is generated: start at [`INDEX.md`](INDEX.md). The single authority
> for every table is `schema/focus_schema.yaml` + `schema/tables/*.yaml`; `tools/schema_tool.py generate` writes
> `sql/ddl/*.sql`, the dictionary pages and `schema/object_allowlist.json`. Hand-written programmability lives in
> `sql/programmability/`. `tools/verify_sql_server.sh` installs everything on a fresh SQL Server 2022 database and runs
> `sql/tests/`. Every change to the schema is re-verified on the real engine before it is committed.

## 1. Why the schema is built this way (lessons from the first build)

The first build wrote ten migration files, a schema ledger and a Python allowlist by hand and **never executed the
migrations on a server**. A later review found, among others: the allowlist named tables no migration created and
missed 29 that existed; ids were `uniqueidentifier` columns while the code used digest strings; two tables had no
writer role; no role could mark outbox events delivered; a trigger blocked the owner-approved evidence purge; two
triggers threw the same error number; sixteen runtime collections had no table at all; and migration 001 used the
reserved word `RowCount` unquoted, so it would have failed on its first install. This rebuild therefore has **one
authority, generated artifacts, and engine verification in CI** (requirement C59).

## 2. Schemas and ownership

| Schema | Owner | FOCUS may | Notes |
| --- | --- | --- | --- |
| `WEB_APP` | Company data feeds | SELECT through explicit, allowlisted projections only | 28 verified source tables. Never created, altered, truncated or written by FOCUS in production; `sql/ddl/01_source_web_app.sql` builds a replica for test databases only. |
| `IE787` | HR | SELECT documented columns only (optional reference) | Never proof of attendance; private HR fields are never extracted. |
| `focus_stage` | Company producers (landing) | SELECT (source and evaluator workers) | Supplemental feeds FOCUS needs. Each feed has a receipt row; empty without a receipt = unknown. |
| `focus` | FOCUS | per role (§5) | Control, source runs, snapshots, plans, publication, commitments, observations, performance, analytics. |
| `gridiron` | FOCUS (Gridiron) | per role (§5) | Derived only from canonical FOCUS facts. |

If a DBA cannot create schemas, the documented fallback is one schema (`WEB_APP`) with prefixes: `focus.X` →
`WEB_APP.FOCUS_FN_X`, `focus_stage.X` → `WEB_APP.FOCUS_STG_X`, `gridiron.X` → `WEB_APP.FOCUS_GR_X`. The application's SQL
layer resolves every object name through `schema/object_allowlist.json` plus one placement setting
(`FOCUS_SQL_PLACEMENT=schemas|webapp_prefix`), so the fallback changes no code.

## 3. Conventions (enforced by `tools/schema_tool.py check`)

- **Identifiers.** FOCUS ids are deterministic `PREFIX-<64 lowercase hex>` in `varchar(80)`: SHA-256 of the canonical
  identity tuple (or of the canonical payload for immutable artifacts). Replays produce the same ids.
- **Native keys** (SOI, line, BEMS id, cert code) are stored exactly as the source wrote them, in columns named for the
  meaning (`Soi`, `LineNumber`, `BemsId`, `CertCode`). No implicit normalization in joins.
- **Time.** `datetime2(6)` UTC in columns ending `Utc`; half-open intervals `[StartUtc, EndUtc)`; `date` columns end
  `Date`/`Day`. `float`/`real`/`datetime` are rejected in FOCUS-owned tables.
- **Money and exact quantities.** Authority is in canonical payloads (integer cents or `{num, den}` rationals). Decimal
  columns ending `Display` are projections for filtering/reporting; nothing reads authority from them.
- **Payloads.** Canonical UTF-8 JSON (sorted keys, compact separators, no NaN/Infinity, decimals as strings).
  `ContentSha` = SHA-256 of the uncompressed canonical bytes. Large payloads: `PayloadGzip` (gzip, compatible with
  T-SQL `DECOMPRESS`). Readback always decompresses and re-hashes.
- **Names.** Lowercase schemas; PascalCase tables and columns; no T-SQL reserved keywords; constraint/index names
  globally unique: `PK_<schema>_<Table>`, `UX_…`, `FK_…`, `CK_…`, `IX_…`, `DF_<schema>_<Table>_<Column>`.
- **Programmability names.** Procedures `<schema>.usp_<Verb><Noun>`; views `<schema>.v<Noun>`; triggers
  `TR_<Table>_<Purpose>`; roles `focus_<role>`.
- **Descriptions.** Every table and column carries `MS_Description` extended properties generated from the YAML, so
  the catalog documents itself.

## 4. Id prefixes (registry)

| Prefix | Entity | Prefix | Entity | Prefix | Entity |
| --- | --- | --- | --- | --- | --- |
| `POL` | policy revision | `CND` | candidate plan | `EVT` | event |
| `WRK` | worker run | `VAL` | validation receipt | `AIV` | actual interval |
| `PIP` | pipeline run | `STG` | plan stage | `DEF` | defect evidence |
| `RET` | retention run | `PLN` | published plan | `AMD` | goal amendment |
| `RUN` | source run | `GOAL` | frozen goal | `CLM` | disruption claim |
| `DS` | source dataset | `UNIT` | earning unit | `DEC` | excusal decision |
| `DSC` | discovery run | `ASG` | plan assignment | `SQV` | sequence violation |
| `SNP` | snapshot | `SIG` | plan signature (tie-break) | `OBR` | observation run |
| `JOB` | job transport id | `EVL` | evaluation | `SCN` | scenario |
| `PHS` | phase transport id | `REC` | recognition event | `XPL` | explanation |
| `PER` | person transport id | `BDG` | badge award | `DCK` | dispatch check |
| `POOL` | pool key | `RPR` | repair request | `IER` | IE review |
| `EDG` | snapshot edge (prompt 11) | `REL` | release milestone (prompt 11) | `DUR` | duration statistic (prompt 09) |
| `BND` | requirement bundle (prompt 08) | `CRT` | certification (prompt 08) | `HLD` | person holding (prompt 08) |
| `AVL` | availability record (prompt 07) | `RTB` | owner rate-table revision (prompt 06) | | |

Gridiron prefixes are registered in `docs/reference/12_GRIDIRON.md` and must not collide with these.

## 5. Roles (least privilege)

| Role | Purpose | May | Must never |
| --- | --- | --- | --- |
| `focus_app_reader` | Web application reads | SELECT read models, views, heads, receipts | write anything; stage, sign or accept |
| `focus_app_command` | Web command endpoints | INSERT `focus.WorkerRun`; UPDATE `CancelRequestedAtUtc` | run schedulers, stage, sign |
| `focus_source_worker` | Acquisition and admission | EXECUTE source-run procedures, INSERT datasets, gaps, snapshots, snapshot projections, SELECT `WEB_APP`/`focus_stage` and only `ScopeKey`, `Purpose`, `PlanId` on `focus.PlanHead` for incumbent references | stage, sign, accept, evaluate |
| `focus_pipeline_worker` | Orchestration and app compute steps | INSERT/UPDATE `focus.PipelineRun`, `PipelineStep`, `WorkerRun`, `Scenario`; INSERT `CandidatePlan`, `Outbox`, `DispatchCheck`, `RepairRequest`, `AdditionProposal`, `Explanation`; EXECUTE `usp_RecordValidation` (non-READBACK) and `usp_InsertScenarioSnapshot` (SCENARIO namespace only) | stage, sign, accept, create LIVE snapshots |
| `focus_stager` | Private stage and readback | EXECUTE `usp_StagePlan`, `usp_ReadPlanStage`, `usp_RecordValidation` and SELECT `focus.vIncumbentAtHead` for the READBACK commitment check | sign or accept, select `focus.PlanHead` or `focus.PublishedPlan` directly |
| `focus_signer` | Signed acceptance and the plan read model | EXECUTE `usp_AcceptPlan`, `usp_FinalizePlanAcceptance`, `usp_RecordDeliveryObservation`, `usp_RecordDeliveryReceipt`; INSERT the plan read model, manifest, commitment results, twin cells | acquire sources, stage, evaluate |
| `focus_evaluator` | Observations and scoring | EXECUTE observation and evaluation procedures to record observations and performance. INSERT job names, recognition events, badges, twin builds and cells, outbox events and the twin build command on `focus.WorkerRun` | stage, sign, accept |
| `focus_observation_producer` | Company producers | INSERT into `focus_stage` landing tables and receipts | read FOCUS tables |
| `focus_outbox_dispatcher` | Event delivery | SELECT `focus.Outbox`; UPDATE (`DeliveredAtUtc`, `DeliveredBy`) only | anything else |
| `focus_retention` | Retention jobs | EXECUTE purge procedures and the control procedures for its own step | ad-hoc DELETE |
| `focus_gridiron_worker` | Weekly Gridiron worker | SELECT canonical read views. INSERT league tables except Franchise and RosterEntry. UPDATE WeekRun, StandingRow and the set-once columns League.RetiredAtUtc, Season.ClosedAtUtc and Player.RetiredAtUtc. Change franchises, week state and roster entries through procedures. EXECUTE pipeline procedures for its own steps and runs. | hold a write grant on any `focus` table |
| `focus_rate_loader` | Owner rate-table loads (operator action under an owner decision) | EXECUTE `usp_LoadEconomicRateTable`, `usp_ActivateEconomicRateTable`; SELECT the rate-table tables and views | anything else (no direct INSERT/UPDATE) |

The source, app compute, staging, signing, evaluation, retention and Gridiron workers have EXECUTE on the six
pipeline-control procedures for their own steps and commands. Claiming, completing or failing a step or command
requires the matching SQL role. A terminal step failure also blocks pending steps with a direct or indirect hard
dependency, even across roles. The signer can read persisted projection rows to reconcile retries. Only the staging
role executes the private stage readback. See `schema/roles.yaml` for exact object and column permissions.

The installer is a DBA principal; no script grants DDL. The app login is never a member of any role except
`focus_app_reader` and `focus_app_command`. Grants are generated from one matrix and tested positively and negatively
on the engine (A89, A98).

## 6. Error-number ranges (`THROW` numbers are unique)

| Range | Domain | Range | Domain |
| --- | --- | --- | --- |
| 51000–51049 | control, pipeline, outbox (51010 outbox append-only) | 51500–51599 | observations, claims, decisions, amendments |
| 51050–51099 | migrations and generated control lifecycle triggers | 51600–51699 | publication (51610 stage idempotency conflict, 51611 stage sha mismatch, 51620 publish lock, 51621 no staged bytes, 51622 no clean readback, 51623 head moved, 51624 finalization lock) |
| 51100–51199 | source runs and snapshots (51110 dataset sealed; 51130–51149 the owner rate table) | 51700–51799 | (reserved) |
| 51200–51299 | workforce, pools, eligibility | 51800–51899 | evaluation and recognition (51821 evidence guard) |
| 51300–51399 | durations and statistics | 51900–51999 | retention |
| 51400–51499 | commitments | 52000–52099 | Gridiron |

## 7. Lifecycle classes (YAML `lifecycle`)

| Lifecycle | Enforcement |
| --- | --- |
| `append_only` | Trigger rejects UPDATE/DELETE (retention exceptions only through a purge procedure that sets `SESSION_CONTEXT('focus_retention')`). |
| `sealed_with_run` | Trigger rejects INSERT/UPDATE/DELETE when the owning source run is not `CAPTURING`. |
| `immutable` | Written once in one transaction; trigger rejects UPDATE/DELETE. |
| `versioned_head` | One row per key; UPDATE only through a procedure with an expected `Version` under `sp_getapplock`. |
| `mutable_projection` | Rebuilt from immutable records; may be updated or purged by retention; verified by a hash manifest. |
| `lease_state` | Status/lease updates by optimistic version; CHECK constraints keep lease columns consistent. |
| `producer_refreshed` | Source/landing tables owned by producers. |

## 8. Programmability layout (`sql/programmability/`, applied in file order after `sql/ddl/`)

| File | Contents |
| --- | --- |
| `01_append_only_triggers.sql` | **Generated** immutability and sealed-run triggers for every table whose lifecycle requires them |
| `02_source_runs.sql` | `focus.usp_BeginSourceRun`, `usp_CompleteSourceRun`, `usp_RejectSourceRun`, `usp_PromoteSourceHead`, `vSourceHead` |
| `03_publication.sql` | `ufn_Base64ToBinary`, `ufn_Sha256Hex`, `usp_RecordValidation`, `usp_StagePlan`, `usp_ReadPlanStage`, `usp_AcceptPlan` (no head move), `usp_FinalizePlanAcceptance` (read model = manifest, head LAST), `vCurrentPlan`, `vIncumbentAtHead` |
| `04_commitments.sql` | `usp_RecordDeliveryObservation`, `usp_RecordDeliveryReceipt`, `vDeliveryCommitmentState` |
| `05_observations.sql` | `usp_RecordAmendment` and observation helpers |
| `06_evaluation.sql` | `usp_AppendEvaluation`, `usp_UpsertTeamShiftPerformance`, `vCurrentEvaluation`, `vTeamXp` |
| `07_workforce_eligibility.sql` | Team-inference procedure, eligibility views (`vEligiblePersonJob`, `vEligiblePersonJobShift`) |
| `08_gridiron.sql` | Gridiron canonical-input views and weekly procedures |
| `09_retention.sql` | `usp_PurgePlanReadModel`, `usp_PurgeSnapshotProjections`, `usp_PurgeEvaluationEvidence` (90 days, only with job records), `usp_PurgeTwinCells` — each writes a `focus.RetentionRun` |
| `10_analytics.sql` | `usp_InsertScenarioSnapshot` (the only way the compute role creates a snapshot, SCENARIO namespace only) |
| `11_durations.sql` | `vDurationStatisticSql` and `usp_CheckDurationParity` — SQL Server recomputes the duration statistics from admitted episodes (PERCENTILE_CONT) and reports drift (A221) |
| `12_economics.sql` | The owner's airline rate table in SQL Server: `usp_LoadEconomicRateTable` (exact file bytes hashed, rows validated, immutable revision), `usp_ActivateEconomicRateTable` (forward-only head + history), views `vActiveEconomicRate`, `vActiveCustomerOperator`, `vActiveCustomerModelRate` (A211, A212) |
| `13_pipeline_control.sql` | `usp_EnsurePipelineRun`, `usp_ClaimPipelineStep`, `usp_CompletePipelineStep`, `usp_FailPipelineStep`, `usp_ClaimWorkerRun` and `usp_FinishWorkerRun` |
| `90_roles_and_grants.sql` | Generated from `schema/roles.yaml` (column-level SELECT for the app reader excludes payload columns; coverage-checked) |

The pipeline procedures serialize runs within one scope. A running pipeline keeps its scope while any step
is pending or running, including forecast work after an executable failure. Each completed step emits a deduplicated
outbox event in the same transaction as its receipt. A finalized plan adds a separate `plan.accepted` event.
`usp_CompletePipelineStep` also supports a scoped event read, reconciliation from committed receipts and a status
update conditional on the sum of step versions. Status updates cannot change leases, step results or plan references.
A failure of `retention` or `gridiron_week` remains visible in that step's receipt and permits the pipeline to
complete if all required steps succeed. Only the retention procedures write `focus.RetentionRun` receipts.

`sql/tests/*.sql` run after installation and print one `PASS` line per proved rule; any failure stops the verification.
Each file runs against a **fresh restore of the installed database** (the runner backs the database up once after
installation), so no test can lean on another's rows by accident; a test that builds on another declares it with a
header line `-- requires: <file> …` and the runner replays exactly those files first.

| Test | Proves |
| --- | --- |
| `01_source_runs_test.sql` | Source-run begin/replay/idempotency, mandatory datasets and same-run `cs_windows`, sealing, forward-only head (A05–A07) |
| `02_publication_test.sql` | FINAL+DETACHED before stage, clean READBACK before accept, read model before finalize, head last, immutability, TEST- keys never accept LIVE (A48, A51, A52) |
| `03_commitments_outbox_test.sql` | Delivery observations atomic and replay-safe, receipts need every observation, append-only outbox (A49, A50) |
| `04_grants_test.sql` | Least privilege executed as each role: reader, command, stager, signer (no snapshot payload bytes), dispatcher, positive EXECUTE per role (A89, A98) |
| `05_snapshot_work_test.sql` | S05 constraints: census reconciliation, reasons, crew sizes, phase shapes, calendar decisions, milestone floors, duration statistics |
| `06_snapshot_work_milestones_test.sql` | S05 native keys (NULLs collide), duplicate-key jobs, REVOKED/UNKNOWN milestones, CS744 due on a GAP fact (DC-04, DC-10, DC-14) |
| `07_eligibility_test.sql` | SQL team inference and the certs-to-jobs / certs-to-people / eligible-people views; individual superset only, no borrowing (A08–A14, A34) |
| `08_landing_economics_test.sql` | Producer receipts, landing event revisions, S07 economics status/due/zero/unknown/summary rules |
| `09_observations_scoring_test.sql` | Amendments, claims, decisions, observation runs and heads, job-record arithmetic, evaluation heads, recognition dedupe/reversal (A121–A127) |
| `10_gridiron_test.sql` | Gridiron schema, procedures and lifecycle triggers |
| `11_duration_parity_test.sql` | The SQL recomputation of duration statistics matches stored statistics; a wrong percentile and a missing group are reported (A221) |
| `12_economics_rate_table_test.sql` | The seeded owner rate table (94 rates, 63 operators) is stored byte for byte with exact rates per airline and minor model; load/activation guards; immutability; only the rate loader writes (A211) |
| `13_retention_test.sql` | Role checks, preview, replay, replacement grace, current heads, recent plans, deletion order and twin counts |

## 9. Installing

```bash
python tools/schema_tool.py generate --check      # generated files are current
python tools/economics_seed.py --check            # the owner rate-table seed matches fixtures/economics/
SQLCMD="sqlcmd" FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh   # disposable SQL Server 2022 only
```

The verification run applies, in order: `sql/ddl/`, `sql/programmability/`, then `sql/seed/` (reference data generated
from repository files and loaded through the production procedures — today the owner's airline rate table, 94 rates),
backs the database up, and runs each `sql/tests/` file on a fresh restore. Production loads the rate table with
`python -m focus.cli rates load … --activate` under `focus_rate_loader` instead of the seed.

Production installation goes through the application's migration runner (`python -m focus.cli migrate --dry-run`, then
`--apply` by an installer principal with the reviewed manifest SHA-256), one transaction per version under
`sp_getapplock('FOCUS_MIGRATIONS')`, checksum ledger in `focus.SchemaVersion`. Never on application import.
