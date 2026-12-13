# Reusing a worker's available start ranges

The [paired trial](results.json) compares the old and new versions of `_SlotReuse.free` on one synthetic shift. A worker can be considered for many lines and release times between changes to that worker's duties. The revised filter walks the worker's fixed duties once per shift geometry, duration and relevant aircraft line. It then clips the resulting gaps to the individual request.

## Why the same starts survive

For an ordinary travel policy, a transfer depends on whether the neighboring duty is on the same line, a different line or at an unknown location. All requested aircraft absent from a worker's fixed duties give the same answers to these comparisons. This holds for both arrival and departure. Derived walks remain movable. A locked walk is fixed. A custom travel policy uses the original direct calculation.

The earliest possible start in a gap is the later of its physical arrival and the requested floor. A new deadline can only shorten the gap on its right. The original right-bound optimization skips an outgoing transfer calculation only when that transfer cannot shorten the requested range. This permits exact intersection with the half-open request interval after computing the complete shift gaps. Physical duty, travel policy, person window and shift objects must all be identical to those used for the walk. The geometry and range tables each hold at most 16,384 entries. Only the last clipped answer for each range entry is kept.

The filter only supplies candidate start times. The scheduler still checks credentials, crew, the complete physical timeline across shifts, travel, activation and budgets against the current ledger. The [focused tests](../../../tests/unit/test_free_geometry.py) compare 7,680 randomized clips with fresh walks, including overtime, protected breaks, both daylight-saving transitions, changed policies and overlapping locks. Separate cases exercise deadline and duration changes, removal, rollback, custom travel and same-line transfers.

## Placement with changing duty

Each pair starts with a fresh 30-person roster and a cap of 25 on a single shift. A seeded sequence draws from 50 aircraft lines, one to three people per task, seven durations and 125 possible release floors. Each prefix runs independently. Every placement uses the real `SlotSearch.find` and commits the duty. An instrumented pair compares all crew probes, preferences, failures, complete new shift rows, activation, person-minutes and ledger decisions. Subsequent pairs check complete answers, duties and resource totals. Timings exclude setup, instrumentation and hashing.

| Requests | Placed | Crew probes | Walks before / after | Median CPU ms before / after | Median elapsed ms before / after |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 50 | 50 | 50 | 1,319 / 602 | 22.823 / 22.331 | 22.820 / 22.330 |
| 200 | 154 | 266 | 4,590 / 1,977 | 230.909 / 205.356 | 231.767 / 205.345 |
| 500 | 166 | 666 | 8,354 / 2,484 | 229.484 / 205.884 | 230.263 / 212.988 |
| 1,000 | 173 | 1,216 | 13,874 / 2,879 | 596.052 / 393.941 | 596.402 / 393.923 |

## Start enumeration with fixed duty

The [prior saturation cases](../saturated/compare.py) use ten people and a cap of eight. Each case compares 500 complete candidate start streams across 50 lines and ten durations. A packed worker has duty in three work windows. A lightly loaded worker has one booking. The complete start vectors matched in all four cases.

| Active / packed | Nonempty | Walks before / after | Median CPU ms before / after |
| ---: | ---: | ---: | ---: |
| 0 / 0 | 500 | 5,000 / 100 | 42.593 / 42.197 |
| 8 / 0 | 500 | 4,000 / 160 | 31.490 / 21.260 |
| 8 / 6 | 500 | 1,900 / 112 | 66.650 / 23.537 |
| 8 / 8 | 62 | 1,200 / 96 | 25.758 / 10.438 |

Five alternating pairs per case ran on a shared host. Raw times vary, especially for lightly loaded shifts and across independent prefixes. Peak RSS was 47,680 KiB. Results cover one shift with synthetic requests and do not establish fleet timings, validation, publication or production performance.

## Reproduction

The [driver](compare.py) loads just the prior `free` implementation from Git commit `19e73a29c6b5f83c04fddebdebc1fb4f72c824e6`. It uses the current shift search and Python start sweep in both measurements. The record includes file hashes. From `focus-app` with verification dependencies installed, run

```sh
(ulimit -v 340000 && PYTHONPATH=. PYTHONHASHSEED=0 nice -n 15 .venv/bin/python -B evidence/30/free_geometry/compare.py) > /tmp/free_geometry.json
.venv/bin/python -m pytest -q tests/unit/test_free_geometry.py tests/unit/test_slot_reuse.py \
    tests/unit/test_exact_placement_reuse.py tests/unit/test_saturated_slots.py \
    tests/unit/test_outgoing_transfer.py tests/unit/test_slot_empty_sweep.py
```
