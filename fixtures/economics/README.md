# Economics fixtures

| File | What it is | Used for |
| --- | --- | --- |
| `airline_economic_proxy.csv` | **The owner's rate table** (supplied 2026-11-11, derived from public data; the owner approved keeping it in the repository). 94 rows, 63 operator airlines × 787 minor model. | The only source of the daily late-delivery rate: column `daily_airline_economic_proxy_usd` ($39,010.36–$84,372.07/day). Owner decision D-31. |
| `ticket_revenue_proxy.csv` | The earlier ticket-revenue estimate (superseded as a rate on 2026-11-11). Customer codes, airline names and firm open orders by minor model (30 Sep 2026). | Only the synthetic fleet's customer/model **mix** (aircraft are drawn in proportion to open orders). Never a rate. |
| `customer_operator_map.csv` | Exact-match list `CustomerCode,RateCustomer` joining the build data's customer codes to the operator names the rate table uses. Built by exact string equality from the two files above — no fuzzy matching. | `tools/build_economics_rows.py --customers`. |

## Stored in SQL Server (what the objective function reads)

The rate table and the customer list are not only files in this repository: they are stored in SQL Server as immutable,
hash-verified revisions, and every pre-shift source run captures the active revision.

| SQL Server object | Holds |
| --- | --- |
| `focus.EconomicRateTable` | One row per revision: the exact bytes of both files (`COMPRESS`ed), their SHA-256, counts (94 rates, 63 operators, 12 customer codes), lowest/highest rate, `ASSUMED` authority, decision `D-31` |
| `focus.EconomicRate` | One row per operator airline × minor model: `OperatorName`, `MinorModel` (8/9/10), `MinorModelText`, `DailyRateText` exactly as in the file, `DailyRate decimal(19,4)` |
| `focus.EconomicCustomerOperator` | One row per customer code → operator airline |
| `focus.EconomicRateTableHead` / `focus.EconomicRateTableActivation` | The active revision per scope (forward-only) and the history of activations |
| `focus.vActiveEconomicRate`, `focus.vActiveCustomerOperator`, `focus.vActiveCustomerModelRate` | The active rates, customer list, and every customer × minor model with its rate or `UNPRICED_OPERATOR_MODEL` |

How it gets there:

- **Verification and fixture databases:** `tools/economics_seed.py` turns the two files into
  `sql/seed/01_airline_economic_proxy.sql` (ASCII only; the exact file bytes travel as base64 and are hashed by the
  engine). `tools/verify_sql_server.sh` applies it to every disposable SQL Server 2022 database, and
  `sql/tests/12_economics_rate_table_test.sql` checks all 94 rows. CI fails if the seed is stale
  (`python tools/economics_seed.py --check`).
- **Production:** an authorized operator in role `focus_rate_loader` runs `python -m focus.cli rates load --rates
  airline_economic_proxy.csv --customers customer_operator_map.csv --scope <scope> --key AIRLINE-PROXY-2026-11
  --decision D-31 --activate` (same parse rules, same procedures), then `rates verify` (re-reads the stored bytes and must
  reproduce every row).
- **Use:** admission captures the active revision (datasets `econ_rate_table`, `econ_customer_operator`) and refuses to
  price an aircraft whose `CUSTOMER_MODEL` term differs from the stored rate (`RATE_TABLE_MISMATCH`); the S07 row records
  `RateTableId`, `OperatorName` and `RateTableRateText`, and a database CHECK refuses a priced row that disagrees.

## Rules (from `docs/reference/05_ECONOMIC_OBJECTIVE.md`)

- Daily rate = `daily_airline_economic_proxy_usd` for the aircraft's operator airline and minor model. No other column is
  used. Rates are `ASSUMED` planning values, never contractual liability (OD-12 open).
- Due = CS744 planned unload + 2 days, to the end of that local day. Lateness begins the next minute. No other grace.
- No cap. Cost = daily rate × minutes late ÷ 1,440, exact.
- An operator/model pair with no row has **no rate**: the aircraft is listed every run and its cost stays unknown until
  the owner supplies a row or a rule (DEC-35). Never an average, a median, another model or another airline.

## Known gaps in the table (verified)

| Customer and minor model | Open orders | Rate |
| --- | ---: | --- |
| Qatar Airways 787-10 | 75 | none in the table |
| Turkish Airlines 787-10 | 15 | none in the table |

Together 90 of the 509 open orders (18%). The synthetic fleet gives these pairs no aircraft (so the fixture forecast can
reach `cost_steering = full`); on real data such an aircraft is listed as unpriced.

## Caveats carried from the owner's table

- 92 rows say "Operator may differ from contractual buyer": the table is keyed by the airline that flies the aircraft. An
  aircraft whose customer is a lessor or another buyer has no row under that name.
- One row is a planned cabin layout (Air Canada 787-10) and one a leased aircraft (IndiGo 787-9).
- The source file's liquidated-damages estimates and hypothetical caps are not used and not kept (they implied a 14-day
  grace period that the owner confirmed is not real).
