# Four-year historical report experiment

The [dashboard design](../../../docs/execution/ROLE_DASHBOARDS.md) calls for a complete
report beyond the interactive 400-day limit. The worker in this folder demonstrates
that operation with synthetic inputs. It has no route, queue, persistent results,
or application or database changes. All scores use the demonstration policy.

## Reproduce

Run from the application directory on Linux.

```sh
.venv/bin/python -m pytest -q evidence/22/long_range/test_worker.py
.venv/bin/python -m evidence.22.long_range.proof > /tmp/focus-long-range.json
.venv/bin/ruff check evidence/22/long_range/*.py
```

The [proof](proof.py) checks the four boundaries, coverage, exact component sums
and SHA-256 of the entire summary against the separate single-range pass in
[the prior range trial](../range/results.json). That pass used the same policy,
input definitions and canonical scoring path. The proof exits with an error on
any discrepancy. Timings and memory can vary. The recorded [result](results.json)
is for one run.

## What the experiment does

- The caller supplies a trusted demo identity, immutable assignment calendar and
  requested production dates. Expected assignments include team, supervisor,
  business unit, local dates and shift numbers. A date range represents every
  listed shift on each included day. Supply separate assignments for breaks,
  transfers and holidays. The worker cannot infer a missing shift from observed
  rows alone.
- The worker checks the reader grant and expected scope, then preflights
  membership across **every** window before reading performance. Restricted
  reads also pass the authorized teams to the repository. A group containing
  an unauthorized team is refused in full.
- The worker submits contiguous inclusive custom windows through the existing
  period validator. It reads only current team-shifts with
  `history.iter_rows` and feeds a single stream into `rollup.summarize`.
  This applies the canonical formula once to exact totals. It keeps only
  current-shift team identifiers to reject duplicates, checking production
  order and assignment coverage as it reads.
- A missing expected member suppresses the full summary. The separate
  `covered_only` result contains just observed members. An observed shift with
  incomplete evidence follows canonical unknown and labeled partial rules.
  Mixed grading policies withhold a comparable score.
- The report pins the fixture history generation and digest, checks after every
  membership lookup, before and after each read window, and before returning.
  A concurrent correction discards that attempt and restarts the entire
  authorization and pooling pass once by default. Persistent drift ends with
  `REVISION_DRIFT`. A caller can set a cancellation event, checked between
  operations and on every row. Progress callbacks report attempt and days
  covered. They never expose incomplete scores. Cancellation discards the
  report and a caller can rerun from the start.

## Observed results

From January 1, 2023 through December 31, 2026 the worker covered **1,461
production days** in windows of 400, 400, 400 and 261 days, including leap
day. Each day had three shifts and 32 teams. All 140,256 expected team-shifts
were present. The complete summary hash matched the single-range reference.

| Measure | Result |
| --- | ---: |
| Planned standard person-minutes | 589,075,200 |
| Excused | 8,415,360 |
| Expected | 580,659,840 |
| Verified on plan | 509,129,280 |
| Credited off plan | 30,155,040 |
| Sequence charge | 0 |
| Demonstration score | 91.8 |

The recorded replay took 83.931 seconds of wall time and 82.616 seconds of CPU
time. Linux process peak RSS rose from 33,376 KiB before the report to 40,032 KiB.
A second run returned identical progress events, report and summary digest.

The 11 [tests](test_worker.py) use compact temporary histories written through
the real fixture repository. They compare one day, 92 days, 400 days,
401 days and four years with direct aggregation at the window boundaries.
A correction during the report changed the pooled demonstration score from
60.0 to 80.0 in a clean second pass, preserving the prior revision.
Other tests cover a change after the last window, cancellation, unauthorized
membership in the last window, incomplete coverage, duplicate entries, mixed
policy hashes and eight concurrent requests across four worker threads.
The duplicate and mixed-policy cases deliberately inject invalid or older
rows at the read boundary.

## Limits

The dense trial replaces the two storage lookups with the same synthetic
membership and typed projection generator as the earlier experiment. Its
temporary fixture pin identifies the generator's roster. The smaller
correction tests exercise actual fixture generation changes. Times include
typed projection generation and report processing. They exclude durable
retrieval at dense scale, SQL, network, browser, scheduling and grading labor.
The fixture journal materializes its whole document on a read. The bounded
worker does not address that storage cost. A production adapter would need
the equivalent reliable revision boundary plus trusted effective-dated
assignments. A business unit has no implied building or position mapping.
The experiment exercises cooperative cancellation within a process and
does not provide durable queueing or web latency measurements.
