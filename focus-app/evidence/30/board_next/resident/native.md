# Synthetic pipeline benchmark for dated-722-demo_50

Synthetic data only. The decision digest describes the executable plan.
Commit `183644d55c727520b13f23c1fafe2792658335d4`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested native, ran native.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 419 MiB.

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
| acquire_admit | 57888 | 57888 |
| assembly | 522 | 156 |
| delay_repair | 1 | 0 |
| economic_redispatch | 2254 | 2861 |
| final_validation | 520 | 822 |
| first_pass | 5825 | 6059 |
| load | 9345 | 1497 |
| neighborhoods | 0 | 0 |
| neutral_seed | 3570 | 3197 |
| project | 823 | 682 |
| schedule | 18642 | 10942 |
| search | 37 | 21 |
| sign_accept_finalize | 5538 | 10658 |
| solver | 0 | 0 |
| stage_readback | 19857 | 25334 |
| store_and_verify | 1412 | 1424 |
| total | 18141 | 10693 |
| validate | 9469 | 14344 |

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
| Cold | 1.91 | 205.065229 | True | True |
| Warm with recovery | 1.82 | 185.903466 | True | True |
| Warm | 1.77 | 189.604931 | True | True |

One app worker per cut reused the original reconstruction after checking the sealed source again for each step. The other roles used separate credentials and processes.

The source experiment used checked binary JSON, one batch of lookahead for dense scalar rows and ordered manifest verification during eligible writes. Other roles used the ordinary transport.

## Team lead before forecast

A separate browser session for the PROD-01 lead uses the restricted SQL reader. Timing starts at the earlier pull or cut and includes checking every assignment for this team and shift. The manager measurement above includes both lead processes.

| Sample | Lead seconds | Dispatch worker ms | Lead browser worker ms | Checked | Dispatchable | Blocked | Named people |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 131.781004 | 10756 | 4862 | 36 | 14 | 22 | 8 |
| Warm with recovery | 125.295224 | 9429 | 5534 | 36 | 14 | 22 | 8 |
| Warm | 123.331359 | 10373 | 5565 | 36 | 14 | 22 | 8 |

The recovery sample interrupted the signer after durable acceptance, resumed the publication and replayed the same request. The replay left the evidence unchanged. Replay time follows the observed display.

## Pipeline steps

Process wall time includes startup and any interrupted attempt. The step duration stored in SQL covers the completed attempt. Values are in milliseconds.

| Step | Median step | Max step | Median wall | Max wall |
| --- | ---: | ---: | ---: | ---: |
| acquire_admit | 52750 | 57888 | 53700 | 59020 |
| schedule_executable | 15535 | 18642 | 16291 | 19286 |
| validate_executable | 9469 | 9638 | 9595 | 9743 |
| stage_readback_executable | 20018 | 20470 | 20930 | 21318 |
| sign_accept_executable | 5175 | 5538 | 6354 | 9502 |
| project_executable | 664 | 823 | 1436 | 1504 |
| schedule_forecast | 10942 | 11159 | 11084 | 11293 |
| validate_forecast | 11606 | 14344 | 11943 | 14652 |
| stage_readback_forecast | 24297 | 25334 | 25116 | 26103 |
| sign_accept_forecast | 8749 | 10658 | 9529 | 11451 |
| project_forecast | 655 | 682 | 1394 | 1834 |
| retention | 180 | 647 | 961 | 1700 |

## Peak process memory

| Role | Median MiB | Max MiB |
| --- | ---: | ---: |
| retention | 46 | 46 |
| scheduler | 417 | 419 |
| signer | 119 | 119 |
| source | 752 | 752 |
| stager | 640 | 640 |
| web | 65 | 67 |

## Bulk paths

The adjacent JSON records each table's row count, batches, seconds and throughput.

| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| acquire_admit | 161784 | 42 | 24.671 | 21.361 | 24.671 |
| sign_accept_executable | 14891 | 5 | 1.199 | 1.199 | 1.279 |
| sign_accept_forecast | 18747 | 7 | 2.112 | 1.839 | 2.112 |

The SQL server clock and the simulated cut use separate dates. ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. The fixture cut, first pull, finalization and display use one monotonic timeline.

## Source acquisition

The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.

| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |
| --- | ---: | ---: |
| cold | 743979 | 826886 |
| warm recovery | 641834 | 661944 |
| warm | 702005 | 743328 |

| Stage | Median ms | Max ms |
| --- | ---: | ---: |
| admission | 2766 | 3146 |
| capture | 2747 | 3586 |
| complete | 247 | 292 |
| projection_rows | 2290 | 2412 |
| readback | 406 | 479 |
| snapshot | 5766 | 6223 |
| store_snapshot | 30916 | 35142 |
| verify | 7463 | 7598 |
