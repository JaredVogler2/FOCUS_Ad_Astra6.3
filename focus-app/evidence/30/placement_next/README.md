# Updating crew preferences when rare skills are needed

The [placement study](results.json) used 50 synthetic aircraft, 30 production teams, 912 rostered people, 90 virtual support records, 5,794 released jobs and 21,308 dependencies. Median CPU time for neutral forecast placement fell **9.1%**. The comparison preserved all 6,891 bookings and their named crews. It provides no full-density or end-to-end deadline estimate.

## How it works

A person holding a scarce qualification can be more valuable on another ready job. The scheduler ranks candidates using the number of distinct rare qualification requirements they cover for that shift. Ten ready jobs requiring the same approved qualification count once. If just one job leaves the queue while another still needs that qualification during the same shift, the person's reserve count must stay unchanged.

The [ready queue](../../../focus/engine/frontier.py) already grouped identical team, qualification and eligibility masks. Different release dates or aircraft calendars can produce distinct masks that overlap across many shifts. The revised implementation tracks coverage across these masks for each team and approved requirement. One integer stores the low bit of every shift's count, the next stores the second bit and so on. Adding a mask propagates carries only at the relevant bits. Removing one propagates borrows. A pool's reserve count changes only for shifts gaining their first eligible mask or losing their last. A newly queried pool reads the current covered shifts directly. A missing reserve entry returns the caller's default without raising a temporary exception.

The eligibility masks still come from the same aircraft calendar, job floor and inclusive shift cutoff. The original certification service still decides which individuals hold the whole requirement over the shift. The full selectors, duty ledger, assignment checks and economic objective are unchanged.

## Measurements

The [driver](compare.py) compares version `142c065` of `frontier.py` with the revised module. One instrumented pass per version counts reserve adjustments and requests to the cached qualification service. Then three blocks of original, revised, revised, original give six timed observations per version. Each uses a fresh context and ledger. All 14 placement passes matched the complete decoder state, including placement order, named crews, original proposals, duty, reservations and activation. There were no forecast deferrals. The protocol 3 Rust start sweep was active in both versions, with 7,477 calls per pass and zero fallbacks.

| Neutral forecast placement | Original | Revised |
| --- | ---: | ---: |
| Pool reserve adjustment calls | 72,828 | 18,458 |
| Requests for holder sets | 18,458 | 18,458 |
| Median CPU seconds | 2.203 | 2.002 |
| Median elapsed seconds | 2.581 | 2.121 |

The following single observations include context construction, both neutral and economic passes and independent final validation. Both versions used a fixed decision clock, zero moves, no repairs and no optional solver. Each pair matched the [previous study](../solver_next/README.md) on candidate, decision and proof hashes, both retained PATH records, economics and all inventory checks. Every solve covered all dependencies with zero violations and zero required skips. The executable view preserves 38 unknown finishes. Forecast completion of all 50 aircraft depends on the supplied eTRAC dates. This cut has no prior commitments.

| Plan | Assignments | CPU seconds, original → revised | Elapsed seconds, original → revised |
| --- | ---: | ---: | ---: |
| Executable | 5,385 | 12.431 → 14.329 | 16.598 → 18.923 |
| Forecast | 7,322 | 20.938 → 19.295 | 27.625 → 25.492 |

In each of the three paired blocks, average placement CPU time was lower for the revised version. The full executable solve took longer and the forecast took less time. One observation per version and purpose cannot establish an overall solve speedup. The process used one logical CPU on a shared Xeon Platinum 8573C host running Python 3.12.14. Peak RSS was 488,672 KiB including fixture setup under a 1,320 MiB address-space limit. No source acquisition, publication or display was timed.

## Reproduce

From `focus-app`, use the locked environment with the [protocol 3 trial wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction). Pass a directory containing the original `focus/engine/frontier.py` from `142c065` as `frontier.py`. The driver checks its hash before loading the module. Select an available logical CPU.

```bash
PYTHONHASHSEED=42 nice -n 8 taskset -c 3 python -B -m evidence.30.placement_next.compare /path/to/original/engine > /tmp/placement-study.json
PYTHONHASHSEED=42 python -B -m pytest -q --tb=short \
  tests/unit/test_{frontier_coverage,ready_reserve_scale,engine_context,eligibility,crew_selection}.py \
  tests/unit/test_{fast_single_crew,immediate_ledger,decoder,slot_reuse,horizon_qualification,commitments}.py \
  tests/integration/test_{slot_optimizer_parity,named_crew,etrac_through_delivery,repair_hints,economic_steering}.py \
  evidence/30/placement_next/test_reserve_receipt.py
```

The [receipt test](test_reserve_receipt.py) recomputes the medians and reconciles decisions and proofs with the previous study. The [new differential cases](../../../tests/unit/test_frontier_coverage.py) compare 361 shift counters with a scalar reference, exercise duplicate updates and overlapping masks, and compare evolving crew counts with direct scans after removals, revocations and resets.
