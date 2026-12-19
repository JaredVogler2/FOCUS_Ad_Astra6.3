# Astra · Prove deterministic replay and constraint compliance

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

## Decide

Report paired cases with control and challenger costs, individual aircraft helped or hurt, first differing comparator level, coverage, validation results, digest agreement, runtime, memory, worst regression and failed attempts. Use fixed work for replay and matched resource envelopes for operational comparison. Measure [both pull-to-display clocks](../performance-10x/implementation/01-baseline.md) for integrated trials. Count all search overhead. A deadline miss remains a miss.

Recommend only a method with demonstrated repeatability, full applicable constraint coverage and a defensible improvement. An advantage on one known fixture is insufficient. Report inconclusive results and unresolved data gaps. Distinguish modeled penalty reductions from factory savings. Keep the incumbent available and defaults unchanged pending review.
