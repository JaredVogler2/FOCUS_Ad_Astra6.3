# Synthetic pipeline benchmark for dated-demo_50

Synthetic data only. The decision digest describes the executable plan.
Commit `1c9384e43c610023cb9afd41c00c9dc06dd9767e`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 414 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"python","max_moves":0,"max_repairs":20,"optimizer_seed":2601027,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off","step_budget_seconds":{"acquire_admit":240,"schedule_executable":420,"sign_accept_executable":60,"stage_readback_executable":120,"stage_sources":180,"validate_executable":60}}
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
| acquire_admit | 98335 | 98335 |
| assembly | 2173 | 2126 |
| delay_repair | 0 | 0 |
| economic_redispatch | 2652 | 5202 |
| final_validation | 1060 | 2124 |
| first_pass | 6335 | 9377 |
| load | 10175 | 10938 |
| neighborhoods | 0 | 0 |
| neutral_seed | 3682 | 4175 |
| project | 630 | 829 |
| schedule | 22629 | 28023 |
| search | 25 | 44 |
| sign_accept_finalize | 7447 | 12751 |
| solver | 0 | 0 |
| stage_readback | 40998 | 26690 |
| store_and_verify | 2121 | 2520 |
| total | 22283 | 27636 |
| validate | 29900 | 22847 |

## Released work

3,040 jobs were known at the cut. Of these, 1,024 had reached their station load date and 2,016 awaited load. Other constraints still apply.
Costs and completion times cover released work only. Future work can change delivery.
Reduced-density SQL demonstration with 64 baseline and 40 possible rework jobs per aircraft. This timing does not establish the full-density fleet deadline.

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
| Cold | 3.45 | 316.94924 | True | True |
| Warm with recovery | 2.71 | 262.424954 | True | True |
| Warm | 2.31 | 265.120392 | True | True |

The recovery sample interrupted the signer after durable acceptance, resumed the publication and replayed the same request. The replay left the evidence unchanged. Replay time follows the observed display.

## Pipeline steps

Process wall time includes startup and any interrupted attempt. The step duration stored in SQL covers the completed attempt. Values are in milliseconds.

| Step | Median step | Max step | Median wall | Max wall |
| --- | ---: | ---: | ---: | ---: |
| acquire_admit | 65869 | 98335 | 67113 | 99686 |
| schedule_executable | 22629 | 29962 | 24107 | 31954 |
| validate_executable | 24124 | 29900 | 25092 | 31199 |
| stage_readback_executable | 25201 | 40998 | 26280 | 44320 |
| sign_accept_executable | 7447 | 8337 | 9089 | 12809 |
| project_executable | 703 | 935 | 1402 | 2040 |
| schedule_forecast | 21306 | 28023 | 22650 | 29603 |
| validate_forecast | 25379 | 34129 | 26231 | 35110 |
| stage_readback_forecast | 26690 | 41105 | 27835 | 41994 |
| sign_accept_forecast | 12751 | 12883 | 14041 | 14250 |
| project_forecast | 861 | 959 | 1893 | 2038 |
| retention | 389 | 563 | 1274 | 1539 |

## Peak process memory

| Role | Median MiB | Max MiB |
| --- | ---: | ---: |
| retention | 45 | 45 |
| scheduler | 411 | 414 |
| signer | 127 | 127 |
| source | 763 | 763 |
| stager | 645 | 645 |
| web | 65 | 70 |

## Bulk paths

The adjacent JSON records each table's row count, batches, seconds and throughput.

| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| acquire_admit | 163998 | 43 | 37.853 | 26.474 | 37.853 |
| sign_accept_executable | 15845 | 6 | 1.713 | 1.713 | 1.744 |
| sign_accept_forecast | 20067 | 7 | 2.749 | 2.749 | 2.924 |

The SQL server clock and the simulated cut use separate dates. ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. The fixture cut, first pull, finalization and display use one monotonic timeline.

## Source acquisition

The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.

| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |
| --- | ---: | ---: |
| cold | 812405 | 877191 |
| warm recovery | 975173 | 1000685 |
| warm | 735984 | 761125 |

| Stage | Median ms | Max ms |
| --- | ---: | ---: |
| admission | 3438 | 3595 |
| capture | 3966 | 8326 |
| complete | 528 | 572 |
| projection_rows | 3798 | 3929 |
| readback | 717 | 732 |
| snapshot | 7375 | 13683 |
| store_snapshot | 39003 | 59373 |
| verify | 7703 | 8281 |
