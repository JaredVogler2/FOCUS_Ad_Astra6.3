# Scheduling across the entire work inventory

**Stage 15 · synthetic evidence · December 13, 2026**

The Python scheduler uses one ledger across aircraft, in-progress work, constraints, work and inspection crews. It compares a neutral plan with economic redispatch, attempts bounded repair and searches for improvements. Each path must pass validation before its result can compete. The comparator protects defended work and known finishes before considering exact controllable cents. Candidate creation has no publication authority. The executable and conditional forecast run separately.

## Workload matters

| Trial | Inventory | What ran | Observed |
|---|---:|---|---|
| [Network at production volume](volume/REPORT.md) | 50 × 7,500 | Census, precedence and line-specific repair links | 920,494 same-line links in 29.050 s. The separate stress profile checked 1,250,000 in 29.983 s |
| [Single aircraft](volume/line-aircraft-1-open.json) | 1 × 7,500 | Capture through executable candidate validation | 63.069 s with all 7,500 open |
| [Four positions](positions/README.md) | 50 × 16 | Capture through executable candidate validation twice | Same 786 scheduled, 14 blocked and 1,384 assignments |
| [Worker](worker-50.json) and [repeat](repeat/worker-50.json) | 50 × 14 | Executable CLI, bounded search, candidate storage and detached checks | 14.389 and 15.263 s with matching decision digest |
| [Size sweep](benchmark/REPORT.md) | 50–300 × 14 | Acquisition, replay and both first passes | 9.951 s at 50 and 88.099 s at 300 |

Only the first row covers all 375,000 jobs simultaneously. The network test does not assign crews. The full 900-second cycle includes real source access, persisted validation, acceptance, publication, recovery and authorized display. These timings cannot establish that result.

The 50 × 14 worker used 103 synthetic people and 1,837 duties for 997 assignment segments. It placed 600 jobs and recorded 100 blockers. Both runs priced all 50 aircraft, with ten estimated rates. With the same ten unknown finishes, known controllable exposure fell from $842,017.45 to $204,160.71 in the synthetic comparison. The separate forecast resolved 46 conditional finishes. See the size sweep for costs, the repeated hour, exact digests and per-stage timings.

## Six-aircraft candidate receipts

The [executable](executable.json) and [forecast](forecast.json) include the complete keys, weights, paths, per-line criticality, objective and coverage. Each run stopped at MOVE_LIMIT after 400 neighborhood moves and validated 402 candidate paths. The optional solver was disabled. No delay-repair candidate was available on this cut. No global optimum is claimed.

| Measured component | Executable | Forecast |
|---|---:|---:|
| Load, ms | 354 | 413 |
| Neutral seed, ms | 27 | 21 |
| Economic redispatch, ms | 11 | 14 |
| First pass, ms | 38 | 36 |
| Search, ms | 4,819 | 6,351 |
| Search share | 99.22% | 99.44% |
| Accepted neighborhood moves | 2 | 4 |
| Assembly and FINAL, ms | 5 + 2 | 6 + 3 |
| Store and verify, ms | 297 | 548 |
| Total worker, ms | 5,524 | 7,366 |
| Travel and wait, minutes | 45 → 30 | 60 → 45 |
| Unplaced phases | 14 → 14 | 2 → 2 |
| Unknown finishes | 1305, 1306 | 1306 |

The seed and selected plan both had zero defended assignments, overtime and continuity breaks. Cost steering was partial in both. Known controllable and accrued subtotals were zero before and after. Four executable and five conditional lines finished on time and had zero daily criticality at finish. Unknown lines retained null criticality and cost. All six had a daily rate. The final signatures differ from the seeds.

For the [51-aircraft gate](benchmark/benchmark_51.json), 714 jobs passed inventory and lineage checks. Acquisition and replay took 5,885 ms. The executable took 1,712 ms and the forecast took 2,032 ms. Total was 9,659 ms including overhead, with peak RSS of 175,940 KiB. Counts for V1–V9 were 1,025 / 1,732 / 777 / 1,025 / 1,025 / 1,880 / 329 / 512 / 40 and 1,114 / 1,732 / 839 / 1,114 / 1,114 / 2,083 / 342 / 512 / 82 respectively.

## Cases at this stage

| Case | Expected | Observed |
|---|---|---|
| A26 | In-progress work retains incomplete predecessors | Unsafe early continuation rejected. Decoder parity covered 50 randomized ledgers. |
| A33 | Two aircraft compete for one qualified inspector | Inspections did not overlap. Retained wait was charged and infeasible retention rolled back. |
| A38 | The ninth person cannot activate in a pool of ten | Every tested mutation path rejected the excess. V8 caught the rehashed forgery. |
| A44 | Economic redispatch improves exact fleet dollars when one crew is scarce | Known controllable cents fell from 24875/18 to 20875/36. The CLI reports the registry weights and complete outcomes. |
| A45 | Exact dollars outrank urgency and an unknown cannot count as zero | Exact comparator and cost tests preserved the known set and compared the priced subtotal. |
| A47 | Check every candidate path for the current independent invariants | V1–V9, inventory and lineage were positive. Forged paths failed and two invalid seeds returned NO_VALID_BASELINE. The full release matrix remains with stage 18. |
| A64 | Forecast support stays out of executable work | Executable recorded support blockers. Forecast used four synthetic TST people on the 50-aircraft template. |
| A70 | Cover every job on 51, 100, 150 and 300 aircraft | Every template run passed all 11 current required checks, zero violations and zero required skips. Missing solver retained a valid baseline. |
| A75 | A change cannot make an already known aircraft unknown to reduce cost | Protected comparisons rejected a swap of unknown sets and held commitment levels. |
| A79 | A forecast failure must leave the executable intact | Injected failure left the stored executable unchanged. Publication order is still a separate gate. |
| A96 | Report first pass and remaining search honestly | The 51-aircraft run was under its share. The 300-aircraft runs raised FIRST_PASS_OVER_BUDGET. Deadline runs marked themselves nonrepeatable. |
| D-36 | Fill missing operator rates from the same model only | All three models steered scarce crew with estimated rates. A missing authoritative feed failed closed. |
| D-37 | Keep per-line work and 4 × 4 working dates | 225,000 baseline instances and 150,000 repairs at the high end. No cross-line dependency or cycle. Four-position trials checked calendar floors and carryover. |
| D-38 | Only line-local work can satisfy A before B | Holding A on 1301 kept its B blocked. On 1302 B began at A’s 00:15 release. 218,550 interior baseline jobs each had 2–5 predecessors and successors. |

The independent checks cover people and timing. Tool overlap is explicitly vacuous in these fixtures, which lack a tool feed. The 11 checks are a subset of the release requirements. These tests do not authorize dispatch. The CLI rejects an unsupported incumbent until its defense is implemented. OR-Tools was absent. Tests covered its unavailable, invalid and fallback behavior. Search repetition was tested with distinct hash seeds and sequential versus speculative evaluation.

## Verification

The offline suite passed 2,402 tests with 29 environment-dependent or opt-in skips. The disposable SQL Server 2022 rehearsal passed 149 repository checks and 77 source checks with four deselections. The [SQL schedule receipt](sql-worker.json) reports 19 jobs, 24 assignments and 41 duties for six aircraft, with no violations or required skips. The separate D-38 suite passed all 39 tests. See [storage](storage/REPORT.md) for compression measurements. The [workload report](volume/REPORT.md) compares memory on identical input.

## Reproduction

Use the project environment. For the two CLI calls set FOCUS_ROLE=app, point FOCUS_RUNTIME_DIR to the synthetic store and use the captured run and policy identifiers. The [benchmark instructions](benchmark/REPORT.md) specify the fixture sizes and scope. For SQL use the disposable 2022 harness.

```bash
python -m pytest -q tests/unit/test_acceptance_key.py tests/unit/test_decoder.py tests/unit/test_urgency.py tests/unit/test_neighborhoods.py tests/unit/test_comparator.py
python -m pytest -q tests/engine/test_qa_inspector_competition.py
python -m pytest -q tests/integration/test_max_pipeline.py tests/integration/test_economic_steering.py tests/integration/test_optimizer_limits.py tests/integration/test_path_rejection.py
python -m focus.cli schedule --source-run "$source_run" --policy "$policy" --purpose EXECUTABLE --budget-seconds 30
python -m focus.cli schedule --source-run "$source_run" --policy "$policy" --purpose FORECAST --budget-seconds 30
python -m focus.cli benchmark --suite template --sizes 51,100,150,300 --solver off --out evidence/15/benchmark
python -m evidence.15.worker_trial
python -m focus.simulation.position_trial
python -m evidence.15.network_trial --aircraft 50
python -m evidence.15.network_trial --aircraft 50 --open-percent 100
python -m evidence.15.volume_trial --open-percent 100
```
