# Prompt 15 — Whole-fleet scheduler (rich MAX)

> Stage 15 of 31 · **Needs:** 11 (graph), 12 (phases/QA), 13 (ledger/crews), 14 (economics) · **Produces:**
> `focus/engine/model.py` (`EngineContext`), `focus/engine/projections.py`, `focus/engine/max/optimizer/{greedy,urgency,
> repair,continuity,neighborhoods,solver,orchestrator}.py`, the `schedule` and `benchmark` CLI commands, `focus.CandidatePlan`
> rows · **Requirement IDs:** C01, C23, C26, C27, C43, C46, C47, C66 · **Acceptance cases:** A26, A38, A44, A45, A47
> (search paths), A70, A79, A96, A33 (scheduling side: stage 12 builds the QA phases; the inspector-overlap and retained-crew
> WAIT parts are proved only once phases are placed here)

## 1. Why this stage matters

This is the scheduler. In one deterministic procedure it places every placeable phase of **every aircraft with open
work** (D-32) through delivery, on named crews in one shared duty ledger, honoring every constraint of
`docs/reference/06_SCHEDULING_CONSTRAINTS.md`, and then improves the plan against the owner's objective — exact
late-delivery dollars under the lexicographic order of `docs/reference/05_ECONOMIC_OBJECTIVE.md`. It is not AI and not a
black box: a neutral list-scheduling seed, an economic redispatch steered by each aircraft's cost of delay, bounded delay
repair and a seeded neighbourhood search, where every retained candidate must pass the independent validator and be
**strictly better** under the exact comparator. The first build proved the approach works and also proved two traps:
an "optimizer" that only prints a cost after an economically neutral schedule is not optimizing anything, and a search
whose first pass eats the whole time budget never improves the plan (DEC-34). This prompt builds the real thing and makes
both traps visible in every receipt.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` (all; §5 comparator, §6 steering, §7 two plans, §9 status, §13 interfaces) | The objective, the comparator and the interfaces you consume from stage 14 |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` §1–§5 | Every constraint, its authority and its proof |
| `prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md` §4, §6 | `DutyLedger`, `choose_crew` — the only way to book people |
| `prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md`, `11_PRECEDENCE_REWORK_AND_PARTS.md`, `12_QUALITY_AND_PHASES.md` | The `Shift`, graph, release-floor and phase interfaces |
| `prompts/16_COMMITMENTS.md` §4–§6, `17_PLAN_REPAIR_AND_SEARCH_BUDGET.md` §6 | How defended tasks and repair hints enter the decoder you build here |
| `docs/sql/08_focus_planning.md` (`focus.CandidatePlan`, `focus.ValidationReceipt`) | Where candidates and receipts are stored |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` A26, A38, A44, A45, A47, A70, A79, A96 | Exact acceptance wording |

## 3. Inputs you can rely on

- An immutable, admitted `PlanningSnapshot` (stage 06) with jobs, typed phases (WORK segments, IP_QA, FINAL_QA,
  OTHER_BUYOFF, zero-work RELEASE), typed edges with signed lags (stage 11), part milestones and floors, durations and role
  demands (stage 09), requirements/holdings (stage 08), pools/windows/carry-in (stage 07), line calendars and shifts,
  same-run CS facts (stage 10), the census with initial dispositions, and the incumbent reference.
- `focus/eligibility.py`, `focus/calendar.py`, `focus/data/graph.py` services (single rule authorities).
- `focus/engine/ledger.py`, `travel.py`, `crew_selection.py` (stage 13).
- `focus/economics/` (stage 14): `build_economics`, `EconomicsRegistry.penalty/marginal/derive_priority_weights`,
  `evaluator.aircraft_completions/line_costs/summarize/objective_status`, `valuation/criticality.py`.
- `focus/validation/plan.py::validate` with `GATE_CHECKS` — built in stage 18. Until stage 18 lands, run with the gate
  **on** against the validator's fixture subset only if it exists; never ship this stage with the gate off. (Order the
  work so stage 18's V1–V9 core exists before you claim this stage `fixture_verified`.)

## 4. Deliverables

### 4.1 `focus/engine/model.py` — `EngineContext`

```python
class EngineContext:
    @classmethod
    def build(cls, snapshot: PlanningSnapshot, policy: Policy, purpose: Purpose, services) -> "EngineContext": ...
    snapshot, policy, purpose, site, cutoff_minute: int
    jobs: dict[job_id, Job]; phases: dict[phase_id, Phase]; job_phases: dict[job_id, list[Phase]]; job_chain: dict[job_id, ...]
    preds: dict[phase_id, tuple[Edge]]; succs: dict[phase_id, tuple[Edge]]          # typed FS/SS/FF/SF with signed lag, hard only
    releases: set[milestone_id]                                                     # zero-work part/QA/rework release milestones
    dispositions: dict[job_id, Disposition]                                         # admission dispositions (census)
    placeability(job_id) -> Placeability(satisfied: bool, placeable: bool, conditional: bool, reasons: tuple[str])
    job_floor(job_id) -> (minute, notes)        # max(cutoff, FIRST_AVAILABLE, same-run CS earliest)
    job_latest(job_id) -> minute | None          # CS hard latest where policy declares one (cs.hard_latest = NONE today)
    release_floor(milestone_id) -> (minute | None, conditional: bool, reason)   # purpose-aware (stage 11)
    line_shifts(line) -> list[Shift]             # eligible shifts within admitted calendar bounds only, time order
    pools, pool_for(team, shift), pool_members(pool_id), windows, travel, shift_policy
    tails: dict[phase_id, int]                   # CPM tail: work minutes on the critical chain from the phase to its aircraft's last release
    qualifies(...), qualifies_within(...), usable_applicable(...), crew_reserve()    # stage 13 contract
    new_ledger() -> DutyLedger                    # windows, travel, pool caps (85% rule), counted kinds, tools, locked carry-in
```

Purpose-specific placeability (D-02 capability rules): **EXECUTABLE** admits only confirmed facts (received parts, real
people with ATTENDANCE_CONFIRMED/SCHEDULED_ROSTER availability, known requirements, located QA holds, confirmed CS date
semantics); **FORECAST/SCENARIO** additionally admit conditional ETAs at their precision floors, INFERRED_NOMINAL and
SYNTHETIC availability (virtual MHE/PSC/TST pools), each flagged conditional on the placement.

### 4.2 `focus/engine/max/optimizer/greedy.py` — the named decoder

```python
LEAD_DEFENDED, LEAD_CONE, LEAD_HINT, LEAD_OTHER = 0, 1, 2, 3       # dispatch classes ahead of the caller's priority key
@dataclass(frozen=True) class DefendedTask: phase_id, incumbent_assignment_id, shift_id, start: int, crew: tuple[str], day_offset: int
@dataclass(frozen=True) class PhasePlacement: phase_id, job, line, kind, start, end, crew, shift_id, pool_id, segments,
                                             assignment_id, conditional, committed, commitment_outcome, notes
@dataclass class DecodeResult: ledger, placements, deferred: dict[phase_id, reason], satisfied: dict[phase_id, minute],
                               milestones: dict[id, minute], waits: dict[phase_id, minutes], commitment_results: list,
                               attempts, kept, rehomed, paths_used: set[str]
class Decoder:
    def __init__(self, ctx, priority: Callable[[str], tuple], *, defended=None, committed=None, hints=None): ...
    def run(self) -> DecodeResult: ...
```

### 4.3 Other optimizer modules

- `urgency.py` — `OpenClock`, `cost_of_delay`, `long_waits` exactly as `05_ECONOMIC_OBJECTIVE.md` §6
  (`COD_STEP_MINUTES = 360`, `COD_DECAY[i] = round(exp(-i/4)·10⁶)`, `LONG_WAIT_MINUTES = 480`, `LONG_WAIT_FOCUS = 40`).
- `repair.py` — `RESOURCE_REASONS = ("NO_FEASIBLE_PLACEMENT", "CREW_", "ACTIVATION_CAP", "PERSON_OVERLAP",
  "TRAVEL_INFEASIBLE", "REGULAR_CAP", "OT_CAP")`; `repairable_jobs(deferred, phase_job)` (resource deferrals only; never
  source/safety blocks; never `PREDECESSOR_UNPLACED`).
- `continuity.py` — `continuity_breaks(placements) -> {job: crew changes between consecutive WORK segments}`.
- `neighborhoods.py` — `Move(kind in {"swap","boost","line"}, jobs, note)`; `Competition(team_jobs)`;
  `PriorityState.apply(move, peers) -> PriorityState` (only dispatch ranks change); `generate(rng, team_jobs, line_jobs,
  focus_jobs, wait_jobs) -> Move | None`.
- `solver.py` — optional, default off (`solver.enabled = false`, `FOCUS_SOLVER_ENABLED` unset): a CP-SAT pooled relaxation
  that only **proposes job orders** to the same named decoder; statuses `DISABLED, UNAVAILABLE, TIMEOUT, UNKNOWN,
  INFEASIBLE, MODEL_INVALID, INVALID_CANDIDATE, NOT_BETTER, CANCELLED, ERROR, IMPROVED`; proof scope
  `POOLED_RELAXATION_ORDER_ONLY`; imported lazily.
- `orchestrator.py` — `MaxOptimizer`, `Evaluation`, `MaxRun`, `StageMetric`, `build_candidate`, `receipt` (it imports
  `key_levels`, `evaluate_key`, `improved_level` and `better` from stage 14's `comparator.py`; never a second copy),
  `decision_digest`; `ALGORITHM = "FOCUS-rich-MAX"`, `VERSION`, `PROOF = "HEURISTIC_NO_PROOF"`, `SPECULATION = 3`.
- `focus/engine/projections.py` — aircraft completion projections for receipts and the forecast views.

### 4.4 CLI

```bash
python -m focus.cli schedule --source-run <id> --policy <id> --purpose EXECUTABLE|FORECAST \
       [--budget-seconds N] [--max-moves N] [--planning auto|full|repair] [--solver on|off] [--seed N]
python -m focus.cli benchmark --complete-scope --sizes 51,100,150,300 --solver off [--purposes EXECUTABLE,FORECAST]
```

`schedule` runs the optimizer on the admitted snapshot of the source run, runs the FINAL validation (stage 18), stores the
candidate (`focus.CandidatePlan`) and its receipts (`focus.ValidationReceipt`), prints a schema-versioned JSON receipt and
exits non-zero when the candidate is invalid or the input unready. It **never** stages, signs or publishes (stage 19).
`benchmark` runs each size in its own process and writes `evidence/<stage>/benchmark_*.json`.

## 5. Rules

- **R15.1 (C46, C27)** Scope is the complete WIP census of the snapshot. Every census job ends with exactly one disposition;
  blocked, quarantined and excluded jobs stay in the output with reasons. No line cap, no "top N", no calendar extension.
- **R15.2** `MaxOptimizer` is the **one** scheduling entry point for full solves, repairs and scenarios. The economic
  redispatch must be reachable on every full solve; a neutral seed with a cost printed after it is not a MAX run.
- **R15.3 (C01, C38)** The decoder never treats a missing, unknown, unplaced or cyclic predecessor as satisfied. A phase
  whose hard predecessor is unplaceable is deferred `PREDECESSOR_UNPLACED: <pred> (<cause>)`; phases that never become ready
  are `PREDECESSOR_CYCLE_OR_UNRESOLVED`. An in-progress phase keeps every incoming incomplete predecessor edge (A26).
- **R15.4 (C26)** Every placement floor includes the job floor (cutoff, `FIRST_AVAILABLE`, same-run CS earliest), every hard
  typed predecessor (FS/SS on the start, FF/SF on the end, signed lag kept) and every part-release floor allowed for the
  purpose — on every scan, every mutation path and every status (idle and in-progress alike).
- **R15.5** People are booked only through `choose_crew` and the shared `DutyLedger` (stage 13). No fallback crew, no cap
  relaxation, no precedence voiding on any path.
- **R15.6 (C23)** Dispatch classes, in order: `LEAD_DEFENDED` (ready defended commitments), `LEAD_CONE` (hard-edge
  ancestors of defended phases), `LEAD_HINT` (repair hints, in incumbent start order), `LEAD_OTHER` (everything else, by
  the caller's priority key). A defended phase that fails both attempts is requeued at ordinary priority
  (`DEFENSE_FAILED_REQUEUED`) so feasible commitments go first; it then gets a minimal audited move or deferral.
- **R15.7 (C43)** Candidates are compared only by the exact comparator of `05_ECONOMIC_OBJECTIVE.md` §5 with levels from
  policy `objective.order` (validated: exactly the six levels); no monetary tolerance; a candidate is kept only if it is
  **strictly better**, loses no commitment the best kept (KEPT stays KEPT; CREW_CHANGED stays KEPT or CREW_CHANGED), and —
  at or after the cost levels — has an unknown-cost aircraft set equal to or a strict subset of the best's.
- **R15.8** Validity before comparison: every retained candidate on every path (seed, economic redispatch, delay repair,
  each neighbourhood move, solver probe) passes the independent validator with `GATE_CHECKS`; an invalid candidate is rolled
  back and logged in `validator_rejections`; any valid candidate beats an invalid best.
- **R15.9 (C27)** Priority weights come only from `EconomicsRegistry.derive_priority_weights` on the neutral seed's
  projected completions (an aircraft with a rate and a due but unknown completion is weighted at its due instant); cost of
  delay = weight × slack decay. Weights only order the search; acceptance always recomputes exact complete-fleet costs.
- **R15.10 (C47)** EXECUTABLE and FORECAST are separate runs on the same snapshot with purpose-specific placeability. The
  scheduler must allow the pipeline to schedule, validate and accept the EXECUTABLE plan **before** the FORECAST starts, and a
  FORECAST failure never invalidates or delays an EXECUTABLE candidate.
- **R15.11** Determinism: fixed `optimizer.seed` (2601027, manual_specified), a seeded `random.Random`, a deterministic
  heap key (ties broken by stable phase id), deterministic iteration over dicts (sorted keys) and an integer decay table.
  Runs stopped by the move bound, by exhaustion or in repair mode are repeatable byte for byte (`decision_digest` equal);
  runs stopped by the wall clock (`deadline`) or a cancel are labeled not repeatable.
- **R15.12 (C66)** The search budget is split explicitly: the first pass (neutral seed + economic redispatch) must finish
  within `optimizer.first_pass_budget_share × budget_seconds` on the benchmark fleets, or the receipt flags
  `FIRST_PASS_OVER_BUDGET`; every receipt reports `first_pass_ms`, `search_ms`, `search_share`, `moves`, `accepted_moves`.
  Details and the budget study rule are in stage 17.
- **R15.13** Truthful receipts: `global_optimality_proven = false` and `proof = HEURISTIC_NO_PROOF` for every heuristic run;
  baseline and final keys, costs (known, conditional, unknown lines), commitment outcomes, deferrals by reason, stage
  timings, validator gate counts and rejections, solver status with reason, engine (python/native) and the D-30
  `objective_status` are always present.
- **R15.14** No full-scan shortcuts that change results: ready-frontier heap, sorted per-person ledgers, bounded candidate
  starts and exact pre-checks (stage 13 R13.17). Never an all-jobs-squared scan or a dense assignment matrix.

## 6. Algorithms and data flow

### 6.1 Building the context (once per snapshot × purpose)

1. Verify the snapshot hash and that the snapshot is admitted; build `jobs`, `phases`, typed `preds/succs` (hard edges
   only; advisory edges kept for explanations), release milestones and their floors for the purpose.
2. Compute `placeability(job)` for the purpose from admission dispositions and capability rules (e.g. an unreceived part
   makes a job `conditional` in FORECAST and `placeable = False` with `PART_NOT_RECEIVED` in EXECUTABLE).
3. Compute CPM **tails** in reverse topological order over the hard graph:
   `tail(p) = work_minutes(p) + max(tail(s) for s in succs(p), default 0)` (FS/SS/FF/SF all propagate; lags added where
   positive). Tails drive the neutral priority and `OpenClock.latest_start`.
4. Build pools (purpose members), person windows (purpose availability bases), pool caps `(85·N)//100`, travel policy, tool
   calendar and the locked carry-in; `new_ledger()` returns a fresh ledger with carry-in loaded.

### 6.2 Priority keys

- **Neutral** (`PriorityState()` with no urgency): `(-tail(p), earliest_availability(p), stable_key(p))`.
- **Economic** (urgency map from `cost_of_delay`): `(-cost_of_delay(p, default 0), -tail(p), earliest_availability(p),
  stable_key(p))` — phases of aircraft with unknown weight carry no urgency (they do not rank; they are not costed as zero).
- **Perturbed** (neighbourhood moves): a `PriorityState` holds per-job rank offsets; the key is the economic key preceded by
  the job's rank (lower first).

### 6.3 The decoder (`Decoder.run`)

```text
result = DecodeResult(ledger = ctx.new_ledger())
for job, phases: info = placeability(job)
    satisfied → result.satisfied[p] = min(ceil(actual_end), cutoff)          (verified-complete anchors)
    not placeable → unplaceable[p] = reasons
for milestone: floor = release_floor(m) → result.milestones[m] = floor, or unplaceable[m] = reason
remaining[p] = number of hard predecessors not yet resolved;  push every ready p with key(p) into a heap
blocked_by[p] = first unplaceable predecessor
while heap:
    pop (key, p); skip if already placed/deferred
    if blocked_by[p]: deferred[p] = "PREDECESSOR_UNPLACED: <pred> (<cause>)"; propagate to successors; release(p); continue
    placement, reason = place(p)
    if reason == DEFENSE_FAILED_REQUEUED: requeue p at ordinary priority; continue
    placement → placements[p] else deferred[p] = reason and propagate blocked_by to successors
    release(p): decrement successors' remaining; push those reaching 0
for p never placed or deferred: deferred[p] = "PREDECESSOR_CYCLE_OR_UNRESOLVED: never became ready"
record UNSAFE for defended phases never reached (SAFETY_OVERRIDE: <cause>)
```

### 6.4 Placing one phase (`_place` → `_search`)

1. **Floors.** `start_floor = job_floor`; for each hard predecessor edge with known times: FS → `pred.end + lag`, SS →
   `pred.start + lag` (start floor); FF → `pred.end + lag`, SF → `pred.start + lag` (end floor). A predecessor placement or
   release floor that is conditional makes this placement conditional.
2. **RELEASE phases** are zero-duration milestones at `max(start_floor, end_floor)`.
3. **No role demand** → `ROLE_DEMAND_MISSING`.
4. **Concurrency.** For a hard CONCURRENT/NON-CONCURRENT partner already placed, apply the admitted mode
   (`REQUIRED_OVERLAP`: start ≥ partner start and < partner end; `NO_OVERLAP`: start ≥ partner end; `SAME_START`: start =
   partner start); an unadmitted mode or an unmeetable bound → `CONCURRENCY_UNMET`.
5. **Defended / hinted** phases go through `_defend` / `_keep` first (§6.5–§6.6).
6. **Search.** For each eligible shift of the line in time order (skip shifts ending before the floor or whose cutoff is
   before it): find the pool for the demanded team (`POOL_MISSING` otherwise); `first = shift.next_open(max(floor,
   shift.start))`; candidate starts = `{first, shift.cutoff_instant} ∪ {each pool member's duty end, and that end + the
   changed-aircraft transfer}` within `[first, cutoff_instant]`, ascending; for each start `t` that is a `valid_start`: try
   regular-only first (`shift.advance(t, work_minutes, ot_allowed=0)`), then with OT up to `shift.maximum_ot_minutes`; a
   fit ending before the end floor moves on to later starts; call `choose_crew`; the first successful booking wins.
   Otherwise `NO_FEASIBLE_PLACEMENT: <last reason>` (or `NO_ELIGIBLE_SHIFT` when no shift qualified).
7. **CS hard latest.** Where policy declares one, a placement ending after it is rolled back (`AFTER_CS_HARD_LATEST`).
8. **WAIT crew.** With `qa.crew_during_ip = WAIT`, the production crew of the segment before an in-process inspection books
   WAIT duty until the inspection ends — atomically with the inspector booking.
9. **Exact start skipping** (optional, stage 13 R13.17): a start where fewer qualified people are bookable than the crew
   needs is skipped without a crew attempt; if the phase ends unplaced and the last reason came from a skipped start,
   re-run that attempt in full to recover the exact reason.

### 6.5 Defended commitments (`_defend`; semantics owned by prompt 16)

For a defended phase not yet requeued: if the committed shift is no longer eligible → `UNSAFE` (calendar changed); if the
start floor is after the committed start → `UNSAFE: FLOOR_AFTER_COMMITTED_START`; if the committed start is no longer a
valid start → `UNSAFE: NO_START_RULE`; if a placed concurrency partner forbids it → `UNSAFE: CONCURRENCY_UNMET`; if the
slot cannot hold the work (regular, then with OT) → `UNSAFE: FINISH_FIT`; if it would end after a CS hard latest →
`UNSAFE: AFTER_CS_HARD_LATEST`. Otherwise **attempt 1** books the exact slot with the exact incumbent crew → `KEPT`;
**attempt 2** books the same slot with an alternate full crew (`choose_crew` without `exact_crew`) → `CREW_CHANGED`;
both failing → record `PENDING_MOVE` (transient) and requeue. At ordinary priority a requeued phase first tries the nearest
slot not before its committed start, then the earliest feasible slot → `MOVED` (with the signed minute delta) or
`DEFERRED` (with the reason). Every outcome is recorded with both attempt results.

### 6.6 Repair hints (`_keep`; used by stage 17)

A hint (an incumbent placement outside the defended horizon) is kept at its exact slot and crew when the same checks as a
defended phase pass and the exact crew books; otherwise the phase is re-placed at once by the ordinary search (counted as
`rehomed`). Kept placements never move earlier.

### 6.7 Evaluating a decode (`MaxOptimizer.evaluate`)

```text
releases[job] = placement of the job's RELEASE (conditional if any phase is) | satisfied anchor | not released (first deferral reason)
completions = evaluator.aircraft_completions(open_jobs, dispositions, releases, lines)      # every required job counts
costs = evaluator.line_costs(registry, completions, cutoff_minute); summary = evaluator.summarize(costs)
travel, wait = sums of TRAVEL and WAIT person-minutes in the ledger; ot = minutes inside authorized OT windows
defended = #outcomes in {KEPT, CREW_CHANGED}; exact = #KEPT; breaks = sum(continuity_breaks); deferred = #deferred phases
signature = digest("SIG", sorted((phase_id, start, crew)))
key = tuple(field[f] for f in key_levels(policy)) with fields
      commitments_defended=-defended, commitments_exact=-exact, unknown_completion_aircraft=len(summary.unknown_lines),
      controllable_known_cents=summary.controllable_known_cents, travel_plus_wait_minutes=travel+wait, ot_minutes=ot,
      continuity_breaks=breaks, deferred_phases=deferred, signature=signature
unknown = frozenset(summary.unknown_lines)
```

### 6.8 The full-solve pipeline (`MaxOptimizer.run`)

```text
t0 = clock()
baseline = evaluate(decode(neutral))                                        # stage "neutral_seed"
weights = registry.derive_priority_weights(completion_minutes(baseline.completions))
urgency = cost_of_delay(ctx, registry, baseline.decode, weights)
seed_valid = valid(baseline, "neutral_seed")                                # may overlap the next decode on a worker thread
econ = evaluate(decode(neutral, urgency))                                   # stage "economic_redispatch"
best = econ if admit(econ, baseline, seed_valid) else baseline              # admit = (best invalid or better) and valid
first_pass_ms = clock() - t0                                                # C66
# stage "delay_repair": at most optimizer.max_repairs boosts, deadline checked before each
for job in repairable_jobs(best.decode.deferred)[:max_repairs]:
    if out_of_time(): stop_reason = "deadline" | "cancelled"; break
    cand = evaluate(decode(best_state.apply(Move("boost", (job,)), peers), best_urgency))
    if admit(cand, best): best = cand
# stage "neighborhoods"
rng = Random(seed); waits = long_waits(best.decode)
while moves < max_moves:
    if out_of_time(): stop_reason = "deadline" | "cancelled"; break
    focus = repairable_jobs(best.decode.deferred) + sorted(jobs with continuity breaks)
    batch = up to SPECULATION moves from generate(rng, team_jobs, line_jobs, focus, waits), remembering rng state after each
    if no move can be generated and none accepted: stop_reason = "no_moves"; break
    decode the batch (in parallel when a GIL-free native core is available, else sequentially)
    for each (move, cand) in batch order: moves += 1
        if admit(cand, best): best = cand; restore rng to the state after this move; waits = long_waits(best.decode); break
else: stop_reason = "move_bound"
[optional solver stage, full solves only: probes = job orders from a pooled CP-SAT relaxation; each probe is a complete
 named decode, validated and compared like any move; status recorded]
return MaxRun(baseline, best, weights, stages, stop_reason, moves, accepted_moves, validated, validator_rejections)
```

Neighbourhood moves only change dispatch order: `swap` exchanges the ranks of two jobs competing for one team; `boost`
moves one job ahead of its competitors (half of the draws boost a long-wait job when any exist, longest first); `line`
moves every job of one aircraft ahead (coupled descendant cone). Each candidate is a **complete re-decode** of the whole WIP
through the same ledger, graph, calendar and crew interfaces, so no move can bypass a constraint. Speculative batches must
accept **exactly** the sequence a sequential run would (later draws in a batch came from the old best and are redrawn).

The deadline is checked only inside delay repair and neighbourhoods, so the seed and the redispatch always run; this is
why the first pass must be engineered to fit its share of the budget (R15.12, stage 17).

### 6.9 Candidate assembly and receipt

`build_candidate(ctx, run, created_at, incumbent_id)` produces the canonical `CandidatePlan` payload (stage 02 codec):
assignments (phase, segments, start/end, shift, pool, crew roles with holding evidence hashes, purpose, predecessor release
ids, duration estimate id, conditional reasons, commitment outcome), duties per person, the complete job disposition census,
aircraft completions and costs (known/conditional/unknown, with reasons), commitment results, and `algorithm_status`:

```json
{"algorithm": "FOCUS-rich-MAX", "version": "1.0", "proof": "HEURISTIC_NO_PROOF", "global_optimality_proven": false,
 "mode": "FULL_SOLVE", "stop_reason": "move_bound", "repeatable": true, "seed": 2601027,
 "budget_seconds": 30, "max_moves": 400, "first_pass_ms": 0, "search_ms": 0, "search_share": 0.0,
 "stages": [{"name": "neutral_seed", "ms": 0, "candidates": 1, "accepted": 1, "note": "…"}, …],
 "moves": 0, "accepted_moves": [], "validated": 0, "validator_rejections": [],
 "paths_used": ["graph", "calendar", "crew_selection", "duty_ledger", "cs_facts", "part_releases", "commitment_defense", …],
 "solver": {"status": "DISABLED", "reason": "solver.enabled is false"}, "engine": {"requested": "native", "available": true, "engine": "native"},
 "baseline_comparison": {"baseline_key": [...], "final_key": [...], "improved_level": "controllable_known_cents",
                         "baseline_costs": {...}, "final_costs": {...}, "planning": {...}},
 "weights": {"<line>": {"status": "known", "raw_rate_cents": {...}, "marginal_cents": {...}, "normalized": {...}, "basis": "…"}},
 "objective_status": {…05 §9…}, "criticality": {…05 §8…}, "decision_digest": "DEC-<64 hex>"}
```

`decision_digest` hashes assignments, duties, dispositions, completions, costs and commitments **excluding** run references
(source run id, snapshot id, availability/estimate ids, evidence), so two runs that made the same decisions on different
snapshots of identical content compare equal.

Persist to `focus.CandidatePlan`: `CandidateId = CND-<sha256(canonical payload)>`, `SnapshotId`, `PolicyId`, `Purpose`,
`Mode`, `WorkerRunId`, `IncumbentPlanId`, `AlgorithmVersion`, `StopReason` (`MOVE_LIMIT` for move_bound, `NO_IMPROVING_MOVE`
for no_moves, `DEADLINE`, `CANCELLED`, `SOLVER_STATUS`; repair runs record their own stop reason, stage 17), `SolverStatus`,
`GlobalOptimalityProven = 0`, `Seed`, `BudgetSeconds`, `ElapsedMs`, `AircraftTotal`, `CostKnownAircraft`,
`CostUnknownAircraft`, `ControllableCostCentsDisplay`, `UnavoidableCostCentsDisplay`, `NvaMinutes`, `OvertimeMinutes`,
`CrewChanges`, `UnplacedForCapacity` (= deferred phases), `DefendedCommitments`, `ExactCommitments`, `CostSteering`,
`ContentSha`, `PayloadGzip`. Display columns never decide anything.

## 7. SQL Server objects

| Object | Use |
| --- | --- |
| `focus.CandidatePlan` (`docs/sql/08_focus_planning.md`) | One row per candidate (insert by the pipeline/app compute role) |
| `focus.ValidationReceipt`, `focus.ValidationViolation` | `PATH` receipts for retained candidates (rejections are summarized in the candidate's `validator_rejections`); `FINAL` receipt for the final candidate (stage 18) |
| `focus.WorkerRun` | `schedule`/`scenario` commands run as worker runs with `BudgetSeconds` and cooperative `CancelRequestedAtUtc` |
| `focus.Snapshot`, `focus.Policy` | Read-only inputs |

The scheduler writes nothing else. Stage 19 projects accepted plans into the read model.

## 8. Failure behavior and reason codes

Decoder deferral reasons (first reason recorded on the phase; successors inherit `PREDECESSOR_UNPLACED`):
`NOT_PLACEABLE` (+ admission reasons, e.g. `PART_NOT_RECEIVED`, `REQUIREMENTS_UNKNOWN`, `DURATION_UNAVAILABLE`,
`IP_HOLD_UNKNOWN_LOCATION`, `CS_DATE_SEMANTICS_UNCONFIRMED`), `ROLE_DEMAND_MISSING`, `CONCURRENCY_UNMET`,
`CONCURRENCY_MODE_UNADMITTED`, `POOL_MISSING`, `NO_ELIGIBLE_SHIFT`, `NO_FEASIBLE_PLACEMENT: <crew or ledger code>`,
`AFTER_CS_HARD_LATEST`, `PREDECESSOR_UNPLACED`, `PREDECESSOR_CYCLE_OR_UNRESOLVED`. Run-level: invalid seed (no valid baseline
→ the run reports `NO_VALID_BASELINE` and nothing can be staged), unready snapshot (`SNAPSHOT_NOT_ADMITTED`), policy order
invalid (`OBJECTIVE_ORDER_INVALID`), `FIRST_PASS_OVER_BUDGET` (flag, not failure). Solver failures never fail the run:
the same-input validated baseline stands with the solver status and reason.

## 9. Tests to write

`tests/unit/test_acceptance_key.py`, `test_decoder.py`, `test_urgency.py`, `test_neighborhoods.py`;
`tests/integration/test_max_pipeline.py`, `test_economic_steering.py`, `test_scale.py` (benchmarks).

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_the_key_follows_the_policy_order` | policy `objective.order` permuted → key field order follows it; an order missing a level → `OBJECTIVE_ORDER_INVALID` | C43 |
| `test_money_outranks_the_deferred_count` | X: $100 cheaper, 2 more deferred phases; same everything else → X better | C43 |
| `test_known_cost_compares_only_the_same_aircraft` | 05 §10 T10: different unknown sets, X cheaper → not better; strict subset → better | A75 |
| `test_kept_commitment_never_downgraded` | X cheaper but KEPT → CREW_CHANGED for one task → not better | A75 |
| `test_a44_economic_redispatch_improves_exact_fleet_cost` | two aircraft share one pure crew, $100/day vs $10/day, different prerequisite chains → final controllable cost < neutral seed's; improved level = `controllable_known_cents`; weights present in receipt | A44 |
| `test_a44_cli_schedule_reports_weights_complete_dispositions_and_costs` | `focus.cli schedule` on the demo → exit 0; receipt has weights, every census job's disposition, known/conditional/unknown costs, `global_optimality_proven=false` | A44 |
| `test_a45_exact_evaluator_beats_weighted_tardiness_and_keeps_unknowns` | a capped term makes the lower weighted-tardiness candidate cost more → exact evaluator governs; an unknown completion stays unknown and counts at level 2 | A45 |
| `test_a26_in_progress_keeps_incoming_edge` | B in progress (remaining 60), predecessor A incomplete with earliest day 2 → B never placed before A's release on any path; validator V2 agrees | A26 |
| `test_predecessor_unplaced_propagates` | A unplaceable (no duration) → A's successors deferred `PREDECESSOR_UNPLACED: A (DURATION_UNAVAILABLE…)` | C01 |
| `test_cycle_never_resolved_by_deletion` | a 3-node hard cycle → all three `PREDECESSOR_CYCLE_OR_UNRESOLVED`; no edge removed | A25 |
| `test_complete_inventory_and_truthful_receipt` | census of N jobs → exactly N dispositions; receipt counts reconcile | C46 |
| `test_final_candidate_passes_independent_duty_reconstruction` | demo full solve → FINAL validation valid, 0 required skips | A47 |
| `test_every_search_path_rolls_back_an_invalid_candidate` | inject a forged violation into the candidate of each path (redispatch, repair, swap, boost, line, solver probe) → rolled back, logged, best unchanged | A47 |
| `test_a38_cap_breach_rejected_on_every_mutation_path` | pool cap 8 with 8 active; moves that would add a ninth → rejected; V8 catches a forged final plan | A38 |
| `test_forecast_labels_virtual_support_and_executable_excludes_it` | job needing TST support → FORECAST places it with `VIRTUAL_SUPPORT_POOL`, EXECUTABLE defers it | A64 |
| `test_a79_forecast_failure_does_not_touch_executable` | forecast run raises mid-search → the executable candidate (already built) is unchanged and valid | A79 |
| `test_runs_repeat_under_the_move_bound` | same inputs, `max_moves=20`, different `PYTHONHASHSEED` → identical `decision_digest`, `stop_reason=move_bound`, `repeatable=true` | R15.11 |
| `test_deadline_runs_are_labeled_not_repeatable` | budget 0.01 s → `stop_reason=deadline`, `repeatable=false`, seed+redispatch still ran | R15.11 |
| `test_speculative_moves_accept_exactly_the_sequential_sequence` | SPECULATION 3 vs 1 → same accepted moves and final digest | R15.11 |
| `test_a96_receipt_reports_search_split` | receipt has `first_pass_ms`, `search_ms`, `search_share`; on the 51-aircraft benchmark the first pass ≤ share × budget or `FIRST_PASS_OVER_BUDGET` is set | A96 |
| `test_cost_of_delay_decay_table` | 05 §10 T15 vectors | C27 |
| `test_weights_at_due_when_completion_unknown` | rate + due, completion unknown → weight = full daily rate at the due instant | C27 |
| `test_a70_benchmark_51_100_150_300` (marked `benchmark`, 51 in the default suite) | scale fleets with scarce certs, travel, rework, parts, QA, DST → every plan valid, 0 required skips, every V-count > 0, complete inventory, runtime and peak memory recorded | A70 |
| `test_solver_unavailable_returns_validated_baseline` | `solver.enabled=true` without OR-Tools → status `UNAVAILABLE`, plan = validated baseline | A70 |

## 10. Lessons from the first build

1. **Time per stage, measured** (synthetic data, 4 vCPU): at 50 aircraft (≈ 298,000 jobs, 445,000 phases, 1.26 M edges)
   one full-fleet decode took ≈ 85 s (Rust search ≈ 70% of it) and each independent validation ≈ 45 s; admission + plan
   was 9.6 min after optimization (15.3 min before), peak memory ≈ 6–7.5 GB. **Budget the whole pipeline from day one.**
2. **The 30-second budget never searched at 50 aircraft.** The first pass alone took 143 s (executable, median) and 340 s
   (forecast); three search moves accepted nothing at that scale. On a 10-aircraft forecast three moves cut late cost by
   24.1%. Hence R15.12 and stage 17.
3. **Crew attempts and re-hashing dominated** a 5-aircraft profile: 65% scheduling passes (≈ 69 crew attempts per phase),
   18% validation of which two thirds was re-hashing, 10% sealing/storing the candidate. Exact start skipping, hashing once
   per process, streaming record hashes and a native canonical encoder fixed most of it.
4. **A compiled core helped 2–5×** on the decoder and crew choice (byte-identical plans; protocol version; Python fallback).
   Build the Python reference first, keep it authoritative, add the native core behind the same contract.
5. **Speculative parallel decoding** is safe only if the accepted sequence is identical to the sequential one — test it.
6. **The deadline check location matters.** Because it is checked only in repair and search, an oversized first pass
   silently consumes the budget; report the split.
7. **Unknown aircraft must never make a plan look cheaper**: the strict-subset rule closed a real hole where a candidate
   could "save" money by leaving an aircraft's completion unknown.
8. **Store less.** At 50 aircraft one shift's candidates were ≈ 0.47 GB; keep candidates compressed (`PayloadGzip`) and let
   retention archive unstaged ones.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_acceptance_key.py tests/unit/test_decoder.py tests/unit/test_urgency.py tests/unit/test_neighborhoods.py
python -m pytest -q tests/integration/test_max_pipeline.py tests/integration/test_economic_steering.py
python -m focus.cli schedule --source-run <demo run> --policy <policy id> --purpose EXECUTABLE --budget-seconds 30
python -m focus.cli schedule --source-run <demo run> --policy <policy id> --purpose FORECAST --budget-seconds 30
python -m focus.cli benchmark --complete-scope --sizes 51 --solver off
```

Record in `evidence/15/REPORT.md`: both receipts (stop reason, stages with timings, first-pass/search split, moves,
accepted moves, baseline vs final key and costs, objective status, criticality), the 51-aircraft benchmark (runtime per
stage, peak RSS, V-counts), and A26/A38/A44/A45/A47/A70/A79/A96 expected vs observed. STATUS.json stage 15 →
`fixture_verified`.

## 12. Do not

- Do not ship a "MAX" that only reports cost after a neutral seed.
- Do not compare candidates by weighted tardiness, job counts or a weighted sum.
- Do not accept a candidate the validator has not passed, on any path.
- Do not satisfy a predecessor by its absence, delete a cycle edge, or skip an in-progress phase's incoming edges.
- Do not shrink scope, extend calendars, or relax crews/caps/breaks to place more work.
- Do not claim optimality, and do not hide a deadline stop behind "repeatable".
- Do not let the forecast block, delay or alter the executable plan.

## 13. Hand-off

Stage 16 supplies `defended_tasks()` (incumbent → `DefendedTask`s) and consumes `commitment_results`; stage 17 supplies
`repair_hints()` and the planning mode, and uses `run(repair=True)`; stage 18 provides `validate()` used by `_valid` and the
FINAL receipt; stage 19 stages and accepts the candidate; stage 20 calls `schedule` for EXECUTABLE then FORECAST inside the
pre-shift window; stage 30 benchmarks and calibrates; stage 29 runs scenarios through the same `MaxOptimizer` with purpose
SCENARIO.
