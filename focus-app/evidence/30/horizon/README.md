# What a 14- or 21-day limit leaves out

**Keep the through-delivery forecast for all released jobs.** In a synthetic test on 50 aircraft, limiting new phase starts to 21 days cut the measured scheduling and validation time by 16.7% but left 36 aircraft without a projected finish. A 14-day limit left 41 without a finish and changed 75 forecast phases in the first three local dates. Both limits preserved the first shift in this sample. A short display window can still show the near-term work from a complete plan.

Two separate studies use the same October 26, 2026 cut at 05:40 in America/New_York. The first counts released work at full density. The second actually reschedules a smaller workload. Neither changes the application or publishes a plan.

## Full-density release census

[release.py](release.py) streams the job and control-station rows from the dated fixture, reconciles all 200 aircraft/position pairs with the [original full forecast](../dated/50/native.json) and runs the [receipt and price audit](../dated/audit.py). The source exposes **214,697 released jobs** out of 375,000 possible lifetime jobs. The remaining 36,000 baseline jobs have yet to release under the 30-day lead assumption, and 124,303 rework jobs have yet to be written.

The [census](release.json) includes 65,069 jobs at stations loaded before October 26 and 7,878 loading that day. Each horizon includes prior loads and local dates starting October 26 up to, but excluding, midnight after the last date shown. This accounts for the November clock change. A load date alone establishes no part, dependency or crew readiness.

| Local dates | Last date | Released baseline | Rework | Included jobs | Excluded jobs | Lines included | Positions with work¹ | Lines split |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 7 | Nov 1 | 73,125 | 25,697 | 98,822 | 115,875 | 25 | 65 | 17 |
| 14 | Nov 8 | 105,750 | 25,697 | 131,447 | 83,250 | 32 | 94 | 17 |
| 21 | Nov 15 | 138,375 | 25,697 | 164,072 | 50,625 | 39 | 123 | 17 |
| 28 | Nov 22 | 171,000 | 25,697 | 196,697 | 18,000 | 47 | 152 | 13 |
| All released | Open | 189,000 | 25,697 | 214,697 | 0 | 50 | 168 | 0 |

¹ Each aircraft/position pair counts once. A split line has released work on both sides of the boundary. The 14-day limit leaves out 18 entire lines and the 21-day limit leaves out 11.

The following figures use the **same original forecast** of all 50 conditional finishes. Due means midnight after the two full local calendar days following CS744 unload. Each row includes two aircraft due exactly at the boundary. No aircraft finished exactly at either boundary.

| Boundary | Finished before | Due by boundary | Due by then but finishing later | All penalties on later finishes | Penalties accruing after boundary |
| --- | ---: | ---: | ---: | ---: | ---: |
| Nov 9, 00:00 | 4 | 11 | 7 | $11,540,485.88 | $10,821,611.56 |
| Nov 16, 00:00 | 12 | 18 | 7 | $9,807,385.08 | $8,694,055.50 |

The final column counts only minutes from the later of the due instant and the boundary to completion, floored at zero. Each minute costs the exact daily customer/operator and minor-model rate divided by 1,440. Ten rates use the same-model mean. The full forecast has 33 late aircraft, 264,590 late minutes and $12,533,252.70 in simulated penalties. Only displayed totals round to cents. These figures show how much forecast exposure lies beyond a boundary. They cannot measure savings from a different schedule.

## Paired scheduling trial

[compare.py](compare.py) admitted and rebuilt the [reduced dated fixture](../dated/reduced.py) once. It retained all 3,040 released jobs, 10,895 dependency edges and the 90-day calendar. Each aircraft has a potential 64 baseline and 40 rework jobs before release filtering. The test limits new working phase starts using the same local boundaries. A phase may finish later. Release milestones and the valuation calendar remain intact. The solver, improvement moves and repairs were disabled. Rust performed candidate start searches and Python handled crew choice, booking and validation.

The [original measurements](paired.json) ran each purpose in the order full, 14, 21, 21, 14, full. Seconds below average the two measurements per case from context construction through final validation. The sum adds the two unrounded means.

| Limit | Executable seconds | Forecast seconds | Sum | Reduction | Executable scheduled / deferred | Forecast conditional / deferred | Forecast finishes known |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Full | 9.060 | 11.268 | 20.329 | — | 2,299 / 0 | 3,040 / 0 | 50 |
| 14 days | 6.940 | 7.658 | 14.598 | 28.2% | 1,476 / 823 | 1,828 / 1,212 | 9 |
| 21 days | 7.572 | 9.366 | 16.938 | 16.7% | 1,806 / 493 | 2,268 / 772 | 14 |

All executable cases held the other 741 jobs for parts or predecessors. The conditional forecast used complete synthetic eTRAC dates. The 14-day forecast had two phases crossing the cutoff and one job started but unfinished. Missing finishes leave the cost unknown even when a rate exists. Comparing the reduced forecasts' partial subtotals to the full $4,614,845.50 would falsely suggest savings.

| Purpose | Limit | Phases starting within window | Changed | Crew changed | Timing changed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Executable | 14 | 1,804 | 20 | 16 | 10 |
| Executable | 21 | 2,210 | 8 | 8 | 7 |
| Forecast | 14 | 2,229 | 144 | 90 | 113 |
| Forecast | 21 | 2,758 | 8 | 8 | 7 |

Each comparison uses the full plan for that purpose through the same cutoff. In-window phase IDs matched. A change can affect crew and timing together. The first shift matched for all 710 executable and 724 forecast phases. Through the first three dates, the 14-day forecast moved two phases outside that interval and changed 75 shared phases, including 27 crew changes. The other trials matched through those three dates.

All 12 plans passed final validation with zero violations and zero required skips, including inventory checks on deferred jobs. There was no incumbent to protect on this first cut. Repeats matched on decision and assignment hashes. Both full decisions matched the [separate reduced control](../dated/reduced.json). Validating a partial schedule permits an explicit deferral. Only the full forecast covered all released work through delivery.

The common fixture write, admission and replay took 54.036 seconds separately. Peak process memory was 779 MiB. This trial measures two repetitions per case on a four-vCPU, 16 GiB host. It omits SQL retrieval, publication, recovery and display. It provides no full-density runtime estimate, proof of optimality, production verification or 15-minute end-to-end result.

## CS722 and shorter windows

**A matching first shift gives little assurance about delivery.** In all five [CS722 scenarios](CS722.md), both limits preserved each plan's first-shift starts, crews, timing, shifts and pools. Each full forecast priced 50 aircraft. The 14-day forecast priced only seven and deferred 1,215 orders. The 21-day forecast priced 14 and deferred 766. A missing finish leaves its penalty unknown.

The [comparison](windows.py) uses a separate control for each scenario and purpose. It asks what changes when the scheduler must stop starting new phases. The [CS722 sensitivity study](CS722.md) asks what changes when the inputs change. For example, 60 extra repairs changed the crews of 275 shared first-shift forecast phases relative to the original control. With those same 60 repairs present on both sides, limiting starts to 14 days preserved the first shift.

| Scenario | First-shift phases, executable / forecast | 14-day forecast, shared starts changed in first three dates | Starts moved out / in over those dates | Shared starts changed across 14 days | Shared starts changed across 21 days |
| --- | ---: | ---: | ---: | ---: | ---: |
| Control | 604 / 640 | 22 | 0 / 0 | 86 | 64 |
| 60 extra repairs | 651 / 676 | 8 | 10 / 1 | 127 | 64 |
| Late kit | 604 / 640 | 22 | 0 / 0 | 82 | 64 |
| Longer standards | 604 / 626 | 41 | 1 / 0 | 110 | 63 |
| Combined | 650 / 678 | 9 | 1 / 2 | 103 | 63 |

Each row compares the limited plan with the complete plan for that row. Each 14-day forecast also brought one additional start into that window. The 21-day limit preserved the first three dates in every scenario. New starts stop at local midnight on November 9 or 16. The three-date comparison ends at midnight on October 29. Release milestones are excluded. An operation crossing a boundary counts where it starts.

All 15 executable plans kept 690 jobs on hold for parts or predecessors. The 14- and 21-day limits deferred another 863 and 523 jobs respectively. Neither limit changed executable starts in the first three dates. Within the overall window, the 14-day limit changed 17 or 18 shared executable phases, and the 21-day limit changed eight.

The [30 validated plans](windows.json) used 2,897 or 2,957 released jobs on 50 aircraft. All five complete forecast decisions match the earlier [CS722 receipts](cs722.json). Each run accounted for all jobs with zero violations and zero skipped required checks. The trial used the Rust start search and a fresh context per plan with no incumbent, optional solver or improvement moves. The estimates cover one synthetic cut. The [six-shift study](SHIFTS.md) separately exercises commitments and new information.

The archive records clean app revision `e7e6381`. Three processes ran different scenarios on a shared worker. Each ran the full plan followed by the 14- and 21-day limits, forecast first. Repeating all 30 plans with the scenario order reversed within the two paired processes reproduced every decision and assignment digest, check count and phase difference. The process peak can include earlier scenarios. Use these measurements to check decisions and coverage. Timing comparisons are sensitive to run order and host load. There was no SQL publication or display.

With the optional Rust wheel installed, run `PYTHONHASHSEED=42 python -m evidence.30.horizon.windows > /tmp/cs722-windows.json` from `focus-app` for a fresh comparison. The driver checks the app source hash, lock hash, snapshots, decisions, assignment hashes, checks and phase differences against the archive. Timings, process memory, host details, Git revision and time-dependent validation IDs may differ. Run `python -m pytest -q evidence/30/horizon/test_windows.py` to check the saved results alone.

## Reproduce and check

Run from `focus-app` in a checkout containing these receipts. The [tests](test_comparison.py) compare archived results to their controls and regenerate the [census](test_release.py) from the source rows. This quick check uses the project's Python verification environment without running the scheduler.

```sh
python -m pytest -q evidence/30/horizon
```

For the paired trial, use Linux, CPython 3.12 (measured with 3.12.14), Cargo and Rust 1.88 or later. The commands below use the measured commit in a separate clean worktree. Package installation needs access to the locked dependencies or their caches. Keep generated files outside the worktree so provenance records a clean revision.

```sh
set -eu
app=$(pwd)
trial=$(mktemp -d)
git worktree add --detach "$trial/source" 9de3a08920ef4d286031bd5b0225b882ea76ac77
cd "$trial/source/focus-app"
python3.12 -m venv "$trial/venv"
. "$trial/venv/bin/activate"
python -m pip install -r requirements.lock maturin==1.9.6
cargo fetch --locked --manifest-path native/Cargo.toml
maturin build --manifest-path native/Cargo.toml --offline --locked --release -o "$trial/wheels"
python -m pip install --no-deps "$trial"/wheels/focus_native-*.whl
python -c 'import focus_native as n; assert n.PROTOCOL == 3 and callable(n.candidate_starts)'
test -z "$(git status --porcelain)"
python -m evidence.30.horizon.release > "$trial/release.json"
python -m evidence.30.horizon.compare > "$trial/paired.json"
cd "$app"
cmp evidence/30/horizon/release.json "$trial/release.json"
python -m evidence.30.horizon.test_comparison "$trial/paired.json"
python -m pytest -q evidence/30/horizon
```

The replay comparison checks the measured revision, source hash, clean-tree flag, snapshot, policy, inventory, both purposes, assignments, decisions, checks and differences. Hardware, timings, peak memory and per-run validation IDs can vary. The JSON retains the original measurements. The commands leave the temporary worktree and output files available under `$trial` for inspection.
