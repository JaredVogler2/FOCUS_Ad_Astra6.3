# Opening an accepted schedule for 50 aircraft

The lead saw all 44 assignments after **1.424 seconds** from opening the dashboard. The manager saw the 50-aircraft table after **3.241 seconds**. The two views were verified at **296.420 seconds** and **453.339 seconds** from the cut. This was one local synthetic run with 11,588 released jobs. The [full-density source](../storage_sql/CAPACITY.md) had 204,675. The [quarter-history trial](../browser_overlap/README.md) measures performance analysis separately.

[Receipt and SQL readback](receipt.json) · [Browser observer](compare.py) · [Audit](test_navigation.py) · [Earlier run](../stage_sql/README.md)

## Where the time went

| Signed-in view | Context request | Data request | Navigation through drawable rows | Entire browser worker | Verified from cut |
| --- | ---: | ---: | ---: | ---: | ---: |
| Team lead | 0.341 s | 0.562 s | 1.424 s | 5.825 s | 296.420 s |
| Manager | 0.632 s | 0.906 s | 3.241 s | 8.626 s | 453.339 s |

The worker timer includes creating the reader process, checking its role, launching Chromium, signing in, opening the page, checking the results and closing the browser. Navigation time starts with the signed-in page request and ends one animation frame after the first row is drawable and the expected number of rows is present. The lead received 72,318 decoded API bytes and the manager received 66,423. The context and data calls are included in navigation time. The worker timers include additional access probes. Each display uses a new browser and app. One sample per view gives no percentile estimate.

| Completed operation | Cumulative seconds |
| --- | ---: |
| SQL acquisition and admission | 109.125 |
| Executable scheduling and validation | 185.315 |
| Executable staged and read back | 248.731 |
| Signed and projected for dispatch | 272.958 |
| Independent dispatch checks | 291.212 |
| Forecast scheduling and validation | 375.030 |
| Forecast staged and read back | 409.081 |
| Signed, projected and audited | 445.065 |

The app verified all six projection tables in manifest order, retaining only the selected team and shift. After dispatch recording, it checked the validation receipt and repair record for each assignment in separate transactions, reusing the idle connection. Dispatch verification took 18.251 s. The [earlier paired-stager run](../stage_sql/README.md) took 24.914 s. Host contention varied and several changes were active together. The comparison cannot isolate each change.

## What the users could rely on

* The executable plan placed 8,385 jobs. Its 3,203 holds remained visible. The lead had eight named people, 22 ready assignments, 22 blocked assignments and zero unchecked. The board matched the stored crew, job, line, rank, time, state and reasons. Anonymous access and another team's request were denied. The lead could not view forecast costs.
* The delivery forecast placed all 11,588 released jobs with 824 named workers and no virtual seats. There were 1,646 synthetic shortage records with delivery dates. The two purposes passed eight independent validation checks across candidates, serialized and detached artifacts, and SQL readback with zero violations and zero required skips. No incoming commitments were present. The accepted executable kept 93 frozen goals and 3,185 goal units.
* The [independent calculation](../repeat_sql/audit.py) checks customer, operator, minor model, rate, planned CS744 unload and the two full local grace days for every aircraft. It reconciles 28 conditional late finishes, 142,112 late minutes and $6,774,996.32 in modeled exposure. The rates are synthetic assumptions. A forecast finish remains conditional until supported by evidence.
* The SQL lease uses the actual date. The modeled cut was October 26 at 09:40 UTC with shift start at 10:00 UTC. The receipt records the clock mismatch. Elapsed times use one monotonic clock from the earlier of the cut and first pull, including both authenticated checks. Disposable installation and source fixture creation precede the cut. Production traffic, full-volume recovery and the workplace network are outside this demonstration.

## Reproduce

Use Linux, Docker, Chromium, the locked Python verification dependencies and the [Rust protocol 3 wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction). Choose an empty output path and leave loopback port 16393 free. From the application directory run

```bash
PYTHONHASHSEED=42 bash evidence/30/board_time/run.sh /tmp/focus-board-clock
python -m pytest -q evidence/30/board_time tests/unit/test_benchmark_board_stream.py
```

The runner removes its temporary SQL instance on exit. The tests verify the archived receipt, current driver hashes, prior schedule decisions, eligibility checks, frozen totals and economics. Replays generate new scope identifiers and timestamps.
