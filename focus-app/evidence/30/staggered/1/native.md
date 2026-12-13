# Synthetic staggered benchmark for staggered_1

Synthetic data only. The decision digest describes the executable plan.
Commit `19e73a29c6b5f83c04fddebdebc1fb4f72c824e6`, dirty tree True.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested native, ran native.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 564 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"native","max_moves":0,"max_repairs":20,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off"}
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
| acquire_admit | 62575 | 62575 |
| assembly | 945 | 4105 |
| delay_repair | 7 | 0 |
| economic_redispatch | 3104 | 18211 |
| final_validation | 1003 | 4958 |
| first_pass | 6267 | 25603 |
| load | 30147 | 31378 |
| neighborhoods | 0 | 0 |
| neutral_seed | 3145 | 7362 |
| schedule | 37561 | 61204 |
| search | 7 | 0 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Released work

4,688 jobs were known at the cut. Of these, 1,313 had reached their station load date and 3,375 awaited load. Other constraints still apply.
Costs and completion times cover released work only. Future work can change delivery.

## Optional Rust operations

- EXECUTABLE used 1226 Rust start-time sweeps.
- FORECAST used 11752 Rust start-time sweeps.
- Rust packed 0 dictionaries and restored 0. Python handled crew selection, booking and independent validation.

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `cbf08527b0eaaa89f2a846e3a5e9cda25a892d49ca7dc4155b0414f028354e61`.
- Search ended with MOVE_LIMIT. Flags NO_COST_STEERING.
- FORECAST had 0 violations and 0 required skips. Decision digest `b59c7551b3737e6acf4b7e94e8105d26e60208e564e89af59119423960bd5f9a`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
