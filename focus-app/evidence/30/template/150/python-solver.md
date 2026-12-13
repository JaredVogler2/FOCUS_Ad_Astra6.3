# Synthetic template benchmark for scale_150

Synthetic data only. The decision digest describes the executable plan.
Commit `c4c8b753462663aa942ef6c8c4c3d7532f33892a`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 257 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"python","max_moves":0,"max_repairs":20,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"on"}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 150 |
| all_jobs | 2100 |
| edges | 5103 |
| open_jobs | 2100 |
| people | 258 |
| phases | 4767 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 13877 | 13877 |
| assembly | 993 | 1007 |
| delay_repair | 0 | 0 |
| economic_redispatch | 5260 | 5598 |
| final_validation | 787 | 687 |
| first_pass | 9334 | 10391 |
| load | 10851 | 10943 |
| neighborhoods | 0 | 0 |
| neutral_seed | 4073 | 4793 |
| schedule | 21298 | 22399 |
| search | 0 | 0 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `7a46391168e430361940922afed2a57de6105ca7726747801663d88da77d894b`.
- Search ended with MOVE_LIMIT. Flags none.
- FORECAST had 0 violations and 0 required skips. Decision digest `41615cd271f5e653b4260619704ae3a8c44d83822c5c0e871e5e3f037cea8d9d`.
- Search ended with MOVE_LIMIT. Flags none.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
