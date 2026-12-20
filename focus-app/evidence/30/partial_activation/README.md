# Partial crew activation opportunities

Brief 06 starts with the existing Python sweep. The [probe](profile.py) falls through to the ordinary search. Each counted call has already missed the current early exits and fast paths. It observes the qualification intervals read by the sweep. A possible mask substitution requires one role, two or three seats, positive duration, the current ledger, a window of at most 4,096 starts, and some activation room below the seat count. Each person must have either no qualifying interval or whole-shift qualification. Partial coverage stays with the reference sweep.

Report the number of such opportunities, emitted minutes and their summed process CPU time for each purpose divided by all inclusive slot search CPU time. Count each generator advance separately, excluding the consumer's bookings and crew checks. Treat that share as an optimistic ceiling within the instrumented sample if all eligible advances were free. The counter overhead remains in the measurement. This cannot establish worker savings, memory use of a new branch or end-to-end performance. No native kernel or solver is requested.

Run from a clean checkout at `focus-app/` with a new output directory. The template uses 50 small aircraft. The other controls cover one production-shaped aircraft and the primary synthetic 135,000 released jobs across 50 aircraft. Retain ordinary movement, repair and time limits. Report interrupted work explicitly. Only completed, independently validated outcomes with nonempty coverage, complete inventory, zero violations and zero required skips may be recorded by this probe. Deadline outcomes are diagnostics only.

```sh
python -m pytest -q --tb=short tests/unit/test_slot_masks.py tests/unit/test_slot_empty_sweep.py tests/unit/test_saturated_slots.py tests/unit/test_slot_reuse.py tests/unit/test_crew_selection.py tests/integration/test_slot_optimizer_parity.py evidence/30/partial_activation evidence/30/readiness_only evidence/30/ci_recovery
export PYTHONHASHSEED=42
out=/path/to/new/private/directory
mkdir "$out"
for case in template production-1 released-135000; do
  nice -n 7 python -m evidence.30.partial_activation.profile "$case" "$out/$case" || exit 1
done
```

The operational path remains untouched. Discard all probe state at the end of each decode. If the primary share is negligible, retain the sweep and record the ceiling. Otherwise require a reversible mask experiment, differential checks and matched performance trials before review.
