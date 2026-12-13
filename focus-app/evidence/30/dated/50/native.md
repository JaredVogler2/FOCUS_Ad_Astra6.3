# Synthetic dated benchmark for dated_50

Synthetic data only. The decision digest describes the executable plan.
Commit `9e36c375f1ff11bc52740a945f986aa65637ed1c`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested native, ran native.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 6154 MiB.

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
| acquire_admit | 1256334 | 1256334 |
| assembly | 90629 | 178778 |
| delay_repair | 603 | 0 |
| economic_redispatch | 317325 | 1057404 |
| final_validation | 39731 | 81222 |
| first_pass | 665643 | 2082847 |
| load | 666540 | 664954 |
| neighborhoods | 0 | 0 |
| neutral_seed | 348317 | 1025443 |
| schedule | 1456597 | 2948179 |
| search | 604 | 0 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Released work

214,697 jobs were known at the cut. Of these, 72,947 had reached their station load date and 141,750 awaited load. Other constraints still apply.
Costs and completion times cover released work only. Future work can change delivery.

## Optional Rust operations

- EXECUTABLE used 215268 Rust start-time sweeps.
- FORECAST used 658541 Rust start-time sweeps.
- Rust packed 999 dictionaries and restored 33. Python handled crew selection, booking and independent validation.

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `79b47c3b8cab71b17d3a8a4f94e5b652723b5a58bc370ddb901debe5bf7e9525`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
- FORECAST had 0 violations and 0 required skips. Decision digest `cde5db535d8d52081cc0e365a51acd4c64f22fcbf210f4f9fb1aa78b7f88e9a8`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
