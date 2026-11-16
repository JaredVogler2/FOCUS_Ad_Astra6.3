# Prompt 30 — Floor simulation, calibration, scale and performance engineering

> Stage 30 of 31 · Needs: 15–22 (and 20 for window measurements) · Produces: the shift-by-shift floor simulator
> (`focus/sim/`), calibration and search-budget tools, the template and production-shaped benchmark suites with measured
> evidence, the native-acceleration decision (and, if justified, the optional byte-identical native kernel), the optional CP-SAT
> ordering stage, and the scoring lab phases 0–3 (`tools/scoring_lab/`, `focus/sim/traits.py`) · Requirement IDs: C27,
> C66, C67, C47 (timing), C49 (timing), C17/C20 (no shortcut may break them) · Acceptance cases: A70, A96, A97, A146,
> A132, A133, A134, A135, A136

## 1. Why this stage matters

Correct first, complete second, fast third — and now fast. The owner's 20-minute window must hold for a whole fleet that is
whichever aircraft have open work (D-32; 50 is a planning size, not a limit). The first build learned three hard facts on
synthetic data: (1) a pure-Python scheduler was about 20× slower than its native kernel at 5 production-shaped aircraft
(1,141 s vs 56 s), (2) at 50 aircraft the first pass alone used the whole shipped 30-second search budget, so the improvement
search never ran (DEC-34) — and the search was worth a quarter of the late cost on a 10-aircraft forecast, (3) every speed-up had
to be **exact**: no shortcut may prune the only feasible rare-role crew or change a plan. This stage measures, decides and
optimizes without changing a single decision the rules make.

## 2. Read first

| File | Sections | Why |
| --- | --- | --- |
| `docs/reference/10_PIPELINE_AND_OPERATIONS.md` | §3 (window budget table), §9 (C4, C5, C17, C25, C26) | Targets and the conflicts measurements resolve |
| `docs/reference/02_ARCHITECTURE.md` | §10 | Performance levers you implement |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` | §6 (steering), §11 lesson 9 | Why search time matters |
| `docs/reference/03_POLICY_REGISTRY.md` | `optimizer.*`, `solver.*`, `crew.search_bound_combinations`, `pipeline.step_budget_seconds`, §5 (DEC-34 row) | Budgets and bounds |
| `prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md` | R17.7, R17.8, §4 (`tools/search_budget_study.py`) | The receipt split and the doubling rule this stage applies at scale |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` | D-20, D-22, DEC-34, R-12 | Exact-shortcut rule; repair; search budget |
| `docs/reference/08_SCORING_AND_PERFORMANCE.md` | formula and pooling | The simulator scores with this, nothing else (C67) |
| `docs/reference/14_SYNTHETIC_FIXTURES.md` | §8 (`scale_51`, `scale_100/150/300`, `rotating_fleets`) | Fleet generators |
| `docs/reference/16_SCORING_LAB_TESTING_GUIDE.md` | all (build §11–§13; phases 0–3) | The scoring lab this stage builds: candidates, axioms, team archetypes, simulator extensions, experiments, metrics, best response, decision rules |
| `docs/reference/15_SCORING_POLICY_DECISION.md` | §4, §5.5, §6 | Why the lab exists and the proposals SP-B1 … SP-B3 it evaluates (implemented only inside the lab) |
| `fixtures/economics/airline_economic_proxy.csv`, `ticket_revenue_proxy.csv` | — | Rates (D-31) and the synthetic open-order mix |

## 3. Inputs you can rely on

The complete scheduler (stages 13–17) with receipts, the validator (18), publication (19), the pipeline (20), observations and
scoring (21–22), the fixture generators of stage 06 (`build_scale_fixture(n)`), the SQL repository on a disposable SQL Server
2022, and the policy bundles.

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/data/production_fixture.py` | `build_production_fixture(n_aircraft, seed) -> FixtureSources` (production shape, §6.2) |
| `focus/data/fullscale_fixture.py` | `FleetSpec` + `build_fleet(spec)` for the simulator (§6.3), priced with the owner's rates |
| `focus/sim/runner.py`, `engine.py`, `execute.py`, `state.py`, `db.py`, `recognition.py` | The floor simulator (§6.3) writing a SQLite research database (`FOCUS_SIM_DB`) |
| `focus/web/sim_api.py` (+ stage 27 views) | Read-only simulation dashboard operations, labeled `synthetic: true`, `DEMONSTRATION` |
| `focus/engine/max/optimizer/solver.py` | Optional CP-SAT ordering stage (§6.6), default off |
| `focus/native.py` + `native/` (only if §6.5 decides so) | Optional native kernel: protocol number, Python fallback, receipts |
| `tools/benchmark.py` (and `python -m focus.cli benchmark`) | Suites `template`, `production`, `pipeline`; JSON + Markdown evidence |
| `tools/search_budget_study.py` (stage 17's tool; this stage supplies the production-shaped builder behind `--shape production`) | DEC-34 study at scale (§6.4) |
| `tools/calibrate_scores.py` | Calibration reports on stored scores or a simulation DB (§6.7) |
| `tools/right_work_score.py` | DEC-33 proposal as a read-only tool outside `focus/` (never read by `focus/`) |
| `focus/sim/traits.py` (+ hooks in `execute.py`, `state.py`, `db.py`, `runner.py`) | `TeamTraits` and the measurement extensions of `16` §5.1: defect events (`FloorSpec.defect_found`, default 0), execution-log tables `exec_wait` / `exec_defect` and twin runs (off by default; nothing changes when off); and, always on, unit facts `perf_unit`, independent random streams keyed by (run seed, stream, entity) and `--fleet-seed` (default: the run seed). |
| `tools/scoring_lab/` (outside `focus/`) | Scoring lab phases 0–3 exactly as `16` §11 lays out (`candidates.py` exists from stage 22), its specs and `preregistration.yaml` |
| `evidence/30/scoring_lab/` | Axiom report, metric tables, best-response table, run receipts and the synthetic `DECISION_REPORT.md` (labeled synthetic) |
| `docs/execution/SCALE_REPORT.md`, `PERFORMANCE.md`, `NATIVE_DECISION.md`, `SEARCH_BUDGET.md`, `CALIBRATION.md` | Measured evidence with commit, configuration, hardware |
| `evidence/30/` | Raw JSON receipts of every benchmark run |

## 5. Rules

1. **MUST** keep every optimization exact: it may not change any assignment, duty, disposition, commitment outcome, cost or
   decision digest. Each shortcut is pinned by a test against the rule it replaces or a brute-force definition (D-20).
2. **MUST NOT** prune a candidate crew, start time or move in a way that can remove the only feasible choice (rare-role crews,
   C22); bounds (e.g. `crew.search_bound_combinations`) end in *no crew/unknown*, never a relaxed crew.
3. **MUST** measure, for every run: commit, policy ids, configuration, hardware (CPU model, vCPU, RAM), Python and package
   versions, engine (python/native), fleet size, open jobs, all jobs, phases, edges, people, wall time per stage, peak RSS, validity,
   required skips, inventory completeness and the decision digest. Never quote a number without them (C17, C26).
4. **MUST** reach these targets on a 4 vCPU / 16 GB runner, production-shaped fleet of **50 aircraft**: `acquire_admit` ≤ 240 s;
   `schedule_executable` ≤ 420 s including the snapshot load, with the first pass ≤ `optimizer.first_pass_budget_share` (0.5) of
   the EXECUTABLE budget under study, so that the improvement search gets ≥ 150 s (with the 30 s fixture budget the receipt
   flags `FIRST_PASS_OVER_BUDGET` — expected, recorded, and the reason DEC-34 exists); FINAL validation ≤ 60 s; stage + readback
   ≤ 120 s; sign + `usp_AcceptPlan` + read-model bulk insert + `usp_FinalizePlanAcceptance` ≤ 60 s; peak RSS ≤ 8 GB for the
   scheduler, ≤ 4 GB for the stager, ≤ 1 GB for the signer and the web. If a target is missed, record it as a defect with the
   profile — never by shrinking scope, skipping checks or loosening rules (C66).
5. **MUST** make the simulator score every team-shift with `focus.performance.score` (`formula`/`status_and_score`) on the
   frozen goal units — no second formula (C67, A97).
6. **MUST** keep the simulator deterministic: same arguments → identical tables down to decision digests, outcomes and scores.
7. **MUST** label every simulation and benchmark output synthetic; never present it as company performance.
8. **MUST** keep any native kernel optional and byte-identical to the Python reference: protocol-versioned; a missing wheel or
   protocol mismatch runs the Python reference and records `engine {requested, available, used, reason}` in the receipt (never in
   the candidate payload); parity tests in CI (A146); prebuilt into the runner image, never compiled in a live pipeline.
9. **MUST** keep the optional CP-SAT stage a *proposer of job orders* only: the same named decoder, the independent validator and
   the exact comparator judge every probe; it runs only in full solves inside worker runs (never on GET); any timeout, error,
   unavailability or invalid probe returns the same-input baseline with a typed status; `global_optimality_proven` stays false.
10. **MUST** use the same policy keys in the simulator as in production (`optimizer.budget_seconds_by_purpose`,
    `optimizer.max_neighborhood_moves`, `optimizer.max_repairs`, `optimizer.first_pass_budget_share`; no special 3600-second
    budgets); a research run with other values is a labeled experiment with its own policy revision.
11. **SHOULD** apply the first build's exact algorithmic optimizations in the Python reference before any native work (§6.5 list).

## 6. Algorithms and data flow

### 6.1 Template suite (complete-scope correctness at growing size)

`build_scale_fixture(n)` (stage 06) for n = 51, 100, 150, 300: a 14-operation template per aircraft; 16 hard FS edges (a cone
joining two chains at J07 and J13); 4 production teams sharing pools with `max(8, ceil(n/8))` mechanics per team and shift;
certification bundles 60% one / 25% two / 15% three certs; final QA on 3 operations; IP holds on J04 and J09 (two holds each,
45 inspector minutes total); rework on ~12% of aircraft; shortages with and without ECD on ~12%; one aircraft ON HOLD and one
missing standards (both stay blocked with reasons); TST forecast-only virtual support on 1 aircraft in 10; a horizon crossing the
2026-11-01 DST fall-back. Run EXECUTABLE and FORECAST per size with the solver off and on.

Pass criteria: every plan valid with zero required skips; every V1–V9 coverage count non-zero; complete inventory (every census
job one disposition); the blocked aircraft remain blocked with reasons; runtime and RSS recorded. First-build reference (4 vCPU
Xeon 2.1 GHz): 51 aircraft 12.8 s / 15.8 s (EXEC/FORECAST after exact optimizations); 150 aircraft 92.9 s / 108.8 s; 300 aircraft
518.9 s / 568.6 s before optimizations; peak RSS 107 / 259 / 401 MB (solver off). A regression beyond 1.25× the first build on
comparable hardware is a defect to explain.

### 6.2 Production-shaped suite (the window)

`build_production_fixture(n)`: per aircraft ~4,500 baseline tasks over positions 0–3 plus roll-out; 3,000 rework tasks (30% open);
~22,000 model-level dependencies plus rework and part links (~27,000 total); one station window per position; teams and QA shared
fleet-wide; ~20% of open work behind late parts. Sizes 1, 5, 10, 25, 50. Measure the full executable path inside the pipeline
(`benchmark --suite pipeline`): admission, schedule (load, first pass, search), FINAL validation, stage + readback, sign + accept +
read model, and the forecast path separately.

First-build reference: 1 aircraft native 10.2 s (first pass 4.7) vs Python 47.7 s; 5 aircraft native 55.9 s (first pass 24.2) vs
Python 1,141 s; 50 aircraft (298,009 jobs, 445,688 phases, 1,258,325 edges, 2,178 people): admission 79.5 s, seed 154.6 s,
cost-of-delay redispatch 129.4 s, three moves 135.8 s, final validation 44.1 s, plan 494.4 s, peak 5.9 GB; executable first pass
median 143 s; repair end-to-end 59 s executable / 108 s forecast. Your targets are in Rule 4.

### 6.3 Floor simulator

```
python -m focus.sim.runner --aircraft 50 --days 14 --db runtime/sim/fleet.db \
       [--purposes EXECUTABLE,FORECAST] [--planning auto|full|repair] [--seed 20261026]
```

Per shift (3 per day): (1) attendance (planned absence 3% at the first shift of a day); (2) pull keyed upserts/removals into
`src_<dataset>`; (3) admit at the cut = shift start − `pipeline.cut_lead_before_shift_minutes` (20, not the first build's 15);
(4) plan both purposes with the production optimizer and policy (previous valid plan of each purpose is its incumbent; 3-day
commitments defended); (5) validate independently — only valid plans become incumbents; an invalid EXECUTABLE plan means no
dispatch that shift; (6) freeze goals from each valid EXECUTABLE plan; each team-shift is judged against the last plan finalized at or before
its start (D-26, R-15; if none, the first plan finalized covering the day stands in);
(7) publish both plans to tables; (8) execute EXECUTABLE assignments starting in the shift with the floor model; (9) score every
team-shift with `score.py` after claims are decided by a simulated reviewer who approves only when the evidence holds;
(10) feed back finished work, new rework, part arrivals/slips, new undated shortages and datings. Work done after the cut reaches
the source only at the next admission (`DONE_BEFORE_SHIFT`).

`FleetSpec` defaults (normative copy: `14_SYNTHETIC_FIXTURES.md` §8a): lines 1201–1250, stations 740–744 (744 = roll-out and due proxy), 7 days per station, 4,500 baseline tasks
per minor-model network, 22,000 edges (98% FS), 3,000 rework per aircraft (30% open), 30 teams of 10–30 mechanics per shift on
three shifts plus QA sized to the inspection load, utilization 0.90, late parts 20% (delays 70% 1–3 days, 25% 4–7, 5% 8–14),
horizon 120 days. Customer/model mix from `ticket_revenue_proxy.csv` open orders; **lateness priced with
`airline_economic_proxy.csv` (D-31)**; a customer/model with no rate gets no synthetic aircraft.

`FloorSpec` defaults (deviations are labeled experiments): duration lognormal σ 0.15; late absence 0.01 per person-shift;
part slip 0.15 (1–3 days); QA reject 0.04; new undated shortage 0.02 per aircraft-shift; dating 0.4 per shift; OOS work 0.15
(discretionary share 0.6, charged once); deviation 0.05; pull-ahead 0.35 (team with ≥ 2 idle hours, horizon 600 min);
unannounced slip 0.5; kit shortage 0.003; upstream defect 0.35. Optional `TeamTraits`, defect events and execution-log
tables for measurement studies only (`16` §5.1): off by default, and a run with them off is identical to one built without
them. Randomness is always drawn from independent streams keyed by (run seed, stream, entity), and the fleet seed is
separate from the run seed (`--fleet-seed`, default the run seed).

The simulator's SQLite tables (`sim_run`, `sim_shift`, `plan_*`, `exec_*`, `perf_*`, `method_*`) are a research store, never a
FOCUS authority. The dashboard refuses an outdated database (`SIMULATION_SCHEMA_OUTDATED`) and shows `SIMULATION_NOT_RUN`
with the build command when absent.

### 6.4 Search-budget study (DEC-34)

`python tools/search_budget_study.py --fleets rotating_fleets --shape production --aircraft 10,25,50 --purposes
EXECUTABLE,FORECAST --budgets 30,60,120,240,480,960 --moves 0,3,10,40,400 --repairs 0,2,5,20 --rates owner|flat --out
evidence/30/search_budget.json`: for each fleet and configuration record `first_pass_ms`, `search_ms`, `search_share`, `moves`,
`accepted_moves`, `stop_reason` and the controllable late cost at the owner's rates.
Decision rule (for the owner): the forecast gets the largest budget that ends ≥ 10 minutes before the next run's cut; the
executable gets what the window leaves after the other steps; stop raising a budget when doubling it saves < 1% on every fleet;
set the move bound so a run normally stops on moves (repeatable), with the deadline as a safety stop. First-build evidence on one
10-aircraft forecast: first pass $1,779,625 → 3 moves + 2 repairs $1,351,099 (−24.1%) → 10 moves + 5 repairs $1,333,078 (−25.1%);
a flat-rate first pass was $1,369,330. Write `SEARCH_BUDGET.md` with the recommended `optimizer.budget_seconds_by_purpose`,
`optimizer.max_neighborhood_moves` and `optimizer.max_repairs` values as a proposed policy revision (values labeled
`open_decision`, DEC-34, R17.8) for the owner; do not change the bundle without the decision.

```
doubling_rule(results):                         # results[fleet][purpose][budget] = controllable cost (exact Fraction)
    for purpose in (EXECUTABLE, FORECAST):
        b = smallest budget whose first pass ends within first_pass_budget_share × b on every fleet
        while 2b is measured and 2b fits the purpose's ceiling:   # EXECUTABLE: step budget − measured load; FORECAST: next cut − 10 min
            saving = max over fleets of (cost[b] − cost[2b]) / cost[b]
            if saving < 1%: break                # stop when doubling saves < 1% on every fleet
            b = 2b
        moves = largest move bound whose runs stop on MOVE_LIMIT (not DEADLINE) in ≥ 95% of runs at budget b
        propose(purpose, budget=b, max_neighborhood_moves=moves, evidence=rows used)
```

### 6.5 Native-acceleration decision

1. Implement the exact Python optimizations first (each pinned by a test): whole time-slot search per phase in one call with every
   opening tried; exact start skipping (skip a start when fewer qualified, bookable people than the demand exist, within the
   activation cap headroom; re-run the last skipped attempt in full to recover the exact reason when a phase ends unplaced);
   person-conflict and cap pre-checks before full crew search; shallow transaction snapshots of only mutated containers;
   keyed-bisect cross-shift overlap; whole-shift-window qualification memo (validity is interval-monotone); memoized transport ids;
   snapshot verified once per process; streamed record hashing; V9 parts check in one topological pass; no quadratic competitor
   lists; cached datetime conversions.
2. Measure the production-shaped suite at 5 and 50 aircraft with the Python reference.
3. **Decision gate:** if `schedule_executable` at 50 aircraft cannot meet Rule 4 with the Python reference, build the native kernel
   (the first build's evidence — ~20× at 5 aircraft — says you should expect to). Scope it to the measured hot paths only:
   (a) the per-phase slot + crew search on the duty ledger (`Ledger.search`, `choose_crew`, `candidate_starts`), (b) canonical
   JSON encoding and hashing. Record the decision, measurements and alternatives in `NATIVE_DECISION.md`.
4. Native kernel contract: Rust crate built with maturin as an abi3 wheel for CPython ≥ 3.12 (`focus_native`), exporting a
   `PROTOCOL` integer that must equal `focus/native.py`'s; the Python reference stays the definition; any input the kernel does not
   support falls back to Python. A rule change is made in four places — policy, Python reference, native kernel, tests — and the
   parity suite fails if one is missed.
5. Parity suite (A146): 4 seeds × 450 random ledger operations (insert/remove/swap/search) compared op by op; the demo fixture
   with 20 moves; the template fleet at 12 aircraft; the production shape at 1 aircraft; canonical bytes of 10,000 random documents;
   speculative move decoding (if used) must accept exactly the sequential sequence.

### 6.6 Optional CP-SAT ordering stage

Pooled relaxation (placed phases, durations, hard graph with lags, job/CS/release floors, team capacity, completion objective
weighted by economics; no named people, qualifications, travel, budgets, breaks or shift windows) → job orders (by relaxation start
and by relaxation completion) as probes for the named decoder → validator → exact comparator; a probe is accepted only when it is
strictly better at a substantive level. Statuses: `DISABLED, UNAVAILABLE, TIMEOUT, UNKNOWN, INFEASIBLE, MODEL_INVALID,
INVALID_CANDIDATE, NOT_BETTER, CANCELLED, ERROR, IMPROVED`. Bounds `solver.budget_seconds` (20), `max_probes` (2),
`max_memory_mb` (2048), `num_workers` (1). Switches: policy `solver.enabled` and `FOCUS_SOLVER_ENABLED`. First-build results on
template fleets: improvements at 51 (travel), 100 and 300 aircraft (controllable cost), NOT_BETTER at 150; probes moved 1,200–7,700
placements (churn). Enabling it in production is the owner's decision (OPT-01) after a shadow run.

### 6.7 Calibration

`tools/calibrate_scores.py store --from D --to D` (stored evaluations) and `sim DB` (simulation): extra-work credit sensitivity
(rate 0.5–1.0), band proposals from the score distribution (DEC-23), scores by shift number, week-to-week stability, the swap watch
(unplanned minutes beside planned work missed with no reason on record, DEC-20), stale plans (shifts scored against a late plan),
`DONE_BEFORE_SHIFT` share, a supervisor-grade check sample without scores, and the `--lead 20` cut lead. Write `CALIBRATION.md` as
proposals for the owner; nothing changes the grading bundle without a decision.

### 6.8 Benchmark receipt (one JSON document per run; `evidence/30/<suite>/<size>/<engine>.json`)

```json
{
  "schema_version": 1, "suite": "template|production|pipeline", "fleet": "scale_51", "seed": 20261026,
  "commit": "<git sha>", "dirty": false, "policy": {"rebuild-v1": "<semantic sha>", "grading-demo-v1": "<semantic sha>"},
  "config": {"purposes": ["EXECUTABLE", "FORECAST"], "planning": "full|repair", "budget_seconds": 30, "max_moves": 400,
             "max_repairs": 20, "solver": "off", "engine_requested": "python|native"},
  "hardware": {"cpu_model": "...", "vcpu": 4, "ram_gb": 16, "os": "...", "python": "3.12.x", "packages_sha": "<lock sha>"},
  "engine": {"requested": "native", "available": true, "used": "native", "reason": null, "protocol": 3},
  "fleet_counts": {"aircraft": 51, "open_jobs": 0, "all_jobs": 0, "phases": 0, "edges": 0, "people": 0},
  "stages_ms": {"load": 0, "first_pass": 0, "delay_repair": 0, "neighborhoods": 0, "solver": 0, "final_validation": 0,
                "stage_readback": 0, "sign_accept_finalize": 0},
  "search": {"first_pass_ms": 0, "search_ms": 0, "search_share": "0.00", "moves": 0, "accepted_moves": 0,
             "stop_reason": "MOVE_LIMIT", "repeatable": true, "flags": []},
  "peak_rss_mb": {"scheduler": 0, "stager": 0, "signer": 0, "web": 0},
  "validity": {"valid": true, "violations": 0, "required_skips": 0, "coverage_nonzero": true, "inventory_complete": true},
  "decision_digest": "<sha256>", "global_optimality_proven": false, "synthetic": true
}
```

Counts that are not known are `null`, never 0. Ratios are decimal strings. A receipt without `commit`, `config` or `hardware`
fails the suite (`BENCHMARK_INVALID`).

### 6.9 Pipeline-suite protocol (SQL Server 2022, per-role processes)

1. Install the schema on a fresh disposable database (`tools/verify_sql_server.sh`), load the production-shaped fixture through the
   SQL repository, create one login per role.
2. Run the plan part exactly as stage 20 does — one process per role with its own `FOCUS_ROLE` and login — three times per size
   (one cold, two warm); report median and maximum per step and peak RSS per role process.
3. Record per table: rows written, batches, seconds, rows/s for the bulk paths (snapshot projections; the read model between
   accept and finalize). The executable read model at 50 aircraft is ~40,000 assignments and ~115,000 duties (first build).
4. Compute the window from the stage receipt's as-of to the finalize commit (stage 20 `window`), with `step_seconds` and
   `over_step_budget`; a size whose window exceeds 20 minutes is a defect with its profile, never a reason to skip a step.

### 6.10 Regression guard (nightly)

`tools/benchmark.py compare --baseline evidence/30/baseline.json --run <receipt>` fails with `REGRESSION` when a stage time
exceeds 1.25× or peak RSS 1.20× the baseline on the same hardware class, or when the decision digest of a deterministic suite
(move-bound stops, fixed seed) differs from the baseline at an unchanged policy and algorithm version — speed work must never
change a decision (Rule 1). A new baseline is accepted only by a reviewed commit that updates `baseline.json` with its reason.

## 7. SQL Server objects

Benchmarks of the `pipeline` suite run against the disposable SQL Server 2022 with the SQL repository: they exercise bulk writes of
snapshot projections (S05–S07) and the plan read model (`focus.PlanAssignment`, `PlanCrewMember`, `PlanDuty`,
`PlanJobDisposition`, `PlanAircraftOutcome`, `CommitmentResult`, `PlanProjectionManifest`) between `usp_AcceptPlan` and
`usp_FinalizePlanAcceptance` (batched inserts, no long transaction holding the publication applock), and `focus.PipelineRun`
window fields (measured to the finalize commit, exactly as stage 20). Record rows written and seconds per table; at 50 aircraft the executable read model is ~40,000 assignments and
~115,000 duties (first-build counts) — the bulk path must keep `sign_accept_executable` ≤ 60 s. The simulator uses its own SQLite
file, never the FOCUS schema.

## 8. Failure behavior and reason codes

| Code | Meaning |
| --- | --- |
| `FIRST_PASS_OVER_BUDGET` | First pass used more than `optimizer.first_pass_budget_share` × budget (receipt flag from stage 15/17; a performance defect to fix at production budgets, expected at the 30 s fixture budget) |
| `REGRESSION` | A guarded metric exceeded its baseline threshold (§6.10); nightly job fails with the diff |
| `OVER_STEP_BUDGET` | A pipeline step exceeded `pipeline.step_budget_seconds` |
| `NATIVE_PROTOCOL_MISMATCH`, `NATIVE_UNAVAILABLE` | Python reference used; reason in receipt |
| `PARITY_FAILURE` | Native and Python outputs differ (CI failure, never shipped) |
| `SIMULATION_SCHEMA_OUTDATED`, `SIMULATION_NOT_RUN` | Dashboard states |
| Solver statuses | §6.6 |
| `BENCHMARK_INVALID` | A benchmark plan was invalid, skipped a required check, lost a job, claimed optimality or engines disagreed (exit 1) |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `tests/bench/test_template_suite.py::test_51_aircraft_complete_and_valid` (default suite) | GIVEN the 51-aircraft template fleet WHEN EXECUTABLE and FORECAST are scheduled THEN valid, zero required skips, every census job one disposition, the ON HOLD and missing-standards aircraft blocked with reasons, runtime and RSS recorded | A70 |
| `--benchmark-sizes 100,150,300` (opt-in) | same at larger sizes | A70 |
| `tests/bench/test_solver_fallback.py::test_timeout_returns_same_input_baseline` | GIVEN solver on with a 0.001 s budget THEN status TIMEOUT and the final candidate equals the baseline byte for byte | A70 |
| `tests/unit/test_exact_shortcuts.py::*` | Each optimization vs its brute-force definition on random cases (person conflict, cap pre-check, start skipping, qualification memo, bisect overlap) | — |
| `tests/integration/test_search_split.py::test_receipt_reports_first_pass_and_search` | THEN `first_pass_ms`, `search_ms`, `search_share`, `moves`, `accepted_moves`, `stop_reason`, `repeatable` present for both purposes; `FIRST_PASS_OVER_BUDGET` set exactly when the first pass exceeds the policy share | A96 |
| `tests/bench/test_receipt_schema.py::test_every_benchmark_receipt_is_complete` | GIVEN any suite output THEN it validates against §6.8 (no number without commit, configuration and hardware) | — |
| `tests/bench/test_regression_guard.py::test_threshold_and_digest_guard` | GIVEN a baseline and a run 1.3× slower or with a different decision digest THEN `REGRESSION` with the metric named | — |
| `tests/unit/test_budget_study.py::test_doubling_rule_on_synthetic_costs` | GIVEN costs where doubling saves 3%, 1.5%, 0.8% on the worst fleet THEN the proposal stops at the third budget and labels it `open_decision` | A96 |
| `tests/bench/test_pipeline_suite.py::test_window_measured_to_finalize` (marked `sql`) | GIVEN the pipeline suite on SQL Server THEN `window.plan_and_dashboard_ready_utc` equals the finalize time, per-table insert seconds recorded | A81 |
| `tests/integration/test_fleet_simulation.py::test_team_scores_are_the_canonical_formula` | GIVEN a 3-aircraft, 2-day simulation THEN every `perf_team_shift` score equals `score.formula` on the frozen units | A97 |
| `::test_simulation_is_deterministic` | Same arguments twice → identical decision digests, outcomes and scores | — |
| `::test_work_finished_after_the_cut_counts_once_in_its_own_shift` | THEN `DONE_BEFORE_SHIFT` in the next shift, never earned twice | A83 |
| `tests/native/test_parity.py::*` (when native exists) | §6.5 item 5 | A146 |
| `tests/native/test_fallback.py::test_protocol_mismatch_uses_python` | GIVEN a wrong protocol THEN Python runs and the receipt says `engine.used = python` with the reason | A146 |
| `tests/scoring_lab/*` | Every test of `16` §12 (parity with `score.py`, axioms and their expected failures, SC2 vectors and excusal counterexamples, TAX10 and `capacity_recovered` vectors, determinism, independent streams, traits-off identity, archetype sanity, harm attribution, metrics, decision rules, private outputs, no import from `focus/`) | A132–A136 |

## 10. Lessons from the first build

1. **Python alone did not fit the window at production shape**, and the native kernel did — but only after the algorithmic,
   exact optimizations (time-slot search per phase, start skipping, hashing less) cut crew attempts from 1.28 million to one per
   phase. Do the exact algorithmic work first; then decide native on evidence.
2. **The 30-second budget was a fixture value that became a production trap.** At 50 aircraft the first pass took 143 s
   (executable) and 340 s (forecast), so the search never ran.
3. **Benchmarks were quoted without configuration** and later contradicted each other (open vs all jobs, 15- vs 20-minute leads,
   different commits). Every number now carries its configuration.
4. **The simulation used a different budget (3,600 s) than production**, so its timings and plans were not production's. Same
   policy keys now.
5. **Repair is the cheap path** between daily full solves: 51 s decode vs 174 s at 50 aircraft for +0.06% cost, but stability
   differs (redispatch kept 48,055 of 92,908 placements exactly). Measure both cost and churn.
6. **The solver helped sometimes and churned a lot.** Keep it a proposer judged by the same comparator, off by default.
7. **Memory was mis-projected** (14–15 GB projected vs 7.5 GB measured). Measure peak RSS per role; 16 GB runners suffice, 8 GB do
   not, at 50 aircraft.

## 11. Acceptance gate

```bash
python -m focus.cli benchmark --suite template --sizes 51 --engine python --out evidence/30/template-51
python -m focus.cli benchmark --suite template --sizes 100,150,300 --engine both --out evidence/30/template   # opt-in, long
python -m focus.cli benchmark --suite production --sizes 1,5,10,25,50 --engine both --out evidence/30/production
python -m focus.cli benchmark --suite pipeline --sizes 50 --out evidence/30/pipeline-50     # SQL Server 2022 required
python -m focus.sim.runner --aircraft 50 --days 14 --db runtime/sim/fleet.db
python tools/search_budget_study.py --fleets rotating_fleets --shape production --aircraft 10,25,50 --purposes EXECUTABLE,FORECAST \
       --budgets 30,60,120,240,480,960 --moves 0,3,10,40,400 --repairs 0,2,5,20 --rates owner --out evidence/30/search_budget.json
python tools/benchmark.py compare --baseline evidence/30/baseline.json --run evidence/30/production/50/native.json
python tools/calibrate_scores.py sim runtime/sim/fleet.db --out evidence/30/calibration
pytest -q tests/bench tests/integration/test_fleet_simulation.py tests/integration/test_search_split.py tests/unit/test_exact_shortcuts.py tests/unit/test_budget_study.py
pytest -q tests/native            # if the native kernel was built
python -m pytest -q tests/scoring_lab
python -m tools.scoring_lab axioms --candidates all --out evidence/30/scoring_lab/axioms
python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/smoke.yaml --workers 2
# manual or weekend: EX1/EX2/EX4–EX6 (16 §5.7), then
python -m tools.scoring_lab metrics --facts runtime/scoring_lab --out evidence/30/scoring_lab/metrics
python -m tools.scoring_lab decide --prereg tools/scoring_lab/preregistration.yaml --metrics evidence/30/scoring_lab/metrics --out evidence/30/scoring_lab/DECISION_REPORT.md
```

Expected: every benchmark plan valid with zero required skips and complete inventory; Rule 4 targets met at 50 aircraft or each
miss recorded as a defect with its profile and plan; parity green; simulation deterministic with canonical scores. Write
`SCALE_REPORT.md`, `PERFORMANCE.md`, `NATIVE_DECISION.md`, `SEARCH_BUDGET.md`, `CALIBRATION.md` and `evidence/30/REPORT.md`
(all with commit, configuration and hardware); set stage 30 to `fixture_verified`. Live timings stay `blocked_live` until the
company loader and non-production SQL Server exist (source pull time, real crowding and certificate bundles are what synthetic
runs cannot show).

## 12. Do not

- Do not shrink scope, skip checks, cap crews or loosen any rule to meet a time target.
- Do not tune any setting to one fleet (D-32) — measure several seeds and sizes.
- Do not let native code define behavior; the Python reference is the definition.
- Do not compile native code in a live pipeline.
- Do not quote a timing without commit, configuration and hardware.
- Do not let the simulator or a calibration tool compute a score with anything but `score.py`, or present synthetic results as
  company performance. The scoring lab's candidates other than SC0 are proposals measured in `tools/`; none enters
  `focus/` without the owner's decision (OD-21).

## 13. Hand-off to the next stage

Stage 31 consumes the evidence (A70, A96, A97, A146), the native decision, the proposed `optimizer.*` revision (DEC-34) and calibration
proposals for the owner, the scoring lab with its synthetic decision report (`16` §13), and folds the benchmark suites into release acceptance (the 51-aircraft template run in the default suite;
larger sizes and the production shape in the nightly job).
