# D-36 · Same-model pricing for missing pairs

On December 13 the owner changed the unpriced-pair rule. This supersedes the historical exact-only result of A73 in [stage 14](../REPORT.md). All eight test aircraft now have a rate, including Qatar Airways and Turkish Airlines 787-10. The [export receipt](build-receipt.json) covers all 36 combinations of 12 mapped customer codes with the three models. Twenty-six have original operator rates and ten use model estimates. The original 94 operator observations are unchanged.

| 787 model | Distinct operators | Exact mean in USD per day | Display |
|---|---:|---:|---:|
| 8 | 31 | 77,681,721 / 1,550 | $50,117.24 |
| 9 | 52 | 20,429,194 / 325 | $62,859.06 |
| 10 | 11 | 1,417,483 / 22 | $64,431.05 |

Use an approved override or contract first, then the exact customer and aircraft model proxy. If there is no effective term, check for an exact operator rate in the same active revision. When the pair is absent, average the complete set of distinct operator observations for that one minor model. Each operator counts once, regardless of customer codes and fleet or order counts. A missing line mapping can use a single unambiguous work-census model for this estimate without guessing a customer. Invalid, conflicting and missing authority still surface as data issues.

The scheduler uses the exact mean in rational cents. S07 and CSV show four decimal places in USD for transport. The estimate has its own source reference with file hash, count, model and full fraction. A marked imported estimate must agree with a fresh calculation from that same reference. Estimate rows never enter the averaging population. The SQL source view, the original operator rate text and earlier sealed plan history stay unchanged. The optional exact-only mode reproduces the historical source coverage audit. A missing due or unknown finish still precludes a final penalty.

[SQL Server 2022 readback](sql-mean.json) verified the sealed and projected rows for an estimated 787-10 with a missing operator pair. The exact cost per minute was 70,874,150 / 15,840 cents. The source operator price field was NULL. The first SQL test attempted to supply file input to a SQL acquisition and was refused by the single-snapshot requirement. The corrected test changed one row of the disposable source, queried all feeds under the SQL reader and restored that row. Both SQL acquisition tests and five source reader tests passed on the fresh instance. The focused run passed 110 with those two SQL tests skipped offline.

```bash
python tools/build_economics_rows.py --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --aircraft tests/data/aircraft_with_unpriced.csv --out /tmp/FOCUS-D36 --scenario-key AIRLINE-PROXY-2026-11 --effective-from 2026-11-11T00:00:00Z --owner synthetic
python -m pytest -q tests/unit/test_economics*.py tests/unit/test_rate_file.py tests/integration/test_rate_table_sql.py tests/integration/test_economics_admission.py
```

## Integrity checks added with the scheduler

An active version must match its complete table hash. Imported estimates are checked against that version, selector scope and model. A missing operator pair can use a model mean when the higher-priority feeds are present or certified empty. An uncertified empty selector source raises ECON_SELECTOR_UNAVAILABLE. SQL Server tests covered both cases. Imported estimates retain an applicable booked liability and cannot change its currency. Querying a new customer returns a separate assumption for each of models 8, 9 and 10. The [scheduler evidence](../../15/REPORT.md) includes scarce-crew steering with those estimates.
