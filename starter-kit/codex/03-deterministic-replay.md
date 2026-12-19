# Astra · Prove faster runtime, deterministic replay and constraint compliance

Use this gate for every [algorithm discovery](02-algorithm-discovery.md) finalist. Run as an independent reviewer in a fresh process. A different algorithm can choose different work. For one algorithm, identical decision inputs must yield identical scheduling decisions. Equal penalty totals alone are insufficient.

## Freeze the decision contract

- Record the normalized full input snapshot, source revision and cutoff, purpose, planning mode, horizon, prior accepted assignments, policy and economic terms, reference calendars, solver settings and ordered decision parameters. Capture code revision, algorithm version, dependency lock, native backend, runtime and supported platform. Record any seed as configuration. A changed source cut is a different test.
- Use exact integer time and rational money. Define stable total ordering for every ready queue, candidate, crew and tied move. Sort by domain keys before enumeration. Avoid dependence on database arrival order, hash iteration, machine time, process ID or worker completion order. Preserve source order when it has contractual meaning.
- Pin work limits before starting, including repairs, neighborhood moves, probes and any solver search bounds. Zero neighborhood moves can still permit delay repairs. A fixed random seed alone does not establish determinism. Use a fixed generator and consumption order if needed. For parallel evaluation, assign proposal indexes in advance, isolate ledgers and consume results in canonical order. Discard obsolete speculative work deterministically.
- Keep the wall clock as an operational guard. Never choose a schedule because it happened to be best when time expired. A timeout, cancellation, missing backend or incomplete fixed-work run is a failed or unavailable experiment. Preserve the existing validated control separately and record the failure. Never report a partial challenger as repeatable or silently mix it with completed results.

Inspect [current repeatability flags](../../focus-app/focus/engine/max/optimizer/orchestrator.py#L163-L175) and [CP-SAT settings](../../focus-app/focus/engine/max/optimizer/solver.py#L205-L255). The current optional solver sets one worker and a seed but also uses elapsed time. Require evidence of deterministic termination and tie handling. A wall-limited feasible incumbent is ineligible. A solver proof limited to a relaxation remains limited to that relaxation.

## Test the selection procedure

```text
for each frozen case and purpose:
    obtain the independently validated current control
    start every challenger from the same original evidence
    process the predeclared candidate sequence in stable order
    reject invalid proposals before economic comparison
    compare eligible candidates with the canonical better() function
    rebuild and independently validate the selected result against the original cut
    if a required proof fails or the run is incomplete:
        record failure, withhold the challenger and preserve the control
    otherwise:
        recompute the decision digest and compare every replay
```

Use fixed order for every comparison. The comparator has individual commitment vetoes and an unknown-set guard, so reducing winners in arbitrary parallel order is unsafe. If the control itself has no valid plan, report that case separately. Never infer savings relative to an invalid baseline. No proposal has publication or dispatch authority.

## Run the replay matrix

1. Start with the existing tests from `focus-app/`. Extend them for the proposed method. Keep historical controls and their rejection cases intact.

   ```sh
   python -m pytest -q tests/integration/test_optimizer_limits.py tests/integration/test_search_budget.py tests/integration/test_path_rejection.py tests/integration/test_schedule_budget.py
   python -m pytest -q tests/integration/test_plan_repair.py tests/integration/test_economic_steering.py tests/integration/test_etrac_shift_changes.py evidence/30/points_next/test_rescue.py
   ```

2. Use fresh interpreters and independent output stores. Exercise at least three replays of each qualifying case, varying `PYTHONHASHSEED` independently of the fixed algorithm seed. Include values 1 and 2136 from the existing tests. Vary cold versus warm caches, CPU contention, and completion order where supported. Compare serial and speculative evaluation for equivalent configurations. Test all supported backends for which parity is claimed.
3. Recompute [decision_digest](../../focus-app/focus/engine/projections.py#L210-L300) from the actual candidate. Compare assignments, start and end times, segments, people, roles, duties, blockers, dispositions, release assumptions, aircraft finishes, exact costs, unknown identities, commitments and the full objective key. Compare stable search traces, stop reason and accepted moves within each method. Keep run IDs, telemetry, elapsed time and independent receipt identities separate. On any mismatch report the earliest divergent choice and reject the determinism claim.
4. Require PATH admission where applicable, independent FINAL and every mandatory check for the tested path. Accepted outputs must have zero violations and zero required skips. Test deliberate invalid candidates including conflicting inspectors, expired credentials, premature material release, a dropped costly aircraft, broken precedence and a downgraded commitment. Require correct rejection or explicit blocking. For a publication-readiness claim also require detached, stored, staged readback, authority and recovery checks. Never infer operational readiness from offline tests.
5. Compare small exhaustively checkable cases, the [728-job challenger](../../focus-app/evidence/30/points_next/RESCUE.md), different bottlenecks and unseen seeds, multiple shifts with actual prior commitments, and full-density synthetic trials. Freeze tuning before holdouts. Include missing dates, early receipts, lost staff, inspection waits, shared tooling and rework. Test changed cuts separately from replays of an identical cut.

## Prove the method runs faster

**Require a strict wall-time improvement over the current configured, independently validated scheduler.** Timing is a qualification test performed after solving. Never use elapsed time to choose which algorithm or schedule wins during a shift.

1. **Freeze the comparison before tuning.** Pin the incumbent revision and ordinary settings. Declare the replacement scope, held-out cases, cold starts, changed shifts with prior commitments, full-density runs, resource limits and repetition count. Test each affected purpose and mode separately. Keep the same admitted facts, horizon, resources, protections, validation, search opportunity and observer. Use fixed work bounds for each algorithm. Do not weaken the control, reduce coverage or shorten search merely to win.
2. **Time the complete method.** Use an external monotonic wall clock from the same admitted-input boundary through the completed, independently validated schedule. Include loading, preparation, indexes, candidate generation, all solver calls, repairs, retries, fallbacks, validation and required persistence and readback. Charge candidate-specific precomputation wherever it runs. If the method builds an incumbent and then improves it, count both. Keep diagnostics for time to first feasible plan and solver CPU separate. No mocked clocks, cached outputs or isolated kernel results for speed claims.
3. **Run matched pairs.** Use at least five complete pairs per primary case, alternating which arm runs first. Match hardware, thread limits, memory, cache conditions and workload. Run a control-versus-control check to estimate timing noise. Set the noise tolerance before evaluating finalists. Record all attempts and failures. Do not discard a timeout or treat its limit as a completed baseline.
4. **Require a clear win.** In every primary case, the challenger must have a strictly lower median wall time, win a majority of pairs and exceed the measured noise tolerance. Compare unrounded values. A tie or slowdown fails. A missing baseline, incomplete run or difference within noise leaves speed unverified. Neither result qualifies. Never average a slower critical case away.
5. **Check the user impact.** Compare the [lead and manager clocks](../performance-10x/implementation/01-baseline.md) under the same conditions. Reject a regression beyond measurement noise, a new deadline miss or work shifted into another stage. If the complete path cannot be measured, label the result an offline finding and withhold a replacement recommendation. The separate [10× program](../performance-10x/implementation/README.md) measures the whole application.

| Case and purpose | Pairs attempted / complete | Incumbent median s | Challenger median s | Seconds saved | Speedup | Pairs won | Noise tolerance | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Cold full solve | | | | | | | | |
| Changed shift | | | | | | | | |

Report speedup as incumbent median divided by challenger median. Attach raw paired times, exact penalty deltas, unknown sets, proof results, decision digests, worst regression and both display times.

## Decide

Report paired cases with control and challenger costs, individual aircraft helped or hurt, first differing comparator level, coverage, validation results, digest agreement, runtime, memory, worst regression and failed attempts. Use fixed work for replay and matched resource envelopes for operational comparison. Measure [both pull-to-display clocks](../performance-10x/implementation/01-baseline.md) for integrated trials. Count all search overhead. A deadline miss remains a miss.

Recommend a replacement only after a speed pass, exact replay, complete independent constraint checks and no worse comparable economic results or lost protections. If any condition fails or remains unverified, retain the incumbent. Distinguish an equal-cost speedup from a demonstrated reduction in penalties. An advantage on one known fixture is insufficient. Report inconclusive results and unresolved data gaps. Distinguish modeled penalty reductions from factory savings. Keep the incumbent available and defaults unchanged pending review.
