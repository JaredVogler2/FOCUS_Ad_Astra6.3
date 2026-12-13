# Synthetic template benchmark for scale_300

Synthetic data only. The decision digest describes the executable plan.
Commit `c4c8b753462663aa942ef6c8c4c3d7532f33892a`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 441 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"python","max_moves":0,"max_repairs":20,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"on"}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 300 |
| all_jobs | 4200 |
| edges | 10209 |
| open_jobs | 4200 |
| people | 513 |
| phases | 9537 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 19654 | 19654 |
| assembly | 2767 | 2033 |
| delay_repair | 1 | 0 |
| economic_redispatch | 16429 | 18788 |
| final_validation | 1177 | 1222 |
| first_pass | 28452 | 34951 |
| load | 12992 | 12866 |
| neighborhoods | 0 | 0 |
| neutral_seed | 12022 | 16162 |
| schedule | 44330 | 50099 |
| search | 1 | 0 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `04d39e90563d787f60d7a0f956f646e15415215c7c22ee644dd1da4b91b518dc`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
- FORECAST had 0 violations and 0 required skips. Decision digest `9a66531af44b9d374503d22430656beff531886349a5d6641c8b75cccde8568c`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
