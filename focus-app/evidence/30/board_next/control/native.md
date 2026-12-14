# Synthetic pipeline benchmark for dated-demo_50

Synthetic data only. The decision digest describes the executable plan.
Commit `6346428df383cfd16639ad841c0d70275a8a5958`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested native, ran native.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 416 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"native","max_moves":0,"max_repairs":20,"optimizer_seed":2601027,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off","step_budget_seconds":{"acquire_admit":240,"schedule_executable":420,"sign_accept_executable":60,"stage_readback_executable":120,"stage_sources":180,"validate_executable":60}}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 50 |
| all_jobs | 3040 |
| edges | 10895 |
| open_jobs | 3040 |
| people | 912 |
| phases | 6736 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 52881 | 52881 |
| assembly | 175 | 215 |
| delay_repair | 0 | 0 |
| economic_redispatch | 2373 | 3318 |
| final_validation | 446 | 1064 |
| first_pass | 4970 | 7311 |
| load | 7482 | 11924 |
| neighborhoods | 0 | 0 |
| neutral_seed | 2596 | 3992 |
| project | 714 | 1065 |
| schedule | 15223 | 23412 |
| search | 41 | 38 |
| sign_accept_finalize | 5956 | 8293 |
| solver | 0 | 0 |
| stage_readback | 20684 | 21542 |
| store_and_verify | 1501 | 1845 |
| total | 14898 | 23058 |
| validate | 9602 | 11679 |

## Released work

3,040 jobs were known at the cut. Of these, 1,024 had reached their station load date and 2,016 awaited load. Other constraints still apply.
Costs and completion times cover released work only. Future work can change delivery.
Reduced-density SQL demonstration with 64 baseline and 40 possible rework jobs per aircraft. This timing does not establish the full-density fleet deadline.

## Optional Rust operations

- EXECUTABLE used 5939 Rust start-time sweeps.
- FORECAST used 7879 Rust start-time sweeps.
- Initial snapshot batches and scalar projection rows used 38495 Rust encodings and 0 Python fallbacks. Independent JSON checks used Python.
- Rust packed 0 dictionaries and restored 0. Python handled crew selection, booking and independent validation.

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `198c6a5adde0f13d448eb31e9a9d8a743ba040b452109b80748202041a038cc0`.
- Search ended with MOVE_LIMIT. Flags none.
- FORECAST had 0 violations and 0 required skips. Decision digest `0d638a2415d40e24239cf5529625aabe08774b26b9947fd7c895825ae77a1078`.
- Search ended with MOVE_LIMIT. Flags none.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

## Work and pricing

The cold cut contains 3,040 jobs, including 3,040 open. The published shift has 1,074 frozen units in 92 goals.

| Plan | Scheduled | Conditional | Unplanned | Rates known | CS744 dates known | Unknown finishes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| EXECUTABLE | 2299 | 0 | 741 | 50 | 50 | 34 |
| FORECAST | 0 | 3040 | 0 | 50 | 50 | 0 |

Unknown finishes leave costs unknown. The JSON records each plan's reasons for unplanned work and all four validation results per plan and sample.

## End-to-end timing

The stages above describe the cold sample. The SQL window ends at executable finalization. The 900-second display clock starts at the earlier of the first pull or cut and includes both plans, audit and the restricted manager's rendered fleet.

| Sample | Finalized in minutes | Display in seconds | Within 900 s | Ready by shift start |
| --- | ---: | ---: | --- | --- |
| Cold | 1.79 | 217.306554 | True | True |
| Warm with recovery | 2.40 | 247.394378 | True | True |
| Warm | 2.03 | 217.545682 | True | True |

## Team lead before forecast

A separate browser session for the PROD-01 lead uses the restricted SQL reader. Timing starts at the earlier pull or cut and includes checking every assignment for this team and shift. The manager measurement above includes both lead processes.

| Sample | Lead seconds | Dispatch worker ms | Lead browser worker ms | Checked | Dispatchable | Blocked | Named people |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 136.724699 | 19991 | 8084 | 39 | 13 | 26 | 8 |
| Warm with recovery | 175.666555 | 23759 | 5920 | 39 | 13 | 26 | 8 |
| Warm | 146.720613 | 18459 | 4242 | 39 | 13 | 26 | 8 |

The recovery sample interrupted the signer after durable acceptance, resumed the publication and replayed the same request. The replay left the evidence unchanged. Replay time follows the observed display.

## Pipeline steps

Process wall time includes startup and any interrupted attempt. The step duration stored in SQL covers the completed attempt. Values are in milliseconds.

| Step | Median step | Max step | Median wall | Max wall |
| --- | ---: | ---: | ---: | ---: |
| acquire_admit | 63466 | 68951 | 64596 | 70158 |
| schedule_executable | 17219 | 18849 | 18116 | 20217 |
| validate_executable | 11154 | 17668 | 11497 | 18007 |
| stage_readback_executable | 20684 | 21031 | 21382 | 22102 |
| sign_accept_executable | 6923 | 7069 | 7958 | 13995 |
| project_executable | 714 | 884 | 1546 | 2069 |
| schedule_forecast | 18292 | 23412 | 18984 | 24402 |
| validate_forecast | 11677 | 11679 | 11932 | 12002 |
| stage_readback_forecast | 21853 | 22369 | 22756 | 23148 |
| sign_accept_forecast | 8293 | 8843 | 9213 | 9551 |
| project_forecast | 717 | 1065 | 1504 | 1971 |
| retention | 193 | 679 | 1014 | 1723 |

## Peak process memory

| Role | Median MiB | Max MiB |
| --- | ---: | ---: |
| retention | 46 | 46 |
| scheduler | 415 | 416 |
| signer | 128 | 128 |
| source | 764 | 764 |
| stager | 646 | 646 |
| web | 65 | 65 |

## Bulk paths

The adjacent JSON records each table's row count, batches, seconds and throughput.

| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| acquire_admit | 163998 | 43 | 19.578 | 27.864 | 33.824 |
| sign_accept_executable | 15845 | 6 | 1.310 | 1.466 | 1.956 |
| sign_accept_forecast | 20067 | 7 | 1.526 | 1.573 | 2.124 |

The SQL server clock and the simulated cut use separate dates. ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. The fixture cut, first pull, finalization and display use one monotonic timeline.

## Source acquisition

The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.

| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |
| --- | ---: | ---: |
| cold | 753182 | 827858 |
| warm recovery | 689004 | 725480 |
| warm | 777334 | 795177 |

| Stage | Median ms | Max ms |
| --- | ---: | ---: |
| admission | 3076 | 3111 |
| capture | 2944 | 3586 |
| complete | 294 | 333 |
| projection_rows | 2437 | 2500 |
| readback | 401 | 408 |
| snapshot | 5827 | 6173 |
| store_snapshot | 40356 | 45944 |
| verify | 7774 | 8869 |
