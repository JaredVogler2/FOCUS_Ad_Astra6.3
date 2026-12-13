# Synthetic pipeline benchmark for dated_1

Synthetic data only. The decision digest describes the executable plan.
Commit `a37794787c3723b256adccc943a757b2da1b085b`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 404 MiB.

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
| acquire_admit | 45167 | 45167 |
| assembly | 358 | 1747 |
| delay_repair | 3 | 0 |
| economic_redispatch | 1030 | 6463 |
| final_validation | 242 | 1233 |
| first_pass | 1903 | 12884 |
| load | 7806 | 10031 |
| neighborhoods | 0 | 0 |
| neutral_seed | 871 | 6408 |
| project | 594 | 1808 |
| schedule | 12579 | 30001 |
| search | 39 | 50 |
| sign_accept_finalize | 6348 | 12042 |
| solver | 0 | 0 |
| stage_readback | 27252 | 24109 |
| store_and_verify | 1517 | 2856 |
| total | 12222 | 29489 |
| validate | 19991 | 24585 |

## Released work

4,688 jobs were known at the cut. Of these, 1,313 had reached their station load date and 3,375 awaited load. Other constraints still apply.
Costs and completion times cover released work only. Future work can change delivery.

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `cbf08527b0eaaa89f2a846e3a5e9cda25a892d49ca7dc4155b0414f028354e61`.
- Search ended with MOVE_LIMIT. Flags NO_COST_STEERING.
- FORECAST had 0 violations and 0 required skips. Decision digest `b59c7551b3737e6acf4b7e94e8105d26e60208e564e89af59119423960bd5f9a`.
- Search ended with MOVE_LIMIT. Flags none.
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
| Cold | 1.94 | 227.320323 | True | True |
| Warm with recovery | 1.93 | 330.578758 | True | True |
| Warm | 2.26 | 273.209532 | True | True |

The recovery sample interrupted the signer after durable acceptance, resumed the publication and replayed the same request. The replay left the evidence unchanged. Replay time follows the observed display.

## Pipeline steps

Process wall time includes startup and any interrupted attempt. The step duration stored in SQL covers the completed attempt. Values are in milliseconds.

| Step | Median step | Max step | Median wall | Max wall |
| --- | ---: | ---: | ---: | ---: |
| acquire_admit | 58624 | 59996 | 59751 | 61454 |
| schedule_executable | 12579 | 18295 | 13617 | 19465 |
| validate_executable | 19991 | 26248 | 21069 | 27264 |
| stage_readback_executable | 20414 | 27252 | 21294 | 28358 |
| sign_accept_executable | 5017 | 6348 | 7721 | 11051 |
| project_executable | 594 | 631 | 1765 | 1856 |
| schedule_forecast | 30001 | 31720 | 31507 | 33197 |
| validate_forecast | 35564 | 85846 | 37389 | 88794 |
| stage_readback_forecast | 31179 | 51596 | 32867 | 53460 |
| sign_accept_forecast | 15060 | 21122 | 16867 | 22335 |
| project_forecast | 1808 | 6138 | 3221 | 7837 |
| retention | 320 | 980 | 1634 | 2154 |

## Peak process memory

| Role | Median MiB | Max MiB |
| --- | ---: | ---: |
| retention | 48 | 48 |
| scheduler | 404 | 404 |
| signer | 188 | 188 |
| source | 571 | 571 |
| stager | 557 | 557 |
| web | 64 | 69 |

## Bulk paths

The adjacent JSON records each table's row count, batches, seconds and throughput.

| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| acquire_admit | 109688 | 45 | 16.205 | 20.737 | 25.742 |
| sign_accept_executable | 7185 | 5 | 0.960 | 0.683 | 0.960 |
| sign_accept_forecast | 27584 | 8 | 2.950 | 3.777 | 6.054 |

The SQL server clock and the simulated cut use separate dates. ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. The fixture cut, first pull, finalization and display use one monotonic timeline.

## Source acquisition

The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.

| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |
| --- | ---: | ---: |
| cold | 790503 | 861128 |
| warm recovery | 752921 | 799212 |
| warm | 1123455 | 1144937 |

| Stage | Median ms | Max ms |
| --- | ---: | ---: |
| admission | 2995 | 5009 |
| capture | 4519 | 4910 |
| complete | 2716 | 2938 |
| projection_rows | 3469 | 3493 |
| readback | 782 | 1129 |
| snapshot | 3043 | 4170 |
| store_snapshot | 31796 | 35632 |
| verify | 6076 | 6827 |

## Timing and search flags

- The cold sample recorded NO_COST_STEERING:EXECUTABLE.
- The warm recovery sample recorded NO_COST_STEERING:EXECUTABLE.
- The warm sample recorded NO_COST_STEERING:EXECUTABLE, FIRST_PASS_OVER_BUDGET:FORECAST.
