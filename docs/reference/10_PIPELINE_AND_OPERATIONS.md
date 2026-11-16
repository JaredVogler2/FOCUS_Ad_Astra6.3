# 10 — Pre-shift pipeline and operations

> **Normative.** The pipelines, their steps and roles, the 20-minute window, the status report, the worker model, the CLI,
> CI/CD, deployment, monitoring, backup/rollback, retention and runbooks. Architecture: [02](02_ARCHITECTURE.md). Policy
> keys: [03](03_POLICY_REGISTRY.md). Tables: [`docs/sql/03_focus_control.md`](../sql/03_focus_control.md) (`PipelineRun`,
> `PipelineStep`, `WorkerRun`, `Outbox`, `RetentionRun`).

## 1. The owner's requirements

| Decision | Words / rule |
| --- | --- |
| D-28 (2026-11-10) | "The scheduling is for production prior to each shift to set the plan. The data gathering and scheduling and dashboard should be ready to go within 20 minutes." Policy `pipeline.pre_shift_budget_minutes = 20`. |
| D-26 (2026-11-02) | Each shift is scored against the plan finalized (published, head moved; `focus.PlanHeadHistory.FinalizedAtUtc`) at or before it starts; a plan finalized after the start is a proposal for that shift. Data retrieval and scheduling run in the last 15–20 minutes of the previous shift; work finished after the cut is captured after the fact (`DONE_BEFORE_SHIFT`). |
| D-22 (2026-11-01) | The executable plan is published first and the forecast follows on the same snapshot; pipelines repair the accepted plan between daily full solves, gated by FINAL validation, falling back to a full solve. |
| D-30 (2026-11-10) | Every run reports what kept it from optimizing cost: `objective`, `readiness_gaps`, `criticality`, `window`. |

## 2. The plan pipeline (three times a day)

### 2.1 Schedule

| Target shift | Starts (local) | Data cut (cron, America/New_York) | Mode in `auto` | Evaluate pipeline (credit deadline + 5 min) |
| --- | --- | --- | --- | --- |
| S1 | 06:00 | 05:40 (`40 5 * * *`) | full solve (`planning.full_solve_shifts = [1]`) | 15:35 (`35 15 * * *`) |
| S2 | 14:30 | 14:10 (`10 14 * * *`) | repair | 00:05 (`5 0 * * *`) |
| S3 | 23:00 | 22:40 (`40 22 * * *`) | repair | 07:05 (`5 7 * * *`) |

The schedule's timezone is America/New_York so DST moves the crons with the shifts. A run plans the shift containing
`cut + planning.cutoff_lead_minutes` (60; stage 17's `target_shift`). `auto` runs a full solve when the target shift is in
`planning.full_solve_shifts`, when no accepted incumbent exists (`REPAIR_NO_INCUMBENT`), or when the incumbent's cut is older
than `planning.repair_max_incumbent_age_hours` (12); otherwise it repairs. A failed or invalid repair falls back to a full
solve (`REPAIR_INVALID`). One pipeline per scope runs at a time (`resource_group: focus-<scope>`; `sp_getapplock` on the
pipeline scope).

### 2.2 Steps

Step names are stable (they are rows of `focus.PipelineStep`). **Needs** = steps that must be `completed` with the outputs
`InputSha` names. **After** = steps that must be terminal (completed, failed or blocked) first — ordering without a success
dependency.

| # | Step | Role | Needs | After | Inputs → outputs | Idempotency | Failure behavior |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 0 | `stage_sources` (company loader, outside FOCUS) | producer | — | — | Official systems → `WEB_APP`/`focus_stage` tables published atomically as of one instant; stage receipt (per dataset: target, rows, min/max row clock, extraction instant, status, duration, mapping version) | Loader-owned | Exit 1 (required dataset failed, nothing published) blocks step 1; exit 2 (optional failed) proceeds with gaps; exit 3 = loader not configured (`STAGE_COMMAND_MISSING`) |
| 1 | `acquire_admit` | source | — | stage_sources | Stage receipt + sources → `SourceRun` (cut = receipt's extraction instant), `SourceDataset`s, `ReadinessGap`s, team inference, duration statistics, `Snapshot` + projections, `SourceHead` | `SourceRun` key `(ScopeKey, IdempotencyKey = pipeline key)`; replay returns the same run | A failed mandatory dataset, schema drift, CS run mismatch or `CUTOFF_MISMATCH` rejects the run; the head never moves; every later step is BLOCKED |
| 2 | `schedule_executable` | app | 1 | — | Snapshot + incumbent → `CandidatePlan` (EXECUTABLE) with receipt (objective status, criticality, search split, stop reason) | Candidate id = hash of payload; replay of the same step recomputes the same candidate | Exceptions FAIL the step (retried up to 3 attempts); an infeasible plan is still a candidate with dispositions |
| 3 | `validate_executable` | app | 2 | — | Candidate + snapshot → FINAL `ValidationReceipt` | Validation id from (candidate, kind, content, validator version) | Invalid → `EXECUTABLE_INVALID`: nothing staged; steps 4–6 BLOCKED; forecast still runs |
| 4 | `stage_readback_executable` | stager | 3 | — | Exact canonical bytes → `PlanStage`; byte-exact readback; READBACK `ValidationReceipt` | Stage `(ScopeKey, IdempotencyKey)`; identical bytes replay; different bytes → 51610 | Readback mismatch or invalid READBACK → `STAGE_REJECTED`; head untouched |
| 5 | `sign_accept_executable` | signer | 4 | — | Verify stage hash + clean READBACK receipt (no snapshot payload load) → sign + verify (`FOCUS_PLAN_V1`) → (a) `usp_AcceptPlan`: `PublishedPlan` + `FrozenGoal`/`GoalUnit`, **no head move** → (b) bulk insert read model (`PlanAssignment`, `PlanCrewMember`, `PlanDuty`, `PlanJobDisposition`, `PlanAircraftOutcome`) + `CommitmentResult` + signed `PlanProjectionManifest` → (c) `usp_FinalizePlanAcceptance`: stored row counts = manifest, then `PlanHead` LAST (expected version, forward only) | Plan id deterministic; (a) replay commits nothing new (51608 if the id is reused with other bytes); (b) inserts only rows missing for that manifest; (c) replay returns the current version | 51621/51622/51609/51612/51613 → `ACCEPTANCE_REFUSED`; 51616/51617 → `READ_MODEL_MISMATCH` (head not moved; retry re-inserts); 51623 → `HEAD_MOVED`, 51618 → `HEAD_NOT_FORWARD`, 51620 → `PUBLICATION_LOCK_UNAVAILABLE` (transient); previous head stays current until (c); **the 20-minute window ends at the (c) commit** |
| 6 | `project_executable` | app | 5 | — | Re-hash the stored read-model rows and compare with `PublishedPlan.ProjectionManifestSha` (finalize checked counts; this checks content) → enqueue one `twin_build` `WorkerRun` (evaluator worker, stage 29) | Manifest-addressed; twin run id from (plan, manifest) | Mismatch → `READ_MODEL_MISMATCH` alert; dashboards show the plan as `DISPLAY_NOT_VERIFIED` until `project --plan ID --rebuild` (signer) restores rows that hash to the signed manifest |
| 7 | `schedule_forecast` | app | 1 | 5 | Snapshot + incumbent → FORECAST candidate (conditional facts labeled), budget `optimizer.budget_seconds_by_purpose["FORECAST"]` | as step 2 | as step 2 |
| 8 | `validate_forecast` | app | 7 | — | FINAL receipt | as step 3 | Invalid → nothing staged for the forecast; dates/costs keep the previous accepted forecast (labeled stale) |
| 9 | `stage_readback_forecast` | stager | 8 | — | as step 4 | as step 4 | as step 4 |
| 10 | `sign_accept_forecast` | signer | 9 | — | as step 5 (no goals: 51613 refuses goals on a non-EXECUTABLE plan), then — for the purpose in `forecast.delivery_commitment_purpose` (FORECAST, OD-14) — `usp_RecordDeliveryObservation` per aircraft and one `usp_RecordDeliveryReceipt` | as step 5; observations keyed by (scope, line, accepted plan): replay = no-op; version conflict THROW 51420 → re-read and re-derive (≤ 3 attempts) | as step 5; a crash between observations is reconciled against `DeliveryReceipt` |
| 11 | `project_forecast` | app | 10 | — | as step 6 | as step 6 | as step 6 |
| 12 | `retention` | retention | — | 11 | Purge plans per policy (`retention.*`) | Retention run id | Non-blocking (`allow_failure`); `RETENTION_BUSY` deletes nothing |

The **evaluate pipeline** (separate part, `FOCUS_PIPELINE_PART=evaluate`):

| # | Step | Role | Needs | Inputs → outputs | Failure behavior |
| ---: | --- | --- | --- | --- | --- |
| E0 | `stage_observations` (loader) | producer | — | Observation landing tables + `focus_stage` producer receipts (8 feeds) | As step 0 |
| E1 | `collect_observations` | evaluator | — | Landing feeds → `ObservationRun`, `ObservationFeedReceipt`s, `Event`, `ActualInterval`, claims, decisions, amendments, `SequenceViolation`, quarantine | A feed without a certifying receipt is `EMPTY_UNCERTIFIED`/`NOT_PROBED`; affected evaluations are `unknown` (honest, exit 0) |
| E2 | `evaluate` | evaluator | E1 | Every team-shift whose credit window closed → `Evaluation` revision (only when evidence changed), `TeamShiftPerformance`, `JobOutcome`, recognition | Store unavailable → exit 3 (unavailable); UNKNOWN results are a valid outcome (exit 0, counted in the receipt) |
| E3 | `gridiron_week` | gridiron | E2 | When the ISO week's last credit deadline has passed: evidence receipts, ratings, games, standings ([12](12_GRIDIRON.md)) | Reconciliation failure withholds the affected cards (`RECONCILIATION_FAILED`); never blocks E1/E2 |

### 2.3 Mechanics (all steps)

- **Durable state.** `focus.PipelineRun` (one per pipeline key) and `focus.PipelineStep` (one per step) are the only state; a step
  runs only when its needs are completed and its `InputSha` (SHA-256 of the canonical `{need: OutputSha}`) matches.
- **Leases.** A worker claims a step by optimistic `Version` update with `LeaseOwner` and `LeaseUntilUtc = now +
  pipeline.lease_seconds` (900). An expired lease may be taken over; the new owner first reconciles from durable receipts
  (stage, acceptance, source run) and re-runs only idempotent work.
- **Attempts.** At most `pipeline.step_max_attempts` (3); then `EXHAUSTED` — a new pipeline key is needed.
- **Outbox.** Exactly one `focus.Outbox` event per completed step in the same transaction (`DedupeKey =
  pipeline:<PipelineId>:<Step>`), re-emitted idempotently after a crash. Consumers dedupe by `DedupeKey`.
- **CLI result.** `status = error` if any step FAILED/EXHAUSTED/ROLE_MISMATCH; `status = blocked` (exit 1) if the role only
  waited (BLOCKED/LEASED/CONTENDED/LEASE_LOST) without progress — CI must never show a green signer job that signed nothing;
  else `ok`.
- **Code provenance.** A live pipeline runs only code from a protected ref (`PipelineRun.CodeRef`); `acquire_admit` refuses any
  other (`UNPROTECTED_CODE_REF`). Full test suites run on merge, not inside the window (D-28); `FOCUS_LIVE_VERIFY=full` restores
  them in every live run.

## 3. The 20-minute window

**Definition (resolves the first build's conflict C1).** The window starts at the **data cut** = `focus.SourceRun.CutoffUtc`,
which in live mode **equals the staging loader's extraction instant** (the stage receipt's as-of; the pipeline passes it to
`acquire`, and acquisition refuses a mismatch with `CUTOFF_MISMATCH`). The window ends when the executable plan's
**`usp_FinalizePlanAcceptance` commits** — `usp_AcceptPlan` has written the plan and frozen goals, the read model equals its
signed manifest, and `PlanHead` moved last (`pipeline.window_end = EXECUTABLE_FINALIZE_COMMIT`). Only then is the plan
visible to the floor; until then the previous head is current. Therefore staging at the cut counts; preloads of slow-changing
data before the cut do not; the forecast, the `project_*` steps, the twin build and the evaluate pipeline are outside the
window.

**Ready instant.** `plan_and_dashboard_ready_utc` is the `@NowUtc` the signer passed to the finalize call that moved the head
(recorded in the step receipt as `finalized_at_utc`; on a recovery replay that finds the head already at this plan, the handler
records `PlanHead.UpdatedAtUtc`). `PublishedPlan.AcceptedAtUtc` stamps step (a) and is earlier; it is never the window end.

**Status fields** (`window` in the pipeline status and on `focus.PipelineRun`): `budget_minutes`, `data_cut_utc`,
`plan_and_dashboard_ready_utc`, `minutes` (one decimal), `within_budget`, `target_shift_id`, `target_shift_start_utc`, `late`
(`ready > target shift start` — a plan ready exactly at the start is still the plan of record, D-26; persisted as
`PipelineRun.AcceptedAfterShiftStart`), `step_seconds` (every window step incl. `stage_sources` from its receipt),
`over_step_budget` (steps above `pipeline.step_budget_seconds`), `pipeline_overhead_seconds` (cut → `acquire_admit` start),
`note`.

**Budget at 50 aircraft (targets to measure; policy `pipeline.step_budget_seconds`):**

| Step | Target | First-build evidence (synthetic, 4 vCPU/16 GB) |
| --- | ---: | --- |
| `stage_sources` (cut → published) | ≤ 180 s | not measured (company loader) |
| `acquire_admit` | ≤ 240 s | admission 69–102 s; the first build's snapshot display parts added 162 s (replaced by bulk projections) |
| `schedule_executable` (load + first pass + search) | ≤ 420 s | lean load 121 s; executable first pass median 143 s; repair decode 59 s end-to-end |
| `validate_executable` | ≤ 60 s | 17–24 s (plan path) to 45 s (full fleet) |
| `stage_readback_executable` | ≤ 120 s | not measured; must load only the validation input |
| `sign_accept_executable` (sign + accept + read-model bulk insert + finalize) | ≤ 60 s | first build's signer reloaded the snapshot (~2 min) — removed; display parts replaced by bulk rows |
| Margin | ≥ 120 s | — |
| **Total** | **≤ 20 min** | first build ≈ 6.5–8 min excluding staging, stage and sign |

Alerts: window `minutes > 15` warns; `> 20` or `late = true` pages the operator; no executable finalize by
`target_shift_start − pipeline.late_risk_alert_minutes_before_shift` (5 min) emits outbox topic `pipeline.late_risk`.

**Late plans (D-26).** A plan accepted after its shift started is only a proposal for that shift; the previous plan stays the
shift's plan of record (if none covers the day, the late plan stands in). The first build's calibration showed late plans
doubled the 95th-percentile shortfall (6% → 13%), so lateness is an operational defect, not a scoring detail.

## 4. The status report (every run, C44)

`python -m focus.cli pipeline --key K --status` (and `GET /api/v1/pipeline-runs/{pipeline_id}` for operators) returns:

| Field | Content |
| --- | --- |
| `pipeline_id`, `scope`, `key`, `version`, `state` | Identity and `completed | failed | in_progress | blocked` |
| `steps[]` | `{name, role, status, attempts, owner, lease_until, output_sha, error, started_utc, finished_utc, duration_ms}` |
| `window` | §3 |
| `readiness_gaps` | `{gap_code: count}` from the admitted run, largest first (incl. open-decision gaps by id, `CALENDAR_ENDS_BEFORE_DUE`, `CALENDAR_NO_DAYS_LEFT`, `SOURCE_TIMEZONE_POLICY_MISSING`, `CS_WINDOW_GAP`, `IP_HOLD_UNKNOWN_LOCATION`, `REQUIREMENTS_UNKNOWN`, `DURATION_UNAVAILABLE`, `REMAINING_UNKNOWN`, unpriced aircraft) |
| `objective` | `{EXECUTABLE: …, FORECAST: …}` — `cost_steering`, `message`, counts and line lists exactly as [05 §9](05_ECONOMIC_OBJECTIVE.md) |
| `criticality` | `{EXECUTABLE: …, FORECAST: …}` — counts by state, highest cost per day, per-line state and weight ([05 §8](05_ECONOMIC_OBJECTIVE.md)); read the forecast's |
| `search` | Per purpose (stage 15/17 receipt fields): `mode_ran` (FULL_SOLVE/REPAIR) and `mode_reason`, `first_pass_ms`, `search_ms`, `search_share`, `moves`, `accepted_moves`, `stop_reason` (MOVE_LIMIT, DEADLINE, NO_IMPROVING_MOVE, CANCELLED, SOLVER_STATUS, REPAIR), `repeatable`, `flags` (`FIRST_PASS_OVER_BUDGET`) |
| `outbox[]` | `{step, output_sha, completed_utc}` |

The same report is persisted (`PipelineRun.StatusReport`) and summarized in the operator dashboard. A run that publishes
while `cost_steering = none` on the forecast has not optimized cost; the report says so in one sentence.

## 5. Workers and commands

Commands from the web never compute; they enqueue a durable `focus.WorkerRun` and return 202.

| Kind | Role / process | Handler | Budget |
| --- | --- | --- | --- |
| `schedule` (ad-hoc candidate, never published) | app worker | `focus.engine.max.optimizer.orchestrator:worker_schedule` | ≤ `api.command_budget_max_seconds` (refuse above, 422 `BUDGET_TOO_LARGE`) |
| `scenario` | app worker | `focus.analytics.scenarios:worker_scenario` — its snapshot is created only through `focus.usp_InsertScenarioSnapshot` (SCENARIO namespace, copied from an immutable base; `focus_pipeline_worker` has no INSERT on `focus.Snapshot`); SCENARIO candidates are never staged | same |
| `twin_build` | evaluator worker | `focus.analytics.twin:worker_twin_build` (enqueued by `project_*` and after `evaluate`) | minutes |
| `explanation` | app worker | `focus.explanations.pipeline:worker_explanation` | provider timeouts |
| `dispatch_check` | app worker | `focus.publication.dispatch:worker_dispatch_check` | seconds |
| `amendment`, `ie_review`, `disruption_claim`, `excusal_decision`, `reported_observation` | evaluator worker | `focus.performance.*` handlers | seconds |
| `rebuild_projection` | signer | `focus.publication.projections:worker_rebuild` | — |
| `gridiron_rebuild_week` | gridiron worker | `focus.gridiron.worker:worker_rebuild_week` | — |

Run statuses `queued → running → completed | failed | cancelled`; lease and attempts as pipeline steps; durable cooperative
cancel through `CancelRequestedAtUtc`. `FOCUS_INPROCESS_WORKER=true` (fixture only) runs only kinds that read no snapshot.

## 6. CLI catalog — `python -m focus.cli <command>`

Every command prints one JSON object `{"schema_version": 1, "command": …, "status": …, …}` (sorted keys). Exit codes:
**0** ok/completed/served (including honest `unknown` evaluation outcomes); **1** error, blocked or busy; **2** invalid input or
invalid result (e.g. a plan that fails validation); **3** unavailable (missing store, credentials or feed). Handlers import lazily
(`import focus.cli` has no side effects).

| Command | Arguments (default) | Role | Output |
| --- | --- | --- | --- |
| `status` | `--init` (create `docs/execution/STATUS.json` + `PROGRESS.md` skeleton) | any | settings (public view), policy ids + semantic hashes, heads, stage statuses |
| `preflight` | `--role web|source|app|stager|signer|evaluator|gridiron|retention|dispatcher|installer` (web), `--probe-sql` | any | PASS/WARN/FAIL checks (interpreter 3.12, settings, identity, session secret, SQL presence/ledger, signing material only on signer, policy, schema version, solver, native protocol); exit 1 on FAIL |
| `policy` | `show|verify|diff --policy <id> [--against <id>]` | any | resolved bundle, semantic + content hashes, authority counts, open decisions |
| `migrate` | `--dry-run` (default) \| `--apply --installer <subject> --confirm-manifest <sha>` \| `--rollback <version>` \| `--emit-dir DIR` \| `--catalog fixture|live` | installer | plan states `APPLIED, PENDING, COLLISION, CHECKSUM_MISMATCH, DRIFT, BLOCKED`; manifest SHA-256 |
| `source-discover` | `--read-only` (required), `--mode fixture|live` | source | drift findings vs `schema/tables/01_source_web_app.yaml` → `DiscoveryRun` |
| `acquire` | `--mode fixture|live`, `--scenario`, `--cutoff RFC3339`, `--stage-receipt PATH` (live, required), `--idempotency-key` | source | run id, status, replayed, snapshot id, head moved, gaps summary |
| `duration-stats` | `--source-run ID` | source | statistics per group (P50/P55/mean/P75/P90, n, window) |
| `rates` | `build --rates CSV --customers CSV` (`CustomerCode,RateCustomer`; alias `--customer-codes`) `--aircraft CSV` (`LineNumber,CustomerCode,MinorModel`) `--owner SUBJECT --out DIR --scenario-key K --effective-from TS [--term-version N]` ([09 §6.2](09_DATA_SOURCES.md); loader `focus/economics/rate_file.py` built in stage 06, consumed by stage 14) | operator | `economics_scenario.csv`, `economics_term.csv` (ASSUMED rows), `unpriced.csv`, `build_receipt.json`, written atomically. Exit **0** every aircraft priced; **2** some unpriced (priced rows still written, unpriced listed — a valid partial result, the one exception to the exit map above); **1** input error (missing column, invalid model or rate, conflicting rows; every problem listed, nothing written) |
| `schedule` | `--source-run`, `--purpose EXECUTABLE|FORECAST`, `--planning full|repair|auto` (policy), `--budget-seconds`, `--max-moves` | app | candidate receipt (costs, objective status, criticality, search split, dispositions, stop reason, `global_optimality_proven=false`) |
| `validate` | `--candidate ID --all-required` | app | receipt summary; exit 2 when invalid |
| `publish` | `--candidate ID --until readback|accepted` | stager / signer | stage/readback/acceptance status; fixture mode labels `fixture_readback` |
| `project` | `--plan ID` \| `--current-plans`, `--rebuild` | app (verify) · signer (`--rebuild`) | rows re-hashed to `PublishedPlan.ProjectionManifestSha`; `--rebuild` re-inserts purged rows, which must hash to the signed manifest |
| `dispatch-check` | `--plan ID --assignment ID` | app | current-facts decision with reasons; repair request when blocked |
| `pipeline` | `--key K`, `--part plan|evaluate`, `--role all|source|app|stager|signer|evaluator|gridiron|retention`, `--step NAME`, `--status`, `--planning`, `--lease-seconds` (900) | per role | §2–§4 |
| `worker` | `--role app|evaluator|signer|gridiron`, `--once|--loop`, `--interval-seconds` (5), `--max-runs` (100) | per role | processed runs |
| `collect-observations` | `--mode fixture|live`, `--as-of` | evaluator | feed receipts |
| `evaluate` | `--shift SHIFT_ID | --closed` (every shift whose credit window closed), `--team`, `--as-of` | evaluator | evaluations appended (only when evidence changed), unknown counts with reasons |
| `performance-ledger` | — | evaluator | rebuild `TeamShiftPerformance` + `JobOutcome` from current evaluations |
| `retention` | `--kind PLAN_READ_MODEL|SNAPSHOT_PROJECTION|EVALUATION_EVIDENCE|TEAM_INFERENCE|DURATION_EVIDENCE|SOURCE_ROWS|GRIDIRON_REPLAY|ALL`, `--apply` | retention | `RetentionRun` receipt (eligible, deleted, kept-because) |
| `gridiron-week` | `--week YYYY-Www` \| `--closed` | gridiron | evidence/ratings/games/standings receipt ([12](12_GRIDIRON.md)) |
| `scenario` | `--source-run`, `--changes JSON`, `--budget-seconds` | app | baseline vs scenario comparison (SCENARIO only) |
| `explain` | `--plan`, `--team`, `--shift-id`, `--candidates` (5), `--provider none|mock|recorded` | app | validated explanation or deterministic fallback |
| `benchmark` | `--suite template|production`, `--sizes` (template `51,100,150,300`; production `1,5,10,25,50`), `--engine python|native|both`, `--solver off|on`, `--out DIR` | app | per-size timings, memory, validity, parity |
| `demo-bootstrap` | `--scenario manufacturing_demo`, `--reset` | fixture | deterministic inputs verified/written; incumbents imported |
| `demo-run` | `--scenario`, `--budget-seconds`, `--max-moves` | fixture | whole fixture flow, idempotent (rerun leaves the runtime byte-identical) |
| `acceptance` | `--out evidence/31`, `--only CASES` | release | judgment of A01–A100 and C01–C70 from test receipts |
| `review` | `--acceptance FILE --reviewer NAME --kind IMPLEMENTER_SELF_CHECK|INDEPENDENT_REVIEW` \| `--verify NNN` \| `--list` | release | next `review/REVIEW-NNN.md` + `VERDICT-NNN.json` (never overwrites) |
| `serve` | `--bind`, `--port` | web | Waitress (threads 8); refuses `PORT_IN_USE` (never kills an occupant) |
| `mcp-catalog`, `mcp-stdio` | `--persona` (fixture) | web | read-only MCP |

Simulation: `python -m focus.sim.runner --aircraft N --days D --db PATH` (stage 30). Tools (thin wrappers, same JSON
convention): `tools/schema_tool.py`, `tools/verify_sql_server.sh`, `tools/check_imports.py`, `tools/build_economics_rows.py`,
`tools/calibrate_scores.py`, `tools/right_work_score.py` (DEC-33 proposal, read-only, outside `focus/`).

## 7. CI/CD

### 7.1 Verification (merge requests and the default branch)

| Job | Image / services | Script | Gate |
| --- | --- | --- | --- |
| `lint_imports` | `python:3.12-slim` | `python tools/check_imports.py`; `python -m focus.cli policy verify --policy rebuild-v1`; `python -m focus.cli migrate --dry-run --catalog fixture` | always |
| `schema` | `python:3.12-slim` | `python tools/schema_tool.py generate --check` | always |
| `sql_server` | `python:3.12-slim` + service `mcr.microsoft.com/mssql/server:2022-latest` (alias `mssql`, `ACCEPT_EULA=Y`, random SA password) + `mssql-tools18` | `tools/verify_sql_server.sh` (fresh database: every DDL, programmability, `sql/tests`); then `pytest tests/sql` (repository contract tests, grant tests A89/A98) against the same instance | always |
| `unit_integration` | `python:3.12-slim` | `pytest -q -p no:cacheprovider tests --ignore=tests/ui --ignore=tests/sql` | always |
| `ui` | Playwright image whose tag equals the locked `playwright` version | `pytest tests/ui` (375/390/820/1280 px, both layouts, accessibility) | always |
| `fixture_pipeline` | `python:3.12-slim` | `demo-bootstrap`; `pipeline --key ci --role all`; `pipeline --status`; `retention --kind ALL --apply` | always |
| `native_parity` | prebuilt runner image with the wheel | `pytest tests/native` (byte-identical parity) | when `native/` changed or nightly |
| `acceptance` | `python:3.12-slim` + mssql service | `python -m focus.cli acceptance --out evidence/31` | default branch, nightly |

### 7.2 Live pipelines (scheduled; protected refs only)

GitLab stages: `stage_sql → source → schedule → stage → sign → project → forecast → forecast_stage → forecast_sign →
forecast_project → retain` for the plan part (`project` and `forecast_project` run in `focus-app`; `sign` and
`forecast_sign` run accept + read model + finalize in `focus-signer`); `stage_sql → observe → evaluate → gridiron` for the evaluate part. Each job runs one
role in its own protected environment (`focus-staging`, `focus-source`, `focus-app` on a runner tagged `focus-scheduler` with ≥ 4
vCPU and 16 GB, `focus-stager`, `focus-signer` — the only place `FOCUS_SIGN_KEY_REF` exists — `focus-evaluator`,
`focus-gridiron`, `focus-retention`). The runner image has the native wheel prebuilt (never compiled in a live pipeline). Manual
gates use `when: manual` **inside `rules:` entries**, never job-level `when` beside `rules` (C21). The `sign` jobs are manual
until the owner decides DEC-11 (`publication.auto_accept` + `FOCUS_AUTO_ACCEPT=true` enable protected automatic acceptance of
plans with clean FINAL and READBACK receipts). Evaluate jobs treat exit 3 (`unavailable`) as allowed failure until the
observation producers exist (OD-15); they never fail because results are honestly `unknown` (C22).

### 7.3 GitHub Actions equivalent

`.github/workflows/ci.yml` mirrors §7.1 (jobs with `services: mssql: image: mcr.microsoft.com/mssql/server:2022-latest`).
Scheduled live pipelines require self-hosted runners inside the company network with GitHub environments per role
(`environment: focus-signer` with required reviewers for manual acceptance) and `concurrency: focus-${{ vars.FOCUS_SCOPE_KEY }}`.
Live schedules use `TZ=America/New_York` cron conversion recorded in the workflow comments (GitHub cron is UTC: convert and
re-check at each DST change, or trigger from an internal scheduler).

## 8. Deployment

| Host | How | Settings | Notes |
| --- | --- | --- | --- |
| **Posit Connect** (first) | Python API content, entrypoint `app:app`: `rsconnect deploy api --entrypoint app:app --title "FOCUS Manufacturing Scheduling" .` (or git-backed `rsconnect write-manifest api`) | `FOCUS_MODE=live`, `FOCUS_ROLE=web`, `FOCUS_IDENTITY_PROVIDER=posit_connect`, `FOCUS_GRANTS_JSON`, `FOCUS_SQL_*` (reader login), `FOCUS_SESSION_SECRET` (≥ 32 random bytes), `FOCUS_SOURCE_TIMEZONE_MAP_JSON={"*":"UTC"}` | Served under `/content/<guid>/`: URLs via `request.script_root` and `<meta name="focus-base">`; give the content **≥ 1.5 GB**; never give it signer/installer credentials |
| **VMware Tanzu** (second) | `cf push -f manifest.yml` with processes `web: python app.py` and `worker: python -m focus.cli worker --loop --role app`; user-provided services `focus-sql` and `focus-secrets`; each pipeline role a separate app/task with its own services | `FOCUS_IDENTITY_PROVIDER=trusted_header`, `FOCUS_TRUSTED_USER_HEADER=X-Forwarded-User` behind an SSO route service | **memory 1536M for web** (the first build's `1G` was below the 1.5 GB recommendation, C16); worker sized to its kinds |
| **Waitress (Windows/Linux, on-prem)** | `python -m focus.cli serve --bind 0.0.0.0 --port 5055` behind IIS/ARR or nginx TLS termination | as Connect, with `trusted_header` from the reverse proxy | Same WSGI object; never kills a port occupant |
| **Pipeline runners** | GitLab runners / Tanzu tasks / internal scheduler | per-role logins and environments | Scheduler runner ≥ 4 vCPU, 16 GB; 8 GB is not enough at 50 aircraft |

**Health:** `GET /health/live` → 200 `{status: live}`; `GET /health/ready` → 200 or 503 with `checks{repository, policy,
source_head, executable_plan_head, schema_version}` and typed reasons (`REPOSITORY_UNAVAILABLE`, `POLICY_UNAVAILABLE`,
`NO_SOURCE_RUN`, `NO_ACCEPTED_PLAN`, `SCHEMA_VERSION_MISMATCH`).

**Go-live gates (owner/operator actions, recorded in `STATUS.json`):** LG-01 collision probe and installer session; LG-02 SQL
repository verified on non-production SQL Server; LG-03 grants, one login per role; LG-04 signing key only in the signer
environment; LG-05 stage/readback/sign/accept/read-model/finalize rehearsed on non-production; LG-06 workforce feeds populated, producer cadences agreed (they replace the
`admission.max_source_age_hours` placeholders) and OD-02…OD-14 decided or accepted as gaps; LG-07 observation producers (OD-15); LG-08 score policy approval (OD-16); LG-09 excusal reviewers
mapped (OD-17); LG-10 identity provider and grants per host; LG-11 reviewed commit deployed (Connect, then Tanzu); LG-12
independent review of bound hashes; LG-13 CI activated with protected environments per role; OPT-01 CP-SAT; OPT-02 BCAI
(OD-18); OPT-03 MCP; OPT-04 economic curves beyond `LINEAR_DAILY`; OPT-05 Gridiron player cards (OD-19); OPT-06 scoring
proposals SP-B1 … SP-B3 decided on the scoring lab's report (OD-21). Pilot path: shadow → pilot (some teams dispatched from
the accepted plan, scores computed but unused, ≥ 4 weeks; the scoring lab's pilot protocol, `16` §8) → calibration of bands
and budgets (DEC-23, DEC-34) → production.

## 9. Resolutions of the first build's architecture conflicts

| # | Conflict | Resolution in the rebuild |
| --- | --- | --- |
| C1 | Window start: loader as-of vs FOCUS acquire time | Cut = loader extraction instant = `SourceRun.CutoffUtc`; staging at the cut counts (§3). |
| C2 | 15- vs 20-minute window | 20 minutes (owner, D-28); 15 appears nowhere as a requirement. |
| C3 | Cut lead name clash (60 vs 15 vs 20) | `pipeline.cut_lead_before_shift_minutes = 20` (when the cut happens, production and simulation); `planning.cutoff_lead_minutes = 60` keeps its first-build name and means only which shift a run plans. |
| C4 | Window estimate omitted stage/sign loads | Signer never loads the snapshot payload; stager loads only the hash-bound validation input; budgets per step (§3). |
| C5 | Search budget consumed by the first pass | Per-purpose budgets (`optimizer.budget_seconds_by_purpose`), the move bound (`optimizer.max_neighborhood_moves`), `optimizer.first_pass_budget_share` with the `FIRST_PASS_OVER_BUDGET` flag; the simulation uses the same keys (C66); production values are DEC-34. |
| C6 | Six vs seven score components | Seven: B0, B, E, Cp, U, Uc, O (D-27); D derived. |
| C7 | Fixture key id prefix | `TEST-` prefix; refused live. |
| C8 | Policy hash scope | Semantic + content hashes ([03 §2](03_POLICY_REGISTRY.md)). |
| C9 | Missing monitoring endpoints | `GET /api/v1/source-runs/{id}` and `GET /api/v1/pipeline-runs/{id}` (operators); `status` shows head gaps. |
| C10 | 22 vs 23 views | 17 operational views + supplementary panels as listed in [11](11_UI_AND_API.md). |
| C11 | Explanations loaded the snapshot in the web request | Explanations are worker runs; the web never loads a snapshot (C56). |
| C12 | In-process worker ran every kind | Fixture only, and only kinds that read no snapshot. |
| C13 | Connect header trusted on any platform | Accepted only when platform detection says Posit Connect. |
| C14 | Settings read outside the allowlist | Every `FOCUS_*` setting is a `Settings` field ([03 §7](03_POLICY_REGISTRY.md)). |
| C15 | Silent command budget clamp | Refuse above `api.command_budget_max_seconds` with 422 `BUDGET_TOO_LARGE`. |
| C16 | Tanzu web memory 1 GB | 1536M minimum for web. |
| C17 | Benchmark job counts (open vs all) | Benchmarks report open jobs, all jobs, phases and edges separately. |
| C18 | Playwright image vs lock | CI image tag equals the locked Playwright version. |
| C19 | Native wheel Python range | abi3 wheel for CPython ≥ 3.12; tested on 3.12 in CI. |
| C20 | OD range ambiguity | OD-01…OD-20 in the policy bundles; decided: OD-01, OD-06. |
| C21 | Job-level `when: manual` with `rules` | `when: manual` inside `rules` entries. |
| C22 | Evaluate job red until feeds exist | Unknown is exit 0; unavailable is exit 3 and an allowed failure. |
| C23 | Forecast skipped when executable invalid | Forecast runs after step 5 is terminal; needs only `acquire_admit`. |
| C24 | Loader as-of vs FOCUS cut | Stage receipt mandatory in live; `CUTOFF_MISMATCH` rejects. |
| C25 | Native wheel built in every live pipeline | Prebuilt into the runner image. |
| C26 | Timing figures from different configurations | Every benchmark records commit, config, hardware; never quote a number without them. |
| C27 | Procfile description | `web` and `worker` processes both documented. |
| C28 | Display part counts | Superseded by the relational read model. |
| C29 | Planning default when the key is missing | Key required; no fallback (`POLICY_INCOMPLETE`). |
| C30 | View widths | UI page defines them ([11](11_UI_AND_API.md)). |

## 10. Monitoring and alerting

| Signal | Source | Warn | Page |
| --- | --- | --- | --- |
| Window minutes | `PipelineRun.WindowMinutesUsed` | > 15 | > 20 or `late` |
| Late-acceptance risk | outbox `pipeline.late_risk` | — | fires at T−5 min |
| Step failures / exhausted | `PipelineStep.Status` | any FAILED attempt | EXHAUSTED, or a live pipeline without an accepted executable plan |
| Source run rejected | `SourceRun.Status` | — | REJECTED (with `RejectReasonCode`) |
| Schema drift | `DiscoveryRun.Outcome` | — | DRIFT |
| Readiness gaps | `ReadinessGap` by code | count increase > 10% shift over shift | new code in `BLOCKS_RUN` |
| Cost steering | `PipelineRun.CostSteeringForecast` | `partial` | `none` |
| Unpriced aircraft | status report `objective.FORECAST.aircraft_without_rate` | > 0 | — (owner action, DEC-35) |
| Validator rejections | candidate receipts | in-search rejections > 0 (investigate) | FINAL invalid |
| Read-model verification | `project_*` step | — | `READ_MODEL_MISMATCH` |
| Evaluation unknown share | `Evaluation.Status` | > 0 after producers exist | — |
| Outbox backlog | undelivered age | > 15 min | > 60 min |
| Retention | `RetentionRun` | failure | 3 consecutive failures |
| Web | 5xx rate, p95 latency, memory | p95 > 2 s, RSS > 1 GB | 5xx > 1% |

All logs are structured JSON with request/pipeline/run ids, never personal data or secrets.

## 11. Backup, restore and rollback

- **Backups (DBA).** Full database backup daily, differential every 6 hours, log backups every 15 minutes; restore rehearsal
  quarterly on non-production. After a restore: in the signer environment re-verify every head's signature (HMAC needs the
  key) and every `ContentSha`; in the app environment re-hash every current read model to its manifest (`project
  --current-plans`); run `python -m focus.cli preflight --role installer --probe-sql`; confirm idempotency keys survived
  (replays are no-ops) and that no plan was left accepted but not finalized (§ interrupted publication).
- **Code rollback.** Posit Connect: activate the previous reviewed bundle; Tanzu: `cf rollback <app> --version <n>` (or push the
  previous reviewed commit); roll back web, workers and role apps together; then `review --verify NNN` must print
  `"matches": true` and `preflight --role <role>` must pass.
- **Plan rollback.** Heads only move forward. To return to earlier content, re-run the pipeline under a new key on current data,
  validate and accept it as a new plan. A historical plan is never executable by itself (dispatch refuses non-current plans).
- **Interrupted publication.** Re-run `pipeline --role signer` with the same key. Recovery resumes at the first missing durable
  record: stage → READBACK receipt → `PublishedPlan` (`usp_AcceptPlan` replay is a no-op) → read-model rows and manifest
  (missing rows inserted) → `usp_FinalizePlanAcceptance` (replay returns the current version). A plan that is accepted but not
  finalized is **not** published: it is invisible to the floor, never dispatched and never a plan of record. A signature alone
  is never success (A51).
- **Schema.** Forward by default; `migrate --rollback <latest>` only while that version holds no data.
- **Key rotation.** Fails closed: the current plan stays verifiable with the old key id until a plan is accepted under the new key;
  rotate only together with a new acceptance.

## 12. Retention jobs

| Kind (`retention --kind`) | Rule | Never deletes |
| --- | --- | --- |
| `PLAN_READ_MODEL` | Read-model rows of non-head plans older than `retention.plan_read_model_keep_days`, outside the grace window; sets `PlanProjectionManifest.PurgedAtUtc` | Manifests, `PlanAircraftOutcome`, `CommitmentResult`, accepted plans, goals |
| `SNAPSHOT_PROJECTION` | Projection rows of snapshots that are not the head and not referenced by a current plan, older than `retention.snapshot_projection_keep_days` | Snapshots (payloads), source runs |
| `EVALUATION_EVIDENCE` | Per-unit evidence older than 90 days **only once** the team-shift's `JobOutcome` record carries the current evaluation (D-25); readers show `DETAILS_EXPIRED` | Evaluations, team-shift rows, job records, recognition |
| `TEAM_INFERENCE`, `DURATION_EVIDENCE` | Rows of unreferenced runs older than the keep period (≥ `retention.minimum_keep_days`) | Rows of head runs or runs referenced by a stage |
| `SOURCE_ROWS` | Datasets of runs no accepted plan's snapshot references, older than `retention.unreferenced_source_rows_keep_days` | Run rows and receipts |
| `GRIDIRON_REPLAY` | Per the Gridiron spec | Standings and ratings history |

Every purge runs through a purge procedure that sets `SESSION_CONTEXT('focus_retention') = 1`, takes a lock, writes a
`focus.RetentionRun` receipt and refuses periods shorter than the minimum. Legal holds (`--legal-hold FILE`) exclude listed
records.

## 13. Runbooks (top failure modes)

| # | Symptom | Diagnose | Act |
| ---: | --- | --- | --- |
| 1 | Window > 20 min or `late` | `pipeline --status` → `window.step_seconds`, `over_step_budget`; stage receipt durations | If staging: escalate to the data team; if scheduling: check the receipt's `FIRST_PASS_OVER_BUDGET` flag, `search_share` and repair mode; never cut validation. The previous plan remains the shift's plan of record (D-26). |
| 2 | Source run REJECTED | `SourceRun.RejectReasonCode`; `ReadinessGap` rows; `DiscoveryFinding` | Mandatory dataset failed → rerun loader; drift → update the reader/allowlist in the company fork (never rename projection columns); CS mismatch → fix the CS load; replay with a new pipeline key. |
| 3 | `EXECUTABLE_INVALID` | FINAL `ValidationViolation` rows by check | A validator violation is a scheduler defect or a data contradiction: file it with the receipt; the previous plan stays; forecast still runs. |
| 4 | `STAGE_REJECTED` / readback mismatch | READBACK receipt E_ARTIFACT codes | Compare stage bytes hash vs candidate; check driver truncation/collation; never sign. |
| 5 | Signer waiting (manual promotion) at T−5 | outbox `pipeline.late_risk` | Promote now if FINAL and READBACK are clean; otherwise let the previous plan stand. |
| 6 | Step `EXHAUSTED` | `PipelineStep.ErrorCode`, attempts | Fix the cause; start a new pipeline key (the old one is history). |
| 7 | `cost_steering = none/partial` | status report `objective.<purpose>.cost_unknown_by_reason`, `aircraft_without_rate`, `aircraft_without_due_date` | Load missing rate rows (DEC-35) or CS744 dates; never fill a value. |
| 8 | `CALENDAR_ENDS_BEFORE_DUE` | gap rows by line | Ask the calendar producer to extend past due (DEC-28); FOCUS never adds days. |
| 9 | Evaluations `unknown` | `ObservationFeedReceipt` statuses | Producer receipt missing/uncertified (OD-15); nothing to fix in FOCUS. |
| 10 | SQL unavailable / login failed | `/health/ready`, preflight `--probe-sql` | Check the role's login and network; never point production at the fixture store. |
| 11 | Signature verification fails after key rotation | acceptance receipt key id | Rotate only with a new acceptance; restore the old key reference until then. |
| 12 | `READ_MODEL_MISMATCH` | `sign_accept_*` (51616/51617, head not moved) or `project_*` receipt (content hash) | In `sign_accept_*`: re-run the signer step (missing rows are inserted, then finalize). After finalize: `project --plan <id> --rebuild` in the signer environment; if it still mismatches, treat as a security incident (rows changed outside the signer). |
| 14 | Accepted but not finalized (`PublishedPlan` without a head move, step failed) | `PipelineStep` error code; `vCurrentPlan` still shows the previous plan | Re-run the signer step with the same pipeline key; if the step is `EXHAUSTED`, the plan stays unpublished (history), the previous head stays current, and a new pipeline key produces a new plan. |
| 13 | Gridiron card `RECONCILIATION_FAILED` | Gridiron receipts | Investigate evidence vs canonical totals; FOCUS scoring is unaffected (A91). |
