# Synthetic fleet scheduling benchmarks

**Stage 15 • December 13, 2026 • A70 template runs and A96 search timing**

For 50 aircraft the scheduler accounted for all 700 jobs and assigned 997 executable work segments to 103 named roster members. It found delivery times for 40 aircraft. The other 10 have explicit constraints that prevent a complete executable delivery schedule. All 11 required stage 15 checks had positive coverage counts, with zero violations and zero required skips in every run.

The first 50-aircraft process took **9.951 seconds** for acquisition, replay and both plans. The repeat took **10.083 seconds** in another fresh process. The snapshot ID, job and delivery counts, per-line results, validation counts, objective comparisons and decision digests matched. Each worker created its own empty filesystem store. Operating-system file caches were uncontrolled.

## What the timings cover

Each worker used generated input documents, the ordinary fixture reader, capture journal, admission and snapshot store. The worker removed its input directory, rebuilt the snapshot from sealed source bytes and compared the full payload, projection manifest and stored rows. Both purposes used that same rebuilt snapshot. The table gives milliseconds. Each planning column includes engine initialization, full-fleet decoding, candidate assembly and independent FINAL validation. Total starts before fixture generation and ends after both plans and benchmark checks. It includes store cleanup. Metadata collection, interpreter startup and JSON report writing are outside this timer.

| Aircraft and receipt | Jobs | Phases | Acquisition and replay | Executable | Forecast | Total | Peak RSS, KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| [50](benchmark_50.json) | 700 | 1587 | 6112 | 1695 | 2114 | 9951 | 174032 |
| [50 repeat](../repeat/benchmark_50.json) | 700 | 1587 | 6134 | 1835 | 2082 | 10083 | 174208 |
| [51](benchmark_51.json) | 714 | 1618 | 5885 | 1712 | 2032 | 9659 | 175940 |
| [100](benchmark_100.json) | 1400 | 3177 | 10204 | 4613 | 5303 | 20171 | 285528 |
| [150](benchmark_150.json) | 2100 | 4767 | 15354 | 8517 | 8954 | 32901 | 416216 |
| [300](benchmark_300.json) | 4200 | 9537 | 29319 | 27820 | 30813 | 88099 | 660800 |

A template aircraft has 14 operations. These measurements cover the Python scheduler at this workload. The production-shaped test with hundreds of thousands of jobs, network query and landing times, SQL publication, readback, signing, acceptance, shift recovery and an authorized display require separate evidence. This benchmark alone cannot establish the 15-minute end-to-end target or live readiness.

## Coverage and search time

Each aircraft appears in both purposes with one disposition per job. The executable and forecast columns count assignment segments and projected deliveries for the respective plans. Forecast deliveries depend on stated conditions. Unresolved aircraft retain unknown cost and completion. First pass and FINAL checks are already included in the timings above.

| Aircraft | Exec segments | Forecast segments | Exec deliveries | Forecast deliveries | Exec first pass, ms | Forecast first pass, ms | Exec FINAL, ms | Forecast FINAL, ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 50 | 997 | 1090 | 40 | 46 | 1307 | 1675 | 95 | 115 |
| 50 repeat | 997 | 1090 | 40 | 46 | 1376 | 1625 | 129 | 111 |
| 51 | 1025 | 1114 | 41 | 47 | 1308 | 1582 | 99 | 110 |
| 100 | 2047 | 2192 | 81 | 94 | 3777 | 4382 | 215 | 221 |
| 150 | 3095 | 3357 | 122 | 142 | 7133 | 7389 | 361 | 335 |
| 300 | 6220 | 6720 | 244 | 286 | 25078 | 27576 | 666 | 742 |

The neutral seed and economic redispatch each passed through the validator. The configured 30-second budget per purpose targets 15 seconds for the first pass. Only the 300-aircraft runs exceeded 15 seconds on the first pass. Both raised `FIRST_PASS_OVER_BUDGET` and retained full validation. This deterministic benchmark used a zero neighborhood move bound, the normal repair limit of 20 and the optional solver switched off. All runs stopped at `MOVE_LIMIT`. Each receipt shows under one millisecond of search. This bounded heuristic provides no optimality guarantee.

The 51-aircraft A70 gate had 714 inventory checks and one lineage check per purpose. In V1 through V9 order, executable counts were 1025, 1732, 777, 1025, 1025, 1880, 329, 512, 40. Forecast counts were 1114, 1732, 839, 1114, 1114, 2083, 342, 512, 82. The V6 person-duty check ran. Its tool-overlap subcheck was vacuous because this template has no tool-demand feed. The files give the full coverage objects for each run.

## Why delivery remains unknown

The synthetic cutoff is 05:40 Eastern on October 26, 2026, twenty minutes before shift start. Attendance rows arrive after the cut. Four production teams share mechanics across lines and QA is a single shared team per shift. The 50-aircraft input supplies eight mechanics per production team and four inspectors per shift. Activation limits permit six and three, respectively. Only two mechanics per team hold the rare three-certificate bundle. The executable plan includes 568 travel duties, 16 in-process inspections and 128 final inspections.

The 50-aircraft executable plan schedules 600 jobs and blocks 100. One line is on hold and another lacks flow standards, accounting for 28 blocked jobs. Two jobs lack a part release date, two lack a confirmed receipt and five need forecast-only support. The remaining 63 are blocked by their dependencies. The forecast permits dated conditional part releases and uses four virtual TST workers, giving 644 conditional jobs and 56 blocked jobs. The four aircraft remaining unresolved in forecast are the held line, the line missing standards and the two with undated shortages.

## Late cost and replay

The 50-aircraft register has 40 exact customer and minor-model matches. The nine QR10 and one TK10 lines use D-36, the unweighted mean of 11 active 787-10 operator prices, **70,874,150 / 11 cents per day**. These assumed prices cannot establish contractual liability. Economic redispatch reduced the known part of executable late cost from $842,017.45 to $204,160.71 with the same 10 unknown lines. This comparison is between two candidate plans on the synthetic cut.

The only late known delivery in that executable plan was line 1303, Turkish Airlines 787-9. CS744 unload on October 26 leaves October 27 and 28 as full grace days. The synthetic late charge starts at midnight Eastern on October 29. J14 first becomes available at 00:30 EDT on November 1. Its line finishes at 01:55 EST after the repeated hour. The elapsed 4,495 late minutes at 6,540,410 cents per day give 2,939,914,295 / 144 cents. The evidence check independently recomputed the local deadlines and exact minute charges for every resolved delivery in all six receipts.

| 50-aircraft purpose | Decision SHA-256 in both runs |
|---|---|
| Executable | `c01c784a67847ebcced170d959f3342cfdb63b6af91500571163825258da610c` |
| Forecast | `a07468727ff6d6f311aa3d57eefec21d67c7c93a5460cb243704309b94ddb603` |

## Reproduce the capture

The runner had a four-vCPU quota, 16 GiB memory limit, AMD EPYC 9V74 host and CPython 3.12.14 on Linux. Each file records package versions, lock hash, base commit, worktree state, source fingerprint, policy and seed. Runs used seed 2601027 with the `rebuild-v1` policy. All six receipts share base commit `ac7003de9c9a1de937fe5eef388e02d04f305cf2` with pending changes and the same Python source SHA-256 `4732cdfc14e160b7f3c1b9c112632c2c5d2011acb80ce8769935d48a0b925e79`.

From the application root with its virtual environment active, run the following commands. Use a fresh output directory for any receipts that must be retained separately.

```bash
export FOCUS_ROLE=app
python -m focus.cli benchmark --suite template --sizes 51,100,150,300 --solver off --out evidence/15/benchmark
python -m focus.cli benchmark --suite template --sizes 50 --solver off --out evidence/15/benchmark
python -m focus.cli benchmark --suite template --sizes 50 --solver off --out evidence/15/repeat
FOCUS_BENCHMARK=1 python -m pytest -q tests/integration/test_scale.py
```

The opt-in integration suite passed all 25 cases. It checks roster capacity and scarce qualifications, D-36 pricing, released, conditional and unknown parts, the fall-back calendar, complete dependency and inspection inventories, CLI authorization, coverage, pricing and budget warnings.
