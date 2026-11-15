# Prompt 14 — Economics: the late-delivery penalty objective

> Stage 14 of 31 · Needs: 06, 10, 11, 13 · Produces: `focus/economics/{rate_file,repository,registry,evaluator}.py`,
> `focus/valuation/criticality.py`, `focus/engine/max/optimizer/comparator.py`, `focus/engine/max/optimizer/urgency.py`,
> `tools/build_economics_rows.py`, the S07 economics projection, tests · Requirement IDs: C12, C27, C40–C46, C58 ·
> Acceptance cases: A23, A44, A45, A46, A73, A74, A75, A76, A77

## 1. Why this stage matters

This is the objective function: what "a better schedule" means. The owner's rule is global minimization of late-delivery
penalty cost across the whole fleet. Get it subtly wrong and the scheduler optimizes something else — the first build had
runs that published plans without comparing a single dollar because every cost was silently unknown, and earlier code
that treated unknown as zero preferred plans that hid aircraft. This stage builds the exact money model, the
lexicographic comparator, the steering weights, criticality and the status that proves the objective is working. The
normative text is `docs/reference/05_ECONOMIC_OBJECTIVE.md`; implement it exactly.

## 2. Read first

- `docs/reference/05_ECONOMIC_OBJECTIVE.md` — all sections. §4 formulas, §5 comparator, §6 steering, §8 criticality, §9 status, §10 test vectors, §13 contract.
- `docs/reference/09_DATA_SOURCES.md` economics sections and `docs/sql/01_source_web_app.md` (the seven
  `FOCUS_SOL_TESTING2_*` tables); `docs/sql/07_focus_snapshot_economics.md` (the projection you write).
- `fixtures/economics/airline_economic_proxy.csv` (the owner's rate table) and `fixtures/economics/README.md`.
- `docs/reference/04_DECISIONS_AND_LESSONS.md`: D-29, D-30, D-31, D-32, OD-06, OD-12, DEC-28, DEC-31, DEC-34, DEC-35.

## 3. Inputs you can rely on

The admitted snapshot (stage 06) with the economics datasets and same-run CS windows; the CS744 due rule and calendar
coverage gaps (stage 10); the release graph and aircraft completion inputs (stage 11); the duty ledger's travel/wait/OT
accounting (stage 13); exact money and time helpers (stage 02).

## 4. Deliverables

| Module / file | Functions |
| --- | --- |
| `focus/economics/rate_file.py` | `load_rate_table(path) -> RateTable` (by column name; `daily_airline_economic_proxy_usd` only), `penalty_terms(rate_table, customer_operator_map) -> list[TermRow]`, `unpriced_pairs(aircraft, rate_table, map) -> list[UnpricedAircraft]` |
| `tools/build_economics_rows.py` | CLI: reads the CSV + an explicit `CustomerCode,RateCustomer` list + the aircraft list; writes ASSUMED rows for the economics term tables; prints unpriced aircraft; exits **2** while any aircraft is unpriced. Never fills a rate. |
| `focus/economics/repository.py` | `build_economics(snapshot) -> dict[int, AircraftEconomics]` — term resolution (§3 of the reference) and due instant |
| `focus/economics/registry.py` | `EconomicsRegistry(economics, policy)`: `supported(line)`, `penalty(line, minute)`, `marginal(line, minute, days=None)`, `derive_priority_weights(completions) -> dict[int, WeightRecord]` |
| `focus/economics/evaluator.py` | `aircraft_completions(open_jobs, dispositions, releases, lines)`, `line_costs(registry, completions, cutoff_minute)`, `summarize(costs) -> CostSummary`, `objective_status(plan, snapshot, planned_at) -> dict` |
| `focus/engine/max/optimizer/comparator.py` | `key_levels(policy)`, `evaluate_key(decode, summary, commitments, ledger) -> ObjectiveKey`, `improved_level(a, b)`, `better(a, b) -> bool` |
| `focus/engine/max/optimizer/urgency.py` | `COD_STEP_MINUTES = 360`, `COD_DECAY` (generated integer table), `OpenClock`, `cost_of_delay(ctx, registry, seed, weights)`, `long_waits(decode, focus=40)` |
| `focus/valuation/criticality.py` | `aircraft_criticality(costs, planned_at)`, `job_criticality(criticality, line)`, `report(criticality)` |
| S07 projection writer | Writes `focus.SnapshotAircraftEconomics` (and the unpriced list) during admission, rebuildable from the snapshot. |

## 5. Rules

1. **MUST** take the daily rate only from the owner's airline economic proxy (`daily_airline_economic_proxy_usd`) through
   economics term rows labeled `ASSUMED`; no other column of the table is used (C40, D-31).
2. **MUST** match customer code → operator airline through an explicit, exact-match list; an aircraft whose
   operator/minor-model pair has no row is **unpriced**: listed every run, cost unknown, never a borrowed, averaged or
   median rate (C40, DEC-35, A73).
3. **MUST** resolve exactly one effective term per aircraft by selector precedence `aircraft_override` > `contract` >
   `customer_model`, on exact keys/bytes/lengths and effectivity, under exactly one current mapping revision and one
   active scenario revision; two candidates at the same precedence are ambiguous → unknown, never resolved by row order (A46).
4. **MUST** compute the due instant as `next_local_midnight(CS744 CS_OP_UNLOAD + 2 days)` in the plant zone from the
   **same source run**; missing → `DUE_UNKNOWN`. The gate date and the earliest date are never the due (C41, A23, A74).
5. **MUST** compute cost exactly: `raw = rate_cents_per_day × max(0, finish − due) minutes ÷ 1,440` (Fraction), cap only
   when the term carries an explicit cap (`economics.cap_policy = EXPLICIT_ONLY`; the owner set no cap), booked liability
   as a floor, controllable = penalty(finish) − penalty(cutoff) (C42).
6. **MUST** define an aircraft's finish as the release of its **last required open job**; one unplaceable required job
   makes the finish unknown and the cost unknown (`COMPLETION_UNKNOWN`); forecast-only facts make it conditional.
7. **MUST** treat unknown as unknown: unknown-cost aircraft are counted at comparator order 2 and excluded from order 3;
   a known zero rate is known (C43).
8. **MUST** compare candidates exactly as `05_ECONOMIC_OBJECTIVE.md` §5: policy `objective.order` must contain exactly the
   six levels; key fields `−defended, −exact, unknown_completion_aircraft, controllable_known_cents,
   travel_plus_wait_minutes, ot_minutes, continuity_breaks, deferred_phases, signature`; no monetary tolerance; the
   strict-subset rule for different unknown sets; a KEPT/CREW_CHANGED commitment of the incumbent best is never lost or
   downgraded (C43, A75).
9. **MUST** derive priority weights as the marginal cost of one more day (`economics.weight_horizon_days = 1`) at each
   aircraft's projected completion (at the due instant when completion is unknown), normalized exactly by the fleet
   maximum, exposing raw rate, marginal, normalized value and basis. Weights order the search only; they never decide
   acceptance (C27, A44, A45).
10. **MUST** compute cost of delay per phase as `marginal_cents × COD_DECAY[max(0, latest_start − earliest_start) // 360]`
    with `COD_DECAY[i] = round(exp(−i/4) × 1,000,000)` for i = 0..58 (precomputed integer table, committed and tested) and
    `latest_start` from `OpenClock` over the line's admitted open regular minutes (no packed days).
11. **MUST** report criticality per `05` §8 from the accepted FORECAST plan: states LATE, ON_TIME, PAST_DUE,
    FINISH_UNKNOWN, NO_RATE_OR_DUE_DATE, NO_OPEN_WORK; weight = cost per day ÷ fleet maximum; unknown states are `null`,
    never 0. Reported only — no plan, goal or score reads it (C45, DEC-31, A77).
12. **MUST** produce `objective_status` for every plan (executable and forecast) with every field of `05` §9, including
    `cost_steering` = full | partial | none, and include `readiness_gaps` (with `CALENDAR_NO_DAYS_LEFT`,
    `CALENDAR_ENDS_BEFORE_DUE`) beside it (C44, C58, A76).
13. **MUST** hold the fleet to whichever aircraft have open tasks at the cut (C46); nothing in economics may filter
    aircraft by customer, rate availability or a configured list.
14. **MUST NOT** add a weighted sum, move money below job counts, or let any economic consideration trade away a
    constraint, a validator pass or a kept commitment.

## 6. Algorithms and data flow

1. **Admission** (stage 06 calls into this stage): `build_economics(snapshot)` → per aircraft `AircraftEconomics(status
   KNOWN|ZERO|UNKNOWN|UNSUPPORTED, daily_rate_cents: Fraction|None, due_at, cap_cents, accrued_floor_cents, authority,
   selector, reasons)`; write the S07 projection rows; add `ECONOMICS_*`/`DUE_UNKNOWN` readiness gaps.
2. **Scheduling** (stage 15 calls): build `EconomicsRegistry`; after the neutral seed, `derive_priority_weights(
   seed_completions)` → `cost_of_delay` per phase → economic redispatch order; every candidate is evaluated with
   `aircraft_completions` → `line_costs` → `summarize` → `evaluate_key`; acceptance uses `better()` only.
3. **Receipts**: every candidate stores `CostKnownAircraft`, `CostUnknownAircraft`, `ControllableCostCentsDisplay`,
   `UnavoidableCostCentsDisplay`, `CostSteering` (`focus.CandidatePlan`) and per-aircraft outcomes
   (`focus.PlanAircraftOutcome` at acceptance) with exact rationals in the payload.
4. **Status**: the pipeline status embeds `objective_status` for both plans and the forecast's `criticality.report`.

Generate and pin the decay table:

```python
COD_DECAY = tuple(int(round(math.exp(-i / 4) * 1_000_000)) for i in range(59))
assert COD_DECAY[:5] == (1000000, 778801, 606531, 472367, 367879) and COD_DECAY[-1] == 1
```

## 7. SQL Server objects

Read: the seven `WEB_APP.FOCUS_SOL_TESTING2_*` tables (through the snapshot), `WEB_APP.FOCUS_CS_WINDOWS` (station 744,
same run). Write: the S07 projection (`docs/sql/07_focus_snapshot_economics.md`), economics readiness gaps
(`focus.ReadinessGap`), candidate summaries (`focus.CandidatePlan`) and accepted per-aircraft outcomes
(`focus.PlanAircraftOutcome`, stage 19). Nothing computes money in SQL; decimal columns are `…Display` projections.

## 8. Failure behavior and reason codes

`ECONOMICS_MISSING`, `NO_EFFECTIVE_TERM` (including ambiguous), `AIRCRAFT_NOT_MAPPED`, `UNPRICED_OPERATOR_MODEL`,
`DUE_UNKNOWN`, `COMPLETION_UNKNOWN`, `UNSUPPORTED_TERM`, `UNSUPPORTED_CURVE`, `UNSUPPORTED_CURRENCY`,
`ECONOMICS_RESTRICTED` (API redaction without an economics grant — null, never zero). `tools/build_economics_rows.py` exit
codes: 0 all priced, 2 some unpriced (rows still written for the priced ones), 1 input error.

## 9. Tests to write

All sixteen vectors of `05_ECONOMIC_OBJECTIVE.md` §10 as named tests (`test_t01_linear_cost_exact` … `test_t16_steering_improves_fleet_cost`), plus:

- `test_a73_unpriced_pair_listed_never_filled` — GIVEN Qatar Airways 787-10 with no row WHEN rows are built THEN the
  aircraft is listed, exit code 2, its cost unknown, and no other row's rate appears for it (A73).
- `test_a74_due_end_of_local_day_dst` — unload 2026-03-08 → due 2026-03-11T04:00Z; finish due+1 min costs rate/1,440 (A74).
- `test_a75_comparator_vectors` — T9–T11 (A75).
- `test_a76_cost_steering_states` — all rates missing / half / none → none / partial / full with exact counts and lists (A76).
- `test_a77_criticality_states` — every state, weights 1, 0.5, 0.25, 0 and nulls (A77).
- `test_a44_economic_redispatch_improves_exact_fleet_cost` — two aircraft share one pure crew, $100 vs $10/day (A44).
- `test_a45_exact_evaluator_beats_weighted_tardiness_and_keeps_unknowns` — capped term counterexample (A45).
- `test_a46_authority_labels_no_fabricated_rates_and_missing_due` and `test_ambiguous_term_is_unknown_not_row_order` (A46).
- `test_a23_due_is_cs744_proxy_not_gate_or_earliest` (A23).
- `test_rate_table_reads_by_column_name` — column order shuffled → same rates; any other column ignored.
- `test_weights_exact_no_rounding` and `test_cod_decay_table_pinned`.
- `test_objective_order_policy_validation` — a policy missing or duplicating a level is rejected at load.

## 10. Lessons from the first build

- A run could finish, publish a plan and never compare a dollar; nothing failed, so nobody noticed (D-30). Hence the
  mandatory `objective_status` and `cost_steering`.
- The comparator's documentation drifted: one page put the deferred-phase count before money. The tests pinned money first
  (`test_money_outranks_the_deferred_count`); `05` §5 is the authority.
- Ticket-revenue rates were 2.7–5.2× the owner's proxy and reordered customers (rank agreement 0.70); only the owner's
  column is used now (D-31).
- The table is keyed by operator airline, not contractual buyer; lessors have no row — list them, never guess.
- Per-job dollar values were investigated and rejected (single-job slips moved no delivery; costs overlapped 2.2–6.2×).
- The shipped 30-second search budget was eaten by the first pass, so rates steered only the first pass; on one fleet
  the search, when it ran, cut late cost by 24% (DEC-34; stage 17 fixes the budget split).
- Calendars that end at the due date make lateness impossible to plan and therefore impossible to cost (D-30).

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_economics*.py tests/unit/test_comparator.py tests/unit/test_urgency.py tests/unit/test_criticality.py tests/unit/test_rate_file.py
python tools/build_economics_rows.py --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --aircraft <snapshot aircraft list> ; echo "exit=$?"
python -m focus.cli schedule --source-run <fixture run> --purpose FORECAST --budget-seconds 30 --json | jq '.objective_status.cost_steering'
```

Evidence: the sixteen vectors with expected/observed values, the unpriced list and exit code, the forecast's
`objective_status` (must be `full` on the fixture fleet, whose synthetic aircraft are all priced), and the criticality
report. Mark stage 14 `fixture_verified`.

## 12. Do not

- Do not invent a default rate, a default due date or a cap.
- Do not compute dollars per job or weight team scores by criticality (owner decisions pending).
- Do not compare known cost across different aircraft sets except by the strict-subset rule.
- Do not let `cost_steering = none` pass silently; it is reported in every status and alert.

## 13. Hand-off

Stage 15 consumes `EconomicsRegistry`, `cost_of_delay`, `better()` and `objective_status`; stage 19 projects per-aircraft
outcomes into `focus.PlanAircraftOutcome`; stage 20 reports `objective`, `criticality` and `readiness_gaps` in every
pipeline status; stage 27 renders them in the Economics, Management and Project views.
