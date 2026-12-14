# Reusing duty totals when ranking mechanics

On five synthetic aircraft sharing one team, median CPU time for one neutral forecast placement pass fell **13.5%**. Both versions produced the same schedule, delivery costs and independent validation results. The [raw samples and hashes](results.json) cover a small Python benchmark. The 15-minute target requires a separate full-fleet test from retrieval through display.

## What changed

Crew selection repeatedly asks for a mechanic's committed regular and overtime minutes. [The ledger](../../../focus/engine/ledger.py) still uses its validated single-line shortcut first. Otherwise it computes the totals on demand and reuses them only for the same person, shift, window object and tuple of committed duties. Replacing duty, including rollback, invalidates that entry. The cache belongs to one ledger and clears before adding an entry at its 4,096-entry limit.

Ranking can include invalid locked history. These cached totals never authorize bookings. [Focused tests](../../../tests/unit/test_ledger_rank_cache.py) cover those controls, changes in crew preference, transfers, overtime, replacement, rollback and eviction.

## Results

| Timed work | Samples per version | Median CPU, ms | Median elapsed, ms | Ranking rows scanned | Booking check rows scanned |
| --- | ---: | ---: | ---: | ---: | ---: |
| One shift, 200 requests | 8 | 120.002 → 108.265 | 120.332 → 108.267 | 21,790 → 2,589 | 7,605 in both |
| Five aircraft, 1,760 jobs | 6 | 860.308 → 744.303 | 860.657 → 744.463 | 41,923 → 13,501 | 33,469 in both |

The [driver](compare.py) alternates original, revised, revised, original with a fresh ledger per sample. Setup, counters, hashing and independent validation run outside the timers. A separate instrumented run for each version counts input rows to `_budget`. It compares the entire sequence of people, shifts and returned totals by hash and requires equal counts of checked calls and rows. Each timed run must match the reference state.

* The [shift case](../free_geometry/compare.py) varies release floors, crew sizes, line IDs and durations across 30 people in one shift. Both versions placed 154 requests in 266 crew probes and matched on failures, decisions, duties and resources. The 46 requests that did not fit exercise shift capacity. Its profile includes 30 final duty reads for the resource hash, outside the timer.
* The forecast times `Decoder.run` on a shared, admitted synthetic snapshot. Each line has 224 baseline and 128 rework jobs, with all jobs open, complete eTRAC dates and assumed rework weights of 1, 1, 4, 4 across four positions. The fixture has 6,182 dependency edges, 42 rostered people and 90 virtual support people. Of 506 person-shifts with work, 265 crossed lines and 101 covered three or more lines. Both versions made 7,475 duty reads and recorded 3,722 work and 646 travel duties. Ranking scanned 67.8% fewer rows.
* A separate [two-pass forecast check](../horizon/parallel.py) per version uses a fixed clock, solver disabled and zero repair or improvement moves. The neutral and economic passes both validated. Retained path hashes, final candidate, decision digest, cost and final proof matched. All 1,760 jobs received conditional forecasts with 2,439 assignments, zero unpriced aircraft, zero violations and zero required skips. The initial cut has no prior commitments to check.

The shared Linux host ran Python 3.12.14. Peak process RSS across the experiment was 179,416 KiB. Forecast CPU times overlapped (757–969 ms original, 728–922 ms revised). The reduction in repeated scans is more reproducible than the measured percentage speedup. The experiment excludes Rust, live sources, staggered releases, publication and dashboard latency. It establishes parity for these cases only.

## Reproduce

Run from `focus-app` with the locked Python environment and Git history including `36fd15a12936cdf5088512fce2357c96cce17718`. The driver extracts that commit's engine, fixtures and helpers into a temporary directory, then compares the archived ledger with the working tree ledger. It records source hashes and enforces a 670 MiB virtual memory limit. Use the file path shown below to isolate imports.

```sh
.venv/bin/python -m pytest -q tests/unit/test_ledger_rank_cache.py
PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/rank_next/compare.py > /tmp/focus-rank.json
.venv/bin/python - <<'PY'
import json
from pathlib import Path

def stable(path):
    report = json.loads(Path(path).read_text())
    del report["hardware"], report["peak_rss_kib"]
    for case in ("shift", "forecast"):
        del report[case]["samples"], report[case]["median_ns"]
    return report

assert stable("evidence/30/rank_next/results.json") == stable("/tmp/focus-rank.json")
PY
```
