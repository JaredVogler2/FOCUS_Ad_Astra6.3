# Travel to an existing assignment

**The crowded, different-aircraft case needed six crew probes instead of 23.** All 18 synthetic searches matched exhaustive Python in assignment, crew, segments, physical duty, travel, activations, reservations, charged minutes and exact failure reasons. This test isolates one possible cause of slower searches on busy shifts. It does not establish its share of fleet runtime.

## Why the bound is safe

The [start filter](../../../focus/engine/max/optimizer/slots.py) already accounted for travel from the previous duty. A candidate can also leave too little time to reach a later assignment. With the full regular budget, a phase starting before a later duty in a regular work window cannot skip across its occupied first minute. A necessary condition for a start at minute `t` is therefore `t + elapsed + travel <= next.start`. Equality remains eligible.

The new bound applies to the next fixed entry only if it is an unlocked assignment with a known target and a regular-window start. Derived walks remain movable. Locked history can fall inside a protected break, and the ledger does not require a walk to a lock. The old bounds remain in effect for these cases and reduced regular budgets. The cache checks both shift geometry identity and committed duty identity.

The full booking probe still checks uninterrupted travel, break placement, cross-shift conflicts, budget, credentials and simultaneous capacity. When the filter skips the final fitting minute and no placement succeeds, the original last-attempt replay obtains the precise failure.

## Measurement

The [script](compare.py) loads the previous slot implementation from Git base `6458d1f46970b186f2ca5b47adf25a5596eae632`. All other dependencies are identical. The [record](results.json) gives source hashes, host details, probes, samples and output digests. Each case uses the same 24-person pool. The two crowded cases start with eight existing ten-minute bookings for everyone on line 1. Each search uses a fresh ledger, with a new phase of 10, 15, 20, 25, 30 or 35 minutes and one, two or three seats in rotation.

| Six searches | Exhaustive probes | Before | After | CPU before (ms) | CPU after (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Empty shift | 6 | 6 | 6 | 1.893 | 1.923 |
| Crowded, same aircraft | 6 | 6 | 6 | 8.015 | 9.069 |
| Crowded, different aircraft | 801 | 23 | 6 | 19.010 | 13.101 |

CPU medians cover `SlotSearch.find` over five alternating pairs. The 30- and 35-minute line changes failed with exactly the same crew shortage messages after one final probe each. Both controls ran slightly slower on the shared host. Probe counts provide the more reliable comparison. Peak process RSS was 38,388 KiB under a 550 MiB address-space cap. The experiment does not time a fleet decoder, validation, publication or display.

[Targeted tests](../../../tests/unit/test_outgoing_transfer.py) also compare every fitting minute against the ledger across 60 randomized shifts with adjacent transfers, overtime, DST, locked breaks, cross-shift occupation, alternate travel costs and rollback. The broader regression suite includes exhaustive control and optional Rust start-sweep parity.

## Reproduce

From `focus-app` with the verification dependencies and base Git commit available, run the following commands. To include the optional Rust cases, put the [trial wheel](../native/SWEEP.md) on the Python import path.

```bash
source .venv/bin/activate
(ulimit -v 563200 && PYTHONPATH=. PYTHONHASHSEED=0 python -B evidence/30/outgoing/compare.py) > /tmp/outgoing.json
(ulimit -v 563200 && python -m pytest -q tests/unit/test_outgoing_transfer.py \
  tests/unit/test_exact_placement_reuse.py tests/unit/test_slot_empty_sweep.py \
  tests/unit/test_exact_shortcuts.py tests/unit/test_slot_reuse.py tests/unit/test_ledger.py \
  tests/unit/test_ledger_properties.py tests/unit/test_crew_selection.py \
  tests/native/test_sweep.py tests/native/test_ledger.py)
```
