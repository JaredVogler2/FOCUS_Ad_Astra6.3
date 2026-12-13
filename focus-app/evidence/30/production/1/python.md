# Synthetic production benchmark for production_1

Synthetic data only. The decision digest describes the executable plan.
Commit `59d0a9587201f4c22031ee17c4a0efd5423d2157`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 712 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"python","max_moves":0,"max_repairs":20,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off"}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 1 |
| all_jobs | 7500 |
| edges | 23846 |
| open_jobs | 5400 |
| people | 102 |
| phases | 13827 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 44869 | 44869 |
| assembly | 1177 | 2705 |
| delay_repair | 9 | 0 |
| economic_redispatch | 2611 | 10779 |
| final_validation | 854 | 1612 |
| first_pass | 4938 | 19723 |
| load | 26507 | 26685 |
| neighborhoods | 0 | 0 |
| neutral_seed | 2326 | 8882 |
| schedule | 33129 | 49326 |
| search | 9 | 0 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `ff567a63f3b51c167d3ca08c7031eb215d85bfa70e027eac49beb381861bf8cc`.
- Search ended with MOVE_LIMIT. Flags NO_COST_STEERING.
- FORECAST had 0 violations and 0 required skips. Decision digest `fe9b718b14f87ad9bd01f0cacb44424cfb1c3ebc16dbdd5ccbe66263bb4cbee6`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
