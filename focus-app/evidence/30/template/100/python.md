# Synthetic template benchmark for scale_100

Synthetic data only. The decision digest describes the executable plan.
Commit `c4c8b753462663aa942ef6c8c4c3d7532f33892a`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 190 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"python","max_moves":0,"max_repairs":20,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off"}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 100 |
| all_jobs | 1400 |
| edges | 3401 |
| open_jobs | 1400 |
| people | 177 |
| phases | 3177 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 7783 | 7783 |
| assembly | 861 | 916 |
| delay_repair | 0 | 0 |
| economic_redispatch | 2571 | 2621 |
| final_validation | 646 | 739 |
| first_pass | 4984 | 5414 |
| load | 5837 | 5981 |
| neighborhoods | 0 | 0 |
| neutral_seed | 2412 | 2792 |
| schedule | 11773 | 12362 |
| search | 0 | 0 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `91381c1748500f06ad0807b794394feecb6134879fb9a4ac3d78d64f795ec9eb`.
- Search ended with MOVE_LIMIT. Flags none.
- FORECAST had 0 violations and 0 required skips. Decision digest `4843ec09f5a89c90324d9dacbd7d4885ab468887baa8b12b8922998472072af2`.
- Search ended with MOVE_LIMIT. Flags none.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
