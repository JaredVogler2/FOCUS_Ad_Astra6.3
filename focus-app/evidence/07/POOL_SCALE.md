# Synthetic workforce pool scaling

Measured with CPython 3.12.14 on Linux x86_64.
Each row uses two fresh processes, run sequentially in opposite orders with Python hash seeds 0 and 1.
Only `build_pools` is timed. Both runs include the complete in-memory census, roster and shift inputs.
This measures shared workforce capacity preparation. It provides no end-to-end scheduling or publication time.

| Lines | Tasks | Rostered people | Days | Run 1 ms | Run 2 ms | Median ms | Peak before MiB | Peak through build MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 7,501 | 990 | 90 | 1,279.2 | 1,114.7 | 1,197.0 | 26.4 | 115.3 |
| 10 | 75,010 | 990 | 90 | 1,284.3 | 1,404.4 | 1,344.4 | 93.2 | 181.2 |
| 25 | 187,525 | 990 | 90 | 1,283.6 | 1,432.4 | 1,358.0 | 223.3 | 305.2 |
| 50 | 375,050 | 990 | 90 | 1,398.3 | 1,700.1 | 1,549.2 | 428.2 | 505.7 |
| 50 | 375,050 | 90 | 90 | 485.3 | 462.4 | 473.8 | 427.2 | 439.1 |
| 50 | 375,050 | 990 | 7 | 383.3 | 372.5 | 377.9 | 427.9 | 432.4 |

Peak columns are the larger Linux process high-water marks from `getrusage` at each checkpoint.
They include the interpreter, imports, retained four-column source rows and census indexes.
The difference between peaks does not measure allocations attributable to pool construction.

## Expected / observed counts

Both processes must match the independent counts, per-purpose caps and virtual support rules.
The final column is the first 16 hex digits of SHA-256 over ordered canonical pool, member and support flag records.
The script checks the complete digest across seeds after timing and memory sampling.

| Lines | People | Days | Tasks | Pools | Member rows | Executable rows | Exclusions | Support flags | Digest prefix |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 990 | 90 | 7,501 / 7,501 | 1,620 / 1,620 | 97,182 / 97,182 | 88,272 / 88,272 | 18 / 18 | 450 / 450 | `9ec31e22661c2cdd` |
| 10 | 990 | 90 | 75,010 / 75,010 | 1,620 / 1,620 | 97,182 / 97,182 | 88,272 / 88,272 | 18 / 18 | 4,500 / 4,500 | `9625b98c3f7e5d87` |
| 25 | 990 | 90 | 187,525 / 187,525 | 1,620 / 1,620 | 97,182 / 97,182 | 88,272 / 88,272 | 18 / 18 | 11,250 / 11,250 | `560ea33b24aec59f` |
| 50 | 990 | 90 | 375,050 / 375,050 | 1,620 / 1,620 | 97,182 / 97,182 | 88,272 / 88,272 | 18 / 18 | 22,500 / 22,500 | `c15a6363e538bb5f` |
| 50 | 90 | 90 | 375,050 / 375,050 | 1,620 / 1,620 | 16,182 / 16,182 | 7,272 / 7,272 | 18 / 18 | 22,500 / 22,500 | `e1e4a163f66adcf8` |
| 50 | 990 | 7 | 375,050 / 375,050 | 126 / 126 | 7,542 / 7,542 | 6,849 / 6,849 | 18 / 18 | 22,500 / 22,500 | `663c9c4d999a7b59` |

## What the benchmark checks

- Each synthetic line contributes 7,501 unique tasks, with 3,000 complete and 4,501 open. The largest case reconciles 150,000 complete and 225,050 admitted jobs. The same people serve all lines.
- Three shifts per local day each have three rostered teams and three virtual teams. One member per rostered group lacks an assignment and stays forecast only. On the first day one other person is absent and another is on leave in each group. Each rostered member has 30 authorized overtime minutes. Virtual members have zero.
- For group size G and D days, expect 18D pools, 9(GD − 2) physical and 90D virtual member rows. Subtract 9D roster-only rows from physical rows for executable membership. Each cap is the floor of 85% of the distinct membership for that purpose. Scenario counts equal forecast counts.
- Of each line's open tasks, 450 are split evenly across MHE, PSC and TST. They remain visible with an executable resource gap. The test checks the union of required codes for each of those teams.
- The four fleet sizes hold workforce and horizon constant. The last two cases independently shorten the roster and horizon at full census size. The fixture shift and requirements adapters supply geometry and codes. Data transfer, census preparation, real calendar and qualification processing, crew selection, optimization, validation, SQL writes and publication are outside the timer.

## Reproduce from focus-app

```bash
python -m evidence.07.pool_scale > evidence/07/POOL_SCALE.md
```
