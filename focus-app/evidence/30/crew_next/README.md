# Crew selection with shared mechanics

The first feasible crew can often be booked without rebuilding every other mechanic's travel. On this synthetic three-aircraft forecast, the shortcut avoided **188 of 581** shift reconstructions. Every placement, booking, person-duty interval and crew rejection matched the full selector. The independent validator found zero violations and zero required skips in both projected candidates.

## What changed

[Slot search](../../../focus/engine/max/optimizer/slots.py) requests only the booking from [crew selection](../../../focus/engine/crew_selection.py). For ordinary counted work with one role and compatible interval data, the selector removes physical conflicts and ranks the remaining qualified people. It keeps the active-first rule when activation room is scarce. If the combination budget allows a trial, it checks the activation cap and asks the duty ledger to plan the entire first crew, including all required transfers. Success proves each person would have cleared the individual checks. Filtering out lower-ranked failures cannot displace that first combination.

A failed trial falls through to the full selector, which decides how many people were free and whether the combination limit was reached. Exact commitments, mixed roles and tools retain their usual checks. The public call still returns all ranked alternatives. Only the internal shortcut omits that report on success. The caller still rechecks the booking on commit.

## Focused probes

Each batch makes 200 read-only requests against one fresh synthetic roster and ledger. All 30 people qualify and 25 are already active, the pool limit. In the transfer cases, each active person finishes at minute 10 on another aircraft. The request spans minutes 50–70. In the busy case, prior work lasts to minute 60, leaving only inactive people available. Both selectors return `ACTIVATION_CAP` for that case.

| Request | Full / shortcut ledger plans | Full / shortcut shift reconstructions | Median CPU per request, µs | Median elapsed per request, µs |
| --- | ---: | ---: | ---: | ---: |
| One seat, transfer | 25 / 1 | 25 / 1 | 488.42 / 96.67 | 489.42 / 97.48 |
| Three seats, transfers | 26 / 1 | 28 / 3 | 509.76 / 108.36 | 510.89 / 108.33 |
| One seat, all active people busy | 0 / 0 | 0 / 0 | 27.03 / 30.19 | 27.00 / 30.17 |

Medians use six batches per selector in three ABBA blocks, with full selection first. Each ledger counter comes from a separate untimed request per case and selector. The busy case took about 3 µs more CPU per request. Neither selector needed to derive a transfer there.

## Three-aircraft forecast

Three staggered aircraft share one production team and QA. Each synthetic line has 800 baseline and 400 rework jobs over its lifetime. The cut exposes 2,125 jobs with 8,614 dependency edges. The fixture uses a 30-day release lead and complete eTRAC delivery estimates. These estimates support a conditional forecast. They do not certify receipt.

The [driver](compare.py) builds one snapshot through fixture capture and admission. Each timed sample gets a fresh engine context and duty ledger. The timer covers Python `Decoder.run` with neutral priority. Both arms use the same wrapper and differ only in the `_booking_only` flag.

| Order | Selector | CPU, ms | Elapsed, ms |
| --- | --- | ---: | ---: |
| A | Full | 743.11 | 743.39 |
| B | Booking only | 871.92 | 872.15 |
| B | Booking only | 781.56 | 782.97 |
| A | Full | 1,140.05 | 1,140.67 |

Median CPU fell from 941.58 to 826.74 ms and median elapsed from 942.03 to 827.56 ms. The fastest individual run used full selection. With two observations per selector on a shared worker, the timing difference is uncertain. The process peaked at 246,784 KiB RSS under a 1 GiB address-space limit.

- All six decoder runs, including two untimed profiles, returned the same state. The driver compares full values for placement order, decisions, deferrals, bookings including proposed shifts, active pool members, duty, tools and remaining decoder outputs.
- The 4,629 placed phases comprised 2,125 release milestones, 2,207 work phases, 82 in-process inspections and 215 final inspections. No phase was deferred. Splitting 2,504 bookings into active segments yielded 2,885 assignments. The ledger recorded 4,029 work and 43 travel intervals for 39 distinct synthetic person identifiers.
- The profiles hashed every crew request and its complete returned booking or error text, including crew and qualification counts on success. The trace excludes the cache, shortcut flag and optional ranking report. Both profiles recorded 2,504 selections, 866 activation rejections and 144 crew-unavailable results. The shortcut succeeded 2,496 times. Ledger plan calls including commit rechecks fell from 5,221 to 5,032.
- Outside the timer, each profile was projected and independently checked with `FINAL`. Plan hashes and validator receipts matched. Fourteen required groups were checked. The commitment group was vacuous because the cut had no incumbent. All 2,125 dispositions were present.

These are first-pass component measurements. They exclude input preparation, context construction, search moves, validation time, SQL, publication and display. They cannot establish the 50-aircraft shift deadline, optimality or live performance.

## Reproduce

Run from `focus-app` with the verification environment and Git history containing `79e8637769e5c3803b2eb8544916547317276dc2`. The driver extracts that commit into a temporary directory. The [record](results.json) includes source, driver, snapshot, policy and decision hashes, hardware, raw nanosecond samples, call counts and validation coverage. The manifest hashes each sorted relative path, a zero byte and the raw SHA-256 digest of its contents.

```sh
PYTHONHASHSEED=42 .venv/bin/python -B -m evidence.30.crew_next.compare > /tmp/crew-next.json
.venv/bin/python -m pytest -q tests/unit/test_fast_single_crew.py tests/unit/test_crew_selection.py \
  tests/unit/test_crew_probe_reuse.py tests/integration/test_slot_optimizer_parity.py
.venv/bin/ruff check evidence/30/crew_next/compare.py
```

For replay, compare all deterministic fields while allowing hardware, memory and timings to vary.

```sh
.venv/bin/python - <<'PY'
import json
from pathlib import Path

def decisions(path):
    data = json.loads(Path(path).read_text())
    for key in ("hardware", "peak_rss_kib"):
        del data[key]
    for case in [*data["micro"], data["forecast"]]:
        del case["runs"], case["median"]
    return data

assert decisions("evidence/30/crew_next/results.json") == decisions("/tmp/crew-next.json")
PY
```
