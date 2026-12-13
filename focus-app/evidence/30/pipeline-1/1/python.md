# Synthetic pipeline benchmark for production_1

Synthetic data only. The decision digest describes the executable plan.
Commit `7cc17b4b65e79367efc622d9e7dafebc5fa74f27`, dirty tree True.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 488 MiB.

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
| acquire_admit | 58988 | 58988 |
| assembly | 676 | 2289 |
| delay_repair | 3 | 0 |
| economic_redispatch | 2436 | 6801 |
| final_validation | 426 | 1359 |
| first_pass | 5067 | 14469 |
| load | 17444 | 13065 |
| neighborhoods | 0 | 0 |
| neutral_seed | 2630 | 7650 |
| project | 789 | 1230 |
| schedule | 26261 | 34501 |
| search | 60 | 30 |
| sign_accept_finalize | 6525 | 13102 |
| solver | 0 | 0 |
| stage_readback | 25464 | 35920 |
| store_and_verify | 1664 | 2381 |
| total | 25717 | 34115 |
| validate | 22278 | 35367 |

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `ff567a63f3b51c167d3ca08c7031eb215d85bfa70e027eac49beb381861bf8cc`.
- Search ended with MOVE_LIMIT. Flags NO_COST_STEERING.
- FORECAST had 0 violations and 0 required skips. Decision digest `fe9b718b14f87ad9bd01f0cacb44424cfb1c3ebc16dbdd5ccbe66263bb4cbee6`.
- Search ended with MOVE_LIMIT. Flags none.
