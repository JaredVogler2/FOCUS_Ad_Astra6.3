# Synthetic pipeline benchmark for dated-demo_50

Synthetic data only. The decision digest describes the executable plan.
Commit `fa4ae295ba7d29a908a27ed09e5cc8bf14097a4c`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 417 MiB.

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
| acquire_admit | 90086 | 90086 |
| assembly | 685 | 2381 |
| delay_repair | 0 | 0 |
| economic_redispatch | 3718 | 5429 |
| final_validation | 523 | 1407 |
| first_pass | 9593 | 11465 |
| load | 12926 | 12079 |
| neighborhoods | 0 | 0 |
| neutral_seed | 5875 | 6035 |
| project | 889 | 1050 |
| schedule | 26278 | 30931 |
| search | 45 | 59 |
| sign_accept_finalize | 8008 | 11563 |
| solver | 0 | 0 |
| stage_readback | 26022 | 28600 |
| store_and_verify | 1678 | 2458 |
| total | 25787 | 30574 |
| validate | 16067 | 25413 |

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
| Cold | 2.87 | 288.216702 | True | True |
| Warm with recovery | 3.36 | 343.076653 | True | True |
| Warm | 3.06 | 307.93971 | True | True |

The recovery sample interrupted the signer after durable acceptance, resumed the publication and replayed the same request. The replay left the evidence unchanged. Replay time follows the observed display.

## Pipeline steps

Process wall time includes startup and any interrupted attempt. The step duration stored in SQL covers the completed attempt. Values are in milliseconds.

| Step | Median step | Max step | Median wall | Max wall |
| --- | ---: | ---: | ---: | ---: |
| acquire_admit | 77613 | 90086 | 78816 | 91661 |
| schedule_executable | 26972 | 38695 | 28696 | 40834 |
| validate_executable | 23151 | 29408 | 24139 | 30732 |
| stage_readback_executable | 27805 | 44907 | 29341 | 45857 |
| sign_accept_executable | 8570 | 10303 | 9780 | 22621 |
| project_executable | 718 | 889 | 1661 | 1678 |
| schedule_forecast | 30931 | 37453 | 32672 | 39842 |
| validate_forecast | 31744 | 37531 | 32946 | 39408 |
| stage_readback_forecast | 29544 | 33476 | 30589 | 34957 |
| sign_accept_forecast | 11563 | 14543 | 12737 | 15370 |
| project_forecast | 1007 | 1050 | 1861 | 1913 |
| retention | 315 | 463 | 1212 | 1257 |

## Peak process memory

| Role | Median MiB | Max MiB |
| --- | ---: | ---: |
| retention | 45 | 45 |
| scheduler | 417 | 417 |
| signer | 127 | 127 |
| source | 763 | 763 |
| stager | 645 | 645 |
| web | 65 | 71 |

## Bulk paths

The adjacent JSON records each table's row count, batches, seconds and throughput.

| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| acquire_admit | 163998 | 43 | 39.366 | 31.946 | 39.366 |
| sign_accept_executable | 15845 | 6 | 2.232 | 1.638 | 2.232 |
| sign_accept_forecast | 20067 | 7 | 2.729 | 2.729 | 3.027 |

The SQL server clock and the simulated cut use separate dates. ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. The fixture cut, first pull, finalization and display use one monotonic timeline.

## Source acquisition

The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.

| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |
| --- | ---: | ---: |
| cold | 782794 | 863320 |
| warm recovery | 866282 | 892396 |
| warm | 866134 | 950740 |

| Stage | Median ms | Max ms |
| --- | ---: | ---: |
| admission | 3887 | 4199 |
| capture | 4471 | 4485 |
| complete | 681 | 785 |
| projection_rows | 3340 | 5033 |
| readback | 464 | 542 |
| snapshot | 7820 | 9391 |
| store_snapshot | 46458 | 58364 |
| verify | 9054 | 9533 |

## Timing and search flags

- The warm recovery sample recorded FIRST_PASS_OVER_BUDGET:EXECUTABLE.
