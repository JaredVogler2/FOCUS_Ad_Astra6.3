# D-38 synthetic scheduling profile

This experiment used the Stage 16 worktree in progress on base `0fa705e45f74041afc84e1b64a0c965a83bd1c58` with Python 3.12.14 on Linux. The base commit alone does not identify the uncommitted code. [The run record](profile-run.txt) contains the snapshot ID, policy hash, decision digest and validation receipt.

**One aircraft** had 4,500 baseline jobs and 3,000 open rework jobs on the interwoven network. The executable schedule contained 2,146 scheduled jobs, 5,354 deferred jobs, 2,687 assignments and 4,017 duties. Of the deferrals, 3,371 followed unplaced predecessors, 1,971 had no feasible placement and 12 had no eligible shift. Completion and late cost were unknown. All 11 required checks ran with zero violations and zero required skips. The fixture had no tool demands, so tool overlap had no cases. This exercise excludes publication, display, live feeds and the 50-aircraft end-to-end time target.

## Time and decision checks

[Comparison output](comparison.txt) records five sequential runs on the same admitted snapshot. Each used a fresh engine context, neutral seed and economic redispatch, with optional moves, repairs and the external solver disabled. The additional caches existed only in this experiment. Each case shared up to 65,536 entries across its two passes.

| Case | Reused computations | Both decoder passes (s) | Solve including validation (s) |
| --- | --- | ---: | ---: |
| 0 | Unmodified | 17.3843 | 22.9930 |
| 1 | Qualification intervals | 14.4370 | 21.1625 |
| 2 | Case 1 plus last feasible shift fit | 10.6994 | 18.2477 |
| 3 | Case 2 plus free ranges for unchanged person and shift duties | 7.0550 | 13.8368 |
| 0 | Unmodified repeat | 16.7033 | 22.8648 |

Case 3 took 59% less decoder time and 40% less solve time than the mean of the two unmodified runs. These are indicative wall times on shared hardware with one observation per variant. Solve includes the experimental pass hashes and excludes context initialization. Loading once took another 38.95 seconds, including 0.52 for fixture preparation, 22.70 for acquisition and admission, and 15.73 for reconstruction and verification. The reported RSS is the process high-water mark across trials.

Both per-pass fingerprints, attempt counts, the selected decision digest and validator counts matched in every case. Fingerprints include placements, deferrals, duties, waits, milestones, satisfied phases and commitment outcomes. This establishes parity for this input only. Before adopting a cache, test invalidation across snapshots, shift and certificate changes, carry-in, rollback and shared resources. Keep full ledger checks at booking.

A [separate cProfile run](profile.txt) measured 29.68 seconds with profiling overhead on the neutral decoder. It called qualification interval construction 563,702 times (9.49 s cumulative), free-range generation 403,825 times (6.28 s), last-fit search 90,415 times (5.21 s) and ledger planning 31,436 times (1.11 s). These times overlap. Repeated availability searches deserve attention alongside acquisition and replay.

## Fifty-aircraft sizing assumptions

[Capacity calculation](capacity.txt) uses the 50-aircraft fixture's small job sample of 12 baseline and four rework jobs per aircraft to inspect the shared calendars, roster, crew rules and duration history. It then applies the 100% open scenario algebraically.

* All 150,000 rework jobs draw two mechanics simultaneously from PROD-B. The rounded 75th percentile is 52 elapsed minutes in both model cohorts and the pooled sample. This implies **15,600,000 person-minutes** for rework alone.
* Each shift has eight rostered PROD-B mechanics. The configured 85% activation fraction permits six. There is no approved overtime. Counting each eligible physical shift once across all lines gives 36 × 430 + 20 × 340 = 22,280 regular minutes per seat. Six seats supply at most **133,680 person-minutes**, before cutoff losses, baseline work, qualifications, travel or waits.
* Demand is **116.70 times** this upper bound. The synthetic roster creates a severe overload. This ratio says nothing about real staffing. A through-delivery trial needs representative rosters, open work, duration history and calendar coverage.

The measured raw snapshot was 113,549,466 bytes for one aircraft. Multiplying by 50 gives an illustrative 5.68 GB, above the 512 MiB raw limit. Shared data and network structure prevent a reliable linear projection. [The earlier 375,000-task test](../../15/volume/REPORT.md) measured inventory and network construction with 920,494 hard links for D-38. It did not time a full fleet solve.

## Reproduce

From `focus-app` in the application virtual environment, run each script in a separate process with assertions enabled. The comparison patches functions temporarily within that process. The scripts use synthetic sources and temporary storage. The recorded profile was exported as text from an intermediate profiler file. The script prints equivalent statistics directly.

```sh
python -m evidence.16.profiling.capacity
python -m evidence.16.profiling.profile_decoder
python -m evidence.16.profiling.compare
```

Comparison output lists wall and process CPU seconds, then attempts and fingerprint for each decode. The solve row lists wall and CPU seconds, decision digest, counts of jobs, assignments and duties, validator status, required skips, violations, peak RSS in KiB and cache statistics. The expected digest is pinned to detect decision changes.
