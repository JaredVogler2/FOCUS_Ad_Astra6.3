# 05 — The economic objective: global minimization of late-delivery penalty cost

> **Status: normative.** Every scheduling stage, the validator's economics check (E_ECONOMICS), the criticality
> report and the dashboards implement exactly what this page says. Where an older document (including the first
> build's `SCHEDULING_CONSTRAINTS.md`) orders the comparison differently, **this page wins** — it is the order the
> first build's tests pinned (`test_money_outranks_the_deferred_count`).

## 1. The owner's requirements, in the owner's words

| Date | Decision | Words |
| --- | --- | --- |
| 2026-11-02 | OD-06 | The delivery due date is the aircraft's planned unload date at control station 744 plus a 2-day grace, as a whole local day. No source carries a customer delivery date. |
| 2026-11-10 | D-29 | "Criticality should be a function of how critical that job is toward the objective function of global minimization of penalty costs." |
| 2026-11-11 | D-31 | "Column should be 'daily_airline_economic_proxy_usd' for daily lateness penalty cost." "Assume deliveries are 744 unload + 2 days." "No cap on penalty costs." "14 day grace period is not real. Lateness begins at 744 unload plus 2 days." |
| 2026-11-11 | D-32 | "a dynamic 50 aircraft only depending on what tasks are open because these tasks state which aircraft they belong on so a schedule derived a year from now will be different from the 50 aircraft of a schedule made today." |

## 2. The objective in one paragraph

Each pre-shift run builds a complete schedule for **every aircraft with open work** (D-32) through delivery, using
named crews, every hard constraint and shared team capacity across the whole fleet. Among schedules that break **no**
constraint (proved by an independent validator), it prefers — in a fixed lexicographic order, never a weighted sum —
more kept commitments, then fewer aircraft whose late cost cannot be worked out, then **lower exact late-delivery
dollars**, then less travel and waiting, then less overtime and churn, then fewer jobs left unplaced for capacity, then
a deterministic tie-break. Late-delivery dollars for one aircraft are its **daily rate × minutes late ÷ 1,440**, exact
to the cent fraction, with **no cap**. The rates also **steer** the search: work is tried in order of its cost of delay
(the aircraft's marginal cost of one more day, fading with slack). Steering only orders the search; the exact comparison
decides what is kept. There is no AI in the scheduler.

## 3. Inputs

| Input | Where it comes from | Rule |
| --- | --- | --- |
| Daily rate per aircraft | Owner's rate table `fixtures/economics/airline_economic_proxy.csv`, column `daily_airline_economic_proxy_usd`, keyed by operator airline + minor model (787-8/-9/-10), $39,010.36–$84,372.07/day, 94 rows, 63 airlines. Loaded as economics term rows (`WEB_APP.FOCUS_SOL_TESTING2_EconomicsTerm`, Provenance `ASSUMED`) by `tools/build_economics_rows.py` through an explicit, exact-match customer-code → operator list. **The table itself is stored in SQL Server** (`focus.EconomicRateTable` with the exact file bytes and SHA-256, `focus.EconomicRate` one row per operator × minor model, `focus.EconomicCustomerOperator`, active revision in `focus.EconomicRateTableHead`; loaded by `rates load`, in verification by `sql/seed/01_airline_economic_proxy.sql`) and captured in every run; a CUSTOMER_MODEL term must equal the stored rate (`RATE_TABLE_MISMATCH` → unknown). | No other column of the table is used. A pair with no row (today: Qatar Airways 787-10, Turkish Airlines 787-10 — 18% of open orders) has **no rate**; the aircraft is listed every run and its cost is unknown until the owner supplies a row or rule (DEC-35). Never an average, a median, another model or another airline. |
| Term resolution | The seven economics source tables (mapping revision → aircraft mapping → scenario → contract assignment → term → sale basis → liability checkpoint). | Exactly one current mapping revision, one active scenario revision, one effective term per aircraft by **selector precedence `aircraft_override` > `contract` > `customer_model`**, matched on exact keys/bytes/lengths and effectivity. Missing → unknown. Two effective candidates at the same precedence → **ambiguous → unknown**, never resolved by row order. |
| Due instant | `WEB_APP.FOCUS_CS_WINDOWS` row for station **744** of the aircraft's line, **in the same source run**: `CS_OP_UNLOAD` + `due.grace_days` (2) calendar days; due = the **end of that local day** (next local midnight, America/New_York, converted to UTC). One implementation: `focus/data/cs_windows.py::due_instant` (stage 10); the economics repository (stage 14) calls it and never re-derives the due. | Missing 744 row or date → `DUE_UNKNOWN` → cost unknown. The gate date and the earliest date are **not** the due. |
| Finish | The scheduled RELEASE time of the **last required open job** on the aircraft. Every open job counts, including those the schedule could not place. Verified-complete jobs count as already released. | One unplaceable required job → finish **unknown** → cost unknown (`COMPLETION_UNKNOWN`). A finish resting on forecast-only facts (part ETA, nominal/virtual crew) is **conditional**. |
| Booked liability | `WEB_APP.FOCUS_SOL_TESTING2_LiabilityCheckpoint.CumulativeAccounted` (latest by SequenceNumber). | A **floor** on modeled exposure — never added on top. Approved contract terms and booked liability are OD-12 (open). |
| Cap | Only an explicit cap on the term. | `economics.cap_policy = EXPLICIT_ONLY`; the scenario's `CapFraction` is never applied silently. Owner: no cap (D-31). |

## 4. Definitions and formulas (all exact)

Money is integer cents or `fractions.Fraction` cents. Time inside the engine is integer UTC minutes since the Unix
epoch; source seconds become "not before" floors by ceiling to the minute.

```
rate_cents_per_day  = Fraction(DailyRate_decimal_string) * 100           # exact; never float
due_minute          = to_minute( local_midnight_after(CS_OP_UNLOAD_744 + 2 days, tz="America/New_York") )
delay_minutes(f)    = max(0, f - due_minute)                             # f = finish minute
raw(f)              = rate_cents_per_day * delay_minutes(f) / 1440       # Fraction cents
modeled(f)          = min(raw(f), cap_cents)   if an explicit cap exists else raw(f)
penalty(f)          = max(modeled(f), accrued_floor_cents) if a booked floor exists else modeled(f)
unavoidable         = penalty(cutoff_minute)        # already incurred at the data cut; same in every candidate
controllable(f)     = penalty(f) - unavoidable      # the only part candidates are compared on
marginal(at, days=1)= penalty(at + 1440*days) - penalty(at)   # cost of one more day late at `at`
```

**Known zero vs unknown vs unsupported.** A supported term with rate 0 is *known zero* (no pressure, still counted as
cost-known). A missing term, missing due, missing authority or ambiguous term is *unknown*. A non-linear curve, an
unsupported currency or a sub-cent rule the code does not implement is *unsupported* (reported, never silently
linearized). Only `LINEAR_DAILY` is supported.

**Authority labels.** The owner's planning rates are `ASSUMED` — a proxy for what a late day costs the airline, never
contractual liability. An `ACTUAL` label requires an approved contract term (OD-12).

## 5. The comparator — how two candidate schedules are compared

A later level only breaks a tie in every level above it. No monetary tolerance (`economics.monetary_tolerance_cents = 0`).
The order comes from policy `objective.order`, which must contain exactly these six levels.

| Order | Level (policy name) | Key field(s), lower is better | Meaning |
| ---: | --- | --- | --- |
| 0 | `FEASIBILITY` | — | Only candidates that pass the independent validator (V1–V9 + extended checks, 0 violations, 0 required skips) are ever compared. No constraint is traded for cost. |
| 1 | `COMMITMENT_DEFENSE` | `−defended`, then `−exact` | More incumbent tasks kept in their committed slot (KEPT or CREW_CHANGED), then more kept with the exact crew (KEPT). |
| 2 | `CONTROLLABLE_COST` | `unknown_completion_aircraft` | Fewer aircraft whose late cost cannot be worked out. |
| 3 | `CONTROLLABLE_COST` | `controllable_known_cents` | Lower exact controllable dollars, summed over cost-known (known + conditional) aircraft. |
| 4 | `NVA_MINUTES` | `travel_plus_wait_minutes` | Less crew travel and waiting (non-value-added person-minutes). |
| 5 | `OT_AND_CHURN` | `ot_minutes`, then `continuity_breaks` | Less authorized overtime, then fewer crew changes on a job. |
| 6 | `SCARCITY_AFFINITY_GATE` | `deferred_phases` | Fewer phases left unplaced for lack of capacity (a backlog tie-break; raw counts never outrank money). |
| 7 | — | `signature` | `SIG-sha256(sorted (phase_id, start, crew))`: deterministic tie-break so runs repeat. |

```python
def better(candidate, best) -> bool:
    level = first_level_where_keys_differ(candidate.key, best.key)        # walk key fields in policy order
    if level is None or candidate.key[level] > best.key[level]:
        return False                                                     # not strictly better
    # Never cheaper by ignoring missing aircraft: at or after the cost levels, a candidate whose unknown-cost aircraft
    # differ from best's is better only if its unknown set is a STRICT SUBSET of best's (makes some known, loses none).
    if level_index(level) >= level_index("unknown_completion_aircraft") \
            and candidate.unknown != best.unknown and not (candidate.unknown < best.unknown):
        return False
    # A kept commitment can never be lost or downgraded by a later candidate.
    for r in best.commitment_results:
        new = candidate.outcome_of(r.incumbent_assignment_id)
        if r.outcome == "KEPT" and new != "KEPT":                       return False
        if r.outcome == "CREW_CHANGED" and new not in ("KEPT", "CREW_CHANGED"): return False
    return True
```

**Worked example (the owner-facing one).** Two aircraft. A costs $76,000/day and is due at the end of 12 March; B costs
$53,400/day and is due at the end of 14 March.

| Schedule | A finishes | B finishes | Cost |
| --- | --- | --- | --- |
| 1 | 14 Mar 12:00 (1.5 days late) | 14 Mar 18:00 (on time) | **$114,000** |
| 2 | 13 Mar 12:00 (0.5 days late) | 15 Mar 06:00 (0.25 days late) | **$51,350** |
| 3 | 12 Mar 20:00 (on time) | one job cannot be planned → unknown | unknown |

Schedule 2 beats 1 at order 3. Schedule 3 loses to both at order 2 (one unknown aircraft); its dollars are never read.
If schedule 2 moved a job already committed to a slot and schedule 1 did not, schedule 1 would win at order 1.

## 6. Steering: priority weights and cost of delay (search order only)

**Priority weights** (`EconomicsRegistry.derive_priority_weights(completions)`):

```
for each aircraft line:
    if term/due unsupported or unknown: status = unknown|unsupported, weight absent (it does not rank; never zero cost)
    at = projected completion minute in the seed, or the due minute when completion is unknown
         ("COMPLETION_UNKNOWN: marginal evaluated at the due instant" — an aircraft with a rate and a due but no finish
          still gets its weight, the full daily rate)
    marginal = marginal(at, days = economics.weight_horizon_days = 1)
normalized = marginal / max(marginal over all lines)      # exact Fraction 0..1, never rounded
expose raw rate, marginal, normalized and basis for every line
```

An aircraft finishing more than a day early has marginal 0 → no economic pressure (there is no carrying cost for early
aircraft; that is an open question, not a feature).

**Cost of delay of a phase** (`urgency.cost_of_delay`) — the apparent-tardiness-cost rule, made exact:

```
slack_minutes   = latest_start − earliest_start
latest_start    = the last instant from which the phase's CPM tail (work minutes on its critical chain to the
                  aircraft's release) still fits into the line's OPEN REGULAR minutes before the due instant —
                  a walk back through the actual admitted shift windows (OpenClock); no averaged or packed days.
earliest_start  = the phase's start in the neutral seed (the cutoff when unplaced)
step            = max(0, slack_minutes) // 360               # 6-hour steps
decay           = COD_DECAY[step] if step < len(COD_DECAY) else 0
COD_DECAY[i]    = round(exp(-i/4) * 1_000_000)  for i = 0..58  (1000000, 778801, 606531, 472367, 367879, …, 1)
                  → one day of slack divides urgency by e; integers only, so every platform orders identically
cost_of_delay   = marginal_cents(aircraft) * decay          # phases of aircraft without a known positive weight: absent
```

**Dispatch key in the economic pass:** committed first, then cost of delay (descending), then critical-path urgency,
then FIFO availability, then stable key. **Long waits:** a phase that waited more than 480 minutes past its earliest
start lost time to its team; up to 40 such jobs are targeted by search moves (move ahead of the jobs that held its team),
kept only when the whole fleet is strictly better.

**Lesson (D-31, DEC-34):** rates steer the plan, not only its price. On one 10-aircraft forecast the first pass alone cost
30% more at the owner's rates than a first pass made with one rate for every aircraft, and the improvement search then
took a quarter off (−24%). The first build's shipped 30-second budget was consumed by the first pass, leaving the search
no time. **The rebuild must make the first pass fast enough that the improvement search gets real time inside the
20-minute pre-shift window**, and must report the search's share of the budget in every receipt.

## 7. Two plans per run

| Plan | Uses | Purpose |
| --- | --- | --- |
| `EXECUTABLE` | Confirmed facts only: received parts, real named people with admitted roster/attendance, known requirements, located QA holds. | Dispatch and the next shift's frozen goals. Published first (D-22); its finalize (head moved) ends the 20-minute window (D-28, C49). Many aircraft legitimately have an unknown finish in it. |
| `FORECAST` | Expected part dates (precision-aware floors), nominal/inferred crews, labeled virtual MHE/PSC/TST support. | Delivery dates, costs, commitments and criticality. Finish dates are labeled conditional. Accepted after the executable plan on the same snapshot. **Judge cost steering on the forecast.** |

## 8. Criticality (D-29) — one definition, from the objective

> **A job's criticality = the modeled cost of one more day late for its aircraft, in the accepted FORECAST plan, as a
> share of the highest such cost in the fleet (0 to 1).** It is a property of the aircraft, shared by its jobs.

| State | Cost of one more day | Example at $80,000/day |
| --- | --- | --- |
| `LATE` (finishes after due) | the daily rate | $80,000 |
| `ON_TIME` (finishes before due) | only what falls past the due | 12 h margin → $40,000; ≥ 1 day margin → $0 |
| `PAST_DUE` (due passed when planned, finish unknown) | the daily rate, whatever the finish | $80,000 |
| `FINISH_UNKNOWN` (not yet due, finish unknown) | unknown — never zero | — |
| `NO_RATE_OR_DUE_DATE` | unknown — never zero, never filled | — |
| `NO_OPEN_WORK` | nothing | $0 |

Weight = cost_per_day / max(cost_per_day over aircraft with a known cost). **Reported only:** no plan, goal or score
reads it. Whether it weights team scores is the owner's decision (DEC-31). Evidence for keeping it aircraft-level: a
single job slipping one shift moved no delivery (378/378 jobs at 5 aircraft, 60/60 sampled at 10, 3,189/3,189 at 50);
single-job costs, where non-zero, overlapped 2.2–6.2× when summed, so a dollar value per job cannot be a points
currency; weighting scores by criticality moved a team's score by 0.05 points on average (max 2.8, rank agreement
0.9996) on a 50-aircraft, 14-day simulation.

## 9. "Is the objective working?" — the status every run must report (D-30)

Every pipeline status (`python -m focus.cli pipeline --key K --status`) and schedule receipt carries, **per plan
(executable and forecast)**, an `objective` block:

| Field | Meaning |
| --- | --- |
| `cost_steering` | `full` (every aircraft has a cost), `partial` (some do; only those compared), `none` (no aircraft has a cost: every candidate ties at orders 2–3 and the plan is chosen on travel/wait/OT; only the search order follows rates). |
| `message` | One sentence saying the same. |
| `aircraft`, `cost_known` | Aircraft in the plan; aircraft with known or conditional cost. |
| `rate_known`, `aircraft_without_rate` | Aircraft with a usable rate; line numbers with none (never filled in). |
| `due_date_known`, `aircraft_without_due_date` | Aircraft with a CS744-derived due; line numbers with none. Every aircraft in work should have one. |
| `past_due_when_planned` | Aircraft whose due had already passed at planning time. |
| `finish_known`, `finish_conditional`, `finish_unknown`, `aircraft_without_finish` | Aircraft by projected finish state. |
| `cost_unknown_by_reason` | First cause per unknown-cost aircraft, counted (`ECONOMICS_MISSING`, `NO_EFFECTIVE_TERM`, `AIRCRAFT_NOT_MAPPED`, `DUE_UNKNOWN`, `COMPLETION_UNKNOWN`, `UNSUPPORTED_TERM`). |
| `unplanned_open_jobs`, `unplanned_open_jobs_by_reason` | Required jobs that could not be planned, by first reason, largest first. |

Beside it: `readiness_gaps` (admitted data gaps by code, largest first, including `CALENDAR_NO_DAYS_LEFT` and
`CALENDAR_ENDS_BEFORE_DUE` — a line whose calendar ends at or before its due can be planned on time or not at all,
never late, so its lateness is never costed; FOCUS never adds calendar days), `criticality` (§8) and `window` (minutes
from the data cut to the executable finalize vs the owner's 20).

**What makes a cost unknown, and the only acceptable fixes**

| Cause | Looks like | Fix (never an invented input) |
| --- | --- | --- |
| No rate | `ECONOMICS_MISSING`, `NO_EFFECTIVE_TERM`, `AIRCRAFT_NOT_MAPPED` | Load a term for that customer and minor model from the owner's table; ask the owner for missing rows (DEC-35). |
| No due | `DUE_UNKNOWN` | The line lacks a CS744 unload date in the same run: fix control-station data. |
| A job has no duration | job blocked with a duration reason | A duration producer, or the owner's fallback decision (OD-02). |
| No control-station window | job blocked with a CS reason | OD-05 and the cs_windows producer. |
| Dependency loop | jobs quarantined | Report loops to the data owner; FOCUS never drops an edge. |
| Invalid crew size | job blocked with a crew reason | OD-01 fixed the meaning (simultaneous); fix the rows. |
| Calendar ends early | `CALENDAR_NO_DAYS_LEFT`, `CALENDAR_ENDS_BEFORE_DUE` | The calendar producer must cover past each due, including days after roll-out for already-late aircraft (DEC-28). |
| Part with no date (executable only) | waits for confirmed receipt | Expected; the forecast uses the expected date and labels it conditional. |

**Rules for anyone wiring live data.** Do not make a cost known by inventing an input — an unknown cost that is reported
is correct; a known cost built on a guess is wrong and looks right. Do not move the cost objective down the order or add a
weighted sum. Report `objective` with every run until the forecast shows `cost_steering = full`. Speed work never comes
before this: a fast pipeline whose objective compares nothing is not doing its job.

## 10. Test vectors (the rebuild must pass all of these)

| # | Given | Then |
| --- | --- | --- |
| T1 | rate $76,000/day; due 12 Mar 24:00 local; finish 14 Mar 12:00 local | delay 2,160 min; cost 7,600,000 × 2,160 / 1,440 = **11,400,000 cents ($114,000)** |
| T2 | rate $53,400/day; finish 6 h after due | 5,340,000 × 360 / 1,440 = **1,335,000 cents** |
| T3 | rate $58,282.43/day (decimal) ; 1 minute late | exact Fraction 5,828,243/1,440 cents — never rounded during comparison |
| T4 | finish before due | cost 0 (known); early is worth nothing extra |
| T5 | explicit cap 1,000,000 cents, raw 1,200,000 | 1,000,000 |
| T6 | booked floor 500,000, modeled 300,000 | penalty 500,000; controllable = penalty − unavoidable |
| T7 | rate 0 | known zero, counted as cost-known, no pressure |
| T8 | no term / ambiguous term / no CS744 / one unplaceable job | unknown (`NO_EFFECTIVE_TERM` / `NO_EFFECTIVE_TERM` (ambiguous) / `DUE_UNKNOWN` / `COMPLETION_UNKNOWN`); counted at order 2, excluded from order 3 |
| T9 | candidate X: 1 unknown aircraft, $10; Y: 0 unknown, $1,000,000 | Y better (order 2) |
| T10 | X and Y both 1 unknown but different aircraft; X cheaper | X is **not** better (unknown sets differ, not a strict subset) |
| T11 | X cheaper by $1 but loses a KEPT commitment Y kept | X is **not** better |
| T12 | a lower weighted-tardiness candidate with a capped or nonlinear term costs more dollars (A45) | the exact evaluator governs; weights alone never claim an improvement |
| T13 | weights: marginals 8,000,000 / 4,000,000 / 2,000,000 cents | normalized 1, 1/2, 1/4 exactly |
| T14 | criticality: late aircraft at $80k/$40k/$20k; one with a week of margin | 1, 0.5, 0.25, 0 |
| T15 | COD_DECAY: slack 0 / 359 / 360 / 1,440 / 21,239 / 21,240 minutes | decay 1,000,000 / 1,000,000 / 778,801 / 367,879 / 1 / 0 — the table's last entry (index 58) covers slack 20,880–21,239; slack ≥ 21,240 (step ≥ 59) → 0 |
| T16 | two aircraft share one pure crew, $100/day vs $10/day, different prerequisite chains (A44) | the CLI schedule's economic redispatch lowers exact fleet cost versus the neutral seed |

## 11. Lessons learned that shape this objective

1. **A run can publish a plan and never compare a dollar** (D-30). Nothing fails, so nothing shows it — hence the
   mandatory `objective` status and `cost_steering`.
2. **Unknown is never zero.** Treating a missing rate, due or finish as zero makes a broken plan look cheap.
3. **Weighted tardiness is not dollars** (A45). Weights order the search; acceptance always recomputes exact
   complete-fleet cost.
4. **The aircraft finish is the release of every required job**, not the max of the jobs that happened to be scheduled.
5. **Dollars per job were investigated and rejected** (task-valuation reports 01–08): a one-shift slip of one job moved
   no delivery; non-zero single-job costs overlapped and could not be summed.
6. **Calendar coverage decides whether lateness can be costed** (D-30): a calendar that stops at the due date makes late
   finishes impossible to plan, so cost silently disappears. Report `CALENDAR_ENDS_BEFORE_DUE`.
7. **The rate table is keyed by operator airline, not contractual buyer**; lessors and other buyers have no row.
8. **Ticket-revenue rates were 2.7–5.2× the owner's proxy** and changed the customer ranking (rank agreement 0.70);
   superseded figures stay labeled in `fixtures/economics/ticket_revenue_proxy.csv` (used only for the synthetic open-order mix).
9. **Search time matters as much as the rule** (DEC-34): budget the first pass so the improvement search runs.

## 12. Open — not decided, do not build without the owner

- OD-12: approved contract terms, sale bases and booked-liability checkpoints for live aircraft (planning rate and no-cap
  are decided).
- DEC-31: whether criticality weights team scores (today: reported only).
- DEC-34: the production search budget (measure on several fleets; never tune to one).
- DEC-35: a rate row or rule for operator/model pairs the table lacks.
- A carrying cost for early aircraft (today an early aircraft costs nothing, so its jobs have criticality 0).
- A proven optimum (the optional CP-SAT stage only proposes job orders to the same comparator; `global_optimality_proven`
  stays false for the heuristic).

## 13. Implementation contract

| Module | Function | Contract |
| --- | --- | --- |
| `focus/economics/repository.py` | `build_economics(snapshot) -> dict[line, AircraftEconomics]` | One term per aircraft by selector precedence; ambiguity/missing → UNKNOWN with reason codes; every CUSTOMER_MODEL rate equal to the captured stored rate table (`RATE_TABLE_MISMATCH` / `RATE_TABLE_UNAVAILABLE`); due from same-run CS744 unload + 2 days, end of local day. |
| `focus/economics/rate_table_store.py` + `sql/programmability/12_economics.sql` | `rates load`, `rates verify`, `usp_LoadEconomicRateTable`, `usp_ActivateEconomicRateTable` | The owner's file stored byte for byte with its SHA-256 and one row per operator × minor model; immutable revisions; forward-only active head; the stored bytes re-parse to the stored rows. |
| `focus/economics/rate_file.py` + `tools/build_economics_rows.py` | `penalty_terms()`, `unpriced_pairs()` | Reads the owner's CSV by column name; exact-match customer-code → operator list; writes ASSUMED rows; exits 2 while any aircraft is unpriced; never fills a rate. |
| `focus/economics/registry.py` | `penalty`, `marginal`, `derive_priority_weights` | §4 and §6 exactly, on Fractions. |
| `focus/economics/evaluator.py` | `aircraft_completions`, `line_costs`, `summarize`, `objective_status` | §3 finish rule, §4 costs, §9 status; unknown lines preserved. |
| `focus/engine/max/optimizer/comparator.py` (stage 14; the orchestrator of stage 15 imports it) | `key_levels`, `evaluate_key`, `improved_level`, `better` | §5 exactly; levels from policy `objective.order`. |
| `focus/engine/max/optimizer/urgency.py` | `OpenClock`, `cost_of_delay`, `long_waits` | §6 exactly; integer decay table. |
| `focus/valuation/criticality.py` | `aircraft_criticality`, `job_criticality`, `report` | §8 exactly; reported only. |
| `focus/validation/plan.py` | E_ECONOMICS | Recomputes completion and cost from the snapshot + final plan independently; mismatch is a violation. |

SQL: per-aircraft results are projected to `focus.PlanAircraftOutcome` (S09) and the candidate summary to
`focus.CandidatePlan` (S08); the resolved term per aircraft to the S07 economics projection. Nothing in SQL computes a
cost; SQL stores exact payloads and display projections.
