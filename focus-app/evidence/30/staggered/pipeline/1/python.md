# Synthetic pipeline benchmark for staggered_1

Synthetic data only. The decision digest describes the executable plan.
Commit `9c1b9120c22502853137de0436040b167c4de594`, dirty tree True.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 405 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"python","max_moves":0,"max_repairs":20,"optimizer_seed":2601027,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off","step_budget_seconds":{"acquire_admit":240,"schedule_executable":420,"sign_accept_executable":60,"stage_readback_executable":120,"stage_sources":180,"validate_executable":60}}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 1 |
| all_jobs | 4688 |
| edges | 22004 |
| open_jobs | 4688 |
| people | 102 |
| phases | 10248 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 55825 | 55825 |
| assembly | 671 | 1453 |
| delay_repair | 6 | 0 |
| economic_redispatch | 1863 | 7239 |
| final_validation | 424 | 1030 |
| first_pass | 3535 | 15264 |
| load | 11298 | 11889 |
| neighborhoods | 0 | 0 |
| neutral_seed | 1669 | 8012 |
| project | 397 | 1759 |
| schedule | 18672 | 33695 |
| search | 26 | 31 |
| sign_accept_finalize | 5097 | 17939 |
| solver | 0 | 0 |
| stage_readback | 21192 | 39207 |
| store_and_verify | 1308 | 2864 |
| total | 17979 | 33394 |
| validate | 23372 | 35686 |

## Released work

4,688 jobs were known at the cut. Of these, 1,313 had reached their station load date and 3,375 awaited load. Other constraints still apply.
Costs and completion times cover released work only. Future work can change delivery.

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `cbf08527b0eaaa89f2a846e3a5e9cda25a892d49ca7dc4155b0414f028354e61`.
- Search ended with MOVE_LIMIT. Flags NO_COST_STEERING.
- FORECAST had 0 violations and 0 required skips. Decision digest `b59c7551b3737e6acf4b7e94e8105d26e60208e564e89af59119423960bd5f9a`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

## Work and pricing

The cold cut contains 4,688 jobs, including 4,688 open. The published shift has 555 frozen units in 12 goals.

| Plan | Scheduled | Conditional | Unplanned | Rates known | CS744 dates known | Unknown finishes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| EXECUTABLE | 442 | 0 | 4246 | 1 | 1 | 1 |
| FORECAST | 0 | 4688 | 0 | 1 | 1 | 0 |

Unknown finishes leave costs unknown. The JSON records each plan's reasons for unplanned work and all four validation results per plan and sample.

## End-to-end timing

The stages above describe the cold sample. The SQL window ends at executable finalization. The 900-second display clock starts at the earlier of the first pull or cut and includes both plans, audit and the restricted manager's rendered fleet.

| Sample | Finalized in minutes | Display in seconds | Within 900 s | Ready by shift start |
| --- | ---: | ---: | --- | --- |
| Cold | 2.18 | 289.679256 | True | True |
| Warm with recovery | 2.64 | 291.434454 | True | True |
| Warm | 3.43 | 367.087774 | True | True |

The recovery sample interrupted the signer after durable acceptance, resumed the publication and replayed the same request. The replay left the evidence unchanged. Replay time follows the observed display.

## Pipeline steps

Process wall time includes startup and any interrupted attempt. The step duration stored in SQL covers the completed attempt. Values are in milliseconds.

| Step | Median step | Max step | Median wall | Max wall |
| --- | ---: | ---: | ---: | ---: |
| acquire_admit | 80449 | 82061 | 82230 | 84600 |
| schedule_executable | 18672 | 30709 | 20218 | 33158 |
| validate_executable | 23372 | 36000 | 24477 | 38679 |
| stage_readback_executable | 26817 | 38780 | 27702 | 40754 |
| sign_accept_executable | 6556 | 7888 | 9037 | 13786 |
| project_executable | 397 | 493 | 1303 | 1309 |
| schedule_forecast | 33695 | 47892 | 36153 | 49716 |
| validate_forecast | 35686 | 38075 | 37021 | 39908 |
| stage_readback_forecast | 39207 | 39819 | 40717 | 40743 |
| sign_accept_forecast | 17939 | 20295 | 18973 | 22187 |
| project_forecast | 1637 | 1759 | 2578 | 3021 |
| retention | 364 | 667 | 1613 | 2305 |

## Peak process memory

| Role | Median MiB | Max MiB |
| --- | ---: | ---: |
| retention | 48 | 48 |
| scheduler | 404 | 405 |
| signer | 188 | 188 |
| source | 571 | 571 |
| stager | 556 | 557 |
| web | 63 | 64 |

## Bulk paths

The adjacent JSON records each table's row count, batches, seconds and throughput.

| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| acquire_admit | 109688 | 45 | 21.320 | 26.567 | 33.371 |
| sign_accept_executable | 7185 | 5 | 0.961 | 0.948 | 0.961 |
| sign_accept_forecast | 27584 | 8 | 3.526 | 3.526 | 3.726 |

The SQL server clock and the simulated cut use separate dates. ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. The fixture cut, first pull, finalization and display use one monotonic timeline.

## Source acquisition

The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.

| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |
| --- | ---: | ---: |
| cold | 1862589 | 1984246 |
| warm recovery | 1404978 | 1455277 |
| warm | 1612719 | 1639687 |

| Stage | Median ms | Max ms |
| --- | ---: | ---: |
| admission | 3686 | 9162 |
| capture | 6605 | 9101 |
| complete | 2809 | 7307 |
| projection_rows | 2409 | 7095 |
| readback | 771 | 1542 |
| snapshot | 2701 | 6648 |
| store_snapshot | 33670 | 55839 |
| verify | 7502 | 7745 |

## Timing and search flags

- The cold sample recorded NO_COST_STEERING:EXECUTABLE, FIRST_PASS_OVER_BUDGET:FORECAST.
- The warm recovery sample recorded NO_COST_STEERING:EXECUTABLE, FIRST_PASS_OVER_BUDGET:FORECAST.
- The warm sample recorded NO_COST_STEERING:EXECUTABLE, FIRST_PASS_OVER_BUDGET:FORECAST.
