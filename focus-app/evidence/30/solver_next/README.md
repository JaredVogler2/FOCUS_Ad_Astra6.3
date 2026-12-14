# Cross-shift qualifications and shorter native start searches

On a synthetic 50-aircraft case with 30 production teams, **median CPU time for neutral forecast placement fell 29.1%**. The [record](results.json) matches both complete plans and independent validation from the [previous study](../slot_next/README.md). This is a reduced-density scheduling experiment. It excludes acquisition, recovery, publication and display.

## Why coverage stays exact

The [slot search](../../../focus/engine/max/optimizer/slots.py) asks the certification service for the actual coverage of a person's complete AND/OR requirement over the planning calendar, including overtime. Within that span, an empty answer stays empty and a single maximal interval can be intersected with each shift. A credential expiring halfway through a shift therefore cannot authorize a booking that finishes later. Multiple intervals, including adjacent holdings or gaps due to revocation, go through the original shift query. The cache belongs to one decode and holds at most 16,384 entries. It never stores a selected crew.

The [optional Rust sweep adapter](../../../focus/engine/max/optimizer/sweep_trial.py) stops sending additional people once enough distinct people cover every candidate minute. Each must have whole-window certification and a gap spanning the entire candidate range, adjusted for the earliest possible finish. There also have to be enough already active people for the remaining activation budget. More people cannot add starts at that point. Final crew selection still considers the full roster, including higher-ranked people omitted from the sweep. The ledger checks every selected booking, including cross-shift occupancy, transfer times and duty caps.

## What ran

The [driver](compare.py) admits one staggered synthetic cut with 5,794 released jobs, 12,685 phases, 21,308 dependencies, 912 rostered people and 90 virtual support records. It uses 128 baseline and 80 potential rework tasks per aircraft, 30% open rework, CS722 at position 2, rework weights of 1, 1, 4, 4, 30-day release lead and 90-day horizon. All shortages have eTRAC dates. No existing commitments were supplied.

One instrumented neutral forecast pass per version counted authority queries and roster entries sent to Rust. Fresh decoder instances then ran twice in original, revised, revised, original order. Only `Decoder.run` is timed here. All 10 passes had identical placements, crew, attempts, duty, reservations, activation and the same 7,477 successful Rust calls with no fallback. Each scheduled all released jobs with 6,891 bookings and no deferrals.

| Forecast placement | Original | Revised |
| --- | ---: | ---: |
| Qualification interval queries | 25,158 | 3,198 |
| Roster entries submitted to Rust | 50,664 | 26,560 |
| Median CPU seconds | 3.034 | 2.150 |
| Median elapsed seconds | 3.049 | 2.195 |

The separate planning comparisons timed context construction through final validation, including the neutral and economic passes. The decision clock was fixed with zero moves, no repairs and no optional solver. All four solves matched their prior corresponding candidate and decision hashes, both PATH records, FINAL proof, economics and inventory. Each checked every dependency and all 50 aircraft, with zero violations and zero required skips. The executable plan kept 38 unknown finishes. Forecast completion of all 50 aircraft remains conditional on dated arrivals.

| Purpose | Assignments | CPU seconds, original → revised | Elapsed seconds, original → revised |
| --- | ---: | ---: | ---: |
| Executable | 5,385 | 12.754 → 11.540 | 19.727 → 19.832 |
| Forecast | 7,322 | 26.999 → 15.816 | 46.733 → 27.107 |

These are single solve observations on a shared host. The driver used one logical CPU on a Xeon Platinum 8573C with 16 GiB of RAM and Python 3.12.14. Peak process RSS was 501,524 KiB under a 1,320 MiB address-space limit. The peak includes fixture generation. Results do not establish a fleet deadline, full-volume savings or production readiness.

## Reproduce

Run in `focus-app` using the locked environment with the [protocol 3 trial wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction). Supply a directory containing the original `slots.py` and `sweep_trial.py` from `focus/engine/max/optimizer` at version `34efed7`. The driver verifies both hashes before loading them. All other code and data are common to both versions. Choose an available logical CPU.

```bash
PYTHONHASHSEED=42 nice -n 9 taskset -c 1 python -B -m evidence.30.solver_next.compare /path/to/original/optimizer > /tmp/solver-study.json
PYTHONHASHSEED=42 python -B -m pytest -q --tb=short \
  tests/unit/test_{horizon_qualification,qualification_window,slot_reuse,slot_masks,slot_empty_sweep,saturated_slots}.py \
  tests/unit/test_{free_geometry,outgoing_transfer,departure_breaks,exact_placement_reuse,exact_shortcuts}.py \
  tests/unit/test_{crew_selection,crew_probe_reuse,immediate_ledger,decoder,commitments,shift_floor_seek}.py \
  tests/integration/test_{slot_optimizer_parity,named_crew,etrac_through_delivery,repair_hints}.py \
  tests/native/test_{sweep_trial,sweep,ledger}.py evidence/30/solver_next/test_solver_receipt.py
```

The 264 focused tests and the archived receipt check passed. The [differential cases](../../../tests/unit/test_horizon_qualification.py) include revocations, qualification alternatives, adjacent holdings, overtime, cache eviction, crew ranking and mixed activation budgets. The [receipt check](test_solver_receipt.py) recomputes medians and compares both complete plans with the earlier 30-team case.
