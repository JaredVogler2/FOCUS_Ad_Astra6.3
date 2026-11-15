# 14 — Synthetic fixtures: the manufacturing_demo scenario and the scale fleets

> **Normative.** The application must be fully buildable and demonstrable on these deterministic fixtures, with no
> company data. Every value here is invented except the owner's public-data rate table and open-order mix
> (`fixtures/economics/`). Fixture people, orders and teams are never claimed to be real.

## 1. Global settings

| Setting | Value |
| --- | --- |
| Scenario id | `manufacturing_demo` |
| Data cut | `2026-10-26T10:00:00Z` (06:00 America/New_York, the start of shift 1 on Monday 2026-10-26) |
| Random seed | `2601027` (every generated value derives from it; reruns are byte-identical) |
| Site / program | `DEMO` / `787` |
| Scope key | `SITE=DEMO;PROGRAM=787` |
| Time zone | `America/New_York` (policy `shift.timezone`) |
| Native key style | SOIs `DEMO-<line>-<code>` (≤ 30 chars); BEMS ids are 7-digit strings `9000001`… (they fit the source's `varchar(10)`, `bigint` and `int` columns, exercising the type-mismatch rules); teams `PROD-A`, `PROD-B`, `QA-1`, `MHE`, `PSC`, `TST` |
| Source mode | `FIXTURE`; fixture signing keys start with `TEST-` |

## 2. Aircraft (lines) and economics

The demo fleet is every line with open work at the cut — six lines. Customers are real operator codes so the owner's
rate table prices every aircraft and the demo forecast reaches `cost_steering = full`.

| Line | Customer → operator | Minor model | Daily rate (owner's table) | CS744 unload | Due instant (unload + 2 days, end of local day) |
| --- | --- | --- | ---: | --- | --- |
| 1301 | BA → British Airways | 787-10 | $84,372.07 | 2026-10-28 | 2026-10-31T04:00:00Z |
| 1302 | AC → Air Canada | 787-8 | $55,264.43 | 2026-10-28 | 2026-10-31T04:00:00Z |
| 1303 | UA → United Airlines | 787-9 | $75,960.07 | 2026-10-29 | 2026-11-01T04:00:00Z |
| 1304 | JL → Japan Airlines | 787-9 | $64,281.13 | 2026-10-29 | 2026-11-01T04:00:00Z |
| 1305 | SQ → Singapore Airlines | 787-10 | $55,340.34 | 2026-10-30 | 2026-11-02T05:00:00Z (DST ended 2026-11-01) |
| 1306 | NH → ANA | 787-9 | $56,508.63 | 2026-10-30 | 2026-11-02T05:00:00Z |

Economics rows are built with `tools/build_economics_rows.py` from `airline_economic_proxy.csv` and
`customer_operator_map.csv`, all `ASSUMED`. **Dedicated test fixtures** (not part of the demo) cover the other cases:
`steering_pair` (two aircraft sharing one crew at $100/day and $10/day aircraft-override terms, A44), `unpriced_pair`
(Qatar Airways 787-10, A73), `capped_term` (explicit cap counterexample, A45), `ambiguous_term` (two terms at the same
precedence, A46).

## 3. Calendars and control stations

- Per line, dates **2026-10-24 … 2026-11-15**, load id `7001`, `IS_ACTIVE = 1`, dense rows: Saturday 2026-10-24
  WORKING; Sunday 2026-10-25 NONWORKING; Monday 2026-10-26 WORKING; Monday 2026-11-02 NONWORKING (holiday variant) before
  WORKING Tuesday 2026-11-03; other weekdays WORKING, other weekends WEEKEND.
- Variants (separate fixture flags): one missing date on line 1302 (gap → blocked, A19); a second active load `7002` on
  line 1304 (conflict → `CS_LOAD_CONFLICT`, A24); a calendar on line 1306 that ends 2026-10-31 (→
  `CALENDAR_ENDS_BEFORE_DUE`, A88).
- Control station 744 rows per line: MBU `DEMO`, load id `7001`, `CS_OP_LOAD` 2026-10-26 (earliest), `CS_OP_UNLOAD` per
  §2 (gate and due anchor), signed offsets 0, plus an alternate negative-offset case (A24). Facts are dated-resolved
  (OD-05 fixture choice recorded in the policy).

## 4. People, teams, pools and certifications

| Team | Shift 1 people | Shift 2 people | N | Activation cap floor(85·N/100) |
| --- | ---: | ---: | ---: | ---: |
| PROD-A | 8 | 8 (distinct people) | 8 | 6 |
| PROD-B | 4 | 4 | 4 | 3 |
| QA-1 | 4 | 4 | 4 | 3 |
| Shift 3 | its own distinct roster per team (fixture defines PROD-A S3 with 3 people → cap 2) | | | |

Certifications `A`, `B`, `C`, `QA` (slash dates; valid from 2026/01/01, expiry 2027/12/31):

| People | Holdings |
| --- | --- |
| PROD-A 1–4 | A |
| PROD-A 5–6 | A + B |
| PROD-A 7 | A + B + C |
| PROD-A 8 | A + C |
| PROD-B 1–3 | B |
| PROD-B 4 | B + C |
| QA-1 1–2 | QA |
| QA-1 3–4 | an irrelevant cert only (cannot inspect) |

Variants: one holding expires 2026-10-26 (expires during shift-2 work), one revoked 2026-10-25, one valid from 2026-11-01
(future), one blank expiry (unknown), one malformed date, the same date in ISO and compact form (must agree), the
9999/12/31 sentinel (perpetual only under the explicit sentinel policy) — A13. Requirement census: every job has either
positive requirement rows or an affirmative `affirmatively_none` census row, except one rework job with neither (blocked
unknown, A14) and one job with an approved OR alternative group (`A` or `C`) (A12). Attendance and roster rows exist for
every real fixture person and shift; one person is absent on 2026-10-26 S1 (A09). Support teams MHE/PSC/TST have **no real
people**; forecasts create exactly 10 synthetic people per team/shift with the union of the team's required certs (A64).

## 5. Work (orders, phases, graph, parts, quality)

| Line | Jobs and facts | Exercises |
| --- | --- | --- |
| 1301 | `A1` WORK 120 min, crew 2, bundle {A} → `A2` WORK 90, crew 2, {A, B} → release | Shared PROD-A capacity, multi-cert crews |
| 1302 | `B1` WORK 120, crew 2, {A} → `B2` WORK 90, crew 2, {A, B} → release | Competes with 1301 for PROD-A; economic steering visible (higher-rate 1301 first when both are late) |
| 1303 | `ROOT3` WORK 100, crew 2, {B}; rework children `NC3` and `PU3` (P75 durations); IP holds after 40 and 80 work-minutes allocating 20 and 25 inspector minutes (45 total); FINAL 45; one parallel `OTHER_BUYOFF` branch of kind `ODAUNITMEMBER` (buyoff row `ODAUNITMEMBER_INSP = 1`) of 20 minutes; root unstarted and hard-gated by both rework final releases | Rework injection, IP 45 total, final 45, AND release, inspector competition (A27, A31–A33) |
| 1304 | `ROOT4` in progress: performed 40, remaining 60; unfinished predecessor `PRE4` WORK 60 with earliest 2026-10-28 | In-progress rule: incoming incomplete edge kept, continuation held (A26) |
| 1305 | `CHILD5` on `ROOT5`; shortage `E5` used on `CHILD5`, date-only ECD 2026-10-27 (forecast floor 2026-10-28T04:00Z); receipt event 2026-10-27T18:15:00Z; then a reopen variant; `ROOT5` → `NEXT5` | Child→root part linkage, ECD floors, receipt vs forecast, reopen re-blocks (A29, A30) |
| 1306 | MHE/PSC/TST support tasks | Virtual support in FORECAST only; EXECUTABLE leaves them unscheduled with a reason (A64) |

Verified first-build behavior to reproduce: admission yields 17 admitted, 1 blocked and 1 verified-complete anchor on
the base fixture.

## 6. Durations

Each NC/PU/CI group has 30 completed comparable elapsed episodes with elapsed minutes 30, 31, …, 59 (crew 2; person
effort = 2 × elapsed; cycle = elapsed + 10). Expected statistics: mean 44.5, P50 44.5, P55 45.95, **P75 51.75 → scheduled
52 minutes** (ceiling after estimation), P90 56.1. Raw clock intervals for the union examples: [0,60], [10,20], [60,90],
[100,110] → active elapsed 100 (A16).

## 7. Incumbent, commitments and performance

- A previous accepted fixture plan (accepted 2026-10-26T09:55Z) has committed jobs at day offsets 0, 1, 2 and one at day
  3, with exact full crews (A42).
- Replans project delivery deltas +1, +2, +6, +7, −1, −3 days with distinct accepted plan ids, plus duplicate and rejected
  variants (A49, A50).
- Performance: an original frozen goal of 200 standard person-minutes for PROD-A on 2026-10-26 S1 with the actual,
  relief, off-plan and OOS variants of A57–A63; the owner's ten-job example and the 1,000-minute worked example are
  separate goal fixtures (A84).
- Plans finalized at 05:55, 14:40 and 22:50 local on 2026-10-26 for the plan-of-record cases (A82), plus one plan
  accepted at 05:58 and finalized at 06:02 (not S1's plan of record) and one accepted plan that never finalizes.

## 8. Scale fleets (benchmarks)

| Fleet | Aircraft | How generated |
| --- | ---: | --- |
| `scale_51` | 51 | Deterministic from the seed; customers/models drawn in proportion to the firm open orders in `ticket_revenue_proxy.csv` **excluding pairs the rate table cannot price** (Qatar Airways 787-10, Turkish Airlines 787-10 — 90 of 509 orders), so every synthetic aircraft is priced; shared PROD/QA pools (never private crews per aircraft); blocked aircraft included |
| `scale_100`, `scale_150`, `scale_300` | 100 / 150 / 300 | Same generator; one aircraft in ten carries sourced in-process QA holds and a forecast-only support task |
| `rotating_fleets` | 3 × 50 | Three different 50-aircraft fleets (different open tasks and customers) for search-budget measurements; never tune to one fleet (D-32, DEC-34) |

Scale fixtures are labeled synthetic; they prove bounded runtime and memory, not live readiness.

### 8a. Production-shaped fleets (window suite and floor simulator)

The scale fleets above prove bounded runtime; the **production-shaped** fleets reproduce the size and shape of a real
787 final-assembly floor so the 20-minute window (D-28) is measured on realistic load. Both builders are deterministic
from the seed and labeled synthetic.

`build_production_fixture(n)` (`focus/data/fullscale_fixture.py`, prompt 30 §6.2) — sizes 1, 5, 10, 25, 50:

| Element | Per aircraft unless stated |
| --- | --- |
| Baseline tasks | ~4,500 over positions 0–3 plus roll-out |
| Rework tasks | 3,000, 30% open |
| Dependencies | ~22,000 model-level (98% finish-to-start) plus rework and part links (~27,000 total) |
| Station windows | one per position |
| Teams and QA | shared fleet-wide (never private crews per aircraft) |
| Late parts | ~20% of open work behind a late part |

`FleetSpec` defaults for `build_fleet(spec)` (the floor simulator, prompt 30 §6.3); a deviation is a labeled experiment:

| Field | Default |
| --- | --- |
| Lines | 1201–1250 (50 aircraft) |
| Control stations | 740–744; 744 = roll-out and the due-date proxy (CS744 planned unload, D-31/OD-06) |
| Station dwell | 7 days per station |
| Baseline network | 4,500 tasks per minor-model network; 22,000 edges (98% FS) |
| Rework | 3,000 per aircraft, 30% open |
| Workforce | 30 teams of 10–30 mechanics per shift on three shifts, plus QA sized to the inspection load; utilization 0.90 |
| Late parts | 20%; delays 70% 1–3 days, 25% 4–7 days, 5% 8–14 days |
| Horizon | 120 days |
| Customer / model mix | proportional to the open orders in `fixtures/economics/ticket_revenue_proxy.csv` |
| Lateness price | `fixtures/economics/airline_economic_proxy.csv`, column `daily_airline_economic_proxy_usd` (D-31) |
| Unpriced pairs | a customer/model pair with no rate gets **no** synthetic aircraft (Qatar Airways 787-10, Turkish Airlines 787-10) |

Certifications for production-shaped fleets follow §4: every synthetic mechanic holds the certs of their team's
skill mix with expiries spread over the horizon (5% expiring inside the first 14 days, so eligibility changes during a
simulation), and every job's required certs come from the same §4 catalog, so the eligible-people-per-job counts are
non-trivial (A241+ exercise them).

## 9. Determinism rules

- One seed; generated ids are content-derived; a rerun of `demo-run` leaves the runtime byte-identical.
- No wall-clock reads inside fixture generation; the cut and all clocks come from this page.
- Floats are never used in fixture arithmetic; durations, money and percentiles use `Decimal`/`Fraction`.
