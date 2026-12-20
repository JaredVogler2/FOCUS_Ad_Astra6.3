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

## Decision for brief 06

**Retain the existing sweep.** Even eliminating the entire eligible generator for free saved at most 0.528 CPU seconds in the primary executable decodes and 3.261 CPU seconds in the two forecast decodes. Together that is 0.78% of the 487.223 CPU seconds in those decodes, including instrumentation. A real replacement still needs qualification, availability and distinct-person masks. The opportunity is too small to justify a second path under the [brief's stop rule](../../../../starter-kit/performance-10x/implementation/06-crew-search.md). No mask candidate, switch, spill or deployment was added. Rollback only requires omitting the observer. A different demand mix warrants its own measurements.

Clean `ea5e98b` ran the unmodified Python reference with the observer, both 30-second limits, up to 400 moves and 20 repairs. [Recheck the six samples](test_crew_observations.py). The columns show the number of calls reaching each eligibility category, eligible emitted start minutes, eligible CPU seconds divided by all `SlotSearch.find` CPU seconds, elapsed scheduler seconds and cumulative process peak. Times exclude SQL, signing and display. Disk use was not sampled.

| Input / purpose | All scans | Eligible 2 / 3 seats | Excluded partial | Starts | CPU s / search s | Share | Scheduler s | MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Template](template/input.json) [executable](template/executable.json) | 7,859 | 135 / 0 | 0 | 109 | 0.015 / 1.872 | 0.804% | 33.168 | 136 |
| Template [forecast](template/forecast.json) | 10,811 | 195 / 0 | 0 | 166 | 0.023 / 3.312 | 0.699% | 32.828 | 136 |
| [Production 1](production-1/input.json) [executable](production-1/executable.json) | 7,565 | 23 / 3 | 0 | 26 | 0.003 / 1.058 | 0.240% | 38.835 | 692 |
| Production 1 [forecast](production-1/forecast.json) | 15,106 | 318 / 105 | 7 | 397 | 0.051 / 3.152 | 1.634% | 71.279 | 692 |
| [135,000](released-135000/input.json) [executable](released-135000/executable.json) | 185,657 | 1,775 / 177 | 101 | 1,805 | 0.528 / 81.675 | 0.647% | 963.471 | 2,681 |
| 135,000 [forecast](released-135000/forecast.json) | 471,089 | 6,770 / 1,559 | 431 | 8,083 | 3.261 / 298.359 | 1.093% | 1,865.149 | 3,656 |

The [earlier primary reference](../released_fleet/configured-258fffd.json) and the instrumented run agree on snapshot, policies, decision digests, rosters, exact deliveries, cost, holds and validation coverage. Both primary searches ended before a move. Across the six observations FINAL retained all jobs, no violations, no required skips and no incumbent to defend. All six stopped at a deadline under concurrent host load. Exclude them from fixed-work comparisons. The first combined test command found a duplicate pytest module name. The uniquely named test now runs with the other evidence suites.
