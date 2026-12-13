# Rework duration lookup at synthetic scale

Each run used a fresh CPython 3.12.14 process on Linux x86_64. The two runs for each workload used hash seeds 0 and 1. Each lookup path ran separately against the same nine indexed statistics, cycling among NC, PU and CI. All lookups returned the expected class, level and **52 scheduled minutes**.

| Episodes | Queries per path | Seed | Admit (s) | Statistics and index (s) | Exact (s) | Team fallback (s) | Class fallback (s) | Peak RSS (MiB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 90 | 7,501 | 0 | 0.0170 | 0.0035 | 0.0081 | 0.0082 | 0.0089 | 17.3 |
| 90 | 7,501 | 1 | 0.0172 | 0.0039 | 0.0085 | 0.0085 | 0.0088 | 17.3 |
| 4,500 | 75,010 | 0 | 0.1148 | 0.1530 | 0.0796 | 0.0852 | 0.0915 | 24.0 |
| 4,500 | 75,010 | 1 | 0.1029 | 0.1431 | 0.0821 | 0.1005 | 0.0914 | 24.0 |
| 30,000 | 375,050 | 0 | 0.6907 | 1.0558 | 0.5132 | 0.4406 | 0.4628 | 62.5 |
| 30,000 | 375,050 | 1 | 0.6569 | 1.3457 | 0.4022 | 0.4364 | 0.5996 | 62.4 |

## Reproducibility

| Episodes | P75 in minutes | SHA-256 of all nine statistic records in both runs |
| ---: | ---: | --- |
| 90 | 51.75 | `62709dd0484c4b805f277c3be40ac40a1e222d6a510220e2cbe6a7498e51dab0` |
| 4,500 | 52.00 | `030da09deeaebce7e51cac959f3acd0b384b8e0f687d5895600c174da18b52f9` |
| 30,000 | 52.00 | `18881493a5ba97a6a2f1d0d5fa62d7291aff68d3f7a7ec040d492fdc43ac82a7` |

The policy was `POL-437ee4aab6459a985d31c929e8c87943efee90a2827ad8931b4e8e8d26ee79cb`. Each run also verified that a P90 policy could not reuse the P75 index.

## Scope

The synthetic feed repeats the 90 verified episodes in `manufacturing_demo` with unique episode keys up to the specified count. The cutoff is 26 October 2026 at 09:40 UTC. The 90-row test has 30 observations per class. The larger tests repeat elapsed values, which changes the interpolated P75. Groups above 5,000 observations retain their descriptive statistics and omit confidence bounds as specified.

Admission includes revision selection, visibility, exact decimal parsing and context checks. Statistics include grouping, percentiles, sample checks, evidence hashes and index construction. The exact query uses team PROD-B, model 9 and two mechanics. Changing crew to three exercises team fallback. Using a different team exercises class fallback. Each lookup time includes selecting the query and checking its result. Peak resident memory includes the interpreter, imports, generated inputs and the index.

The largest path makes 375,050 calls, equivalent in count to one check per task for 50 lines of 7,501 tasks. The three paths are separate trials. Timings exclude input generation, query execution, data transfer, flow resolution, schedule construction, validation, publication and display. They establish only the cost of duration calibration and lookup on these synthetic groups.

## Reproduce from focus-app

```sh
python -m evidence.09.duration_scale > evidence/09/SCALE.md
```
