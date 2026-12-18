# 05 · Prepare the initial readiness state once per optimizer

[Implementation rules](README.md) · [Original review](../05-scheduling.md)

Implement an opt-in reuse path for the static setup inside `Decoder.run` in `focus-app/focus/engine/max/optimizer/greedy.py`. Measure how much initialization actually costs before expanding the change. The neutral and economic passes have different priorities. Both must still run, and every proposed move still gets a full decode and independent gate.

## Build and consume a template

`EngineContext._init_graph` in `focus-app/focus/engine/model.py` already indexes the graph, anchors and release floors. Reuse those authorities. In `focus-app/focus/engine/max/optimizer/orchestrator.py`, give each `MaxOptimizer` one private, lazily built template. Pass it through `MaxOptimizer.decode`. Keep direct and exhaustive decoder calls on the original path as controls.

Extract the initialization around lines 232–267 of `greedy.py`. Store immutable tuples of key/value pairs for satisfied phase minutes, milestone minutes, conditional release labels, release failures, first blocking predecessors and remaining counts. Store initially ready IDs in current open-phase iteration order. Preserve sorted release order and the original `_incoming` traversal, including partners.

```text
build once from this context:
    classify satisfied phases and releases exactly as today
    for phase in open_phases:
        count = 0
        for edge in incoming(phase):
            if predecessor failed release: remember first blocker
            else if predecessor neither satisfied nor released: count += 1
        store (phase.id, count)
        if count == 0: append phase.id to initial_ready

each decode:
    reset readiness and create fresh ledger and result
    copy template into separate mutable maps, including part_floor
    restore original path flags, compute defense cone and hint limits
    for id in initial_ready: call existing ready(id)
    continue existing heap loop, requeues and unresolved-cycle handling
```

Keep the release-classification portion independent of priority, hints and reserved crews. Preserve existing side-effect order if setup callbacks depend on it. Never cache heap keys, conditional labels propagated during placement, mutable counts, crew reservations or a validation judgment.

## Boundaries and cost

Between shifts, retain only measurement summaries. Build after admission, partition by exact optimizer context and purpose, and discard on completion, cancellation, changed snapshot, policy, incumbent or mode. A repair fallback creates a fresh optimizer. On unsupported input or memory-budget limits use the original initialization.

For D decodes, P phases, E incoming edges and R releases, target one O(P + E + R log R) build plus O(P + R) copying per decode, excluding unchanged heap and placement work. Charge O(P + R) extra storage. Count all visits to outgoing edges separately.

## Verify and roll back

From `focus-app` run both paths with fixed work limits.

```sh
python -m pytest -q tests/unit/test_decoder.py tests/unit/test_commitments.py tests/integration/test_line_precedence_decoder.py tests/integration/test_economic_steering.py tests/integration/test_plan_repair.py tests/integration/test_path_rejection.py
```

Add differential tests for duplicate typed relationships, completed anchors, cycles, undated parts, conflicting hints and a second decode after cancellation. Compare initial state, ordered pops, blocker reasons, ledger, objective, PATH and FINAL coverage. Measure construction, copy, whole-worker wall time and peak memory with zero moves and configured search. Disable reuse on any divergence, worker regression or insignificant net saving.
