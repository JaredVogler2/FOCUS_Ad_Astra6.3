# Booking the first feasible crew once

On two reduced synthetic fleets, median CPU time for one neutral forecast placement pass fell **6.9%**. The [comparison](results.json) matched every slot result and the decisions and independent checks of both plan purposes. Neither experiment measures a full-density pre-shift deadline.

## Why one ledger check is enough here

[Slot search](../../../focus/engine/max/optimizer/slots.py) previously asked [crew selection](../../../focus/engine/crew_selection.py) to plan a crew, then immediately committed the result. A saved proposal must be checked again because another reservation could have changed the physical timeline. For ordinary work the first ranked crew already wins if the complete ledger check succeeds. At that point the selector can call [DutyLedger.book](../../../focus/engine/ledger.py) once to check and apply the entire crew. The ledger still verifies every person's segments, transfers, physical occupancy, pool membership, budgets and the combined activation cap.

The private slot request uses this operation only on the existing first-crew shortcut for a single role. Only a successful immediate operation returns `BOOKED` to slot search. A failed first attempt reserves nothing and goes through normal individual probes and combination limits. Exact crews, mixed roles, tools and inspection transactions keep their existing paths. Ordinary selection calls still return a proposal. There is no cache of proposed bookings, and the public commit method still recomputes all saved proposals.

## Results

Each row compares the original selector and slot search with the revised pair. Six samples per version ran in three blocks of original, revised, revised, original, always with fresh contexts and ledgers. The timer covers Python `Decoder.run` alone. A separate instrumented pair per case counted calls and compared a digest of all ordered slot results, including proposed shifts and exact failures.

| Aircraft and released jobs | Slot attempts / successes | Ledger plan calls | Full shift derivations | Median CPU ms | Median elapsed ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5 aircraft, 1,760 jobs | 3,884 / 2,040 | 6,884 → 5,194 | 5,309 → 4,202 | 755.713 → 703.532 | 755.863 → 707.697 |
| 50 aircraft, 1,454 jobs | 2,278 / 1,830 | 5,604 → 4,300 | 4,602 → 3,678 | 576.914 → 537.109 | 578.751 → 537.295 |

The 1,690 and 1,304 fewer ledger plans correspond exactly to fewer separate commits. Every timed pass also matched the original decoder state, including placement order, deferrals, bookings, duty, pool activation and tools. The five-aircraft forecast state and paired forecast checks matched the [earlier ranking study](../rank_next/results.json).

* Five aircraft shared one production team over 48 calendar days. All 224 baseline and 128 rework jobs per aircraft were open, with 6,182 dependency edges. The seed was 2601027.
* Fifty aircraft shared three production teams over 90 days, with staggered station loads and a 30-day release lead. The lifetime fixture included 32 baseline and 20 potential repairs per aircraft. Only 1,454 jobs were released, with 5,364 dependency edges. The seed was 2601028. This is a smaller inventory and a different staffing profile from the [full CS722 SQL attempt](../board_next/README.md#full-cs722-deadline).
* Both had CS722 at position 2, repair weights of 1, 1, 4 and 4, complete eTRAC dates and no incumbent. Forecast finishes depend on those dates. No operational work was released.

### Separate two-pass solves

The [driver](compare.py) ran a separate full-planning comparison for each purpose and fleet, with neutral and economic dispatch, a fixed decision clock, zero improvement moves and repairs, and no optional solver. Both passes reached independent validation. All eight solves matched their counterpart on candidate and decision hashes, retained PATH records, FINAL proof, economics and inventory. Every check returned zero violations and zero required skips. Commitment checks had no prior assignments.

| Aircraft | Purpose | Assignments | Duty rows | Unknown finishes | Elapsed seconds, original → revised |
| --- | --- | ---: | ---: | ---: | ---: |
| 5 | Executable | 1,683 | 2,676 | 4 | 2.270 → 2.189 |
| 5 | Forecast | 2,439 | 4,368 | 0 | 3.607 → 3.472 |
| 50 | Executable | 1,529 | 2,758 | 33 | 2.355 → 2.232 |
| 50 | Forecast | 2,043 | 3,844 | 0 | 3.061 → 3.014 |

Each solve timing is one observation from context construction through final validation. The shared Linux host reported a Xeon Platinum 8573C, 4 vCPU, 16 GiB and Python 3.12.14. Peak process RSS was 195,140 KiB under a 670 MiB address-space limit. Sample ranges overlap. The timing excludes source preparation, acquisition, storage, signing and display. It cannot establish full-volume savings, a 900-second result or optimality.

## Reproduce

Run from `focus-app` in the locked environment with history including `7d1b4d7d38a408f9993a38710eeaebed73e3926e`. The driver extracts the base code and fixture helpers to a temporary directory. It substitutes only the two working-tree engine files above for the revised runs. The receipt records hashes for each file, the driver and the extracted inputs.

```sh
PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/immediate_next/compare.py > /tmp/immediate.json
PYTHONHASHSEED=42 .venv/bin/python -B -m pytest -q --tb=short \
  tests/unit/test_immediate_ledger.py tests/unit/test_ledger.py tests/unit/test_ledger_properties.py \
  tests/unit/test_mixed_duty_insert.py tests/unit/test_ledger_rank_cache.py \
  tests/unit/test_fast_single_crew.py tests/unit/test_crew_selection.py tests/unit/test_crew_probe_reuse.py \
  tests/unit/test_exact_placement_reuse.py tests/unit/test_slot_reuse.py tests/unit/test_slot_masks.py \
  tests/unit/test_exact_shortcuts.py tests/unit/test_outgoing_transfer.py tests/unit/test_decoder.py \
  tests/unit/test_inspection_duty.py tests/unit/test_commitments.py \
  tests/integration/test_slot_optimizer_parity.py tests/integration/test_named_crew.py \
  tests/integration/test_etrac_through_delivery.py tests/integration/test_repair_hints.py
```

The focused run passed 240 tests. The [new cases](../../../tests/unit/test_immediate_ledger.py) cover transfer and split duty for one to three people, rollback, cross-shift occupancy, stale proposals, failed first choices, unavailable crews, activation limits, exact selection, inspection failure, missing tools and multiple roles.
