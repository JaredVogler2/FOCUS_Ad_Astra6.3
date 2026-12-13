# Synthetic production benchmark for production_5

Synthetic data only. The decision digest describes the executable plan.
Commit `59d0a9587201f4c22031ee17c4a0efd5423d2157`, dirty tree True.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 2286 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"python","max_moves":0,"max_repairs":20,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off"}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 5 |
| all_jobs | 37500 |
| edges | 119495 |
| open_jobs | 27000 |
| people | 297 |
| phases | 69126 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 228800 | 228800 |
| assembly | 8058 | 28622 |
| delay_repair | 69 | 25 |
| economic_redispatch | 39044 | 200390 |
| final_validation | 11982 | 12145 |
| first_pass | 82141 | 342718 |
| load | 130898 | 133241 |
| neighborhoods | 0 | 0 |
| neutral_seed | 43032 | 142100 |
| schedule | 221848 | 505622 |
| search | 69 | 26 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `eabc047e647ad7e6674eeb885fdc2ea95311864d4ab232b91da0b3fc867b26de`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
- FORECAST had 0 violations and 0 required skips. Decision digest `17bf1632c98e517417f84d46ceae531293f475ea002f143220472f49509e1b94`.
- Search ended with MOVE_LIMIT. Flags FIRST_PASS_OVER_BUDGET.
Scheduling settings RESEARCH_OVERRIDE with revision `9a5d82a821e5d52345c67dd73085c37df33ca03e2f3d2263cf6c0a40e72757f7`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
