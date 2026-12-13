# Fleet scale and performance engineering

**In progress · Synthetic data only · December 13, 2026**

The goal is 50 aircraft with 325,000–375,000 jobs, from the earlier of first pull and cut to a verified, authorized display in 900 seconds. The scheduler starts once, 20 minutes before the shift. Preserve approved work, clock boundaries, unknown delivery outcomes, shared resources, qualifications and all independent checks.

## Workloads

| Workload | What it checks |
| --- | --- |
| [Earlier 50-aircraft publication](../26/fleet/README.md) | 5,000 jobs across 50 aircraft. Shared resources, role separation, validation, pricing, publication, recovery and browser reads. |
| Template | 51 aircraft with 14 jobs each. Used for repeatability, timeout and coverage tests. |
| [Full-density source](../../focus/data/fullscale_fixture.py) | 4,500 baseline jobs and 3,000 line-specific rework jobs per aircraft, 30% of rework open. The 50-aircraft source has 375,000 jobs, of which 270,000 are open. |
| Production-shaped SQL | The same dense profile with fresh SQL queries, a separate process and principal for each role, both plan purposes, independent checks and a restricted browser. Each size uses a new disposable SQL Server. |

The default owner profile uses four workdays per position, synthetic station codes 700, 9901, 9902 and 9903, then CS744. Interwoven baseline networks are templates instantiated separately for each line. Rework keys are specific to a line. The 22,000-link reference profile is a separate experiment. Source data simulates clustered late kits and some individual shortages. Of the 50 aircraft, ten have no direct parts delay in this workload. The roster is sized against synthetic demand. A fixed-size control is available for overload tests. These assumptions need verification against the plant roster and production mix.

## One aircraft at full density

These [three SQL receipts](pipeline-1/1/python.json) cover 7,500 jobs and 23,846 dependencies. A 4-vCPU, 16 GiB host ran the Python reference implementation and local SQL Server. The trial used a synthetic shift clock anchored to elapsed time. Each sample starts at the earlier of first pull or cut. The final column includes both plan purposes and first observation in authorized Chromium. Executable finalization occurred earlier.

| Sample | Acquisition and admission | Executable finalized | Manager display |
| --- | ---: | ---: | ---: |
| Cold | 58.988 s | 144.944 s | 279.993 s |
| Interrupted and recovered | 55.587 s | 142.097 s | 276.926 s |
| Repeat | 52.969 s | 135.919 s | 279.831 s |

Of 5,400 open jobs, 974 were planned, 1,165 lacked parts and 3,261 had a predecessor that could not execute. The other 2,100 jobs were complete at cut. The forecast contained 5,400 conditional jobs. Both decision fingerprints repeated exactly. Both independent validations found zero violations and zero required skips in each sample. A same-key retry after recovery left committed results unchanged. Peak scheduler RSS was 488 MiB. The source process reached 703 MiB and the stager reached 669 MiB.

Limitations matter for interpreting these measurements.

- With zero improvement moves, each executable sample reported `NO_COST_STEERING`. The recovered forecast also reported `FIRST_PASS_OVER_BUDGET`. No economic optimality claim follows.
- Every internal shift window flagged `ACQUISITION_CLOCK_MISMATCH`. The benchmark measured its own first pull and displayed results separately. The internal overhead calculation is unavailable in these samples. The recorded first-pull time is later than the cut for every run.
- This development run records parent `7cc17b4` with local changes. The [original report](pipeline-1/1/python.md) and raw receipt are preserved. The fingerprint of the measured Python application is `d93989c24b4813cbc93fc24d7022a96e01889209ff8b7034bf7d714a059476b3`.
- This establishes a one-aircraft reference. It cannot establish scaling across 50 aircraft or readiness for production.

## What to measure

- [Exact scheduling optimizations](exact/README.md) compare the same job set before and after the change, including the decision fingerprint.
- [Projection checks](projection/README.md) compare SQL input values and independently recomputed hashes. The offline times exclude network and server work.
- [Benchmark CLI](../../focus/simulation/benchmark.py) records commit, environment, policy, experiment, fleet counts, resources, timed stages and validation. A failed run writes a separate failure record. Partial timings cannot establish successful scheduling.
- [Search budget study](../../tools/search_budget_study.py) compares exact controllable costs. Changing the shipped search budget remains an owner decision under DEC-34.
- [Regression checks](../../focus/simulation/benchmark_receipts.py) require matching workload, environment and policy to compare timings. A repeatable decision change is an error. No new baseline is approved by this experiment.

## Reproduce

Use the [local verification environment](../../README.md#install-from-this-directory). The SQL check requires a loopback disposable SQL Server 2022 instance and local headless Chromium. The source replica is seeded before the trial clock starts. The clock includes producer checks and the actual pull into the application. Database setup and synthetic source generation are reported separately. The executable finalize time and first authorized browser observation are different measurements.

```sh
python -m focus.cli benchmark --suite template --sizes 51 --engine python --solver both --max-moves 1 --out /tmp/template-51
python -m focus.cli benchmark --suite production --sizes 1 --engine python --max-moves 0 --out /tmp/dense-one
(
    source tools/disposable_sql.sh
    bash tools/verify_sql_server.sh
    export FOCUS_CONTRACT_SQL=1
    python -m focus.cli benchmark --suite pipeline --sizes 1 --max-moves 0 --out /tmp/sql-one
)
```

These limited search settings isolate the cost of computing a feasible plan, verifying it and publishing it. They leave economic optimization quality and the final production budget open. The Python engine is the reference. The optional native engine has no installed implementation here. The CLI records fallback explicitly. The optional order proposer requires OR-Tools. A missing solver is recorded and cannot alter the baseline.

## Remaining

Measure the full global path, finalization, readback, signed publication, authorized display and retry at 50 dense aircraft. Quantify CPU and memory by role. Complete the larger templates, simulator, score calibration and policy experiments. Real rosters, plant calendars, producer contracts, access controls, company network latency and deployment are unverified.
