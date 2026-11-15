# Prompt 20 — Pre-shift pipeline, workers and the 20-minute window

> Stage 20 of 31 · Needs: 06–19 · Produces: `focus/orchestration.py` (durable role-separated pipeline: steps, needs/after,
> leases, attempts, input hashes, outbox, window, status report), `focus/workers.py` (durable command runs), the CLI commands
> `pipeline`, `worker`, `status`, live CI jobs and alerts · Requirement IDs: C44, C47, C48, C49, C68, C69, C66 (receipt fields),
> C59 (role grants exercised) · Acceptance cases: A71, A79, A80 (pipeline side), A81, A98, A99 (collection step), A141, A142,
> A143, A147

## 1. Why this stage matters

The owner's second job for FOCUS is operational: **before every shift, three times a day, within 20 minutes of the data cut, an
accepted executable plan and its dashboard data must be ready** (D-28). If the plan is accepted after the shift starts it is
only a proposal for that shift and the previous plan is what the team is judged against (D-26) — the first build's calibration
showed late plans doubled the 95th-percentile shortfall (6% → 13%). This stage wires the stages you built into one durable,
restartable, role-separated pipeline whose clock, steps and objective are visible on every run.

## 2. Read first

| File | Sections | Why |
| --- | --- | --- |
| `docs/reference/10_PIPELINE_AND_OPERATIONS.md` | all (especially §2–§6, §9) | Steps, needs/after, window definition and budgets, status report, workers, CLI, resolutions |
| `docs/reference/02_ARCHITECTURE.md` | §2, §4, §7, §10 | Roles and boundaries; one shift end to end; performance levers |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` | §7, §8, §9 | Two plans per run; criticality; the `objective` block |
| `docs/reference/03_POLICY_REGISTRY.md` | `pipeline.*`, `planning.*`, `optimizer.*`, `publication.*`, `retention.*` | Every number this stage uses |
| `sql/programmability/03_publication.sql` (header), `04_commitments.sql`, `10_analytics.sql` | the 11-step acceptance protocol; error numbers 51601–51649, 51420, 51701–51703 | What `sign_accept_*` calls and how failures surface |
| `docs/sql/03_focus_control.md` | `PipelineRun`, `PipelineStep`, `WorkerRun`, `Outbox`, `RetentionRun` | Tables you write |
| `docs/sql/00_SCHEMA_GUIDE.md` | §5 roles, §6 error ranges | Role separation the grants enforce |
| `docs/reference/08_SCORING_AND_PERFORMANCE.md` | plan of record, credit window | Why acceptance time matters (D-26) |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` | D-21, D-22, D-26, D-28, DEC-11, DEC-34 | Decisions this stage implements |

## 3. Inputs you can rely on

- Stage 06: `acquire(mode, cutoff, stage_receipt, idempotency_key) -> SourceRunResult`, `admit(run_id)`, the snapshot and its
  projections, `ReadinessGap` rows, `Policy.live_gaps()` raised on live snapshots.
- Stages 13–17: `MaxOptimizer.schedule(snapshot, purpose, planning, incumbent, budget) -> CandidateResult` with receipts
  (objective status, criticality, search split, stop reason), repair mode and fallback.
- Stage 18: `validate(snapshot, candidate, kind) -> ValidationReceipt` (FINAL, DETACHED, READBACK, DISPATCH).
- Stage 19: `publish(candidate, until="readback"|"accepted") -> PublicationResult` with the stager/signer split and the
  signer's three durable phases — `usp_AcceptPlan` (PublishedPlan + FrozenGoal + GoalUnit, **no head move**), the bulk
  read model + `CommitmentResult` + signed `PlanProjectionManifest`, `usp_FinalizePlanAcceptance` (row counts = manifest,
  `PlanHead` LAST) — plus `recover(key)`, `record_delivery_observations(plan)` and `dispatch_check(plan, assignment)`.
- Stage 17: `target_shift(cutoff, policy)` (`planning.cutoff_lead_minutes`) and `choose_mode(...)`.
- Stages 21–22: `collect_observations(mode, as_of)`, `evaluate_closed(as_of)`; stage 24/25 provides `gridiron_week(week)` later
  (register the step now; it is a no-op returning `NOT_INSTALLED` until stage 25).
- Stage 04: the SQL repository and the fixture repository implementing `PipelineRepository` and `WorkerRepository`.

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/orchestration.py` | `StepSpec`, `PLAN_STEPS`, `EVALUATE_STEPS`, `Pipeline`, `ensure_pipeline`, `claim_step`, `run_step`, `run_role`, `window`, `status`, `reconcile_outbox`, `late_risk_check`, `cli_pipeline` |
| `focus/workers.py` | `WorkerKind` registry, `enqueue`, `claim_run`, `run_once`, `run_loop`, `request_cancel`, `cli_worker` |
| `focus/cli.py` | registers `pipeline`, `worker`, extends `status` (heads + latest pipeline window + gaps), `preflight` role checks |
| `focus/web/operations.py` (route stubs) | `GET /api/v1/pipeline-runs/{pipeline_id}` and `GET /api/v1/source-runs/{source_run_id}` (operator/manager grants) returning the status report and the run receipt with gaps — UI in stage 27 |
| `.gitlab-ci.yml` | live plan part and evaluate part jobs per 10 §7.2; verification jobs per 10 §7.1 including the `sql_server` service job |
| `.github/workflows/ci.yml`, `.github/workflows/live-pipeline.yml` | equivalents per 10 §7.3 (self-hosted runners for live) |
| `ops/schedules.md` | the six crons (plan 05:40/14:10/22:40, evaluate 15:35/00:05/07:05 America/New_York) and the DST procedure |
| `tests/integration/test_pipeline_*.py`, `tests/sql/test_pipeline_grants.py` | §9 |
| `evidence/20/REPORT.md` | §11 |

**Step specification (exact).**

```python
@dataclass(frozen=True)
class StepSpec:
    name: str            # stable; equals focus.PipelineStep.Step
    ordinal: int
    role: str            # source | app | stager | signer | evaluator | gridiron | retention
    needs: tuple[str, ...]   # must be 'completed'; their OutputSha feed InputSha
    after: tuple[str, ...]   # must be terminal (completed | failed | blocked); no success dependency
    in_window: bool          # counted in window.step_seconds
    allow_failure: bool      # a failure does not fail the pipeline state

PLAN_STEPS = (
  StepSpec("acquire_admit",            1, "source",    (),                          (),                         True,  False),
  StepSpec("schedule_executable",      2, "app",       ("acquire_admit",),          (),                         True,  False),
  StepSpec("validate_executable",      3, "app",       ("schedule_executable",),    (),                         True,  False),
  StepSpec("stage_readback_executable",4, "stager",    ("validate_executable",),    (),                         True,  False),
  StepSpec("sign_accept_executable",   5, "signer",    ("stage_readback_executable",), (),                      True,  False),
  StepSpec("project_executable",       6, "app",       ("sign_accept_executable",), (),                         False, False),
  StepSpec("schedule_forecast",        7, "app",       ("acquire_admit",),          ("sign_accept_executable",), False, False),
  StepSpec("validate_forecast",        8, "app",       ("schedule_forecast",),      (),                         False, False),
  StepSpec("stage_readback_forecast",  9, "stager",    ("validate_forecast",),      (),                         False, False),
  StepSpec("sign_accept_forecast",    10, "signer",    ("stage_readback_forecast",), (),                        False, False),
  StepSpec("project_forecast",        11, "app",       ("sign_accept_forecast",),   (),                         False, False),
  StepSpec("retention",               12, "retention", (),                          ("project_forecast",),      False, True),
)
EVALUATE_STEPS = (
  StepSpec("collect_observations",     1, "evaluator", (), (), False, False),
  StepSpec("evaluate",                 2, "evaluator", ("collect_observations",), (), False, False),
  StepSpec("gridiron_week",            3, "gridiron",  ("evaluate",), (), False, True),
)
```

`focus.PipelineStep.NeedsJson` stores `{"needs": [...], "after": [...]}` for each step (the column holds a JSON document).

## 5. Rules

1. **MUST** run each step only in a process whose `FOCUS_ROLE` equals the step's role and whose SQL login holds that role; a
   mismatch is `ROLE_MISMATCH` (C68). The signer step is the only place a signing key exists.
2. **MUST** start a step only when every `needs` step is `completed` and every `after` step is terminal; compute
   `InputSha = sha256(canonical({need: OutputSha}))` and record it; a step started early is `BLOCKED` with the missing needs named.
3. **MUST** pass the staging loader's extraction instant as the source run cutoff in live mode; acquisition refuses a mismatch
   (`CUTOFF_MISMATCH`) — the window starts at `SourceRun.CutoffUtc` (C49, A141).
4. **MUST** end the window when the executable plan's `usp_FinalizePlanAcceptance` commits — after `usp_AcceptPlan` (no head
   move) and after the read model matches its signed manifest — so the plan and its dashboard data become visible together
   (`pipeline.window_end = EXECUTABLE_FINALIZE_COMMIT`; C49, C56). `PublishedPlan.AcceptedAtUtc` is never the window end.
5. **MUST** publish the executable plan first; forecast steps run after `sign_accept_executable` is terminal and need only
   `acquire_admit`, so an invalid executable plan never suppresses the forecast (C47, A79, A142).
6. **MUST** choose the planning mode by `planning.default_mode` (auto): full solve for shifts in `planning.full_solve_shifts`,
   for a missing incumbent, or for an incumbent older than `planning.repair_max_incumbent_age_hours`; otherwise repair; a failed or
   impossible repair falls back to a full solve in the same step and the receipt says why (`REPAIR_NO_INCUMBENT`,
   `REPAIR_INVALID`) (C48).
7. **MUST NOT** let the signer load the snapshot payload: it verifies the staged bytes' SHA-256 and the clean READBACK receipt
   bound to exactly those bytes (stager role, allowlisted validator version, matching snapshot and policy hashes), signs and
   verifies, then runs the three phases — `usp_AcceptPlan`, the read-model bulk insert computed from the signed payload alone
   (the payload carries every projected label), `usp_FinalizePlanAcceptance` (A143).
8. **MUST** give each purpose its own search budget from `optimizer.budget_seconds_by_purpose` (fallback
   `optimizer.budget_seconds`), with the move bound `optimizer.max_neighborhood_moves` and `optimizer.max_repairs`; the forecast
   budget must end at least 10 minutes before the next scheduled cut; the receipt reports `first_pass_ms`, `search_ms`,
   `search_share`, `moves`, `accepted_moves`, `stop_reason`, `repeatable` and the `FIRST_PASS_OVER_BUDGET` flag when the first
   pass exceeds `optimizer.first_pass_budget_share` × budget (C66). Production values are DEC-34.
9. **MUST** lease every running step for `pipeline.lease_seconds`; an expired lease may be taken over only after reconciling durable
   receipts (source run status, stage, acceptance); idempotent handlers make re-runs safe; at most `pipeline.step_max_attempts`
   attempts, then `EXHAUSTED`.
10. **MUST** write exactly one outbox event per completed step in the same transaction as the step's completion; re-emit
    missing events idempotently (`reconcile_outbox`).
11. **MUST** produce the status report of 10 §4 on every run — `objective` for both plans, `readiness_gaps`, `criticality`,
    `window`, `search`, `steps`, `outbox` — persist it on `PipelineRun.StatusReport`, and mark a publication with forecast
    `cost_steering = none` in one sentence (C44).
12. **MUST** emit `pipeline.late_risk` when no executable plan is finalized `pipeline.late_risk_alert_minutes_before_shift`
    minutes before the target shift starts (A147), and set `late = true` only when the finalize commits **after** the shift
    start — a plan ready exactly at the start is still the plan of record (D-26, A81).
13. **MUST** run live pipelines only from protected refs (`PipelineRun.CodeRef`); `acquire_admit` refuses others
    (`UNPROTECTED_CODE_REF`) unless `FOCUS_LIVE_VERIFY=full` reran the suites in the same pipeline (D-28).
14. **MUST** make the evaluate part honest: feeds without certifying receipts make affected evaluations `unknown` and the step
    `completed` (exit 0) with counts; a missing store is `unavailable` (exit 3) (C69, A99).
15. **MUST** serialize pipelines per scope (applock `FOCUS_PIPELINE:<scope>` plus the CI resource group); two pipelines of one scope
    never interleave steps (A71).
16. **MUST** keep acceptance manual (an authorized person promotes `sign_accept_*`) unless the owner decides DEC-11: automatic
    acceptance requires `publication.auto_accept = PROTECTED_AUTOMATIC` **and** `FOCUS_AUTO_ACCEPT=true` in the signer environment, and
    only for plans with clean FINAL and READBACK receipts.
17. **MUST NOT** run full test suites inside the live window unless `FOCUS_LIVE_VERIFY=full`; import checks, preflight and the
    staged-schema check stay in every run.
18. **MUST NOT** compile the native kernel inside a live pipeline; the runner image carries the prebuilt wheel (stage 30).
19. **MUST NOT** let a web request execute any step; commands enqueue `WorkerRun`s (202) and the worker processes them under the
    kind's role.

## 6. Algorithms and data flow

### 6.1 Pipeline lifecycle

```
ensure_pipeline(scope, key, part, request) -> PipelineRun
    pid = digest_id("PIP", scope, key)
    if exists(pid): verify RequestSha equal, else IDEMPOTENCY_CONFLICT
    else insert PipelineRun(pid, target = planning.target_shift(cut, policy), Mode, BudgetMinutes, CodeRef)   # stage 17
         and one PipelineStep row per StepSpec (Status 'pending', Attempts 0, Version 1)

run_role(pid, role, worker_id):
    progressed = False
    for spec in steps(part) ordered by ordinal where spec.role == role:
        outcome = claim_step(pid, spec, worker_id)          # CLAIMED | TAKEN_OVER | ALREADY_COMPLETED | LEASED | BLOCKED | EXHAUSTED | CONTENDED
        if outcome in (CLAIMED, TAKEN_OVER):
            result = run_step(pid, spec)                    # COMPLETED | FAILED | LEASE_LOST
            progressed |= result == COMPLETED
            if result != COMPLETED: break
        elif outcome == ALREADY_COMPLETED: continue
        else: break                                          # waiting or exhausted
    return status = error if any FAILED/EXHAUSTED/ROLE_MISMATCH else blocked if not progressed and waited else ok
```

`claim_step`: one UPDATE with `WHERE PipelineId = @p AND Step = @s AND Version = @expected AND (Status = 'pending' OR (Status =
'running' AND LeaseUntilUtc < SYSUTCDATETIME()))` setting `Status='running'`, owner, lease, `Attempts += 1`, `Version += 1`,
`StartedAtUtc` (first time); rows affected 0 → re-read and classify (LEASED/BLOCKED/ALREADY_COMPLETED/CONTENDED). Needs/after are
checked from the re-read rows before the update; `Attempts` at the maximum → `EXHAUSTED`.

`run_step`: dispatch to the handler, which must be idempotent given its inputs; on success one transaction sets
`Status='completed'`, `OutputSha`, `ReceiptPayload`, `FinishedAtUtc`, `DurationMs`, clears the lease, and inserts the outbox
event; on failure `Status='failed'` (or back to `pending` if attempts remain and the error is transient: `SQL_TRANSIENT`,
`LOCK_TIMEOUT`), `ErrorCode`, lease cleared.

### 6.2 Step handlers (inputs → outputs)

| Step | Handler | Output recorded (`ReceiptPayload`) |
| --- | --- | --- |
| `acquire_admit` | `focus.data.acquisition.acquire(mode, cutoff=stage_receipt.as_of, stage_receipt, idempotency_key=f"pipeline:{key}")` then `admit` | `{source_run_id, snapshot_id, snapshot_sha, head_version, readiness_gaps{code:count}, datasets{name:{status, rows}}}` |
| `schedule_executable` | `orchestrator.schedule(snapshot, "EXECUTABLE", planning=mode, incumbent=accepted EXECUTABLE head (vIncumbentAtHead), budget=policy budget for EXECUTABLE)` | `{candidate_id, mode_ran, mode_reason, objective, criticality, search{first_pass_ms, search_ms, search_share, moves, accepted_moves, stop_reason, repeatable, flags}, dispositions{…}}` |
| `validate_executable` | `validation.validate(snapshot, candidate, kind="FINAL", incumbent=…)` | `{validation_id, valid, violations, required_skips}`; invalid → `EXECUTABLE_INVALID` failure (forecast unaffected) |
| `stage_readback_executable` | `publication.publish(candidate, until="readback")` | `{stage_id, readback_validation_id, status}` |
| `sign_accept_executable` | `publication.publish(candidate, until="accepted")` — accept → read model → finalize | `{plan_id, accepted_at_utc, manifest_sha, row_counts, head_version, finalized_at_utc, recovered_from (null or the first missing phase), late}` |
| `project_executable` | `publication.projections.verify(plan_id)` then `workers.enqueue("twin_build", scope, key=f"twin:{plan_id}")` | `{manifest_sha, rehashed_sha, verified, twin_run_id}` |
| forecast steps | same with purpose FORECAST and its budget; `sign_accept_forecast` also calls `record_delivery_observations(plan_id)` after finalize (51420 → re-read and re-derive, ≤ 3 attempts) and `usp_RecordDeliveryReceipt` | as above + `{delivery_observations, delivery_receipt}` |
| `retention` | `focus.retention.run(kind="ALL", apply=True)` | `RetentionRun` id and counts |
| `collect_observations` | `focus.performance.actuals.collect(mode, as_of)` | feed receipts by feed |
| `evaluate` | `focus.performance.score.evaluate_closed(as_of)` | `{evaluated, appended, unchanged, unknown, reasons}` |
| `gridiron_week` | `focus.gridiron.worker.run_closed_weeks(as_of)` | per-week receipt (or `NOT_INSTALLED` before stage 25) |

### 6.3 Window and late flag

```
window(pid):
    cut   = SourceRun(acquire_admit.output.source_run_id).CutoffUtc
    ready = sign_accept_executable.output.finalized_at_utc    # @NowUtc of the finalize call that moved PlanHead (never AcceptedAtUtc)
    target = PipelineRun.TargetShiftStartUtc
    minutes = round_half_up((ready - cut) / 60 s, 1)
    return {budget_minutes, data_cut_utc: cut, plan_and_dashboard_ready_utc: ready, minutes,
            within_budget: minutes <= budget, target_shift_id, target_shift_start_utc: target, late: ready > target,
            step_seconds: {stage_sources (from stage receipt), acquire_admit, schedule_executable, validate_executable,
                           stage_readback_executable, sign_accept_executable},
            over_step_budget: [s for s, secs in step_seconds if secs > pipeline.step_budget_seconds[s]],
            pipeline_overhead_seconds: acquire_admit.StartedAtUtc - cut, note}
```

Worked example: cut 05:40:00 local, `usp_AcceptPlan` at 05:57:58, finalize at 05:58:12 → minutes 18.2 (measured to the
finalize), within budget, not late. Finalized 06:00:00.000000 exactly → 20.0 minutes, not late (D-26 counts "at or before").
Finalized 06:03:40 → 23.7 minutes, `late = true`; the S1 plan of record stays the previous plan (D-26) and the new plan
becomes the next shift's.

### 6.4 Late-risk check

`late_risk_check(scope, now)`: for the pipeline whose target shift starts within the next
`pipeline.late_risk_alert_minutes_before_shift` minutes and whose `sign_accept_executable` is not completed (finalize not committed), insert outbox
event `pipeline.late_risk` (dedupe per pipeline). Runs every minute from the dispatcher process.

### 6.5 Workers

`enqueue(kind, scope, idempotency_key, request, requested_by)` inserts `WorkerRun` (`WRK-sha256(kind|scope|key)`), replay with
identical `RequestSha` returns the existing run (`replayed: true`), different bytes → 409 `IDEMPOTENCY_CONFLICT`. Budgets above
`api.command_budget_max_seconds` are refused (422 `BUDGET_TOO_LARGE`, no silent clamp). `run_once(role)` claims one queued run of
a kind that role may execute (lease + optimistic version), executes, writes the result receipt; `request_cancel` sets
`CancelRequestedAtUtc`, handlers check it at checkpoints (`RunCancelled` → status `cancelled`, no result).

### 6.6 Recovery matrix of `sign_accept_<purpose>` (same pipeline key, lease taken over)

| Crash after | Durable state found | The next claimant | What the floor sees |
| --- | --- | --- | --- |
| signing, before `usp_AcceptPlan` | stage + clean READBACK receipt | re-verifies the binding and signs again (HMAC is deterministic: same envelope → same signature), then accepts | previous head |
| `usp_AcceptPlan` commit | `PublishedPlan` + `FrozenGoal` + `GoalUnit` | `usp_AcceptPlan` replay is a no-op; computes the rows from the signed payload; inserts every batch | previous head |
| some read-model batches | part of the rows | inserts only the missing rows (deterministic row keys), then the manifest if missing | previous head |
| manifest insert, before finalize | all rows + manifest | calls `usp_FinalizePlanAcceptance` with the head version it reads now | previous head |
| finalize commit, before the step completed | head at this plan | finalize replay returns the current version; records `finalized_at_utc = PlanHead.UpdatedAtUtc`; completes the step and its outbox event in one transaction | new plan |
| repeated finalize failure (51616/51617) | accepted, never finalized | step `EXHAUSTED`; alert; a new pipeline key is needed | previous head |

`recovered_from` in the step receipt names the first missing phase (`SIGN`, `ACCEPT`, `READ_MODEL`, `MANIFEST`, `FINALIZE`,
or null for a clean run). Recovery never re-runs the scheduler or the validator and never loads the snapshot payload.

## 7. SQL Server objects

| Object | Use |
| --- | --- |
| [`focus.PipelineRun`](../docs/sql/03_focus_control.md) | One row per pipeline key; target shift, cut, mode, window fields, cost steering, status report |
| [`focus.PipelineStep`](../docs/sql/03_focus_control.md) | One row per step; needs/after JSON, input/output hashes, lease, attempts, receipts |
| [`focus.Outbox`](../docs/sql/03_focus_control.md) | One event per completed step; `pipeline.late_risk`; `plan.accepted`; delivered once by the dispatcher |
| [`focus.WorkerRun`](../docs/sql/03_focus_control.md) | Command runs; cancel requests |
| [`focus.RetentionRun`](../docs/sql/03_focus_control.md) | Retention step receipts |
| `focus.SourceRun`, `focus.ReadinessGap`, `focus.CandidatePlan`, `focus.ValidationReceipt`, `focus.PlanStage`, `focus.PublishedPlan`, `focus.PlanHead`, `focus.PlanProjectionManifest`, `focus.DeliveryReceipt` | Read for the window, recovery and the status report |
| `focus.vIncumbentAtHead` (pipeline role only), `focus.vCurrentPlan` | The scheduler's incumbent with its exact signed bytes; the head → plan → manifest binding the web and `project_*` check |
| `focus.usp_AcceptPlan`, `focus.usp_FinalizePlanAcceptance`, `focus.usp_RecordDeliveryObservation`, `focus.usp_RecordDeliveryReceipt` (signer); `focus.usp_InsertScenarioSnapshot` (pipeline role) | Called by stage 19's publisher and stage 29's scenario worker through this stage's steps and worker kinds |

Grants exercised (tests in `tests/sql/test_pipeline_grants.py`; the matrix is `schema/roles.yaml`): `focus_pipeline_worker`
inserts/updates `PipelineRun`, `PipelineStep`, `WorkerRun`, inserts `Outbox`, executes `usp_RecordValidation` and
`usp_InsertScenarioSnapshot` — and has **no** INSERT on `focus.Snapshot` (scenario snapshots only through the procedure,
SCENARIO namespace); only `focus_stager` may execute `usp_StagePlan`/`usp_ReadPlanStage` and record READBACK; only
`focus_signer` may execute `usp_AcceptPlan`, `usp_FinalizePlanAcceptance`, `usp_RecordDeliveryObservation`,
`usp_RecordDeliveryReceipt` and insert read-model rows; `focus_outbox_dispatcher` may update only
`Outbox.DeliveredAtUtc`/`DeliveredBy`; the app logins can do none of the privileged operations (A98).

## 8. Failure behavior and reason codes

| Code | Step | Meaning / effect |
| --- | --- | --- |
| `ROLE_MISMATCH` | any | Process role ≠ step role; nothing runs |
| `BLOCKED` | any | Needs not completed / after not terminal (names listed); exit 1 if no progress |
| `LEASED`, `CONTENDED`, `LEASE_LOST` | any | Another worker holds or took the step |
| `EXHAUSTED` | any | Attempts used up; new pipeline key required |
| `UNPROTECTED_CODE_REF` | acquire_admit | Live run from an unprotected ref without full verification |
| `CUTOFF_MISMATCH` | acquire_admit | Stage receipt as-of ≠ run cutoff; run rejected |
| `STAGE_COMMAND_MISSING` | stage_sources | Loader not configured (exit 3) |
| `ACQUISITION_REJECTED` | acquire_admit | Source run REJECTED (reason code from stage 06) |
| `REPAIR_NO_INCUMBENT`, `REPAIR_INVALID` | schedule_* | Repair impossible/invalid; full solve ran instead (not a failure) |
| `EXECUTABLE_INVALID` | validate_executable | Nothing staged for dispatch; forecast still runs |
| `STAGE_REJECTED`, `READBACK_MISSING` | stage_readback_* | Nothing to sign; previous head stays |
| `ACCEPTANCE_REFUSED` | sign_accept_* | 51621 no stage with these bytes, 51622 no clean READBACK, 51609 signature domain, 51612 TEST key on a LIVE executable plan, 51613 goals on a non-EXECUTABLE plan, 51608 plan id reused with other bytes; previous head stays |
| `READ_MODEL_MISMATCH` | sign_accept_* / project_* | 51616/51617 (counts ≠ manifest, head not moved; a retry re-inserts missing rows) or content re-hash ≠ manifest after finalize (alert; `DISPLAY_NOT_VERIFIED`) |
| `HEAD_MOVED`, `HEAD_NOT_FORWARD` | sign_accept_* | 51623 expected version stale (re-read, retry), 51618 a later-accepted plan is already head; previous head stays |
| `PUBLICATION_LOCK_UNAVAILABLE` | sign_accept_* | 51620; transient — back to `pending` while attempts remain |
| `ACCEPTED_NOT_FINALIZED` | sign_accept_* | A `PublishedPlan` exists but the head never moved (step failed or exhausted): not published, never dispatched, never a plan of record |
| `DELIVERY_VERSION_CONFLICT` | sign_accept_forecast | 51420 from `usp_RecordDeliveryObservation`; re-read and re-derive, at most 3 attempts |
| `NOT_INSTALLED` | gridiron_week | Before stage 25 |
| `IDEMPOTENCY_CONFLICT` (409), `BUDGET_TOO_LARGE` (422) | commands | — |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_pipeline_flow.py::test_fixture_pipeline_all_roles_accepts_both_plans` | GIVEN the demo fixture WHEN `pipeline --role all` THEN both plans accepted, read models verified, outbox has one event per completed step, status report has objective/gaps/criticality/window/search | A79 |
| `::test_window_measured_from_stage_receipt_as_of` | GIVEN a stage receipt as-of 05:40 and a fixed clock advancing per step WHEN the pipeline completes at 05:58:12 THEN `window.minutes = 18.2`, `within_budget`, `late = false` | A81, A141 |
| `::test_cutoff_mismatch_rejects_run` | GIVEN a receipt as-of 05:40 and `acquire --cutoff 05:41` THEN `CUTOFF_MISMATCH`, head unchanged | A141 |
| `::test_late_acceptance_sets_late_and_keeps_plan_of_record` | GIVEN acceptance at 06:03:40 for S1 THEN `late = true`; the S1 plan of record is the previous plan | A81 |
| `::test_forecast_runs_when_executable_invalid` | GIVEN a forced FINAL violation on the executable candidate THEN `EXECUTABLE_INVALID`, nothing staged for EXECUTABLE, forecast accepted | A79, A142 |
| `::test_repair_fallback_to_full_solve` | GIVEN no incumbent / an invalid repair THEN the receipt shows `mode_ran = full` with `REPAIR_NO_INCUMBENT` / `REPAIR_INVALID` | A80 |
| `::test_signer_does_not_load_snapshot` | GIVEN an instrumented snapshot repository WHEN `sign_accept_executable` runs THEN zero snapshot payload reads; the read model and goals come from the signed payload; acceptance verifies the READBACK binding | A143 |
| `::test_window_ends_at_finalize_not_accept` | GIVEN accept at 05:57:58 and finalize at 05:58:12 THEN `ready = 05:58:12`, `minutes = 18.2` | A81, C49 |
| `::test_ready_exactly_at_shift_start_is_not_late` | GIVEN finalize at exactly 06:00:00 for S1 THEN `late = false` and the plan is the S1 plan of record | A81, A82 |
| `::test_crash_between_accept_and_finalize_recovers` | GIVEN a crash after `usp_AcceptPlan` (and again after half the read-model batches) WHEN the step is retried THEN `recovered_from` names the phase, missing rows are inserted, finalize moves the head once, one outbox event | A51 |
| `::test_accepted_not_finalized_is_not_published` | GIVEN finalize always fails (51617) THEN the step ends `EXHAUSTED`, `vCurrentPlan` shows the previous plan, dispatch and plan-of-record selection ignore the accepted-but-unfinalized plan | A51, A82 |
| `::test_project_rehash_detects_tampered_row` | GIVEN one read-model row altered after finalize THEN `project_executable` reports `READ_MODEL_MISMATCH` and the plan is `DISPLAY_NOT_VERIFIED` | A87 |
| `::test_blocked_signer_exits_one` | WHEN the signer role runs before stage_readback completes THEN status `blocked`, exit 1, nothing signed | A71 |
| `::test_lease_takeover_reconciles` | GIVEN a crash after acceptance before the step was recorded WHEN the lease expires and another worker takes over THEN `publish` returns RECOVERED, one plan, one outbox event | A50, A51 |
| `::test_exhausted_after_three_attempts` | GIVEN a handler that always fails THEN after 3 attempts `EXHAUSTED` | — |
| `::test_competing_pipelines_serialize` | GIVEN two pipelines of one scope started concurrently THEN steps never interleave (applock), the second waits | A71 |
| `::test_outbox_reemits_missing_event` | GIVEN a completed step whose outbox insert was rolled back by a crash WHEN `reconcile_outbox` runs THEN exactly one event exists | — |
| `::test_late_risk_event_at_t_minus_5` | GIVEN no acceptance 5 minutes before the shift THEN one `pipeline.late_risk` event (deduped) | A147 |
| `::test_status_report_cost_steering_sentence` | GIVEN a forecast with every rate missing THEN `objective.FORECAST.cost_steering = none` and the message says the plan was not chosen on cost | A76 |
| `::test_search_split_reported` | THEN each candidate receipt carries `first_pass_ms`, `search_ms`, `search_share`, `moves`, `accepted_moves`, `stop_reason`; with the 30 s fixture budget on the 51-aircraft template fleet the flag `FIRST_PASS_OVER_BUDGET` appears in the status report | A96 |
| `::test_delivery_version_conflict_retries` | GIVEN a concurrent writer bumps `DeliveryCommitment.Version` THEN 51420 → re-read and re-derive; at most 3 attempts; no duplicate observation | A50 |
| `test_pipeline_evaluate.py::test_uncertified_feeds_give_unknown_not_failure` | GIVEN feeds NOT_PROBED THEN evaluate completes (exit 0) with `unknown` counts; store missing → exit 3 | A99 |
| `test_workers.py::test_idempotent_enqueue_and_conflict` | identical replay → same run `replayed`; different body → 409 | A68 |
| `::test_budget_above_max_refused` | budget 99,999 s → 422 `BUDGET_TOO_LARGE` | — |
| `::test_cancel_is_cooperative` | cancel a running scenario → status `cancelled`, no result, no live head touched | A65 |
| `tests/sql/test_pipeline_grants.py::test_roles_can_only_do_their_steps` | On the disposable SQL Server: each role login can perform only its operations; the app login cannot execute `usp_AcceptPlan` or `usp_FinalizePlanAcceptance` (permission denied) | A89, A98 |
| `::test_pipeline_role_cannot_insert_snapshot` | The pipeline login's direct INSERT into `focus.Snapshot` is denied; `usp_InsertScenarioSnapshot` with a FIXTURE/LIVE base creates only a `SCENARIO` row; a changed payload under a reused id → 51703 | A65, A89 |

## 10. Lessons from the first build

1. **The window clock started at the wrong instant.** The code used the moment `acquire` ran, so staging, schema checks and the
   native wheel build were invisible, while the owner's words count staging. The cut is now the loader's as-of, enforced.
2. **Cold snapshot loads were the hidden cost.** Three role processes each reloaded a 50-aircraft snapshot (~2 minutes each,
   7 GB). The signer no longer loads the snapshot payload; the stager loads only the validation input.
3. **The search never ran at 50 aircraft.** A 30-second budget was consumed by the first pass (median 143 s executable, 340 s
   forecast). Per-purpose budgets (`optimizer.budget_seconds_by_purpose`) and a first-pass share flag
   (`FIRST_PASS_OVER_BUDGET`) make this visible; the production budget is measured, not guessed (DEC-34).
4. **The forecast depended on executable success.** An invalid executable plan silently suppressed delivery dates and costs.
   Forecast steps now run after the executable step is terminal.
5. **A green job that did nothing is a lie.** The first build made a waiting signer exit 1 (`blocked`); keep that.
6. **Evaluate jobs were red every shift** because unknown results exited 2. Unknown is an honest outcome; only unavailability
   is a failure class.
7. **Manual promotion inside a 20-minute window is fragile.** Five minutes of margin at 05:55 is not much; the late-risk alert and
   the owner's DEC-11 decision path exist for that reason.
8. **CI syntax was never linted.** Run GitLab CI Lint (or `actionlint`) in the verification job.

## 11. Acceptance gate

```bash
python -m focus.cli demo-bootstrap --scenario manufacturing_demo --reset
FOCUS_ROLE=source    python -m focus.cli pipeline --key gate20 --role source
FOCUS_ROLE=app       python -m focus.cli pipeline --key gate20 --role app
FOCUS_ROLE=stager    python -m focus.cli pipeline --key gate20 --role stager
FOCUS_ROLE=signer    python -m focus.cli pipeline --key gate20 --role signer
FOCUS_ROLE=app       python -m focus.cli pipeline --key gate20 --role app        # forecast
FOCUS_ROLE=stager    python -m focus.cli pipeline --key gate20 --role stager
FOCUS_ROLE=signer    python -m focus.cli pipeline --key gate20 --role signer
FOCUS_ROLE=app       python -m focus.cli pipeline --key gate20 --role app        # project_forecast
FOCUS_ROLE=retention python -m focus.cli pipeline --key gate20 --role retention
python -m focus.cli pipeline --key gate20 --status > evidence/20/status.json
FOCUS_ROLE=evaluator python -m focus.cli pipeline --key gate20-eval --part evaluate --role evaluator
pytest -q tests/integration/test_pipeline_*.py tests/integration/test_workers.py
SQLCMD=... FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh && pytest -q tests/sql/test_pipeline_grants.py
```

Expected: every role command exits 0 when it progressed (a role run before its needs exits 1 `blocked` — record that too); the
status shows both plans accepted, `window.within_budget = true` in fixture time, `objective` for both purposes, readiness gaps,
criticality and search splits; grant tests pass on SQL Server 2022. Save `evidence/20/` (status JSON, role outputs, grant test
log) and `REPORT.md`; set stage 20 to `fixture_verified`. Live verification (`live_verified`) needs a non-production SQL Server,
the staging loader and protected environments (gates LG-02, LG-05, LG-13) — record them as `blocked_live` with the owner named.

## 12. Do not

- Do not measure the window from anything but the source run cutoff, or stop it before `usp_FinalizePlanAcceptance` commits.
- Do not move a head anywhere but in `usp_FinalizePlanAcceptance`, or treat an accepted-but-unfinalized plan as published.
- Do not let one process hold two roles' credentials, or run pipeline steps inside the web process.
- Do not let the signer load the snapshot payload or re-run the scheduler.
- Do not skip FINAL or READBACK validation to save time, or treat a skipped required check as success.
- Do not make the forecast depend on executable success.
- Do not compile native code or run full suites inside the live window.
- Do not report `ok` when a role only waited.

## 13. Hand-off to the next stage

Stage 21 consumes the evaluate part (`collect_observations`, `evaluate` steps) and the finalized executable plans with their
ready instants (plan of record, D-26: only plans whose head move committed are candidates). Stage 25 replaces the `gridiron_week` no-op. Stage 27 renders the operator view from
`GET /api/v1/pipeline-runs/{id}` and `GET /api/v1/source-runs/{id}`. Stage 30 measures the window at 51/100/150/300-aircraft template
fleets and the production-shaped fleet; stage 31 rehearses the live gates.
