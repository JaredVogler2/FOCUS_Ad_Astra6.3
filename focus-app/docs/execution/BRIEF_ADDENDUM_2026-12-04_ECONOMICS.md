# Owner brief addendum of 2026-12-04 — economics per line, customer and minor model

This record answers Addendum 1 of the owner brief (`focus-app/docs/execution/OWNER_BRIEF_2026-12-04.md:43`). It says what
the repository already holds, what it lacks, where the specification already provides the table the owner asks for,
and whether the owner's description of the penalty proxy agrees with the decision the owner recorded on 2026-11-11
(D-31). It follows decision A-02 (`focus-app/docs/execution/DECISIONS.md:14`): a recorded owner decision stays in force
until the owner changes it explicitly; nothing is silently applied or silently dropped.

Words used below:

- **Line** or **line number**: the number of one aircraft in the factory (for example 1301).
- **Customer code**: the short code of the airline that ordered the aircraft (for example `BA`).
- **Operator**: the airline name the owner's rate table uses (for example `British Airways`). A fixed list joins a
  customer code to an operator.
- **Minor model**: 787-8, 787-9 or 787-10 (stored as 8, 9 or 10).
- **Daily rate**: the dollars one late day of one aircraft costs in the plan. Cost = daily rate × minutes late ÷ 1,440.
- **Due**: planned unload at control station 744 plus 2 days, to the end of that local day.
- **Census line**: an aircraft line in a planning run's data snapshot, that is "every line with any non-complete job at
  the cut" (`schema/tables/05_focus_snapshot_work.yaml:15`); every such line gets one economics row.
- **Term row**: one row of the company's economics data that gives the daily rate for a customer code and minor model
  (or for one line or one contract).
- **Unpriced**: no daily rate can be found for the aircraft; its late cost is shown as unknown, never as zero.
- **Stage**: one numbered step of the build plan (`prompts/NN_*.md`); the stage that builds a part owns it.

Every statement about the specification gives the file (path from the repository root) and line. Line numbers are
those of the specification commit `d6ba4aaa`; no specification file outside `focus-app/` has changed since (checked with
`git diff --name-only d6ba4aa HEAD` at HEAD `6dc2adc` and again at `c5088e6`, the commit that added this record).
Files under `focus-app/` are cited as they stand at that HEAD. All numbers were recomputed from the primary files with
exact arithmetic (`decimal.Decimal`, `fractions.Fraction`). "Observation from the rows" marks an arithmetic relation
proven from the files; it is never a claim about how the owner made a figure.

## 1. The owner's words

> There also must be a table of economics per line number/customer/minor model. Let me know if you do not already have
> this data. As a proxy for late penalties we were looking at the price per customer, the minor model number of seats
> there are per typical customer of each minor model to imply a total cost to fill the aircraft of passengers and
> associate that as lost revenue per aircraft late.

(Recorded verbatim at `focus-app/docs/execution/OWNER_BRIEF_2026-12-04.md:43`; spelling is the owner's.)

## 2. Answer in short

1. The specification already defines the table: `focus.SnapshotAircraftEconomics`, one row per aircraft line, with
   customer code, minor model, operator, daily rate and due (`schema/tables/07_focus_snapshot_economics.yaml:7`, `:17`,
   `:29-30`, `:38`, `:48`, `:52`).
2. The repository holds the owner's rate table (94 rates, 63 operators), a 12-code customer list, and an earlier
   ticket-revenue file with seats, fares and open orders for those 12 customers (509 open orders).
3. It does not hold the real line-to-customer assignment, rates for Qatar Airways 787-10 and Turkish Airlines 787-10
   (90 of 509 open orders), contract terms, or seats and fares for the other 51 operators.
4. The specified dashboard and API do not show customer and minor model next to the rate on one per-line table. A
   small addition is proposed (section 6a).
5. The daily rate in force stays the owner's 2026-11-11 choice, column `daily_airline_economic_proxy_usd` (D-31). The
   addendum describes a seats-times-price figure; of the repository's files, only the earlier ticket-revenue file holds
   seats and fares (observation from the rows, section 4), and the owner's rate table has no seat or fare column.
   Whether the addendum changes D-31 is asked once (BA-1); until the owner answers, nothing changes.

## 3. Clause by clause

Classifications follow `focus-app/docs/execution/BRIEF_RECONCILIATION.md:5-12`: **SPEC_MORE_DETAILED** (covered, in
more detail), **NOT_IN_SPEC**, **CONFLICT**; plus **AMBIGUOUS** (the words allow two readings, one of which conflicts
with a recorded decision).

| Clause | What the specification has (file:line) | Classification | Default in force | What the build does, and in which stage |
| --- | --- | --- | --- | --- |
| "There also must be a table of economics per line number/customer/minor model" | Stored per-line table `focus.SnapshotAircraftEconomics`: "grain: one row per (SnapshotId, LineNumber) for every census line" (`schema/tables/07_focus_snapshot_economics.yaml:17`), with `CustomerCode` (`:29`), `MinorModel` (`:30`), `DailyRateText` (`:38`), `OperatorName` (`:48`), `DueUtc` (`:52`). Source table per selector `WEB_APP.FOCUS_SOL_TESTING2_EconomicsTerm` with `CustomerCode`, `MinorModel`, `LineNumber` "for aircraft overrides" and `DailyRate` (`schema/tables/01_source_web_app.yaml:654`, `:673`, `:676-677`, `:683`). The API line list has no customer or minor model: "lines[{line, rate_authority, daily_rate_cents, …}]" (`docs/reference/11_UI_AND_API.md:352`). | SPEC_MORE_DETAILED for the stored table; NOT_IN_SPEC for one screen that shows customer and minor model next to the rate | Build as specified | Stage 06 stores the rate table and writes term rows; stage 14 writes the per-line rows; stage 19 writes the per-plan outcome; stages 26 and 27 serve and show them. Proposed addition G-A1 (section 6a) in stages 26 and 27. |
| "Let me know if you do not already have this data." | Asking the owner for missing rows is the recorded practice: "Build rows from the owner's table; ask for missing rows; leave unknown unknown" (`docs/reference/04_DECISIONS_AND_LESSONS.md:260`); "ask the owner for missing rows (DEC-35)" (`docs/reference/05_ECONOMIC_OBJECTIVE.md:209`). | SPEC_MORE_DETAILED | Missing pairs stay unpriced and listed every run (`docs/reference/05_ECONOMIC_OBJECTIVE.md:33`) | This record answers it (sections 4 and 6b); open items BA-4 and BA-5. |
| "As a proxy for late penalties we were looking at the price per customer, the minor model number of seats … to imply a total cost to fill the aircraft of passengers" | D-31: "Column `daily_airline_economic_proxy_usd` of the owner's rate table" (`docs/reference/04_DECISIONS_AND_LESSONS.md:221-222`); "No other column of the table is used." (`docs/reference/05_ECONOMIC_OBJECTIVE.md:33`). Seats and fares exist only in the earlier file: "The earlier ticket-revenue estimate (superseded as a rate on 2026-11-11). … Never a rate." (`fixtures/economics/README.md:6`). | AMBIGUOUS (section 7) | D-31 column (A-02 point 5, `focus-app/docs/execution/DECISIONS.md:14`) | No change. Asked once (BA-1, BA-2). No alternative is built until the owner says which figure is meant. |
| "and associate that as lost revenue per aircraft late." | Cost is per late day, pro rata by the minute: "daily rate × minutes late ÷ 1,440" (`docs/reference/05_ECONOMIC_OBJECTIVE.md:24`); policy `economics.penalty_curve` = "LINEAR_DAILY" (`docs/reference/03_POLICY_REGISTRY.md:158`). | AMBIGUOUS: "per aircraft late" may mean once per late aircraft, which would conflict with the linear daily curve | Per late day, pro rata (D-31) | No change. Asked in BA-2. |

## 4. The data the repository holds

`fixtures/economics/` holds four files: `README.md` (62 lines) and three CSV files. Counts are recounted from the files
(script `recheck.py`, see the end of this record).

| File | Data rows | Columns | What it holds | What it is used for |
| --- | ---: | ---: | --- | --- |
| `airline_economic_proxy.csv` | 94 | 7 | The owner's rate table: one row per operator and minor model (63 operators; 31 rows of 787-8, 52 of 787-9, 11 of 787-10). Header: `operator,minor_model,mission_profile,estimated_flights_per_day,expected_ticket_sales_usd_per_day,daily_airline_economic_proxy_usd,caveat` (`fixtures/economics/airline_economic_proxy.csv:1`). Daily rate $39,010.36 to $84,372.07. No seat, fare or load-factor column. | "The only source of the daily late-delivery rate: column `daily_airline_economic_proxy_usd`" (`fixtures/economics/README.md:5`). |
| `customer_operator_map.csv` | 12 | 2 | `CustomerCode,RateCustomer`: one operator name per customer code. All 12 names appear exactly as operators in the rate table. | "Exact-match list … no fuzzy matching" (`fixtures/economics/README.md:7`). |
| `ticket_revenue_proxy.csv` | 28 | 27 | The earlier ticket-revenue estimate: per customer code and minor model, seats by cabin, `total_seats`, one fare per cabin, load factor, `revenue_per_flight_usd`, `ticket_revenue_usd_per_day` and `open_orders` (509 in all: 0 for 787-8, 237 for 787-9, 272 for 787-10). 12 customer codes, the same 12 as the customer list. | "Only the synthetic fleet's customer/model **mix** … Never a rate." (`fixtures/economics/README.md:6`). |

**The earlier ticket-revenue file is never a rate.** The specification says so in several places: "Never a rate."
(`fixtures/economics/README.md:6`); "Ticket-revenue rates were 2.7–5.2× the owner's proxy … (used only for the synthetic
open-order mix)" (`docs/reference/05_ECONOMIC_OBJECTIVE.md:257-258`); "L-14 The penalty rate was replaced … Dollar
figures in reports before 2026-11-11 are superseded." (`docs/reference/04_DECISIONS_AND_LESSONS.md:371-372`); conflict
X-20 "Ticket-revenue rates … The decisions win; reports are historical." (`docs/reference/04_DECISIONS_AND_LESSONS.md:560`).

**How the two money columns of the owner's rate table relate (observation from the rows).** In all 94 rows,
`daily_airline_economic_proxy_usd` = 0.15 × `expected_ticket_sales_usd_per_day` + K, rounded half-up to cents, with
K = 6,000 for 787-8, 7,400 for 787-9 and 8,000 for 787-10. Half-up rounding (halves of a cent rounded up) reproduces
94 of 94 rows; half-even rounding (halves rounded to the even cent) reproduces 80. So the daily rate is between 16.5713% (British Airways 787-10) and 17.8556% (Air Premia 787-9) of the
expected daily ticket sales on the same row; put the other way, expected sales are 5.6005 to 6.0345 times the rate.
The 94 rows give 91 different ratios, so the rate is not a fixed share. The repository does not say how the owner made
either column; the only statement is "supplied 2026-11-11, derived from public data" (`fixtures/economics/README.md:5`).
How the owner derived the figures is not stated in the repository.

**How the earlier ticket-revenue file is built (observation from the rows).** In all 28 rows, `total_seats` is the sum
of the four cabin seat counts, and `revenue_per_flight_usd` = Σ (seats × cabin fare) × load factor ÷ 100, rounded to
whole dollars (half-even reproduces 28 of 28; the largest gap before rounding is $0.50). That is a seats-times-price
quantity of the kind the addendum describes, with a load factor applied. Each customer has one fare set, the same for
all its minor models; 6 rows mark the fare confidence "low" or "low (premium economy benchmark)" (EY, BR, KE).

**Per customer code and minor model.** Every customer on the list × each minor model: 36 rows, as the specified view
`focus.vActiveCustomerModelRate` lists them (`sql/programmability/12_economics.sql:36-51`). Seats and open orders come
from `ticket_revenue_proxy.csv`; the daily rate in force and the expected ticket sales come from
`airline_economic_proxy.csv`. "no row" = the pair has no row in the ticket file. UNPRICED = the operator has no row for
that minor model in the owner's rate table.

| Customer code | Airline (operator) | Minor model | Seats | Open orders | Daily rate in force (USD) | Expected ticket sales per day (USD) |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| AA | American Airlines | 787-8 | 234 | 0 | 53,418.84 | 316,125.60 |
| AA | American Airlines | 787-9 | 244 | 19 | 70,379.37 | 419,862.45 |
| AA | American Airlines | 787-10 | no row | no row | UNPRICED | — |
| AC | Air Canada | 787-8 | 255 | 0 | 55,264.43 | 328,429.50 |
| AC | Air Canada | 787-9 | 298 | 0 | 68,206.66 | 405,377.70 |
| AC | Air Canada | 787-10 | 332 | 14 | 81,276.56 ¹ | 488,510.40 |
| BA | British Airways | 787-8 | 204 | 0 | 56,865.89 | 339,105.90 |
| BA | British Airways | 787-9 | 215 | 0 | 74,290.25 | 445,935.00 |
| BA | British Airways | 787-10 | 251 | 38 | 84,372.07 | 509,147.10 |
| BR | EVA Air | 787-8 | no row | no row | UNPRICED | — |
| BR | EVA Air | 787-9 | 278 | 8 | 63,958.88 | 377,059.20 |
| BR | EVA Air | 787-10 | 342 | 4 | 55,301.79 | 315,345.24 |
| EY | Etihad Airways | 787-8 | no row | no row | UNPRICED | — |
| EY | Etihad Airways | 787-9 | 303 | 4 | 64,300.66 | 379,337.70 |
| EY | Etihad Airways | 787-10 | 336 | 19 | 53,569.98 | 303,799.86 |
| JL | Japan Airlines | 787-8 | 186 | 0 | 46,167.96 | 267,786.40 |
| JL | Japan Airlines | 787-9 | 195 | 10 | 64,281.13 | 379,207.50 |
| JL | Japan Airlines | 787-10 | no row | no row | UNPRICED | — |
| KE | Korean Air | 787-8 | no row | no row | UNPRICED | — |
| KE | Korean Air | 787-9 | 278 | 6 | 58,383.07 | 339,887.10 |
| KE | Korean Air | 787-10 | 325 | 47 | 54,029.44 | 306,862.92 |
| NH | ANA | 787-8 | 240 | 0 | 49,637.37 | 290,915.80 |
| NH | ANA | 787-9 | 206 | 24 | 56,508.63 | 327,390.84 |
| NH | ANA | 787-10 | 294 | 1 | 59,814.00 | 345,426.69 |
| QR | Qatar Airways | 787-8 | 254 | 0 | 52,940.36 | 312,935.70 |
| QR | Qatar Airways | 787-9 | 311 | 57 | 66,907.91 | 396,719.40 |
| QR | Qatar Airways | 787-10 | 332 ² | 75 | UNPRICED | — |
| SQ | Singapore Airlines | 787-8 | no row | no row | UNPRICED | — |
| SQ | Singapore Airlines | 787-9 | no row | no row | UNPRICED | — |
| SQ | Singapore Airlines | 787-10 | 337 | 3 | 55,340.34 | 315,602.28 |
| TK | Turkish Airlines | 787-8 | no row | no row | UNPRICED | — |
| TK | Turkish Airlines | 787-9 | 300 | 38 | 65,404.10 | 386,694.00 |
| TK | Turkish Airlines | 787-10 | 332 ² | 15 | UNPRICED | — |
| UA | United Airlines | 787-8 | 243 | 0 | 58,154.87 | 347,699.10 |
| UA | United Airlines | 787-9 | 222 | 71 | 75,960.07 | 457,067.10 |
| UA | United Airlines | 787-10 | 318 | 56 | 79,470.04 | 476,466.90 |

¹ The rate-table row is marked "Planned layout; verify before use" (`fixtures/economics/airline_economic_proxy.csv:5`).
² Estimated cabin: "ESTIMATED: cabin not announced" (`fixtures/economics/ticket_revenue_proxy.csv:9`, `:29`).

Totals: 26 pairs priced, 10 unpriced. Only two unpriced pairs have open orders: QR 787-10 (75) and TK 787-10 (15),
together 90 of 509 = 17.68%. The specification rounds this to 18% (`docs/reference/05_ECONOMIC_OBJECTIVE.md:33`;
`fixtures/economics/README.md:53`). Of the 26 priced pairs, 17 have open orders. The other 68 rows of the rate table
(51 operators not on the customer list) have no seat or fare data anywhere in the repository.

## 5. Where the per-line table lives

### Schema objects

| Object | Grain | Line | Customer | Minor model | Rate | Due | Where |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `WEB_APP.FOCUS_SOL_TESTING2_AircraftMapping` (company source) | one row per (MappingRevisionId, LineNumber) | `LineNumber` | `CustomerCode varchar(7)` | `MinorModel tinyint` | — | — | `schema/tables/01_source_web_app.yaml:563`, `:567`, `:575-579` |
| `WEB_APP.FOCUS_SOL_TESTING2_EconomicsTerm` (company source) | one row per TermId | `LineNumber` "Line for aircraft overrides." | `CustomerCode` | `MinorModel` | `DailyRate decimal(19,4)` | — | `schema/tables/01_source_web_app.yaml:654`, `:661`, `:673`, `:676-677`, `:683` |
| `focus.EconomicRate` (the stored owner table) | one row per (RateTableId, OperatorName, MinorModel) | — | via `focus.EconomicCustomerOperator` | `MinorModel` | `DailyRateText`, `DailyRate` | — | `schema/tables/07_focus_snapshot_economics.yaml:161`, `:169`, `:176-180`; customer list `:193`, `:201`, `:208-209` |
| `focus.vActiveCustomerModelRate` (view) | every listed customer × {8, 9, 10} | — | `CustomerCode`, `OperatorName` | `MinorModel` | `DailyRateText` or `PriceStatus` UNPRICED_OPERATOR_MODEL | — | `sql/programmability/12_economics.sql:39-51` |
| `focus.SnapshotAircraftEconomics` (the per-line table) | "one row per (SnapshotId, LineNumber) for every census line" | `LineNumber` | `CustomerCode` "from the current aircraft mapping (the economics key)", `OperatorName` | `MinorModel` | `DailyRateText`, `DailyRateCentsDisplay` | `Cs744UnloadDate`, `DueProxyDate`, `DueUtc` | `schema/tables/07_focus_snapshot_economics.yaml:7`, `:17`, `:24`, `:29-30`, `:38-39`, `:48`, `:50-52`, `:54` |
| `focus.PlanAircraftOutcome` (per accepted plan) | one row per (PlanId, LineNumber) | `LineNumber` | `CustomerCode varchar(10)` "as admitted" | `MinorModel varchar(10)` "as admitted" | `DailyRateCentsDisplay` | `DueUtc`, `MinutesLate`, cost columns | `schema/tables/09_focus_publication.yaml:387`, `:394`, `:401-414` |

The per-line table holds no late-delivery cost (cost depends on a plan); it does carry money display columns for cap,
booked-liability floor and original sale price (`schema/tables/07_focus_snapshot_economics.yaml:43-45`). The cost per
line is in `focus.PlanAircraftOutcome` (`schema/tables/09_focus_publication.yaml:412-414`). Where its customer and
minor model come from (the aircraft mapping or the job rows) is not stated in the repository.

### Data flow

1. **The owner's files are stored.** Stage 06 builds the store for the rate table (`RateTableStore`) and the load
   command (`rates load`, run under the database role `focus_rate_loader`) (`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:72-73`;
   `docs/reference/09_DATA_SOURCES.md:816-822`). The rows land in `focus.EconomicRateTable`, `focus.EconomicRate` and
   `focus.EconomicCustomerOperator`. Of the file's columns only operator, minor model and the rate are stored as columns
   (`schema/tables/07_focus_snapshot_economics.yaml:176-180`); the other columns survive only inside the compressed file
   bytes (`PayloadGzip`, `:142`), and a database rule (CHECK) pins the column: "RateColumn =
   'daily_airline_economic_proxy_usd'" (`:152`). Verification databases get the same rows from
   `sql/seed/01_airline_economic_proxy.sql`, generated by `tools/economics_seed.py` (`fixtures/economics/README.md:24-26`).
   `ticket_revenue_proxy.csv` is not loaded.
2. **Term rows are written.** Stage 06 builds the command that writes them (`rates build`,
   `prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:70-71`). It takes
   the rate table, the customer list and an aircraft list "(LineNumber, CustomerCode, MinorModel of the current aircraft
   mapping)" (`docs/reference/09_DATA_SOURCES.md:760-763`) and writes one row per (CustomerCode, MinorModel) with
   "SelectorType `CUSTOMER_MODEL`, LineNumber NULL, … OriginalSalePrice `0.0000`" (`docs/reference/09_DATA_SOURCES.md:804-806`),
   plus `unpriced.csv` (`:810-811`). The company economics import puts them into the seven `WEB_APP` economics tables
   (`docs/reference/09_DATA_SOURCES.md:767-769`).
3. **Every source run captures them,** including the stored table (`econ_rate_table`, `econ_customer_operator`)
   (`docs/reference/09_DATA_SOURCES.md:201-209`; `prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:185-187`). Stage 06.
4. **Each line gets its term.** Stage 14 builds the step that finds each line's rate (`build_economics`,
   `prompts/14_ECONOMIC_OBJECTIVE.md:68`): "cust, model =
   mapping[0].CustomerCode, mapping[0].MinorModel # the ONLY economics keys" (`:200`); precedence AIRCRAFT_OVERRIDE,
   CONTRACT, CUSTOMER_MODEL (`:208`); the rate must equal the stored table, else `RATE_TABLE_MISMATCH`
   (`docs/reference/09_DATA_SOURCES.md:841-845`). The due comes from stage 10's `due_instant`
   (`docs/reference/05_ECONOMIC_OBJECTIVE.md:35`).
5. **The per-line row is written** at admission, one per census line, priced or not (`prompts/14_ECONOMIC_OBJECTIVE.md:74`,
   `:458`). Stage 14.
6. **The plan outcome is written** at acceptance of a plan, by the signing service ("writer: signer (projection
   step)", `schema/tables/09_focus_publication.yaml:395`; `prompts/14_ECONOMIC_OBJECTIVE.md:462`;
   `prompts/19_PUBLICATION_AND_DISPATCH.md:44`). Stage 19.
7. **The API serves it.** Stage 26 registers every operation of the API page and adds "economics redaction"
   (`prompts/26_WEB_SHELL_AND_API.md:56`, `:59`): `/economics` (`docs/reference/11_UI_AND_API.md:352`), `/fleet` (`:325`),
   `/aircraft/{line}` (`:326`).
8. **The dashboard shows it.** Stage 27 builds the Economics view: "per-line table (rate, due, finish, minutes late,
   unavoidable, controllable, marginal one-day cost, cost state, reason)" (`prompts/27_OPERATIONAL_DASHBOARDS.md:220-225`),
   and the Management view's fleet table "(line, model · customer, open jobs, finish state, finish, due, minutes late,
   cost state, controllable cost …)" (`prompts/27_OPERATIONAL_DASHBOARDS.md:113-114`).

### Who may see it

Only callers with the grant `manager` or `scenario_planner` (`docs/reference/11_UI_AND_API.md:135-136`). "Economics
(cost columns, terms, rates) requires `manager` or `scenario_planner`; otherwise cost fields are `null` with reason
`ECONOMICS_RESTRICTED`, never zero." (`docs/reference/11_UI_AND_API.md:142-143`). `/economics` answers 403 to others
(`prompts/26_WEB_SHELL_AND_API.md:297-298`), and the view shows "Economics are withheld for your grants"
(`prompts/27_OPERATIONAL_DASHBOARDS.md:226`). In SQL the application reader may read every economics table and view
except the stored file bytes (`schema/roles.yaml:11-14`; `sql/programmability/90_roles_and_grants.sql:131`), so the
restriction is enforced by the application. No acceptance case in `docs/reference/13_ACCEPTANCE_CATALOG.md` covers it
(no match for `ECONOMICS_RESTRICTED` or `scenario_planner`); the only test is `test_economics_withheld` in stage 26.

### Differences inside the specification found on the way

These go to `SPEC_CONFLICTS.md` (decision A-06); none of them is resolved here.

- **Which customer code prices an aircraft.** "CUSTOMER_CODE … joins the rate table through an explicit
  customer-to-operator list (D-31)" (`schema/tables/01_source_web_app.yaml:29`) against "`CustomerCode`/`MinorModel` are
  the **only** economics keys (never the master `CUSTOMER_CODE`/`MINOR_MODEL_IDENT`)" (`docs/reference/09_DATA_SOURCES.md:648`).
  The same difference in the generated dictionary is already listed at `focus-app/docs/execution/BRIEF_RECONCILIATION.md:392`.
- **Fields of the per-line screens.** The normative API page lists the Economics per-line content as "per-line
  unavoidable / controllable / marginal one-day cost, cost state and reason" (`docs/reference/11_UI_AND_API.md:620`) and
  the Management fleet card as "finish state, due, minutes late, cost state, criticality"
  (`docs/reference/11_UI_AND_API.md:530-531`); stage 27 adds rate, due, finish and minutes late to the first
  (`prompts/27_OPERATIONAL_DASHBOARDS.md:224`) and model and customer, open jobs, finish and controllable cost to the
  second (`:113-114`).
- **Unpriced pairs today.** The view's comment says "(today: Qatar Airways 787-10, Turkish Airlines 787-8 and 787-10)"
  (`sql/programmability/12_economics.sql:37`); the reference says "(today: Qatar Airways 787-10, Turkish Airlines 787-10 —
  18% of open orders)" (`docs/reference/05_ECONOMIC_OBJECTIVE.md:33`). A recount of the view over the repository files
  gives 10 unpriced pairs (section 4); only QR 787-10 and TK 787-10 have open orders. Editorial: no behavior depends on
  the comment.

## 6. Gaps

### 6a. What the specified API and dashboard lack against the owner's sentence

Each item is a **proposed addition, to be recorded as an application decision (A-NN) in the stage that builds it**, with
a line in `PROGRESS.md` under deviations (`focus-app/docs/execution/DECISIONS.md:5-6`). The API page is normative:
"Prompts 03, 26, 27, 28 and 29 implement exactly what this page says." (`docs/reference/11_UI_AND_API.md:3`). Stage 27
points a missing fact to stage 26: "add it to the operation (and its read model through the schema YAML) in stage 26's
modules" (`prompts/27_OPERATIONAL_DASHBOARDS.md:285-287`). The registry test compares only "names, methods, paths,
grants and success statuses" (`prompts/26_WEB_SHELL_AND_API.md:282-284`), so a new data field does not break it.

| id | What is missing | Evidence | Smallest additive change | Owning stage |
| --- | --- | --- | --- | --- |
| G-A1 | One per-line table with customer code, minor model and operator next to the daily rate. `/economics` has the rate but no customer or minor model; `/fleet` has customer and model but no daily rate; `/aircraft/{line}` shows one line only. | `docs/reference/11_UI_AND_API.md:352`, `:325`, `:326` | Add `customer_code`, `minor_model` and `operator` to `/economics` `lines[]`, read from `focus.SnapshotAircraftEconomics` (`CustomerCode`, `MinorModel`, `OperatorName`: the keys that priced the line, `schema/tables/07_focus_snapshot_economics.yaml:29-30`, `:48`). "S07 economics" is already a declared read model of `/economics` (`docs/reference/11_UI_AND_API.md:352`), so no schema change. Add the three columns to the Economics view's per-line table. Same economics restriction. | 26 (operation data schema, serializer), 27 (view) |
| G-A2 | The rate card per customer and minor model, with unpriced pairs. The Terms card names "the owner's airline economic proxy per customer airline and minor model" (`docs/reference/11_UI_AND_API.md:619`), but the only terms field is `terms_note` (`:352`). | `sql/programmability/12_economics.sql:36-51`; app reader "Economics view" (`schema/tables/07_focus_snapshot_economics.yaml:120`) | Add `terms[]` (customer code, operator, minor model, daily rate or UNPRICED) to `/economics`, read from `focus.vActiveCustomerModelRate`, which the app reader may already select (`sql/programmability/90_roles_and_grants.sql:131`); show it in the Terms card. | 26, 27 |
| G-A3 | Search by line, customer or minor model. `/economics` and `/fleet` take no parameters. | `docs/reference/11_UI_AND_API.md:352`, `:325` | Optional query parameters `line`, `customer`, `model` on `/economics`. Lowest priority; the view can filter the returned rows. | 26 |

Seats, fares and ticket revenue per line are not proposed: no schema table holds them, and adding them depends on the
owner's answer to BA-3.

### 6b. Data only the owner or the company can supply

| Data | What the system does until it is supplied | Rule (file:line) |
| --- | --- | --- |
| The real line → customer code and minor model assignment (the aircraft mapping). The repository has no rows for it; the demo uses six synthetic lines, 1301–1306 (`docs/reference/14_SYNTHETIC_FIXTURES.md:27-32`). | `AIRCRAFT_NOT_MAPPED`: the line's cost is unknown. | `docs/reference/09_DATA_SOURCES.md:835` |
| Rates for Qatar Airways 787-10 and Turkish Airlines 787-10 (90 of 509 open orders). | Listed every run; cost unknown; `rates build` exits 2. | `docs/reference/05_ECONOMIC_OBJECTIVE.md:33`; `docs/reference/09_DATA_SOURCES.md:810-813` |
| Rates for the other 8 unpriced customer × model pairs (AA 787-10, BR 787-8, EY 787-8, JL 787-10, KE 787-8, SQ 787-8, SQ 787-9, TK 787-8). No open orders today. | Same as above if such an aircraft appears. | same |
| Customer codes not on the 12-code list. | `CUSTOMER_CODE_NOT_MAPPED`: unpriced and listed. | `docs/reference/09_DATA_SOURCES.md:810` |
| Rates for aircraft whose customer is a lessor or another buyer. | No row under that name: unpriced and listed. | `fixtures/economics/README.md:58-59`; `docs/reference/05_ECONOMIC_OBJECTIVE.md:256` |
| The planned unload date at control station 744 for each line. | `DUE_UNKNOWN`: cost unknown. | `docs/reference/05_ECONOMIC_OBJECTIVE.md:35` |
| Approved contract terms, sale prices and booked liability. | Planning rate labelled ASSUMED; liability unknown; sale price written as `0.0000` and used in no cost. | `docs/reference/04_DECISIONS_AND_LESSONS.md:260`, `:521`; `docs/reference/09_DATA_SOURCES.md:806` |
| Confirmation of the Air Canada 787-10 row ("Planned layout; verify before use"; 14 open orders). | Used as is; no rule in the repository withholds it. | `fixtures/economics/airline_economic_proxy.csv:5`; `fixtures/economics/README.md:60` |
| How the owner's rate table was derived. | Not needed to plan; not stated in the repository beyond "derived from public data". | `fixtures/economics/README.md:5` |
| Seats and fares for the 51 operators not on the customer list (68 rate rows). | Not needed under D-31. Needed only if the owner chooses a seats-times-fare figure (BA-1, BA-2). | — |

## 7. Which figure is the daily penalty

**What the owner decided on 2026-11-11.** The owner's words: "Column should be 'daily_airline_economic_proxy_usd' for
daily lateness penalty cost." "Assume deliveries are 744 unload + 2 days." "No cap on penalty costs." "14 day grace
period is not real. Lateness begins at 744 unload plus 2 days." (`docs/reference/05_ECONOMIC_OBJECTIVE.md:14`). The
register: "**D-31 The daily late-delivery rate is the airline economic proxy (owner, 2026-11-11).** Column
`daily_airline_economic_proxy_usd` of the owner's rate table ($39,010.36–$84,372.07/day; 94 rows, 63 airlines)"
(`docs/reference/04_DECISIONS_AND_LESSONS.md:221-222`). The owner's words name a column; they do not mention seats or
a price per customer.

**What the addendum says.** "As a proxy for late penalties we were looking at the price per customer, the minor model
number of seats … to imply a total cost to fill the aircraft of passengers and associate that as lost revenue per
aircraft late." It is written in the past tense ("we were looking at").

**The two readings side by side.**

| | Reading A: a description of how a figure was arrived at | Reading B: a request to make the daily penalty a seat-based revenue figure |
| --- | --- | --- |
| What it means | Background. The owner's rate table holds no seats or fares (`fixtures/economics/airline_economic_proxy.csv:1`). The description resembles the earlier ticket-revenue file, whose figures are reproduced by seats × cabin fare × load factor (observation from the rows, section 4), and that file was "superseded as a rate on 2026-11-11" (`fixtures/economics/README.md:6`). So "we were looking at" may recall the approach D-31 replaced. | The rate becomes seats × price. The words do not say which figure: per day (`ticket_revenue_usd_per_day` in the earlier file, or `expected_ticket_sales_usd_per_day` in the owner's table) or one fill of the aircraft (`revenue_per_flight_usd`, or seats × fare at full load); nor whether it is charged per late day or once per late aircraft. |
| Agrees with | D-31 (`docs/reference/04_DECISIONS_AND_LESSONS.md:221-225`); "No other column of the table is used." (`docs/reference/05_ECONOMIC_OBJECTIVE.md:33`); L-14 (`docs/reference/04_DECISIONS_AND_LESSONS.md:371-372`); X-20 (`:560`); policy `economics.rate_column` (`docs/reference/03_POLICY_REGISTRY.md:155`); C40 (`docs/reference/13_ACCEPTANCE_CATALOG.md:51`) | The words "associate that as lost revenue per aircraft late" |
| Conflicts with | Nothing recorded | All of the left column; "Never a rate." (`fixtures/economics/README.md:6`) for the earlier file; "LINEAR_DAILY" (`docs/reference/03_POLICY_REGISTRY.md:158`) for a once-per-aircraft amount |
| Effect | None | See below |

**Default in force: D-31, unchanged (column `daily_airline_economic_proxy_usd`; this is also what Reading A gives).**
Why:

- A-02 point 2: "A recorded owner decision stays in force until the owner changes it explicitly"; point 5: "the
  recorded decision is the default in force" (`focus-app/docs/execution/DECISIONS.md:14`).
- The register lists the rate column as settled: "Already decided — do not ask again: … rate column, lateness start,
  no cap (D-31)" (`docs/reference/04_DECISIONS_AND_LESSONS.md:533-535`), and "A decision recorded here is not reopened
  without the owner." (`docs/reference/04_DECISIONS_AND_LESSONS.md:7-8`). A-02's rejected alternatives add that decided
  items "must not be re-asked or re-introduced from other material" (`focus-app/docs/execution/DECISIONS.md:14`).
- Here the owner raised the subject. This record reads an answer to the owner's own message as not re-asking, and
  A-02 point 2 says the brief "is not silently ignored". BA-1 is therefore one confirmation question; if the owner does not answer it, D-31
  stays. Whether the addendum is itself an explicit change is not stated in the repository.
- A-02 point 5 asks for the alternative to be built behind a switch that is off. Under Reading B the alternative is not
  defined (four candidate figures, two charging rules), so no switch is built until BA-2 is answered; building one now
  would be a guess.

**What would change under Reading B (computed).**

- Size of every late-dollar amount, per customer and minor model, over the 26 priced pairs: × 2.6720 (KE 787-9) to
  × 5.2042 (SQ 787-10) with `ticket_revenue_usd_per_day`; × 5.6005 to × 6.0345 with `expected_ticket_sales_usd_per_day`
  (all 94 rows); × 2.1668 (QR 787-8) to × 4.0008 (EY 787-10) with one flight's `revenue_per_flight_usd`
  ($114,710–$256,118); × 2.5107 (QR 787-8) to × 4.9347 (BR 787-10) with seats × fare at full load ($132,920–$302,740).
  The first range reproduces the register's "2.7–5.2×" (`docs/reference/04_DECISIONS_AND_LESSONS.md:371`).
- Illustration, not a forecast: one aircraft per priced open order (419), each one day late. D-31: $28,946,258.41
  (mean $69,084.15 per aircraft-day). With `ticket_revenue_usd_per_day`: $123,094,000.00 (× 4.2525). With
  `expected_ticket_sales_usd_per_day`: $171,576,381.48 (× 5.9274). The earlier file also has rows for QR 787-10
  ($357,000 a day) and TK 787-10 ($259,000 a day); with them its total is $153,754,000.00 over 509 orders.
- The order of customers changes. The rank correlation (Spearman) of `ticket_revenue_usd_per_day` against the daily
  rate over the 26 priced pairs is exactly 407/585 = 0.6957 (observation from the rows; it reproduces the register's
  "rank agreement 0.70", `docs/reference/04_DECISIONS_AND_LESSONS.md:371-372`; which measure the register used is not
  stated in the repository). Plans would favour different aircraft.
- File and stored revision. With `expected_ticket_sales_usd_per_day` the file stays `airline_economic_proxy.csv`, but a
  new stored revision is needed and the schema refuses it today: "RateColumn = 'daily_airline_economic_proxy_usd'"
  (`schema/tables/07_focus_snapshot_economics.yaml:152`). With the earlier file, its rows carry a customer code and an
  airline name in a column `customer` (no column `operator`) and minor models written 8, 9, 10, while the loader needs a
  column `operator` (`docs/reference/09_DATA_SOURCES.md:788-789`) and minor models written exactly `787-8`, `787-9` or
  `787-10` (`:795`); and the file is not stored at all today.
- Nothing in code reads another column. The seed generator: "the policy column `daily_airline_economic_proxy_usd` (no
  other column is read)" (`tools/economics_seed.py:15`), `RATE_COLUMN = "daily_airline_economic_proxy_usd"` (`:39`);
  the specified parser: "no other column is read" (`docs/reference/09_DATA_SOURCES.md:789-790`); stage 14 rule 1: "no
  other column of the table is used (C40, D-31)" (`prompts/14_ECONOMIC_OBJECTIVE.md:135-136`). A change would touch the
  policy `economics.rate_column` (`docs/reference/03_POLICY_REGISTRY.md:155`), the seed generator and the generated
  seed, the CHECK above, and the test that pins the column and D-31 (`sql/tests/12_economics_rate_table_test.sql:16`).

This record recommends no change to D-31.

## 8. Open items for the owner

| id | Question in plain words | Default in force | What changes with the alternative |
| --- | --- | --- | --- |
| BA-1 | We read your note of 4 December as describing the late penalty as seats × price per customer, the revenue of a full aircraft. On 11 November you chose the "airline economic proxy" column of your rate table. In that table the proxy is about one sixth (16.6% to 17.9%) of the expected daily ticket sales. Was the note describing how a figure was arrived at, or do you want the daily penalty changed? | The 11 November figure: $39,010.36 to $84,372.07 per aircraft per late day, by airline and minor model. | Every late-dollar amount rises about 2 to 6 times (section 7); the order of airlines changes, so plans favour different aircraft; the schema, policy, seed and a test change, and a new stored revision is needed. |
| BA-2 | Only if you want a change: which figure? (a) the earlier daily ticket revenue, (b) the expected daily ticket sales in your 11 November table, (c) the revenue of one full flight (about $115,000–$256,000 at the recorded load factors, or $133,000–$303,000 with every seat sold). And is it charged for every day an aircraft is late, pro rata by the minute as today, or once per late aircraft? | Not applicable while BA-1 keeps D-31. | (a) also prices Qatar Airways and Turkish Airlines 787-10 but uses a file the specification marks "Never a rate"; (b) keeps today's file and its 94 rows; (c) once per aircraft would replace the linear daily curve. Seats and fares exist only for 12 customers, so (a) and (c) leave 51 operators without a figure. |
| BA-3 | Besides the daily rate, do you want the per-aircraft table to show seats, fares and ticket revenue, for information only? | As specified, the per-aircraft table shows the daily rate, due, cost state and the reason when unknown; with the proposed addition G-A1 it also shows customer, minor model and airline. No seats or fares. | A display-only addition: a new stored table for the earlier file (not loaded today). Costs and plans would not change. Data exists for 12 customers only; fares are one set per customer, some marked low confidence. |
| BA-4 | Your rate table has no row for Qatar Airways 787-10 or Turkish Airlines 787-10 (90 of 509 open orders). Can you supply the two rates or a rule? (Same as register Q11, `docs/reference/04_DECISIONS_AND_LESSONS.md:518`, and question 37 of `focus-app/docs/execution/BRIEF_RECONCILIATION.md:211`.) | Unpriced and listed every run; cost shown as unknown, never zero. | They are priced and take part in the dollar comparison. Options recorded in DEC-35: add rows (recommended), a marked stand-in from the same airline's 787-9, a model average, or leave unpriced (`docs/reference/04_DECISIONS_AND_LESSONS.md:311`). |
| BA-5 | The Air Canada 787-10 row of your table says "Planned layout; verify before use". Is it confirmed? It prices 14 open orders. | Used as is. | If withdrawn, those aircraft become unpriced and listed. |

## 9. Not established

The points below are statements from the working notes behind this record or from earlier records that the files,
re-opened for this record, do not support as written; the corrected reading is the one used above.

- The repository head was `6dc2adc` when this record was written (now `c5088e6`, the commit that added it), not
  `d6ba4aa`, `4acf78e` or `60196ad` as the working notes reported; only files under `focus-app/` changed since `d6ba4aa`.
- `focus-app/docs/execution/BRIEF_RECONCILIATION.md` is now committed (`15474bf`); earlier reports said it did not
  exist or was untracked. Its line 433 still says this addendum file did not exist when it was written.
- A case-insensitive search of `schema/tables/*.yaml` for seat, fare or ticket matches 8 lines, not 1 (7 only through
  the name `FranchiseAttribute`, one the word "ticket" in an evidence-reference note,
  `schema/tables/02_landing_supplemental_feeds.yaml:76`); none is an economics column. The conclusion (no seat, fare or ticket column) stands.
- "`focus.SnapshotAircraftEconomics` holds no cost column": it has no late-delivery cost column, but it has cap, floor
  and sale-price display columns (`schema/tables/07_focus_snapshot_economics.yaml:43-45`).
- "The application reader may select every `focus.*` object": `schema/roles.yaml:12` excludes three `focus` objects
  (and two `gridiron` ones) and lines 13-14 five payload columns; for the economics objects the statement holds except the two file-byte columns.
- "Take customer and minor model for `/economics` from `focus.PlanAircraftOutcome`": its source is not stated
  (`schema/tables/09_focus_publication.yaml:402-403`), so G-A1 uses the per-line table instead.
- "The six demo lines are not generated from the seed": not stated; `docs/reference/14_SYNTHETIC_FIXTURES.md:22-32`
  only fixes their values.
- "The master list's minor model is display only": only the customer code is marked display
  (`schema/tables/05_focus_snapshot_work.yaml:31-32`).
- "Whether an owner statement can reopen a 'do not ask again' item is not stated": the register lets the owner change
  a decision (`docs/reference/04_DECISIONS_AND_LESSONS.md:7-8`); only whether this addendum is such a change is unstated.
- Line corrections: the D-31 row of `prompts/00_READ_FIRST.md` is line 122, not 120; the confidentiality sentence of
  `docs/reference/04_DECISIONS_AND_LESSONS.md` is line 38, not 36; "All reads require one of the reader grants" is
  `docs/reference/11_UI_AND_API.md:297`, not 296.
- One investigation's method note said `tools/economics_seed.py` mentions `expected_ticket_sales`; it does not.
- The register's conflict X-23 says the highest rate is 1.8× the lowest "over the customer pairs with open orders"
  (`docs/reference/04_DECISIONS_AND_LESSONS.md:563`); over the 17 priced pairs with open orders the spread is 1.5750×,
  and 1.8275× only when pairs with no open orders are counted (recomputed with `spread.py`; the table-wide 2.16× holds,
  2.1628×). Not used above.

---

Scripts: `focus-app/evidence/00/economics_addendum/recheck.py` (output `recheck.out` in the same folder) recomputes
every count, rate, ratio, total and the 36-row table of this record, and `spread.py` in the same folder the X-23
spreads (output `spread.out`). Both run with `python3 -I` from any folder, read only `fixtures/economics/`, open the CSV
files as UTF-8 and keep money in `Decimal`/`Fraction`.
