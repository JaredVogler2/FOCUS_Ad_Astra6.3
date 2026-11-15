# Prompt 14 — Economics: the late-delivery penalty objective

> Stage 14 of 31 · Needs: 02 (exact money and time helpers), 06 (admitted snapshot, economics datasets, rate-file loader),
> 10 (`due_instant`, calendar coverage gaps), 11 (release graph), 13 (duty-ledger travel/wait/OT accounting) · Produces:
> `focus/economics/{repository,registry,evaluator}.py`, `focus/valuation/criticality.py`,
> `focus/engine/max/optimizer/comparator.py`, `focus/engine/max/optimizer/urgency.py`, the S07 economics projection,
> tests (it consumes `focus/economics/rate_file.py` and `tools/build_economics_rows.py`, built in stage 06) ·
> Requirement IDs: C12, C27, C40–C46, C58 · Acceptance cases: A23, A44, A45, A46, A73, A74, A75, A76, A77, A206 (with 06),
> A211 (with 06), A212

## 1. Why this stage matters

This is the objective function: what "a better schedule" means. The owner's rule is **global minimization of
late-delivery penalty cost across the whole fleet**: every aircraft with open work, through delivery, on named crews,
inside every hard constraint. Get it subtly wrong and the scheduler optimizes something else. The first build had runs
that published plans without comparing a single dollar because every cost was silently unknown, and earlier code that
treated unknown as zero preferred plans that hid aircraft. A weighted-tardiness shortcut once claimed improvements that
cost more real dollars.

This stage builds five things, and nothing else may re-implement them:

1. the **exact money model** — integer/Fraction cents, minutes late from a due instant, no float, no cap unless a term
   carries one;
2. the **lexicographic comparator** — feasibility first, then kept commitments, then fewer aircraft with unknown cost,
   then lower exact controllable dollars, then travel/wait, overtime/churn, deferred phases and a deterministic tie-break;
3. the **steering weights** — the marginal cost of one more day per aircraft and the cost of delay per phase, which only
   order the search;
4. **criticality** (D-29) — reported, never decisive;
5. the **objective status** (D-30) — the proof, in every run, that the objective compared real dollars.

The normative text is `docs/reference/05_ECONOMIC_OBJECTIVE.md`. This prompt restates it with the data contracts,
algorithms and worked numbers you implement; if the two ever disagree, report both (file and line) and stop.

## 2. Read first

| Document | Sections | Why |
| --- | --- | --- |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` | all (§4 formulas, §5 comparator, §6 steering, §8 criticality, §9 status, §10 vectors, §13 contract) | The normative objective |
| `docs/reference/09_DATA_SOURCES.md` | §4.7 (the seven economics datasets), §6.1–§6.3 (rate file → terms → per-aircraft resolution) | Source contracts and the resolution order you implement |
| `docs/sql/07_focus_snapshot_economics.md` | `SnapshotAircraftEconomics`, `SnapshotEconomicsSummary` | The projection you write |
| `docs/sql/08_focus_planning.md`, `docs/sql/09_focus_publication.md` | `CandidatePlan` cost columns, `PlanAircraftOutcome` | Where receipts and accepted outcomes land |
| `fixtures/economics/airline_economic_proxy.csv`, `customer_operator_map.csv`, `README.md` | all | The owner's rate table and the exact-match customer list |
| `docs/reference/03_POLICY_REGISTRY.md` | `economics.*`, `objective.order`, `due.grace_days`, `due.basis`, `criticality.*` | Every constant is policy data |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` | D-29, D-30, D-31, D-32, OD-06, OD-12, DEC-28, DEC-31, DEC-34, DEC-35 | The decisions this stage implements |
| `docs/reference/14_SYNTHETIC_FIXTURES.md` | §2 (six priced demo aircraft and the dedicated economics fixtures) | Your test data |

## 3. Inputs you can rely on

- The admitted snapshot (stage 06) with the seven economics datasets captured **in the same source run** as
  `cs_windows`, re-read and hashed; the rate-file loader and the `rates build` CLI (stage 06 §6.12) that write the
  `ASSUMED` term rows.
- **The owner's rate table stored in SQL Server** (stage 06 `rates load`; seed `sql/seed/01_airline_economic_proxy.sql`):
  `focus.EconomicRateTable` (exact file bytes + SHA-256), `focus.EconomicRate` (one row per operator airline × 787
  minor model, the rate text exactly as in the file), `focus.EconomicCustomerOperator` (customer code → operator) and
  the active revision in `focus.EconomicRateTableHead`, captured in every run as datasets `econ_rate_table` and
  `econ_customer_operator`. Every CUSTOMER_MODEL rate the objective uses must equal this table.
- `focus/data/cs_windows.py::due_instant(fact, policy) -> (due_minute | None, unknown_reason | None)` (stage 10): the
  **only** implementation of the due rule; calendar coverage gaps `CALENDAR_NO_DAYS_LEFT` and `CALENDAR_ENDS_BEFORE_DUE`.
- The release graph (stage 11): every job's RELEASE node; verified-complete jobs are satisfied anchors.
- The duty ledger (stage 13): TRAVEL and WAIT person-minutes, minutes inside authorized OT windows, continuity breaks.
- Stage 02 helpers: `Fraction` money, integer UTC minutes, canonical JSON, `digest_id`.

## 4. Deliverables

| Module / file | Functions |
| --- | --- |
| `focus/economics/rate_file.py`, `tools/build_economics_rows.py` | **Built in stage 06** (prompt 06 §6.12: `load_rate_table`, `penalty_terms`, `unpriced_pairs`; `rates build` with `--customers`, exit 2 while any aircraft is unpriced). This stage consumes them unchanged and adds tests that pin their economic meaning (A73). |
| `focus/economics/repository.py` | `build_economics(snapshot, policy) -> dict[int, AircraftEconomics]` — per-aircraft term resolution (§6.1) and due; `economics_projection(economics) -> (rows, summary_row)` for S07 |
| `focus/economics/registry.py` | `EconomicsRegistry(economics, policy)`: `supported(line)`, `penalty(line, minute)`, `unavoidable(line, cutoff)`, `marginal(line, minute, days=None)`, `derive_priority_weights(completions) -> dict[int, WeightRecord]` |
| `focus/economics/evaluator.py` | `aircraft_completions(open_jobs, dispositions, releases, lines) -> dict[int, Completion]`, `line_costs(registry, completions, cutoff_minute) -> dict[int, LineCost]`, `summarize(costs) -> CostSummary`, `objective_status(plan, snapshot, planned_at) -> dict` |
| `focus/engine/max/optimizer/comparator.py` | `key_levels(policy) -> tuple[str, ...]`, `evaluate_key(decode, summary, commitments, ledger) -> ObjectiveKey`, `improved_level(a, b) -> str | None`, `better(candidate, best) -> bool` — the orchestrator of stage 15 imports these; no second copy |
| `focus/engine/max/optimizer/urgency.py` | `COD_STEP_MINUTES = 360`, `COD_DECAY` (generated, pinned integer table), `OpenClock`, `cost_of_delay(ctx, registry, seed, weights) -> dict[str, int]`, `long_waits(decode, focus=40)` |
| `focus/valuation/criticality.py` | `aircraft_criticality(costs, completions, planned_at) -> dict[int, Criticality]`, `job_criticality(criticality, line)`, `report(criticality) -> dict` |
| S07 projection writer | Writes `focus.SnapshotAircraftEconomics` (one row per census line, priced or not) and `focus.SnapshotEconomicsSummary` during admission, rebuildable from the snapshot |

### 4.1 Data contracts (exact names; stages 15–20, 26–27 and 30 depend on them)

```python
@dataclass(frozen=True)
class AircraftEconomics:                     # one per census line, priced or not
    line: int
    status: Literal["KNOWN", "ZERO", "UNKNOWN", "UNSUPPORTED"]
    authority: Literal["ASSUMED", "ACTUAL", "UNKNOWN"]
    customer_code: str | None; minor_model: int | None          # from the current aircraft mapping only
    selector: Literal["AIRCRAFT_OVERRIDE", "CONTRACT", "CUSTOMER_MODEL"] | None
    term_id: str | None; term_version: int | None; contract_key: str | None
    daily_rate_text: str | None              # exactly as read, e.g. "84372.0700"
    daily_rate_cents: Fraction | None        # Fraction(Decimal(daily_rate_text)) * 100; None unless KNOWN/ZERO
    curve: str                               # policy economics.penalty_curve; only "LINEAR_DAILY" is supported
    cap_cents: Fraction | None               # an explicit cap on the term only (economics.cap_policy = EXPLICIT_ONLY)
    accrued_floor_cents: Fraction | None     # latest liability checkpoint × 100 (a floor, never added on top)
    cs744_unload: date | None; due_proxy_date: date | None; due_minute: int | None
    reasons: tuple[str, ...]                 # resolution order; reasons[0] is FirstUnknownReason when not known

@dataclass(frozen=True)
class Completion:
    line: int
    state: Literal["KNOWN", "CONDITIONAL", "UNKNOWN", "NO_OPEN_WORK"]
    finish_minute: int | None                # release of the LAST required open job; None when UNKNOWN
    last_job: str | None
    first_unplaced: tuple[str, str] | None   # (job id, first deferral reason) when UNKNOWN

@dataclass(frozen=True)
class LineCost:
    line: int
    status: Literal["KNOWN", "CONDITIONAL", "UNKNOWN", "UNSUPPORTED"]
    delay_minutes: int | None
    penalty_cents: Fraction | None; unavoidable_cents: Fraction | None; controllable_cents: Fraction | None
    reason: str | None                       # first cause when UNKNOWN/UNSUPPORTED

@dataclass(frozen=True)
class CostSummary:
    controllable_known_cents: Fraction       # sum over KNOWN + CONDITIONAL lines
    unavoidable_known_cents: Fraction
    known_lines: frozenset[int]; conditional_lines: frozenset[int]; unknown_lines: frozenset[int]
    unknown_by_reason: Mapping[str, int]

@dataclass(frozen=True)
class ObjectiveKey:
    fields: tuple[tuple[str, int | Fraction | str], ...]   # (field name, value) in policy objective.order
    unknown: frozenset[int]                                # the unknown-cost aircraft of this candidate
    commitment_outcomes: Mapping[str, str]                 # incumbent assignment id → KEPT | CREW_CHANGED | MOVED | LOST

@dataclass(frozen=True)
class WeightRecord:
    line: int
    status: Literal["WEIGHTED", "UNKNOWN", "UNSUPPORTED"]
    raw_rate_cents: Fraction | None; at_minute: int | None
    marginal_cents: Fraction | None; normalized: Fraction | None
    basis: str                               # "PROJECTED_COMPLETION" | "COMPLETION_UNKNOWN: marginal evaluated at the due instant"
```

## 5. Rules

1. **MUST** take the daily rate only from the owner's airline economic proxy (`daily_airline_economic_proxy_usd`) through
   economics term rows labeled `ASSUMED`; no other column of the table is used (C40, D-31). A CUSTOMER_MODEL rate is
   used only when it equals the stored rate-table revision captured in the same run (`RATE_TABLE_MISMATCH` /
   `RATE_TABLE_UNAVAILABLE` otherwise — the line is UNKNOWN, never priced from either source alone) (A212).
2. **MUST** match customer code → operator airline through the explicit, exact-match list (whitespace trimmed, case and
   accents significant); an aircraft whose operator/minor-model pair has no row is **unpriced**: listed every run, cost
   unknown (`NO_EFFECTIVE_TERM`), never a borrowed, averaged or median rate (C40, DEC-35, A73).
3. **MUST** resolve exactly one effective term per aircraft in the order of `09_DATA_SOURCES.md` §6.3 (§6.1 below):
   one current mapping revision, one active effective scenario, one mapping row for the line, selector precedence
   `AIRCRAFT_OVERRIDE` > `CONTRACT` > `CUSTOMER_MODEL`, effectivity tested once at the cutoff, the highest `TermVersion`
   within the winning selector; a shared top version is `TERM_VERSION_CONFLICT` and two contract assignments are
   `CONTRACT_ASSIGNMENT_CONFLICT` — ambiguity is **unknown**, never resolved by row order (A46).
4. **MUST** take the due instant only from `due_instant` (stage 10): the end of the local day of
   `CS744 CS_OP_UNLOAD + due.grace_days (2)` in America/New_York, from the **same source run**; missing → `DUE_UNKNOWN`.
   The gate date and the earliest date are never the due (C41, A23, A74).
5. **MUST** compute cost exactly: `raw = rate_cents_per_day × max(0, finish − due) ÷ 1,440` as a `Fraction`; cap only
   when the term carries an explicit cap (`economics.cap_policy = EXPLICIT_ONLY`; the owner set none); booked liability
   is a floor; controllable = penalty(finish) − penalty(cutoff) (C42). No monetary tolerance
   (`economics.monetary_tolerance_cents = 0`).
6. **MUST** define an aircraft's finish as the release of its **last required open job**; one unplaceable required job
   makes the finish unknown and the cost unknown (`COMPLETION_UNKNOWN`); a finish resting on forecast-only facts (part
   ETA, nominal or virtual crew) is CONDITIONAL and still cost-known.
7. **MUST** treat unknown as unknown: unknown-cost aircraft are counted at comparator order 2 and excluded from order 3;
   a known zero rate is known (C43). An unknown is never coerced to 0 anywhere — receipts, API, SQL display columns.
8. **MUST** compare candidates exactly as §6.5: policy `objective.order` contains exactly the six levels; key fields
   `−defended, −exact, unknown_completion_aircraft, controllable_known_cents, travel_plus_wait_minutes, ot_minutes,
   continuity_breaks, deferred_phases, signature`; the strict-subset rule for different unknown sets; a KEPT or
   CREW_CHANGED commitment of the incumbent best is never lost or downgraded (C43, A75).
9. **MUST** derive priority weights as the marginal cost of one more day (`economics.weight_horizon_days = 1`) at each
   aircraft's projected completion (at the due instant when completion is unknown), normalized exactly by the fleet
   maximum, exposing raw rate, marginal, normalized value and basis. Weights order the search only; they never decide
   acceptance (C27, A44, A45).
10. **MUST** compute cost of delay per phase as `marginal_cents × COD_DECAY[max(0, latest_start − earliest_start) // 360]`
    with `COD_DECAY[i] = round(exp(−i/4) × 1,000,000)` for i = 0..58 (a committed, pinned integer table; 0 beyond it),
    `latest_start` from `OpenClock` over the line's admitted **open regular** minutes (no packed or averaged days).
11. **MUST** report criticality per §6.8 from the accepted FORECAST plan: states LATE, ON_TIME, PAST_DUE,
    FINISH_UNKNOWN, NO_RATE_OR_DUE_DATE, NO_OPEN_WORK; weight = cost per day ÷ fleet maximum; unknown states are `null`,
    never 0. Reported only — no plan, goal or score reads it (C45, DEC-31, A77).
12. **MUST** produce `objective_status` for every plan (executable and forecast) with every field of §6.9, including
    `cost_steering = full | partial | none`, and include `readiness_gaps` (with `CALENDAR_NO_DAYS_LEFT`,
    `CALENDAR_ENDS_BEFORE_DUE`) beside it (C44, C58, A76).
13. **MUST** hold the fleet to whichever aircraft have open tasks at the cut (C46, D-32); nothing in economics filters
    aircraft by customer, rate availability or a configured list. Every census line gets exactly one S07 row.
14. **MUST NOT** add a weighted sum, move money below job counts, or let any economic consideration trade away a
    constraint, a validator pass or a kept commitment.
15. **MUST** keep money out of SQL: the database stores exact payloads and `…Display` projections; nothing in SQL resolves
    a term or computes a cost (the validator's E_ECONOMICS recomputes independently in Python).

## 6. Algorithms and data flow

### 6.1 Per-aircraft resolution (`build_economics`, admission)

```python
def build_economics(snapshot, policy) -> dict[int, AircraftEconomics]:
    lines = snapshot.census.lines                                  # every line with open work (D-32)
    if policy.str("economics.penalty_curve") != "LINEAR_DAILY":     return all_lines(lines, "UNSUPPORTED", "UNSUPPORTED_CURVE")
    rev = exactly_one(econ_mapping_revision where IsCurrent = 1)   # 0 → NO_CURRENT_MAPPING_REVISION, ≥2 → MULTIPLE_CURRENT_MAPPING_REVISIONS
    scn = exactly_one(econ_scenario where IsActive and effective(cutoff))   # NO_SINGLE_ACTIVE_SCENARIO / MULTIPLE_ACTIVE_SCENARIOS
    out = {}
    for line in lines:
        reasons = []
        due_minute, due_reason = due_instant(snapshot.cs_fact(line, "744"), policy)     # stage 10; same run only
        mapping = rows(econ_aircraft_mapping, MappingRevisionId = rev, LineNumber = line)
        if not mapping:   out[line] = unknown(line, "AIRCRAFT_NOT_MAPPED", due_minute); continue    # no term search at all
        if len(mapping) > 1: out[line] = unknown(line, "ECON_ROW_INVALID", due_minute); continue
        cust, model = mapping[0].CustomerCode, mapping[0].MinorModel                     # the ONLY economics keys
        assignments = active_effective(econ_contract_assignment, line, scn, cutoff)
        if len(assignments) > 1: out[line] = unknown(line, "CONTRACT_ASSIGNMENT_CONFLICT", due_minute); continue
        candidates = {
          "AIRCRAFT_OVERRIDE": terms(scn, SelectorType="AIRCRAFT_OVERRIDE", LineNumber=line),
          "CONTRACT":          terms(scn, SelectorType="CONTRACT", ContractKey=assignments[0].ContractKey) if assignments else [],
          "CUSTOMER_MODEL":    terms(scn, SelectorType="CUSTOMER_MODEL", CustomerCode=cust, MinorModel=model),
        }                                                             # effective at the cutoff; byte-exact keys and lengths
        selector = first(s for s in PRECEDENCE if candidates[s])      # PRECEDENCE = AIRCRAFT_OVERRIDE, CONTRACT, CUSTOMER_MODEL
        if selector is None: out[line] = unknown(line, "NO_EFFECTIVE_TERM", due_minute); continue  # includes unpriced pairs
        top = max(t.TermVersion for t in candidates[selector])
        winners = [t for t in candidates[selector] if t.TermVersion == top]
        if len(winners) > 1: out[line] = unknown(line, "TERM_VERSION_CONFLICT", due_minute); continue
        term = winners[0]
        if term.Currency != "USD": out[line] = unsupported(line, "UNSUPPORTED_CURRENCY"); continue
        rate = Fraction(Decimal(term.DailyRate_text)) * 100           # DAILY_RATE_INVALID when unparseable or negative
        if selector == "CUSTOMER_MODEL":                              # the stored owner table must agree (§6.1a)
            stored, why = stored_rate(snapshot, cust, model)        # (RateTableId, operator, rate text) | reason
            if why: out[line] = unknown(line, why, due_minute, term=term); continue   # RATE_TABLE_UNAVAILABLE / _MISMATCH
            if Fraction(Decimal(stored.rate_text)) * 100 != rate:
                out[line] = unknown(line, "RATE_TABLE_MISMATCH", due_minute, term=term); continue
        authority, more = authority_of(term, sale_basis_count(line, term))   # ASSUMED + ASSUMED_PLANNING_TERM | ACTUAL | UNKNOWN + TERM_AUTHORITY_UNPROVEN
        floor = liability_floor(line, term, cutoff)                    # highest SequenceNumber ≤ cutoff; tie → CHECKPOINT_SEQUENCE_CONFLICT, no floor
        if scn.CapFraction != 0: more.append("CAP_FIELD_NOT_APPLIED")  # never applied silently
        if due_minute is None: out[line] = unknown(line, due_reason or "DUE_UNKNOWN", None, term=term); continue
        status = "ZERO" if rate == 0 else "KNOWN"
        out[line] = AircraftEconomics(line, status, authority, cust, model, selector, term.TermId, top, ...,
                                      daily_rate_cents=rate, cap_cents=term_cap(term), accrued_floor_cents=floor,
                                      due_minute=due_minute, reasons=tuple(reasons + more))
    return out
```

**§6.1a `stored_rate`.** From the run's captured `econ_customer_operator` and `econ_rate_table` (both must carry one
`RateTableId`; none captured → `RATE_TABLE_UNAVAILABLE`): operator = the row for the line's `CustomerCode` (byte-exact;
none → `RATE_TABLE_MISMATCH`), stored rate = the row for (operator, `MinorModel`) (none → `RATE_TABLE_MISMATCH`). The S07
row records `RateTableId`, `OperatorName` and `RateTableRateText`; `CK_SnapshotAircraftEconomics_RateTable` refuses a
KNOWN/ZERO CUSTOMER_MODEL row whose rate differs, so a disagreement can never be stored as priced. Example: BA 787-10
term `84372.0700` and stored `84372.07` agree (exact decimal equality); a term of `84372.0800` is `RATE_TABLE_MISMATCH`.

An unparseable economics value never rejects the run: every aircraft it could affect gets `ECON_ROW_INVALID` and the run
completes (A206). Every census line gets exactly one S07 row; `SnapshotEconomicsSummary` counts `AircraftTotal`,
`RateKnown`, `DueKnown`, `PricedKnown` (≤ `RateKnown`), `PastDueAtCutoff`, and lists the lines without rate or due and the
unknown reasons, and records the stored rate-table revision captured in the run (`RateTableId`; `RateTableSha` = the
owner rate file's SHA-256, `focus.EconomicRateTable.FileSha`).

### 6.2 Exact money (`EconomicsRegistry`)

```python
def penalty(self, line, f):                      # Fraction cents; only for supported lines
    e = self.economics[line]
    delay = max(0, f - e.due_minute)
    raw = e.daily_rate_cents * delay / 1440
    modeled = min(raw, e.cap_cents) if e.cap_cents is not None else raw
    return max(modeled, e.accrued_floor_cents) if e.accrued_floor_cents is not None else modeled

def unavoidable(self, line, cutoff):  return self.penalty(line, cutoff)          # already incurred; same in every candidate
def controllable(self, line, f, cutoff): return self.penalty(line, f) - self.unavoidable(line, cutoff)
def marginal(self, line, at, days=None):
    d = days or self.policy.int("economics.weight_horizon_days")                   # 1
    return self.penalty(line, at + 1440 * d) - self.penalty(line, at)
```

Worked numbers (assert exactly):

| Case | Inputs | Result |
| --- | --- | --- |
| T1 | rate $76,000.00/day → 7,600,000 cents; due D; finish D + 2,160 | 7,600,000 × 2,160 / 1,440 = **11,400,000 cents** ($114,000) |
| T2 | rate $53,400/day; finish D + 360 | 5,340,000 × 360 / 1,440 = **1,335,000 cents** |
| T3 | rate $58,282.43/day; finish D + 1 | **5,828,243/1,440 cents** exactly (never rounded inside a comparison) |
| Controllable | rate $60,000/day; cutoff D + 340 (already late); finish D + 2,160 | unavoidable 6,000,000 × 340 / 1,440 = 4,250,000/3; penalty 9,000,000; **controllable 22,750,000/3 cents** |
| Floor | floor 500,000; modeled 300,000 | penalty **500,000**; controllable = 500,000 − unavoidable |
| Demo | line 1301, $84,372.07/day, due 2026-10-31T04:00:00Z, finish 2026-10-31T16:00:00Z (720 min late) | 8,437,207 × 720 / 1,440 = **8,437,207/2 cents** ($42,186.035) |

### 6.3 Aircraft completion (`aircraft_completions`)

```python
for line in lines:
    required = [j for j in open_jobs if j.line == line]                    # every open job counts, placed or not
    if not required:                         completion = Completion(line, "NO_OPEN_WORK", None, None, None)
    elif any(releases[j] is NOT_RELEASED for j in required):
        job = first(j for j in required if releases[j] is NOT_RELEASED)   # stable job order
        completion = Completion(line, "UNKNOWN", None, None, (job, releases[job].reason))
    else:
        last = max(required, key=lambda j: (releases[j].minute, j))       # verified-complete anchors count as released
        state = "CONDITIONAL" if any(releases[j].conditional for j in required) else "KNOWN"
        completion = Completion(line, state, releases[last].minute, last, None)
```

The finish is never "the max of the jobs that happened to be scheduled": a line with one unplaced required job has an
unknown finish, and therefore an unknown cost, however early its other jobs end.

### 6.4 Line costs and the summary (`line_costs`, `summarize`)

```python
for line, comp in completions.items():
    e = registry.economics[line]
    if e.status in ("UNKNOWN", "UNSUPPORTED"):    cost = LineCost(line, e.status, None, None, None, None, e.reasons[0])
    elif comp.state == "UNKNOWN":                  cost = LineCost(line, "UNKNOWN", None, None, None, None, "COMPLETION_UNKNOWN")
    elif comp.state == "NO_OPEN_WORK":             cost = known zero controllable (penalty already fixed by the cutoff)
    else:
        p = registry.penalty(line, comp.finish_minute); u = registry.unavoidable(line, cutoff_minute)
        cost = LineCost(line, comp.state, max(0, comp.finish_minute - e.due_minute), p, u, p - u, None)
summary.controllable_known_cents = sum(c.controllable_cents for c in costs if c.status in ("KNOWN", "CONDITIONAL"))
summary.unknown_lines = frozenset(c.line for c in costs if c.status in ("UNKNOWN", "UNSUPPORTED"))
summary.unknown_by_reason = Counter(c.reason for c in costs if c.line in summary.unknown_lines)
```

### 6.5 The comparator (`comparator.py`)

Only candidates that pass the independent validator (V1–V9 plus the extended checks, zero violations, zero required
skips) are ever compared — that is order 0, `FEASIBILITY`. Then, in policy `objective.order`:

| Order | Level | Key field(s), lower is better |
| ---: | --- | --- |
| 1 | `COMMITMENT_DEFENSE` | `−defended` (KEPT + CREW_CHANGED), then `−exact` (KEPT) |
| 2 | `CONTROLLABLE_COST` | `unknown_completion_aircraft` |
| 3 | `CONTROLLABLE_COST` | `controllable_known_cents` (exact Fraction) |
| 4 | `NVA_MINUTES` | `travel_plus_wait_minutes` |
| 5 | `OT_AND_CHURN` | `ot_minutes`, then `continuity_breaks` |
| 6 | `SCARCITY_AFFINITY_GATE` | `deferred_phases` |
| 7 | — | `signature` = `digest("SIG", sorted((phase_id, start, crew)))` |

```python
def evaluate_key(decode, summary, commitments, ledger) -> ObjectiveKey:
    f = dict(commitments_defended=-commitments.defended, commitments_exact=-commitments.exact,
             unknown_completion_aircraft=len(summary.unknown_lines),
             controllable_known_cents=summary.controllable_known_cents,
             travel_plus_wait_minutes=ledger.travel_minutes + ledger.wait_minutes, ot_minutes=ledger.ot_minutes,
             continuity_breaks=decode.continuity_breaks, deferred_phases=len(decode.deferred),
             signature=decode.signature)
    return ObjectiveKey(tuple((k, f[k]) for k in key_fields(key_levels(policy))), summary.unknown_lines, commitments.outcomes)

def better(candidate, best) -> bool:
    level = improved_level(candidate, best)          # first field where the keys differ, walking policy order
    if level is None or value(candidate, level) > value(best, level):
        return False                                 # not strictly better
    if field_index(level) >= field_index("unknown_completion_aircraft") \
            and candidate.unknown != best.unknown and not (candidate.unknown < best.unknown):
        return False                                 # never cheaper by losing sight of a different aircraft
    for assignment_id, outcome in best.commitment_outcomes.items():
        new = candidate.commitment_outcomes.get(assignment_id, "LOST")
        if outcome == "KEPT" and new != "KEPT":                              return False
        if outcome == "CREW_CHANGED" and new not in ("KEPT", "CREW_CHANGED"): return False
    return True
```

`key_levels(policy)` refuses at policy load an `objective.order` that misses, repeats or adds a level
(`OBJECTIVE_ORDER_INVALID`).

**The owner-facing example (assert).** Aircraft A costs $76,000/day, due the end of 12 March; B costs $53,400/day, due
the end of 14 March.

| Schedule | A finishes | B finishes | Exact cost | Outcome |
| --- | --- | --- | --- | --- |
| 1 | 14 Mar 12:00 (1.5 days late) | 14 Mar 18:00 (on time) | **$114,000** | loses to 2 at order 3 |
| 2 | 13 Mar 12:00 (0.5 days late) | 15 Mar 06:00 (0.25 days late) | $38,000 + $13,350 = **$51,350** | best |
| 3 | 12 Mar 20:00 (on time) | one job cannot be placed → unknown | unknown | loses to both at order 2; its dollars are never read |

If schedule 2 moved a job already committed to a slot and schedule 1 did not, schedule 1 would win at order 1.

**Unknown sets (assert).** Best unknown {1305}; candidate unknown {} → better at order 2 (strict subset). Best {1305},
candidate {1306}, candidate $1 cheaper → **not** better (same count, different set, T10). Best {1305, 1306}, candidate
{1304} → **not** better although it has fewer unknown aircraft: {1304} is not a subset of {1305, 1306}, so the
candidate would trade sight of 1304 for 1305 and 1306. Best {1305, 1306}, candidate {1305} → better (strict subset).

### 6.6 Priority weights (`derive_priority_weights`, search order only)

```python
for line, e in registry.economics.items():
    if e.status not in ("KNOWN", "ZERO"): weights[line] = WeightRecord(line, e.status, ...); continue   # absent ≠ zero
    at = completions[line].finish_minute if completions[line].state in ("KNOWN", "CONDITIONAL") else e.due_minute
    basis = "PROJECTED_COMPLETION" if at != e.due_minute or completions[line].finish_minute is not None \
            else "COMPLETION_UNKNOWN: marginal evaluated at the due instant"
    m = registry.marginal(line, at)                  # 1-day horizon
    records[line] = (e.daily_rate_cents, at, m, basis)
top = max(m for (_, _, m, _) in records.values()) or None
normalized = m / top if top else Fraction(0)          # exact; never rounded; all-zero fleet → every weight 0
```

Worked: marginals 8,000,000 / 4,000,000 / 2,000,000 cents → normalized **1, 1/2, 1/4** (T13). An aircraft at $80,000/day
finishing 12 h before its due has marginal $40,000 (only the last 12 h of the next day fall past the due); one finishing
more than a day early has marginal 0 — no economic pressure (early aircraft carry no cost; that is an open question,
not a feature). An aircraft with a rate and a due but an unknown finish keeps its full daily rate as its weight (basis
`COMPLETION_UNKNOWN: …`).

### 6.7 Cost of delay (`urgency.py`)

```python
COD_STEP_MINUTES = 360
COD_DECAY = tuple(int(round(math.exp(-i / 4) * 1_000_000)) for i in range(59))
assert COD_DECAY[:5] == (1000000, 778801, 606531, 472367, 367879) and COD_DECAY[-1] == 1

def cost_of_delay(ctx, registry, seed, weights) -> dict[str, int]:
    cod = {}
    for phase in ctx.open_phases:
        w = weights.get(phase.line)
        if w is None or w.status != "WEIGHTED" or not w.marginal_cents: continue            # absent, never 0-urgent by default
        latest = OpenClock(ctx, phase.line).latest_start(phase, due=registry.economics[phase.line].due_minute)
        earliest = seed.start_of(phase) or ctx.cutoff_minute
        step = max(0, latest - earliest) // COD_STEP_MINUTES
        decay = COD_DECAY[step] if step < len(COD_DECAY) else 0
        cod[phase.id] = int(w.marginal_cents * decay)                                         # integer ordering key
    return cod
```

`OpenClock.latest_start` walks **backwards** from the due instant through the line's admitted open regular minutes (actual
shift windows, protected breaks removed) and returns the last start from which the phase's CPM tail — the work minutes on
its critical chain to the aircraft's release — still fits. One day of slack divides urgency by e; integers make every
platform order identically. Worked (T15): slack 0 / 359 / 360 / 1,440 / 21,239 / 21,240 minutes → decay 1,000,000 /
1,000,000 / 778,801 / 367,879 / 1 / 0 (index 58, the last entry, covers slack 20,880–21,239; step ≥ 59 → 0). At $80,000/day late (marginal 8,000,000 cents) and slack 1,440 the cost of
delay is 8,000,000 × 367,879 = **2,943,032,000,000**.

The economic redispatch key (stage 15) is: committed first, then cost of delay descending, then critical-path urgency,
then FIFO availability, then the stable key. `long_waits(decode, focus=40)` returns up to 40 phases that waited more than
480 minutes past their earliest start; search moves target them and are kept only when `better()` says the whole fleet
improved.

### 6.8 Criticality (`criticality.py`, D-29, reported only)

| State | Cost of one more day | Example at $80,000/day |
| --- | --- | --- |
| `LATE` (forecast finish after due) | the daily rate | $80,000 |
| `ON_TIME` (finish before due) | only what would fall past the due | 12 h margin → $40,000; ≥ 1 day → $0 |
| `PAST_DUE` (due passed when planned, finish unknown) | the daily rate | $80,000 |
| `FINISH_UNKNOWN` (not yet due, finish unknown) | unknown — `null`, never 0 | — |
| `NO_RATE_OR_DUE_DATE` | unknown — `null`, never filled | — |
| `NO_OPEN_WORK` | nothing | $0 |

Weight = cost per day ÷ max(cost per day over aircraft with a known cost): late aircraft at $80k/$40k/$20k and one with a
week of margin → 1, 0.5, 0.25, 0 (T14). `job_criticality` gives every job its aircraft's value; nothing in planning,
goals, scores or Gridiron reads it (DEC-31).

### 6.9 Objective status (`objective_status`, D-30)

Every schedule receipt and pipeline status carries, per plan, this block (shape; values illustrative):

```json
{"plan": "FORECAST", "cost_steering": "partial",
 "message": "6 of 7 aircraft have a late-delivery cost; plans are compared on those 6 (1 without a rate).",
 "aircraft": 7, "cost_known": 6,
 "rate_known": 6, "aircraft_without_rate": [1307],
 "due_date_known": 7, "aircraft_without_due_date": [],
 "past_due_when_planned": [],
 "finish_known": 4, "finish_conditional": 3, "finish_unknown": 0, "aircraft_without_finish": [],
 "cost_unknown_by_reason": {"NO_EFFECTIVE_TERM": 1},
 "unplanned_open_jobs": 0, "unplanned_open_jobs_by_reason": {}}
```

`cost_steering` is `full` when every aircraft is cost-known, `partial` when some are, `none` when none are (every
candidate then ties at orders 2–3 and the plan is chosen on travel/wait/OT; only the search order follows rates). Beside
it the status carries `readiness_gaps` (largest first, including `CALENDAR_NO_DAYS_LEFT` / `CALENDAR_ENDS_BEFORE_DUE`),
`criticality` (§6.8) and `window` (cut → executable finalize, against the owner's 20 minutes). The demo fixture's
forecast must report `full` (all six aircraft are priced, `14_SYNTHETIC_FIXTURES.md` §2).

### 6.10 Where results land

| Destination | Written by | Content |
| --- | --- | --- |
| `focus.SnapshotAircraftEconomics` (S07) | admission (`economics_projection`) | Status, authority, first unknown reason and all reasons, mapping/scenario/assignment/term ids, selector, version, `DailyRateText` (exact) and `DailyRateCentsDisplay`, the verifying `RateTableId`, `OperatorName` and `RateTableRateText`, curve, cap policy, cap and floor display, CS744 unload, due proxy date, `DueUtc`, due basis |
| `focus.SnapshotEconomicsSummary` (S07) | admission | Counts, lines without rate/due, unknown by reason, `RateTableId` and `RateTableSha` (the rate file's SHA-256) |
| `focus.EconomicRateTable`, `EconomicRate`, `EconomicCustomerOperator`, `EconomicRateTableHead` | stage 06 `rates load` (operator, role `focus_rate_loader`) | The owner's rate file itself (bytes + SHA-256), one rate per operator × minor model, the customer list, the active revision — the stored source the objective's rates are verified against |
| `focus.CandidatePlan` (S08) | stage 15 | `CostKnownAircraft`, `CostUnknownAircraft`, `ControllableCostCentsDisplay`, `UnavoidableCostCentsDisplay`, `CostSteering`, plus the exact rationals in the payload |
| `focus.PlanAircraftOutcome` (S09) | stage 19 at acceptance | Per aircraft: due, finish and state, minutes late, rate authority, cost state and reason, controllable/unavoidable/marginal-day display, criticality state and value, open and unplanned jobs |

## 7. SQL Server objects

Read (through the snapshot only): the seven `WEB_APP.FOCUS_SOL_TESTING2_*` tables (`MappingRevision`,
`AircraftMapping`, `EconomicsScenario`, `ContractAssignment`, `EconomicsTerm`, `OriginalSaleBasis`,
`LiabilityCheckpoint`), `WEB_APP.FOCUS_CS_WINDOWS` (station 744, same run) and the stored owner rate table
(`focus.vActiveEconomicRate`, `focus.vActiveCustomerOperator`; objects in `sql/programmability/12_economics.sql`, proved by
`sql/tests/12_economics_rate_table_test.sql` with all 94 seeded rows). Write: the S07 projection
(`docs/sql/07_focus_snapshot_economics.md`; its CHECKs refuse a KNOWN row without a due or term, a ZERO row with a positive
rate, an UNKNOWN row without a reason and `PricedKnown > RateKnown` — proved by `sql/tests/08_landing_economics_test.sql`),
economics readiness gaps (`focus.ReadinessGap`), candidate summaries (`focus.CandidatePlan`) and accepted per-aircraft
outcomes (`focus.PlanAircraftOutcome`, stage 19). Nothing computes money in SQL; decimal columns are `…Display`
projections of exact payload values. Cost columns are withheld from users without an economics grant
(`ECONOMICS_RESTRICTED` — `null`, never 0).

## 8. Failure behavior and reason codes

| Code | Raised when | Effect |
| --- | --- | --- |
| `UNSUPPORTED_CURVE` | `economics.penalty_curve` ≠ `LINEAR_DAILY` | every line UNSUPPORTED |
| `NO_CURRENT_MAPPING_REVISION` / `MULTIPLE_CURRENT_MAPPING_REVISIONS` | not exactly one `IsCurrent = 1` revision | every line UNKNOWN |
| `NO_SINGLE_ACTIVE_SCENARIO` / `MULTIPLE_ACTIVE_SCENARIOS` | not exactly one active effective scenario | every line UNKNOWN |
| `AIRCRAFT_NOT_MAPPED` | no mapping row for the line in the current revision | line UNKNOWN; no term search |
| `ECON_ROW_INVALID` | duplicate mapping rows or an unparseable value affecting the line | line UNKNOWN; run continues (A206) |
| `CONTRACT_ASSIGNMENT_CONFLICT` | > 1 active effective assignment | line UNKNOWN |
| `NO_EFFECTIVE_TERM` | no candidate under any selector (includes unpriced operator/model pairs) | line UNKNOWN; listed every run |
| `TERM_VERSION_CONFLICT` | two winners share the top version | line UNKNOWN (ambiguous) |
| `UNSUPPORTED_CURRENCY` / `DAILY_RATE_INVALID` | non-USD term / unparseable or negative rate | UNSUPPORTED / UNKNOWN |
| `DUE_UNKNOWN` (or the CS reason from `due_instant`) | no admitted same-run CS744 unload | line UNKNOWN |
| `COMPLETION_UNKNOWN` | a required job could not be placed | line cost UNKNOWN in that candidate |
| `RATE_TABLE_UNAVAILABLE` | no stored rate-table revision active for the scope (or the two captured datasets name different revisions) | every CUSTOMER_MODEL line UNKNOWN |
| `RATE_TABLE_MISMATCH` | the CUSTOMER_MODEL term's rate differs from the stored table, or the stored list lacks the customer or the operator × model row | line UNKNOWN; listed until the term or the table is corrected |
| `ASSUMED_PLANNING_TERM`, `TERM_AUTHORITY_UNPROVEN`, `CHECKPOINT_SEQUENCE_CONFLICT`, `CAP_FIELD_NOT_APPLIED` | information codes on resolved lines | recorded in `ReasonCodes`; no floor on a checkpoint conflict |
| `ECONOMICS_RESTRICTED` | caller lacks the economics grant | API returns `null` costs (403 for `/economics`) |
| `OBJECTIVE_ORDER_INVALID` | `objective.order` misses, repeats or adds a level | policy refused at load |

`tools/build_economics_rows.py` exit codes (stage 06): 0 all priced, 2 some unpriced (rows written for the priced pairs),
1 input error (nothing written).

## 9. Tests to write

All sixteen vectors of `05_ECONOMIC_OBJECTIVE.md` §10 as named tests:

| Test | Vector |
| --- | --- |
| `test_t01_linear_cost_exact` | $76,000/day, 2,160 min late → 11,400,000 cents |
| `test_t02_six_hours_late` | $53,400/day, 360 min → 1,335,000 cents |
| `test_t03_decimal_rate_exact_fraction` | $58,282.43/day, 1 min → 5,828,243/1,440 cents, never rounded |
| `test_t04_early_is_zero_known` | finish before due → 0, cost-known |
| `test_t05_explicit_cap_only` | cap 1,000,000, raw 1,200,000 → 1,000,000; scenario `CapFraction` never applied |
| `test_t06_booked_floor` | floor 500,000 over modeled 300,000 → 500,000; controllable = penalty − unavoidable |
| `test_t07_zero_rate_known` | rate 0 → ZERO, cost-known, no pressure |
| `test_t08_unknown_causes` | no term / ambiguous / no CS744 / one unplaceable job → the four reasons; order 2 counts them, order 3 excludes them |
| `test_t09_fewer_unknown_wins` | 1 unknown $10 vs 0 unknown $1,000,000 → the second is better |
| `test_t10_different_unknown_sets_not_better` | same count, different aircraft, cheaper → not better |
| `test_t11_kept_commitment_never_lost` | $1 cheaper but loses a KEPT commitment → not better |
| `test_t12_exact_evaluator_beats_weighted_tardiness` | capped/nonlinear counterexample (A45) |
| `test_t13_weights_exact` | 8,000,000 / 4,000,000 / 2,000,000 → 1, 1/2, 1/4 |
| `test_t14_criticality_weights` | $80k / $40k / $20k late and one early → 1, 0.5, 0.25, 0 |
| `test_t15_cod_decay_steps` | slack 0 / 359 / 360 / 1,440 / 21,239 / 21,240 → 1,000,000 / 1,000,000 / 778,801 / 367,879 / 1 / 0 |
| `test_t16_steering_improves_fleet_cost` | two aircraft, one pure crew, $100 vs $10/day (A44): the economic redispatch lowers exact fleet cost versus the neutral seed |

Plus:

- `test_a73_unpriced_pair_listed_never_filled` — Qatar Airways 787-10 with no row → listed, exit 2, cost unknown, and no
  other row's rate appears for it anywhere (A73).
- `test_a74_due_end_of_local_day_dst` — unload 2026-03-08 → due 2026-03-11T04:00Z; unload 2026-10-28 →
  2026-10-31T04:00Z; unload 2026-10-30 → 2026-11-02T05:00Z (DST ended); finish due + 1 min costs rate/1,440 (A74).
- `test_a75_comparator_vectors` — T9–T11 and the four unknown-set cases of §6.5 (A75).
- `test_a76_cost_steering_states` — all rates missing / half / none missing → none / partial / full with exact counts,
  lists and message (A76).
- `test_a77_criticality_states` — every state, weights 1, 0.5, 0.25, 0 and nulls (A77).
- `test_a44_economic_redispatch_improves_exact_fleet_cost` (A44) and
  `test_a45_exact_evaluator_beats_weighted_tardiness_and_keeps_unknowns` (A45).
- `test_a46_authority_labels_no_fabricated_rates_and_missing_due` and `test_ambiguous_term_is_unknown_not_row_order` —
  shuffle term rows 20 times: the same `TERM_VERSION_CONFLICT` every time (A46).
- `test_a23_due_is_cs744_proxy_not_gate_or_earliest` (A23) and `test_due_uses_due_grace_days_not_gate_grace` — set
  `gate.proxy_grace_days` to 5 in a grading revision: the due does not move.
- `test_resolution_order_matches_09_6_3` — one case per step of §6.1, each producing exactly its reason.
- `test_a212_rate_table_agreement` — a CUSTOMER_MODEL term equal to the stored rate (`84372.0700` vs `84372.07`) is KNOWN
  with `RateTableId`, `OperatorName`, `RateTableRateText` on the S07 row; a term of `84372.0800` → `RATE_TABLE_MISMATCH`;
  no active revision → `RATE_TABLE_UNAVAILABLE`; an AIRCRAFT_OVERRIDE term is not compared (A212).
- `test_every_census_line_has_one_s07_row` — priced or not; `PricedKnown ≤ RateKnown`.
- `test_owner_example_three_schedules` — the §6.5 table, exact dollars and winners.
- `test_rate_table_reads_by_column_name` — column order shuffled → same rates; any other column ignored.
- `test_weights_exact_no_rounding`, `test_weight_for_unknown_finish_is_full_daily_rate`, `test_cod_decay_table_pinned`.
- `test_objective_order_policy_validation` — a policy missing or duplicating a level is refused at load.
- `test_no_float_in_money` — a static scan of `focus/economics` and the comparator finds no `float(`, `round(` on money,
  or `/` on integers outside `Fraction`.

## 10. Lessons from the first build

- A run could finish, publish a plan and never compare a dollar; nothing failed, so nobody noticed (D-30). Hence the
  mandatory `objective_status` and `cost_steering`.
- The comparator's documentation drifted: one page put the deferred-phase count before money. The tests pinned money first
  (`test_money_outranks_the_deferred_count`); `05` §5 is the authority.
- Ticket-revenue rates were 2.7–5.2× the owner's proxy and reordered customers (rank agreement 0.70); only the owner's
  column is used now (D-31).
- The table is keyed by operator airline, not contractual buyer; lessors have no row — list them, never guess.
- The first build reused the recognition grace key (`gate.proxy_grace_days`) for the delivery due; the rebuild has one
  due key (`due.grace_days`) and one implementation (`due_instant`).
- Per-job dollar values were investigated and rejected (single-job slips moved no delivery; costs overlapped 2.2–6.2×).
- The shipped 30-second search budget was eaten by the first pass, so rates steered only the first pass; on one fleet
  the search, when it ran, cut late cost by 24% (DEC-34; stage 17 fixes the budget split).
- Calendars that end at the due date make lateness impossible to plan and therefore impossible to cost (D-30).

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_economics*.py tests/unit/test_comparator.py tests/unit/test_urgency.py tests/unit/test_criticality.py tests/unit/test_rate_file.py
python tools/build_economics_rows.py --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --aircraft <snapshot aircraft list> --out out/econ ; echo "exit=$?"
python -m focus.cli schedule --source-run <fixture run> --purpose FORECAST --budget-seconds 30 --json | jq '.objective_status.cost_steering'
```

Evidence (`evidence/14/REPORT.md`): the sixteen vectors with expected and observed values, the owner example, the
unpriced list and exit code, the forecast's `objective_status` (`full` on the demo fleet), the S07 rows of the demo
snapshot, and the criticality report. Mark stage 14 `fixture_verified`.

## 12. Do not

- Do not invent a default rate, a default due date or a cap.
- Do not compute dollars per job or weight team scores by criticality (owner decisions pending).
- Do not compare known cost across different aircraft sets except by the strict-subset rule.
- Do not let `cost_steering = none` pass silently; it is reported in every status and alert.
- Do not round money anywhere before display; do not compute money in SQL.

## 13. Hand-off

Stage 15 consumes `EconomicsRegistry`, `derive_priority_weights`, `cost_of_delay`, `evaluate_key`/`better()` and
`objective_status`; stage 18's E_ECONOMICS recomputes completion and cost independently; stage 19 projects per-aircraft
outcomes into `focus.PlanAircraftOutcome`; stage 20 reports `objective`, `criticality` and `readiness_gaps` in every
pipeline status; stage 27 renders them in the Economics, Management, Project and Objective & Readiness views.
