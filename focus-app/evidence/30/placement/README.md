# Placement and crew selection

The [paired comparison](compare.py) runs only the Python decoder on two synthetic aircraft sharing one production team. Each aircraft has 4,500 baseline jobs and 3,000 rework jobs. The cut has 15,000 jobs, 27,642 phases, 47,692 edges and 105 roster records. Both variants receive the same admitted in-memory cut and fresh engine contexts. The control restores the ledger, crew selector and start search from `7d742ac`. The [results](results.json) record both sets of file hashes, the synthetic cut and policy, timing samples and decision hashes.

## What changed

* A shift can reuse its roster of qualified workers for a particular requirement only if each member has either whole-window or zero coverage. Any partial coverage returns to the original interval checks. The same rule applies independently to the count of applicable certifications used in ranking.
* Occupancy filtering checks the same ledger and avoids constructing an exception for each rejected person. Every selected booking still checks the crew, capacity, movements, time windows and budget at selection and commit.
* After all single-person probes, a single-role crew may have too few free active members to fit under the activation cap. Every combination then fails the same activation test. The optimized selector preserves the policy's unknown result if the number of combinations exceeds the limit. Exact incumbents, multiple roles and exhaustive search retain the original checks.
* The start search locates the last fixed duty starting at or before the proposed minute. Earlier duties cannot generate a gap starting after that minute. The algorithm still derives the walk from the last fixed duty and scans all later duties.

## Measurements and interpretation

Three alternating timed pairs per purpose used the neutral priority and identical seed. A separate instrumented pair compared the complete proposed crew, preference ordering, rejection message and proposed duty rows at every attempted start. The decoder also compared assignments, deferred reasons, satisfied phases, milestones, waits, ledger contents, commitments and tool reservations. All compared decisions and attempts matched.

| Purpose | Crew probes | Selected | Activation denied | Crew unavailable | Median CPU before / after | Median elapsed before / after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Executable | 9,495 | 7,089 | 2,399 | 7 | 5.879 / 2.929 s | 5.942 / 2.960 s |
| Forecast | 23,562 | 12,642 | 9,603 | 1,317 | 18.375 / 14.648 s | 23.812 / 38.881 s |

The forecast made 665,985 exact interval lookups in the control and 72,060 after reuse. Both made 46,894 ledger plan calls and 26,494 complete travel recomputations. Elapsed times varied widely on a shared machine with the comparison running at low priority. The forecast's elapsed median increased despite lower CPU time. These results do not establish a fleet-wide speedup or a pre-shift deadline.

The earlier [50-aircraft log](../decoder/executable50.jsonl) counts placement calls across both executable passes. The increments from 180,000 to 190,000 and from 360,000 to 370,000 took 81.325 and 80.918 seconds respectively. Neither measures 10,000 successful assignments. In the smaller forecast, full batches of 1,000 phase calls required anywhere from 595 to 1,530 crew probes. Work mix and activation denials can therefore change the effort per batch. The 50-aircraft trace lacks per-batch probe counts and CPU samples, so the exact cause of its peaks remains unresolved.

## Reproduction

Run from `focus-app` with Python 3.12, the locked dependencies and local Git history. The script archives the control and overlays only the three candidate files. The process address space is capped at 900 MiB. The optional native trial is separate.

```bash
PYTHONHASHSEED=42 nice -n 19 .venv/bin/python -B evidence/30/placement/compare.py
.venv/bin/python -m pytest -q tests/unit/test_exact_placement_reuse.py
```

The [native sweep tests](../../../tests/native/test_sweep.py) also passed using the protocol 3 trial wheel and the Python exhaustive reference. The timed comparison uses no Rust, solver, search moves, repairs, final validation or publication. No production data is used.
