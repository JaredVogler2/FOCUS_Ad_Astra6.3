# Synthetic pipeline benchmark for dated-demo_50

Synthetic data only. The decision digest describes the executable plan.
Commit `3602dcf28b2e058cccbe44a742c3c184b0385518`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested native, ran native.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 415 MiB.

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
| acquire_admit | 57377 | 57377 |
| assembly | 228 | 217 |
| delay_repair | 0 | 0 |
| economic_redispatch | 2828 | 3335 |
| final_validation | 579 | 585 |
| first_pass | 5450 | 6447 |
| load | 8743 | 8903 |
| neighborhoods | 0 | 0 |
| neutral_seed | 2621 | 3111 |
| project | 656 | 1368 |
| schedule | 17387 | 18968 |
| search | 41 | 49 |
| sign_accept_finalize | 5870 | 9058 |
| solver | 0 | 0 |
| stage_readback | 20251 | 22524 |
| store_and_verify | 1582 | 1946 |
| total | 17094 | 18693 |
| validate | 10126 | 14601 |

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
| Cold | 1.91 | 196.005886 | True | True |
| Warm with recovery | 2.01 | 201.17251 | True | True |
| Warm | 2.46 | 239.011332 | True | True |

The recovery sample interrupted the signer after durable acceptance, resumed the publication and replayed the same request. The replay left the evidence unchanged. Replay time follows the observed display.

## Pipeline steps

Process wall time includes startup and any interrupted attempt. The step duration stored in SQL covers the completed attempt. Values are in milliseconds.

| Step | Median step | Max step | Median wall | Max wall |
| --- | ---: | ---: | ---: | ---: |
| acquire_admit | 59929 | 78852 | 61219 | 79731 |
| schedule_executable | 17387 | 19102 | 18053 | 19868 |
| validate_executable | 10631 | 12153 | 10897 | 12438 |
| stage_readback_executable | 21421 | 27100 | 22328 | 28008 |
| sign_accept_executable | 5870 | 6830 | 7920 | 10893 |
| project_executable | 691 | 924 | 1469 | 1664 |
| schedule_forecast | 20144 | 24562 | 20705 | 25208 |
| validate_forecast | 14601 | 15082 | 14941 | 15375 |
| stage_readback_forecast | 24275 | 25219 | 25149 | 26240 |
| sign_accept_forecast | 9058 | 11154 | 9814 | 11967 |
| project_forecast | 1068 | 1368 | 2069 | 2537 |
| retention | 207 | 583 | 1190 | 1388 |

## Peak process memory

| Role | Median MiB | Max MiB |
| --- | ---: | ---: |
| retention | 45 | 45 |
| scheduler | 413 | 415 |
| signer | 127 | 127 |
| source | 764 | 764 |
| stager | 645 | 645 |
| web | 65 | 70 |

## Bulk paths

The adjacent JSON records each table's row count, batches, seconds and throughput.

| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| acquire_admit | 163998 | 43 | 21.814 | 22.472 | 31.032 |
| sign_accept_executable | 15845 | 6 | 1.245 | 1.417 | 1.786 |
| sign_accept_forecast | 20067 | 7 | 2.338 | 2.338 | 2.869 |

The SQL server clock and the simulated cut use separate dates. ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. The fixture cut, first pull, finalization and display use one monotonic timeline.

## Source acquisition

The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.

| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |
| --- | ---: | ---: |
| cold | 693978 | 773107 |
| warm recovery | 1060245 | 1083063 |
| warm | 592443 | 609764 |

| Stage | Median ms | Max ms |
| --- | ---: | ---: |
| admission | 3227 | 3232 |
| capture | 3695 | 3926 |
| complete | 397 | 565 |
| projection_rows | 2801 | 2811 |
| readback | 465 | 654 |
| snapshot | 7258 | 7361 |
| store_snapshot | 35592 | 50516 |
| verify | 6469 | 9826 |
