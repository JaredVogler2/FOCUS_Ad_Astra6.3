# 06 · Find a feasible crew faster without changing who gets booked

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Use prompt 05’s profile to identify where scheduling time goes inside the crew and shift search. Distinguish reduced search work from faster execution of the same checks.

## Inspect

- [Possible start generation](../../focus-app/focus/engine/max/optimizer/slots.py#L399-L598) and [slot selection](../../focus-app/focus/engine/max/optimizer/slots.py#L724-L793) already use interval and mask techniques, with an exhaustive path for comparison. Count calls to each before proposing new indexes.
- [Qualification and booking](../../focus-app/focus/engine/crew_selection.py#L106-L341) include faster paths for simple work. Inspect the cost and hit rate of each fallback, including combinations rejected by the ledger.
- [Prior cross-shift qualification study](../../focus-app/evidence/30/solver_next/README.md) measured 29.1% less median neutral forecast placement CPU on one reduced case. [Earlier crew reuse](../../focus-app/evidence/30/feasible_next/README.md) had mixed effects. Start with the current implementation.

## Design the experiment

1. Profile shift scans, intersected windows, qualification lookups, candidates per start, duty probes, transfer searches, ledger commits, rollbacks, native calls and Python conversion costs. Separate simple production, mixed roles and inspection. Include a saturated pool and a sparsely qualified team.
2. Compare one improvement at a time. Consider per-shift availability summaries invalidated on booking or rollback, or passing a bounded group of candidate intervals to the existing native path. Preserve exact first feasible minute, ranking and fallback. Keep exhaustive checks on small cases as an independent reference.
3. Test a credential expiring inside the interval, alternate qualifications, a break, overtime, activation at the pool cap, two-aircraft travel, retained production crew waiting for QA, an absent inspector and tool contention where evidence exists. Missing tool data cannot establish tool feasibility.
4. On identical input and search effort compare slow and optimized paths for chosen crew, start/end, segments, rejected reasons, ledger occupancy and the next assignment after a failed probe. Run both economic passes and a multi-shift repair with prior commitments.

## Return

List the dominant failure or success path, exact saved probes, per-purpose wall time, native fallback rate, memory and final economic decisions. Reject a speedup that shifts the cost into later ledger repair, changes the winner or weakens independent validation.
