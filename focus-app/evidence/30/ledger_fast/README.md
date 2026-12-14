# Avoiding unnecessary travel calculations

The [start-range filter](../../../focus/engine/max/optimizer/slots.py) used to search a worker's calendar for a walk after each fixed duty, including adjacent duties. It now tests the available gap assuming zero travel first. A real transfer can only move arrival later. For gaps that can still fit, the filter computes the full walk from the worker's actual last duty, including protected breaks. The last gap of the shift gets the same check. A start exactly at a prior finish survives when no travel is needed.

Locked history still uses the more permissive bound because a lock can fall inside a break. A derived walk can still move. The final crew and ledger checks are unchanged, including activation, qualifications, cross-shift overlaps, overtime, travel and budget checks. [Boundary tests](../../../tests/unit/test_gap_arrival.py) compare to exhaustive starts and cover an unknown origin, exact arrivals, a removable walk and rollback.

## Synthetic measurements

[Driver](compare.py) · [Raw results](results.json)

The first case uses one shared team and three aircraft with 6,000 jobs. An instrumented pair checked the complete stream of worker gaps, assignments in placement order, original bookings, physical duty, active workers and tool reservations. Both versions passed these comparisons. They made **8,671** protocol 3 Rust start-sweep calls apiece, with zero fallback. The change is in the Python code that prepares worker ranges for either sweep. The transfer counts below refer to that filter only.

| Dense forecast | Prior | Revised |
| --- | ---: | ---: |
| Transfer interval searches | 106,531 | 27,350 |
| Median placement CPU seconds | 4.080 | 3.692 |
| Median elapsed seconds | 5.127 | 4.093 |

Three blocks of prior, revised, revised, prior ran on a shared host. Timing covers only neutral forecast placement. Each replay creates a fresh decoder and duty ledger while retaining the same context. Profile counters and comparisons run outside the clock. Median CPU time fell **9.5%**. Average CPU time fell in two of the three blocks and rose in the first. Peak RSS across both cases was 253,448 KiB under a 1 GiB address-space limit.

A separate staggered case covered all 50 synthetic aircraft, 1,454 released jobs and 5,364 dependencies. The scheduler ran neutral and economic dispatch for executable and forecast purposes with no optional moves, repairs or CP-SAT, using a fixed decision clock for reproducible proofs. Both versions matched on economic weights, accepted candidate and proof hashes, decisions, costs and unknown finishes. All required checks passed with zero violations or required skips.

These reduced cases do not establish a full-volume speedup or an end-to-end processing time. No source system, SQL publication or browser was timed.

## Reproduction

Use the locked verification dependencies, [trial wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) and Git history containing the recorded control commit. From `focus-app`, choose an available logical CPU in place of 4.

```bash
PYTHONHASHSEED=42 nice -n 12 taskset -c 4 python -B -m evidence.30.ledger_fast.compare > /tmp/ledger_fast.json
python -B -m pytest -q -p no:cacheprovider \
  tests/unit/test_{gap_arrival,free_geometry,slot_reuse,exact_placement_reuse,saturated_slots,outgoing_transfer,slot_empty_sweep,departure_breaks,slot_masks,decoder,ledger}.py \
  tests/integration/test_economic_steering.py evidence/30/ledger_fast
```
