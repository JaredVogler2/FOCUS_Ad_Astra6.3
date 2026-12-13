# Synthetic staggered benchmark for staggered_50

Synthetic data only. The decision digest describes the executable plan.
Commit `9c1b9120c22502853137de0436040b167c4de594`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested native, ran native.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 6030 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"native","max_moves":0,"max_repairs":20,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off"}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 50 |
| all_jobs | 214697 |
| edges | 956932 |
| open_jobs | 214697 |
| people | 2886 |
| phases | 467005 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 1345636 | 1345636 |
| assembly | 76446 | 147186 |
| delay_repair | 330 | 107 |
| economic_redispatch | 273212 | 839693 |
| final_validation | 30843 | 119504 |
| first_pass | 519575 | 1598630 |
| load | 628903 | 620756 |
| neighborhoods | 0 | 0 |
| neutral_seed | 246362 | 758936 |
| schedule | 1233512 | 2376353 |
| search | 331 | 108 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Released work

214,697 jobs were known at the cut. Of these, 72,947 had reached their station load date and 141,750 awaited load. Other constraints still apply.
Costs and completion times cover released work only. Future work can change delivery.

## Optional Rust operations

- EXECUTABLE used 215268 Rust start-time sweeps.
- FORECAST used 628765 Rust start-time sweeps.
- Rust packed 972 dictionaries and restored 33. Python handled crew selection, booking and independent validation.

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `146eaf2afdb014d0a4b20cb5e6f947aea5e7f804a1f7245e73158c4966a9fa10`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
- FORECAST had 0 violations and 0 required skips. Decision digest `42baa34e16bfc3a7bb854c0e638d9516ac1f9ec0edfd90c4a60535a7ff88ee78`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
