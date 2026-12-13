# Synthetic template benchmark for scale_51

Synthetic data only. The decision digest describes the executable plan.
Commit `59d0a9587201f4c22031ee17c4a0efd5423d2157`, dirty tree False.
Runner INTEL(R) XEON(R) PLATINUM 8573C, 4 vCPU, 16 GiB, Linux-6.18.64-x86_64-with-glibc2.41, Python 3.12.14.
Requested python, ran python.
Package lock `1a7fcbf8ea90d24dbe90bd4aaa1ce4d9aff8ecc7a57d066c1dcd0c117f9bf15d`.
Peak scheduler RSS 127 MiB.

## Configuration

```json
{"budget_seconds":{"EXECUTABLE":30,"FORECAST":30},"engine_requested":"python","max_moves":1,"max_repairs":20,"planning":"full","purposes":["EXECUTABLE","FORECAST"],"solver":"off"}
```

## Fleet

| Measure | Count |
| --- | ---: |
| aircraft | 51 |
| all_jobs | 714 |
| edges | 1732 |
| open_jobs | 714 |
| people | 108 |
| phases | 1618 |
| virtual_people | 90 |

## Stages

| Elapsed milliseconds | Executable | Forecast |
| --- | ---: | ---: |
| acquire_admit | 4776 | 4776 |
| assembly | 256 | 273 |
| delay_repair | 0 | 0 |
| economic_redispatch | 1052 | 1108 |
| final_validation | 211 | 178 |
| first_pass | 1986 | 2145 |
| load | 2907 | 2951 |
| neighborhoods | 878 | 991 |
| neutral_seed | 934 | 1036 |
| schedule | 6054 | 6384 |
| search | 878 | 991 |
| sign_accept_finalize | Unmeasured | Unmeasured |
| solver | 0 | 0 |
| stage_readback | Unmeasured | Unmeasured |

## Verification

- EXECUTABLE had 0 violations and 0 required skips. Decision digest `5aff65581409580942717bf8cc7314e9371d97406a48d64e26e8105aed84d139`.
- Search ended with MOVE_LIMIT. Flags none.
- FORECAST had 0 violations and 0 required skips. Decision digest `48e7b70c854782628de2ea80a04368ff6fb363654c31d151362c1ecfe6f3a3d5`.
- Search ended with MOVE_LIMIT. Flags none.
Scheduling settings RESEARCH_OVERRIDE with revision `244fae8625be89c16e06249727770940184c77380b9f3a62452f4fc26c2d0424`.

This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.
