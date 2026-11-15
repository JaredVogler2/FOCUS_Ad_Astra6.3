# Prompt 17 — Plan repair between full solves, and the search budget

> Stage 17 of 31 · **Needs:** 15 (scheduler), 16 (commitments and repair hints) · **Produces:** repair mode
> (`MaxOptimizer(repair=True)`), `focus/engine/max/optimizer/planning.py` (mode selection and the drift check), the
> search-budget split and its receipts, `tools/search_budget_study.py`, tests · **Requirement IDs:** C47, C48, C49, C66
> · **Acceptance cases:** A80, A96 (and A79 for the executable-first interplay)

## 1. Why this stage matters

The owner runs FOCUS before every shift, three times a day, and requires the data cut → accepted executable plan →
dashboard data to fit in **20 minutes** (D-28). At 50 aircraft a full solve of one shift took about 4 minutes for the
executable plan and 6 for the forecast in the first build, and the first pass alone consumed the whole 30-second search
budget, so the improvement search — which cut late cost by about a quarter on a 10-aircraft forecast — never ran at fleet
scale (DEC-34). Two owner directions answer this (D-22, 2026-11-01): publish the executable plan first, and **repair** the
accepted plan between daily full solves instead of rebuilding it. A repair keeps every accepted placement whose slot and crew
still hold, re-places what changed over the whole horizon, and redispatches by cost of delay, so delivery dates and
penalties still follow every shift's results — at a fraction of the time. This stage builds repair mode, decides when each
mode runs, measures how far repairs drift from full solves, and makes the search budget an engineered, reported quantity
instead of an accident.

## 2. Read first

| Read | Why |
| --- | --- |
| `prompts/15_WHOLE_FLEET_SCHEDULER.md` §6.6–§6.8 | `_keep`, the full-solve pipeline and the deadline semantics |
| `prompts/16_COMMITMENTS.md` §5, §6.1 | Defended tasks and `repair_hints` |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` §6 (lesson on rates steering the first pass), §11 lesson 9 | Why search time matters |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` §4 rows `optimizer.*`, `planning.*`, `solver.*` | Policy values |
| `docs/reference/10_PIPELINE_AND_OPERATIONS.md` (window measurement, executable-first, three runs a day) | How the pipeline calls the planner |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` D-22, D-28, DEC-34 | Owner directions and the open budget decision |

## 3. Inputs you can rely on

- `MaxOptimizer`, `Decoder` (with `hints` and `LEAD_HINT`), `evaluate`, `better`, `cost_of_delay`, receipts (stage 15).
- `defended_tasks()` and `repair_hints()` (stage 16): every open incumbent phase outside the defended horizon, at its
  incumbent slot and crew; completed and performed work and vanished phases keep nothing.
- The accepted head per `(scope, purpose)` and its cutoff.
- Policy (fixture_default unless noted): `planning.default_mode = auto`, `planning.full_solve_shifts = [1]`,
  `planning.cutoff_lead_minutes = 60` (a run plans the shift containing its cutoff plus this lead),
  `planning.repair_max_incumbent_age_hours = 12`, `planning.drift_check = true`; `optimizer.budget_seconds = 30`,
  `optimizer.max_neighborhood_moves = 400`, `optimizer.max_repairs = 20`, `optimizer.seed = 2601027`; new in this rebuild:
  `optimizer.first_pass_budget_share = 0.5` and `optimizer.budget_seconds_by_purpose = {"EXECUTABLE": 30, "FORECAST": 30}`
  (fixture_default; production values are open decision DEC-34; `optimizer.budget_seconds` remains the fallback);
  `pipeline.pre_shift_budget_minutes = 20` (owner_decision, D-28).

## 4. Deliverables

```python
# focus/engine/max/optimizer/planning.py
@dataclass(frozen=True)
class PlanningDecision:
    requested: str            # auto | full | repair
    ran: str                  # FULL_SOLVE | REPAIR
    reason: str               # REQUESTED_FULL | REQUESTED_REPAIR | FULL_SOLVE_SHIFT | REPAIR_NO_INCUMBENT |
                              # INCUMBENT_TOO_OLD | REPAIR_INVALID (set after a failed repair) | AUTO_REPAIR
def choose_mode(requested: str | None, policy, incumbent: IncumbentPlan | None, target_shift_number: int,
                snapshot_cutoff: datetime) -> PlanningDecision
def drift(repair: Evaluation, full: Evaluation, repair_seconds: float) -> dict          # the drift record (§6.3)

# orchestrator.py
class MaxOptimizer:
    def __init__(..., repair: bool = False, hints: Mapping[str, DefendedTask] | None = None, ...)
    def _run_repair(self) -> MaxRun            # two decodes (§6.2); stop_reason "repair" (repeatable)

def plan(ctx, services, *, purpose, requested_mode, budget) -> tuple[CandidatePlan, ValidationReceipt, PlanningDecision]
    # chooses the mode, runs repair or full, FINAL-validates; on an invalid repair runs the full solve (REPAIR_INVALID)
```

```bash
python -m focus.cli schedule ... --planning auto|full|repair          # the decision is in the receipt
python tools/search_budget_study.py --fleets <fleet specs> --purposes EXECUTABLE,FORECAST \
       --budgets 30,60,120,240,480 --moves 0,3,10,40 --repairs 0,2,5 \
       [--shape template|production] [--aircraft 10,25,50] [--rates owner|flat] --out evidence/17/search_budget.json
# --shape template (default) uses the stage-01 fixture generator; production needs stage 30's build_production_fixture
# (until then it exits 2 with SHAPE_NOT_AVAILABLE). --rates owner (default) prices with airline_economic_proxy.csv;
# flat gives every aircraft one rate — the control that shows rates steer the plan (§6.5). --repairs bounds
# optimizer.max_repairs per run.
```

## 5. Rules

- **R17.1 (C48)** Mode selection (`choose_mode`): `full` → full solve; `repair` → try repair first; `auto` (default) → full
  solve when **any** holds: the run plans a shift number in `planning.full_solve_shifts`; there is no compatible accepted
  incumbent (`REPAIR_NO_INCUMBENT`); the incumbent's cutoff is older than `planning.repair_max_incumbent_age_hours`
  (`INCUMBENT_TOO_OLD`); otherwise repair (`AUTO_REPAIR`). The decision (requested, ran, reason) is recorded in every
  candidate and pipeline step receipt.
- **R17.2 (C48)** A repair is two decodes through the same decoder, ledger and constraint services as a full solve:
  (1) defended commitments first (offsets 0–2, attempt 1/2, minimal move — stage 16), then every other incumbent placement as
  a **hint** kept at its exact slot and crew when the slot still holds (shift exists and is eligible; every predecessor
  released by the start; parts, QA and station rules allow the start; the same crew is free, qualified and within budget;
  pool activation room), otherwise re-placed at once by the ordinary earliest-feasible search; new and changed work last in
  neutral critical-path order. (2) The full solve's cost-of-delay redispatch applied to that repair (hints still lead; new,
  changed and re-placed work dispatched by cost of delay computed from decode 1). The exact comparator keeps decode 2 only if
  strictly better.
- **R17.3 (C48)** A repair runs no delay repair, no neighbourhood search, no in-search validation and no solver stage
  (solver status `DISABLED` with reason "repair mode"). The **FINAL** independent validation still runs with every check
  required; if it fails, the full solve runs instead and the decision reason becomes `REPAIR_INVALID`.
- **R17.4 (C48)** A kept placement never moves earlier, even when capacity frees up (that gain appears at the next full
  solve; the drift check measures it). A repair re-plans the **whole horizon**: unfinished work returns with its remaining
  minutes (progress written back before the cut), and its successors and crew-sharing work move as far as they must, so each
  aircraft's completion, days late and penalty are recomputed by the same exact evaluator every shift.
- **R17.5 (C48)** Drift check: on each `auto` full solve that has a compatible accepted incumbent, decode the repair it
  replaces first and record the drift record (§6.3) in the candidate's `baseline_comparison.planning.drift` and the pipeline
  status. `costs_comparable` is true only when both leave the same aircraft with unknown completion.
- **R17.6 (C47)** The pipeline schedules, validates, stages, reads back, signs and accepts the EXECUTABLE plan first; the
  FORECAST follows on the same snapshot outside the window. The planner exposes per-purpose budgets so the executable gets
  what the window leaves and the forecast gets the largest budget that still ends before the next run.
- **R17.7 (C66)** Budget split, reported on every run: `first_pass_ms` (neutral seed + its validation + economic
  redispatch), `search_ms` (delay repair + neighbourhoods + solver), `search_share = search_ms / (first_pass_ms +
  search_ms)`, `moves`, `accepted_moves`, `stop_reason`, `repeatable`. A full solve whose first pass exceeds
  `optimizer.first_pass_budget_share × budget_seconds` sets `FIRST_PASS_OVER_BUDGET` in the receipt and the pipeline status
  (a warning, never a reason to skip validation or shrink scope).
- **R17.8 (C66)** The production budget is chosen **by measurement on several different fleets** (D-32: the fleet changes
  every shift), never tuned to one: raise the budget while doubling it saves ≥ 1% of controllable cost on at least one fleet;
  stop when doubling saves < 1% on every fleet; prefer a **move bound** that fits the budget over a wall-clock stop, because
  move-bound runs repeat exactly and clock-stopped runs do not. Record the study and the chosen values with authority
  `open_decision` (DEC-34) until the owner decides.
- **R17.9 (C49)** Nothing in repair or budget engineering may relax a constraint, skip the FINAL validation, shrink the
  census, or extend a calendar. Speed comes only from exact shortcuts (stage 13 R13.17), reuse and parallelism.

## 6. Algorithms and data flow

### 6.1 Choosing the mode

```text
def choose_mode(requested, policy, incumbent, target_shift, cutoff):
    requested = requested or policy.planning.default_mode
    if requested == "full":   return Decision(requested, "FULL_SOLVE", "REQUESTED_FULL")
    if incumbent is None:     return Decision(requested, "FULL_SOLVE", "REPAIR_NO_INCUMBENT")
    if requested == "repair": return Decision(requested, "REPAIR", "REQUESTED_REPAIR")
    if target_shift in policy.planning.full_solve_shifts:             return Decision("auto", "FULL_SOLVE", "FULL_SOLVE_SHIFT")
    if cutoff - incumbent.previous_cutoff > hours(policy.planning.repair_max_incumbent_age_hours):
                                                                       return Decision("auto", "FULL_SOLVE", "INCUMBENT_TOO_OLD")
    return Decision("auto", "REPAIR", "AUTO_REPAIR")
```

The target shift is the shift that contains `cutoff + planning.cutoff_lead_minutes` (pipelines run shortly before each
shift). With `full_solve_shifts = [1]`, one full solve runs per production day (before shift 1); shifts 2 and 3 repair.

### 6.2 Repair (`_run_repair`)

```text
t = clock()
repaired = evaluate(decode(neutral, urgency=None, defended=defense.defended, hints=repair_hints))      # decode 1
weights  = registry.derive_priority_weights(completion_minutes(repaired.completions))
urgency  = cost_of_delay(ctx, registry, repaired.decode, weights)
econ     = evaluate(decode(neutral, urgency, defended=…, hints=…))                                    # decode 2
best     = econ if better(econ, repaired) else repaired
stages   = [StageMetric("repair", …, note="<kept> of <hints> kept at slot and crew, <rehomed> re-placed; <placed> placed,
                                           <deferred> deferred"),
            StageMetric("repair_redispatch", …, accepted=int(best is econ))]
run.stop_reason = "repair"; run.repeatable = True; paths_used ⊇ {"repair_hints"}; ∌ {"neighborhoods", "delay_repair"}
receipt.planning = {requested, ran: "REPAIR", reason, hints, kept, rehomed, deferred}
then: FINAL validation (all checks). Invalid → full solve; planning.reason = "REPAIR_INVALID".
```

### 6.3 The drift record

| Field | Meaning |
| --- | --- |
| `repair_controllable_known_cents`, `full_controllable_known_cents`, `controllable_delta_cents` | Exact controllable penalty of each and repair − full |
| `costs_comparable` | Both leave the same aircraft with unknown completion |
| `repair_unknown_aircraft`, `full_unknown_aircraft` | Unknown-completion aircraft in each |
| `repair_deferred_phases`, `full_deferred_phases` | Work left deferred by each |
| `aircraft_completion_moved`, `max_completion_days_moved` | Aircraft finishing at a different time, and the largest difference in days |
| `repair_seconds` | Repair decode time |

A delta near zero means repairs lose little; a large delta means the daily full solve recovers a lot and more full solves a
day (`planning.full_solve_shifts`) may be worth their time — an owner decision informed by this record.

### 6.4 Engineering the first pass (so the search gets time)

Measure the first pass per stage on the benchmark fleets (51/100/150/300 synthetic aircraft and the production-shaped
1/5/10/25/50) and apply, in this order, only exact techniques:

1. **Crew search cost.** Exact start skipping and one-call time-slot search per phase in a compiled core (stage 13 §10):
   the first build went from ≈ 69 crew attempts per phase to about one.
2. **Hash once.** Verify the snapshot once per process; stream record hashes; native canonical encoder for seals, lineage
   hashes and decision digests (the first build's canonical dumps were a third of admission time).
3. **Overlap independent work.** The seed's independent validation runs on a worker thread while the economic redispatch
   decodes (judged only after the seed's verdict, exactly as in sequence).
4. **Reuse admitted data.** Load the admitted snapshot lean and reuse it across schedule, stage and sign in one process
   (the first build cut cold loads on the executable path from 7 to 3; at 50 aircraft a lean load took ≈ 121 s vs 224 s).
   Applying shift deltas to the last snapshot (incremental admission) is the next step; measure it before relying on it.
5. **Parallel search.** Decode up to `SPECULATION` moves at once when the core releases the GIL; accept exactly the
   sequential sequence.
6. **Repair instead of rebuild** between daily full solves (this stage).

### 6.5 The budget study (`tools/search_budget_study.py`)

For each fleet (several different synthetic fleets with the owner's rates, plus real-shaped fleets when available), each
purpose, each budget and move bound: run the scheduler, record controllable cost (exact), late days, travel/OT, accepted
moves, first-pass and search time, stop reason and repeatability. Output a table and apply R17.8. The first build's
10-aircraft forecast (owner's rates, 6 aircraft late in every plan): first pass $1,779,625 (22.91 late days); 3 moves +
2 repairs $1,351,099 (−24.1%, 16.98 late days, +55 s forecast / +22 s executable); 10 moves + 5 repairs $1,333,078
(−25.1%, +127 s / +48 s). With one rate for every aircraft the first pass was cheaper ($1,369,330) and 3 moves found
nothing — **rates steer the plan**. Reproduce the method, not the numbers.

### 6.6 The 20-minute window as an engineering budget

The window runs from the data cut (the source run's `CutoffUtc`) to the executable plan's **finalize** — read model
written and verified, `PlanHeadHistory` row appended, head moved (D-28, C49; stage 20 measures it). Staging at the cut counts; a preload before the cut does not and
suits only data that does not change within a shift. Treat it as a budget with a line per step, measured every run:

| Step (executable path) | First build, 50 aircraft (synthetic) | Rebuild target to defend |
| --- | --- | --- |
| Acquire + admit (snapshot + projections) | 69–90 s load; admission 79.5 s after optimization | ≤ 3 min including source pull (live pull time is unmeasured: ~300,000 task rows and 1.3 M dependency rows) |
| Schedule executable (repair on shifts 2–3; full solve on shift 1) | repair 59 s; full 214 s (end to end incl. FINAL) | repair ≤ 2 min; full ≤ 5 min |
| Independent FINAL validation | 17–45 s | ≤ 1 min |
| Detached validation + stage + exact readback + READBACK validation | ≈ 2 min snapshot reload each for stage and sign in the first build (cut by lean reuse) | ≤ 2 min with one lean load per process |
| Sign + accept + read model | write 5–7 s (calibration runs) | ≤ 1 min (bulk paths, R-14) |
| **Total** | 3.6–5.2 min in calibration runs; 16.7 min mean per shift in the 14-day simulation incl. both purposes | **≤ 20 min with headroom ≥ 25%** |

The forecast follows acceptance on the same snapshot and has until the next run's cut (its budget is the largest that still
ends before the next run, R17.6). Record per-step durations in `focus.PipelineStep.DurationMs` and the window in
`focus.PipelineRun.WindowMinutesUsed` / `WithinBudget` / `AcceptedAfterShiftStart`.

### 6.7 The budget study output (`evidence/17/search_budget.json`)

```json
{"schema_version": 1, "rates": "airline_economic_proxy (D-31)", "policy_hash": "…",
 "runs": [{"fleet": "scale100-seed20261026", "aircraft": 100, "purpose": "FORECAST", "budget_seconds": 60, "max_moves": 10,
           "first_pass_ms": 0, "search_ms": 0, "moves": 10, "accepted_moves": 2, "stop_reason": "move_bound",
           "repeatable": true, "controllable_known_cents": {"num": 0, "den": 1}, "late_days": "0", "cost_unknown_aircraft": 0,
           "travel_wait_minutes": 0, "ot_minutes": 0, "valid": true}],
 "decision": {"rule": "stop when doubling saves < 1% on every fleet; prefer a move bound", "executable_budget_seconds": null,
              "forecast_budget_seconds": null, "max_moves": null, "authority": "open_decision", "decision_ref": "DEC-34"}}
```

Several fleets means different sizes **and** different customer/model mixes and seeds (D-32: next year's fleet is not
today's). A fleet where every candidate ties on cost (`cost_steering = none`) says nothing about the budget; report it and
exclude it from the decision.

## 7. SQL Server objects

- `focus.CandidatePlan.Mode` = `FULL_SOLVE` | `REPAIR`; `StopReason` for repairs — the stop-reason CHECK must accept
  `REPAIR` (see hand-off); the drift and planning records live in the payload.
- `focus.PipelineRun.Mode` = `AUTO | FULL_SOLVE | REPAIR` (the request) and its `StatusReport` carries the planning
  decision, the drift record and the budget split per purpose.
- `focus.PipelineStep` receipts (`schedule_executable`, `schedule_forecast`) carry `DurationMs` per step for the window.

## 8. Failure behavior and reason codes

`REPAIR_NO_INCUMBENT`, `INCUMBENT_TOO_OLD`, `FULL_SOLVE_SHIFT`, `REQUESTED_FULL`, `REQUESTED_REPAIR`, `AUTO_REPAIR`,
`REPAIR_INVALID` (FINAL validation failed; full solve ran), `FIRST_PASS_OVER_BUDGET` (warning). A repair never fails
silently into a stale plan: either a FINAL-valid repair, a FINAL-valid full solve, or no candidate (and the previous
accepted plan stays the head — stage 19).

## 9. Tests to write

`tests/integration/test_plan_repair.py`, `tests/unit/test_planning_mode.py`, `tests/integration/test_search_budget.py`.

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_choose_mode_auto_rules` | shift 1 → FULL_SOLVE_SHIFT; shift 2 with fresh incumbent → AUTO_REPAIR; no incumbent → REPAIR_NO_INCUMBENT; incumbent 13 h old → INCUMBENT_TOO_OLD; `full`/`repair` requests honored | A80 |
| `test_a80_repair_keeps_valid_placements` | nothing changed since acceptance → every hint kept at exact slot and crew; plan valid; stop_reason `repair`, repeatable | A80 |
| `test_a80_late_part_removes_a_kept_slot` | a part's ETA moves past a kept slot → that work re-placed after the part; the aircraft's completion moves later; cost recomputed | A80 |
| `test_kept_placements_never_move_earlier` | a shift ran ahead and freed capacity → kept placements stay; drift check shows the gain | R17.4 |
| `test_repair_redispatch_kept_only_if_strictly_better` | decode 2 equal on every level → decode 1 kept | R17.2 |
| `test_a80_invalid_repair_falls_back_to_full_solve` | corrupt a hint so FINAL validation fails → full solve runs; decision reason `REPAIR_INVALID`; final plan valid | A80 |
| `test_repair_runs_no_search_and_no_solver` | repair receipt: paths include `repair_hints`, exclude `neighborhoods`/`delay_repair`; solver `DISABLED` | R17.3 |
| `test_drift_record_on_auto_full_solve` | auto full solve with an incumbent → drift record with every field; `costs_comparable` false when unknown sets differ | R17.5 |
| `test_a96_budget_split_reported` | every receipt has first_pass_ms, search_ms, search_share, moves, accepted_moves, stop_reason, repeatable | A96 |
| `test_first_pass_over_budget_flagged` | tiny budget → `FIRST_PASS_OVER_BUDGET` flag; validation and scope unchanged | A96 |
| `test_move_bound_runs_repeat_and_clock_runs_are_labeled` | move-bound runs identical across processes; wall-clock stop → `repeatable=false` | R17.8 |
| `test_a79_executable_accepted_before_forecast_starts` (with stage 20) | pipeline timeline: executable acceptance timestamp < forecast schedule start | A79 |
| `test_target_shift_from_cutoff_lead` | cutoff 05:40 with lead 60 → target S1 of that date; cutoff 13:50 → S2; cutoff 22:20 → S3 labeled by its start date | R17.1 |
| `test_repair_rehomes_when_crew_member_absent` | one incumbent crew member's attendance withdrawn → that hint re-placed with a full crew at its earliest feasible slot; `rehomed` = 1 | A80 |
| `test_repair_recomputes_delivery_and_cost_every_shift` | unfinished work returns with remaining minutes → aircraft completion and controllable cost recomputed; forecast shows the new date | R17.4 |
| `test_repair_respects_commitments_first` | defended tasks (offsets 0–2) handled by attempts 1/2 before any hint | R17.2 |
| `test_search_budget_study_outputs_decision_block` | study run on two fleets → JSON with runs and a `decision` block labeled `open_decision` / DEC-34 | R17.8 |
| `test_cost_steering_none_fleet_excluded_from_budget_decision` | a fleet with every rate missing → reported, excluded from the decision rule | R17.8 |
| `test_per_purpose_budgets` | executable and forecast budgets read from policy separately; the forecast budget never makes the executable wait | R17.6 |

## 10. Lessons from the first build (measured on synthetic data)

1. **Repair variants on a 50-aircraft forecast** (≈ 355,000 jobs, 466,000 phases, 1.2 M edges; decode times only):

   | Variant | Decode | Controllable penalty | Repair − full | Aircraft finishing differently |
   | --- | ---: | ---: | ---: | --- |
   | Full solve | 174 s | $115.82M | — | — |
   | Kept slots only (decode 1) | 39 s | $153.0M | +$37.2M | 32, by up to 12.6 days |
   | **Kept slots + cost-of-delay redispatch (the repair)** | **51 s** | **$115.89M** | **+$0.07M (0.06%)** | **6, by up to 1.7 h** |
   | Accepted order only, earliest slot | 32 s | $182.3M | +$66.5M | 30, by up to 14.7 days |
   | Accepted order + redispatch | 66 s | $117.85M | +$2.0M | 13, by up to 1.3 days |

   Holding accepted slots is not what costs money; the **dispatch order** of displaced and new work is, and the cost-of-delay
   redispatch fixes it.
2. **End to end** (incl. candidate build + FINAL validation): forecast full 417 s vs repair 108 s; executable full 214 s vs
   repair 59 s; both valid. Defended commitments unchanged.
3. **The 30-second budget searched nothing at 50 aircraft** (first pass 143 s executable / 340 s forecast, medians over 42
   shifts), while three moves saved 24% at 10 aircraft. Report the split; engineer the first pass; choose the budget by study.
4. **Stability vs cost.** The redispatch kept 48,055 of 92,908 accepted placements at exact slot/crew (decode 1 kept
   81,789); most changes were beyond the defended three days, which a full solve repacks anyway.
5. **A replay is a stress test**: replaying stored shifts where the floor worked a different plan exaggerates churn; real
   shift-to-shift repairs change less.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_planning_mode.py tests/integration/test_plan_repair.py tests/integration/test_search_budget.py
python -m focus.cli schedule --source-run <demo run> --policy <id> --purpose FORECAST --planning repair
python tools/search_budget_study.py --fleets demo,scale51,scale100 --purposes EXECUTABLE,FORECAST --budgets 30,60,120 --moves 0,3,10 --out evidence/17/search_budget.json
```

Evidence (`evidence/17/REPORT.md`): repair receipts (kept/rehomed/deferred), the fallback case, a drift record, the budget
study table with the R17.8 decision recorded as `open_decision` DEC-34, and A80/A96 expected vs observed. STATUS.json
stage 17 → `fixture_verified`.

## 12. Do not

- Do not skip the FINAL validation for a repair, and do not publish an invalid repair.
- Do not move kept placements earlier inside a repair; do not run search or the solver in repair mode.
- Do not tune the budget to one fleet, and do not hide a wall-clock stop behind "repeatable".
- Do not buy speed by relaxing constraints, shrinking scope or extending calendars.

## 13. Hand-off

Stage 20 calls `plan(..., requested_mode=<pipeline --planning>)` for EXECUTABLE then FORECAST and reports the planning
decision, drift and budget split in the pipeline status and the 20-minute window. Stage 30 runs the budget study and the
benchmarks on several fleets. Schema note for the main agent: `CK_CandidatePlan_Stop` must accept `REPAIR` (the first build's
repair stop reason, repeatable), and `optimizer.first_pass_budget_share` and `optimizer.max_repairs` must be registered in the
policy registry.
