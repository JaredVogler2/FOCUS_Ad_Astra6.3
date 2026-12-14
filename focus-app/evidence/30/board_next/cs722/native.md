# Synthetic pipeline benchmark for dated-722-demo_50

Synthetic data only. The decision digest describes the executable plan.
Commit `e3553520b9f8233a4eb72787017ef192f6d949c0`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested native, ran native.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 413 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"native","max_moves":0,"max_repairs":20,"optimizer_seed":2601027,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off","step_budget_seconds":{"acquire_admit":240,"schedule_executable":420,"sign_accept_executable":60,"stage_readback_executable":120,"stage_sources":180,"validate_executable":60}}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 50 |
| all_jobs | 2897 |
| edges | 10521 |
| open_jobs | 2897 |
| people | 912 |
| phases | 6439 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 61448 | 61448 |
| assembly | 158 | 193 |
| delay_repair | 0 | 0 |
| economic_redispatch | 2812 | 2811 |
| final_validation | 497 | 1008 |
| first_pass | 6682 | 5953 |
| load | 10477 | 8286 |
| neighborhoods | 0 | 0 |
| neutral_seed | 3869 | 3142 |
| project | 533 | 660 |
| schedule | 20632 | 17836 |
| search | 56 | 26 |
| sign_accept_finalize | 5747 | 6831 |
| solver | 0 | 0 |
| stage_readback | 25048 | 20267 |
| store_and_verify | 1721 | 1687 |
| total | 19950 | 17572 |
| validate | 10023 | 10977 |

## Released work

2,897 jobs were known at the cut. Of these, 881 had reached their station load date and 2,016 awaited load. Other constraints still apply.
Costs and completion times cover released work only. Future work can change delivery.
CS722 is position 2. The experiment assumes 80% of potential repairs at positions 2 and 3.
Reduced-density SQL demonstration with 64 baseline and 40 possible rework jobs per aircraft. This timing does not establish the full-density fleet deadline.

## Optional Rust operations

- EXECUTABLE used 5735 Rust start-time sweeps.
- FORECAST used 7471 Rust start-time sweeps.
- Initial snapshot batches and scalar projection rows used 37084 Rust encodings and 0 Python fallbacks. Independent JSON checks used Python.
- Rust packed 0 dictionaries and restored 0. Python handled crew selection, booking and independent validation.

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `d269460cfba8bf82760851c3410f2a22fc6ef8814cc8b234e00c21bdd03a46df`.
- Search ended with MOVE_LIMIT. Flags none.
- FORECAST had 0 violations and 0 required skips. Decision digest `5186ec4d9b1251ac7248d66e627b67eae5dfefa8e104463e96f15e0c996aec51`.
- Search ended with MOVE_LIMIT. Flags none.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

## Work and pricing

The cold cut contains 2,897 jobs, including 2,897 open. The published shift has 906 frozen units in 89 goals.

| Plan | Scheduled | Conditional | Unplanned | Rates known | CS744 dates known | Unknown finishes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| EXECUTABLE | 2207 | 0 | 690 | 50 | 50 | 34 |
| FORECAST | 0 | 2897 | 0 | 50 | 50 | 0 |

Unknown finishes leave costs unknown. The JSON records each plan's reasons for unplanned work and all four validation results per plan and sample.

## End-to-end timing

The stages above describe the cold sample. The SQL window ends at executable finalization. The 900-second display clock starts at the earlier of the first pull or cut and includes both plans, audit and the restricted manager's rendered fleet.

| Sample | Finalized in minutes | Display in seconds | Within 900 s | Ready by shift start |
| --- | ---: | ---: | --- | --- |
| Cold | 2.12 | 217.227611 | True | True |
| Warm with recovery | 1.82 | 197.431102 | True | True |
| Warm | 1.79 | 197.254705 | True | True |

The source experiment used checked binary JSON, one batch of lookahead for dense scalar rows and ordered manifest verification during eligible writes. Other roles used the ordinary transport.

## Team lead before forecast

A separate browser session for the PROD-01 lead uses the restricted SQL reader. Timing starts at the earlier pull or cut and includes checking every assignment for this team and shift. The manager measurement above includes both lead processes.

| Sample | Lead seconds | Dispatch worker ms | Lead browser worker ms | Checked | Dispatchable | Blocked | Named people |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 149.997959 | 16834 | 4895 | 36 | 14 | 22 | 8 |
| Warm with recovery | 131.294434 | 16199 | 4814 | 36 | 14 | 22 | 8 |
| Warm | 131.856575 | 18051 | 5533 | 36 | 14 | 22 | 8 |

The recovery sample interrupted the signer after durable acceptance, resumed the publication and replayed the same request. The replay left the evidence unchanged. Replay time follows the observed display.

## Pipeline steps

Process wall time includes startup and any interrupted attempt. The step duration stored in SQL covers the completed attempt. Values are in milliseconds.

| Step | Median step | Max step | Median wall | Max wall |
| --- | ---: | ---: | ---: | ---: |
| acquire_admit | 52346 | 61448 | 53193 | 62589 |
| schedule_executable | 15860 | 20632 | 16448 | 21717 |
| validate_executable | 10023 | 10440 | 10425 | 10716 |
| stage_readback_executable | 22007 | 25048 | 22956 | 25936 |
| sign_accept_executable | 5747 | 5975 | 7007 | 9507 |
| project_executable | 562 | 612 | 1207 | 1252 |
| schedule_forecast | 17233 | 17836 | 17817 | 18393 |
| validate_forecast | 10977 | 10996 | 11245 | 11252 |
| stage_readback_forecast | 20169 | 20267 | 20915 | 21309 |
| sign_accept_forecast | 7328 | 8044 | 8052 | 8827 |
| project_forecast | 672 | 751 | 1437 | 1438 |
| retention | 251 | 455 | 975 | 1113 |

## Peak process memory

| Role | Median MiB | Max MiB |
| --- | ---: | ---: |
| retention | 46 | 46 |
| scheduler | 411 | 413 |
| signer | 119 | 119 |
| source | 752 | 752 |
| stager | 640 | 640 |
| web | 65 | 66 |

## Bulk paths

The adjacent JSON records each table's row count, batches, seconds and throughput.

| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| acquire_admit | 161784 | 42 | 26.981 | 21.434 | 26.981 |
| sign_accept_executable | 14891 | 5 | 1.146 | 1.180 | 1.208 |
| sign_accept_forecast | 18747 | 7 | 1.520 | 1.569 | 1.621 |

The SQL server clock and the simulated cut use separate dates. ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. The fixture cut, first pull, finalization and display use one monotonic timeline.

## Source acquisition

The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.

| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |
| --- | ---: | ---: |
| cold | 772858 | 847030 |
| warm recovery | 662157 | 678953 |
| warm | 532448 | 552838 |

| Stage | Median ms | Max ms |
| --- | ---: | ---: |
| admission | 2687 | 3053 |
| capture | 2468 | 3668 |
| complete | 219 | 225 |
| projection_rows | 2234 | 2391 |
| readback | 377 | 397 |
| snapshot | 5460 | 5590 |
| store_snapshot | 32722 | 37314 |
| verify | 6288 | 8553 |
