# Economics fixtures

| File | What it is | Used for |
| --- | --- | --- |
| `airline_economic_proxy.csv` | **The owner's rate table** (supplied 2026-11-11, derived from public data; the owner approved keeping it in the repository). 94 rows, 63 operator airlines × 787 minor model. | The only source of the daily late-delivery rate: column `daily_airline_economic_proxy_usd` ($39,010.36–$84,372.07/day). Owner decision D-31. |
| `ticket_revenue_proxy.csv` | The earlier ticket-revenue estimate (superseded as a rate on 2026-11-11). Customer codes, airline names and firm open orders by minor model (30 Sep 2026). | Only the synthetic fleet's customer/model **mix** (aircraft are drawn in proportion to open orders). Never a rate. |
| `customer_operator_map.csv` | Exact-match list `CustomerCode,RateCustomer` joining the build data's customer codes to the operator names the rate table uses. Built by exact string equality from the two files above — no fuzzy matching. | `tools/build_economics_rows.py --customers`. |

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
