# Reserving the walk to the next assignment across breaks

The [slot search](../../../focus/engine/max/optimizer/slots.py) can reject a start before testing a crew if the person cannot both finish the work and reach their next planned duty. On a reduced 50-aircraft synthetic fleet sharing one production team, this removed 14,374 of 21,309 forecast booking attempts. Median CPU time for the placement pass fell 32.2%. With 30 production teams, attempts fell 5.6% and median CPU time was nearly flat. The [paired results](results.json) support the change most strongly when many aircraft compete for the same team.

## Why the bound holds

A job can pause for lunch. A walk between aircraft must fit in one uninterrupted open interval. Suppose lunch runs from minute 180 to 200, the next duty starts at minute 210, and the person needs 15 minutes to walk there. Ten minutes after lunch cannot cover the walk. The latest walk starts at minute 165 and ends at minute 180. A ten-minute job can still start at minute 155 and finish exactly when that walk begins.

When regular capacity covers the full shift, a job starting before an existing duty that begins in regular time must finish by the duty's start. Otherwise its work segments would overlap that duty. For a planned duty on a known line after a break, the search walks backward through the person's merged open intervals to reserve the latest possible uninterrupted transfer. It then counts back the phase duration using only regular work minutes. An inclusive last feasible minute becomes an exclusive upper bound by adding one. Zero travel still requires enough work minutes.

Locks, reduced regular budgets, duties outside the regular windows and missing destinations retain the previous treatment. A lock in a break can lie between two segments. A reduced budget can move work into overtime. The filter only removes impossible starts. Crew selection and the duty ledger still validate bookings, including the actual travel interval. The search still checks the last failure when no start works.

## Measurements

Both cases used 50 aircraft, 128 baseline and 80 potential rework jobs per aircraft, 30% open rework, 30 days of release lead, a 90-day horizon, complete eTRAC dates and seed 2601027. CS722 is position 2 and the rework weights are 1, 1, 4, 4. Both fixtures use demand-based staffing and release 5,794 jobs each. The single shared production team case has 87 people, 12,729 phases and 21,352 dependency edges. The default 30-team case has 912 people, 12,685 phases and 21,308 edges. Each also models 90 virtual support people. Compare original with revised within each case because the two fixtures differ. There were no prior commitments to check.

### Neutral Python forecast placement

Each version warmed once. Two blocks of original, revised, revised, original gave four timed observations per version. Each ran Python `Decoder.run` with a fresh context and ledger prepared outside the timer. All runs within a case had identical decoder state apart from the diagnostic attempt count. The comparison includes placement order, bookings and original proposals, duties, pool activation and tool reservations. No forecast work was deferred.

| Staffing | Attempts | Bookings | Median CPU seconds | Median elapsed seconds |
| --- | ---: | ---: | ---: | ---: |
| 1 team | 21,309 → 6,935 | 6,935 | 7.712 → 5.229 | 15.208 → 10.049 |
| 30 teams | 7,298 → 6,891 | 6,891 | 2.974 → 2.989 | 4.095 → 4.151 |

### Separate complete planning solves

The [driver](compare.py) enabled the optional Rust sweep of possible start minutes for both versions, with 137,738 native calls and zero fallbacks. It timed one solve per version, purpose and staffing case, from context construction through independent final validation. The decision clock was fixed for exact comparisons, with neutral and economic passes, zero improvement moves and repairs, and no optional solver. The wall and CPU clocks continued to run. Both versions matched on candidate and decision digests, both PATH candidate and proof pairs, FINAL proof, inventory and economics. Every solve covered every released job and dependency with zero violations and zero required skips. The executable view preserves unknown finishes. The forecast depends on dated arrivals.

| Staffing | Purpose | Assignments | Unknown finishes | CPU seconds | Elapsed seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 team | Executable | 5,812 | 38 | 23.515 → 14.068 | 24.331 → 14.114 |
| 1 team | Forecast | 7,853 | 0 | 22.997 → 17.256 | 27.610 → 17.278 |
| 30 teams | Executable | 5,385 | 38 | 14.004 → 14.553 | 20.241 → 20.433 |
| 30 teams | Forecast | 7,322 | 0 | 18.258 → 21.240 | 25.660 → 29.658 |

The arrows show original → revised. One logical CPU at a time was available on a shared Linux host. It was reassigned once during the run. Competing processes affected elapsed time. Single solve observations are descriptive only. Both solves took less CPU time in the shared case and more in the 30-team case. In particular, the 30-team forecast took 16.3% more CPU time on this run. Repeat measurements at representative density are needed to establish the overall effect. The Xeon Platinum 8573C host reported 16 GiB of RAM and Python 3.12.14. Peak process RSS was 512,060 KiB under a 1,200 MiB address-space limit. These tests exclude source acquisition, publication, signing and display. They do not establish savings at full job density or a pre-shift deadline.

## Reproduce

Use the locked environment in `focus-app` with the [protocol 3 trial wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) installed and history containing `5d2f9f924a41dfb5ee509f171c24cf9ad8d847a9`. The driver uses a temporary archive at that revision and substitutes only the revised slot search from this checkout. The receipt identifies both engine files, the archive manifest and the driver hashes. Select an available logical CPU in place of 1 as needed.

```bash
PYTHONHASHSEED=42 nice -n 8 taskset -c 1 python -B evidence/30/slot_next/compare.py > /tmp/slot-study.json
PYTHONHASHSEED=42 python -B -m pytest -q --tb=short \
  tests/unit/test_{departure_breaks,outgoing_transfer,free_geometry,saturated_slots,exact_placement_reuse}.py \
  tests/unit/test_{exact_shortcuts,slot_empty_sweep,slot_masks,slot_reuse,ledger,ledger_properties,ledger_rank_cache}.py \
  tests/unit/test_{crew_selection,fast_single_crew,immediate_ledger,crew_probe_reuse,decoder,inspection_duty,commitments}.py \
  tests/integration/test_{slot_optimizer_parity,named_crew,etrac_through_delivery,repair_hints}.py \
  tests/native/test_{sweep,ledger}.py
```

The focused suite passed all 302 tests. The [added tests](../../../tests/unit/test_departure_breaks.py) exercise exact arrival boundaries, split work, narrower person windows, rollback, partial budgets, locks, daylight saving transitions, last failures and one- to three-person crews. They compare the surviving ranges against minute-by-minute ledger probes.

## Combined path verification

After integrating the tuple encoder and benchmark observer changes, the [native parity run](native.json) compared six plans with and without the Rust candidate search. Both purposes matched byte for byte for the demo, 12-aircraft template and one full-density aircraft. The native verification suite passed 195 tests. Run `PYTHONHASHSEED=42 bash tools/verify_native.sh` with the same wheel. This is separate from the eight paired scheduling solves above.
