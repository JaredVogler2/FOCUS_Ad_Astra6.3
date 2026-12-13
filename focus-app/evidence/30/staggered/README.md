# Released work and aircraft station loads

A job appears in the source when released. According to [D-39](../../../docs/execution/OWNER_REQUIREMENTS.md), that normally happens roughly one month before its control station loads. Each actual cut governs what can be planned. A station load is the earliest possible start for its own line and station. A job visible early can reserve future resources. An unfinished job from an earlier position stays in scope. Verified completions can satisfy dependencies. A minor-model template alone cannot create a new work order.

The scheduler takes the latest applicable lower bound from the cut, station load, first available time, predecessor releases, parts and other constraints. Crew, inspections, shared resources and calendars can move the start later. [Boundary tests](../../../tests/integration/test_line_cs_release.py) exercised two cuts, two plans, three stations, two lines, overnight shifts, unfinished work and first-available rounding. Moving an assignment one minute before the binding gate failed independent validation. [Zero-lag FINISH <= START](../pnet_reuse/README.md#finish-to-start-at-the-exact-minute) permits equality.

## What was measured

All counts below are synthetic. For this experiment, 50 aircraft entered position 0 between 12 working days before and 22 working days after the first observation. Each position lasts four working days. Baseline work appears 30 local calendar days before its own load. The lead is configurable in the synthetic source. Rework is written in four cohorts during the position. This distribution is an experiment. Actual release and defect records take precedence. The fixture uses midnight in America/New_York for resolved load dates. Confirm the live date and time semantics before rollout.

The same 50 lines retain their identities, calendars, roster and model rules across three observations. The [source audit](arrivals.json) compares every released identifier, parent, station and source ordinal. It deliberately records no completions, so the accumulated backlog is conservative.

| Local cut | Visible jobs | Load reached | Awaiting station load | New since prior cut | Written rework included |
|---|---:|---:|---:|---:|---:|
| Oct 26 | 214,697 | 72,947 | 141,750 | — | 25,697 |
| Nov 2 | 258,386 | 126,761 | 131,625 | 43,689 | 46,886 |
| Nov 25 | 345,198 | 309,198 | 36,000 | 86,812 | 120,198 |

These are population checks. The first cut contains 189,000 baseline jobs and 25,697 written repairs. Another 36,000 baseline jobs and 124,303 possible future repairs are outside that cut. Reaching load alone cannot prove eligibility. The rest of the job-specific source records follow the same visibility rule. The full reusable minor-model PNET stays available. The separate [stress fixture](../production/50/executable.json) retains its full 375,000 jobs. Receipt validation independently reconciles the staggered census and prevents substitution for that fixture.

## Scheduling checks

The [reduced 50-aircraft run](reduced50.json) used 64 baseline tasks and 40 possible repairs per aircraft. It captured 3,040 released jobs and 10,895 edges. It took 74.227 seconds through fixture preparation, admission and reconstruction, 10.311 seconds for executable and 12.213 seconds for forecast. Total elapsed was 96.818 seconds, peak RSS 796,124 KiB. The executable placed 2,299 jobs with 571 named people and recorded 741 blocked. The forecast placed 2,941 conditionally and recorded 99 blocked. Each covered all released jobs with zero violations and zero required skips. This diagnostic used the optional Rust start sweep, Python crew allocation and independent FINAL. It excluded publication and display.

At full per-aircraft density the [Python](1/python.md) and [opt-in Rust](1/native.md) CLI benchmarks agreed on the one-aircraft cut, decision digests, delivery records, objectives and independent check counts. Both saw 4,688 jobs, including 188 written repairs. They scheduled 442 executable jobs and reported 4,246 blocked, with 4,688 conditional in forecast. Both passed FINAL. Rust executed 1,226 and 11,752 start sweeps. Neither used framed dictionaries at this size. Elapsed times were 74.229 and 139.568 seconds respectively on a shared host with uneven concurrent load. The acquisition step also changed substantially. Each is one observation. Use the [fixed-clock parity comparison](../native/dispatch.jsonl) for byte-level equivalence without elapsed-time changes. These development runs record the parent revision, dirty status and source hashes.

A [separate shift lookup trial](seek.log) compared 12,000 release bounds across 50 lines on 120-day calendars. Median CPU fell from 110.830 to 74.849 ms, using a prefix maximum and binary search to skip shifts already closed. It matched the same shifts, work segments and failures as the linear reference. The probe used a trivial booking callback. [Shared crew search](../free_geometry/README.md) was measured independently.

## Reproduce

Use the project Python environment with the optional prebuilt [protocol 3 wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) installed for native calls. Each CLI benchmark starts a child with a restricted environment. With the wheel absent a native request records Python fallback. No command below publishes a plan.

```bash
PYTHONPATH=. python -B evidence/30/staggered/inventory.py
PYTHONPATH=. python -B evidence/30/staggered/seek.py
PYTHONPATH=. python -B evidence/30/staggered/solve.py
python -m focus.cli benchmark --suite staggered --sizes 1 --engine both --solver off --max-moves 0 --out /tmp/staggered-1
python -m focus.cli benchmark --suite staggered --sizes 50 --engine python --solver off --max-moves 0 --out /tmp/staggered-50
```

The full staggered 50-aircraft cut still needs end-to-end timing through authorized display. The planning clock and scoring rules are unchanged. No calendar lookahead filter is applied to production rows.
