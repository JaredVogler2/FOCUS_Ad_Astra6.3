# Prompt 22 — Canonical team-shift scoring, rollups and job outcomes

> Stage 22 of 31 · **Needs:** 21 (observations, unit facts, relief, off-plan and OOS facts, coverage) ·
> **Produces:** `focus/performance/score.py` (the one formula), evaluation revisions, the light team-shift rows, any-group
> any-period rollups, the permanent job record, the 90-day evidence retention, the performance read API, the scoring
> diagnostics (swap watch, plan executability), the incentive guardrail tests and the shared scoring-candidate module ·
> **Requirement IDs:** C31, C39, C52, C53, C54, C55, C67 · **Acceptance cases:** A57, A58, A59, A60, A84, A85, A86, A97,
> A129, A130, A131

## 1. Why this stage matters

This is the third job FOCUS exists for: **score each team's shift against the plan published (finalized) before that shift started,
with an excusal process, in one formula.** The owner decided the formula (D-27, 2026-11-10): planned work done earns full
credit; any other verified work earns 80% of the same minutes; the last 20% comes only from doing the planned jobs; a
missed planned job costs its points unless a reviewer excuses it; a discretionary out-of-sequence start costs 10% of
that job's planned minutes, once. Every surface — iOS and Classic dashboards, the API, MCP, Gridiron, reports — reads the
**stored** evaluation. Nobody recomputes a score anywhere else.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/08_SCORING_AND_PERFORMANCE.md` (all of it; especially §9, §11–§17) | The normative formula, statuses, pooling, rollups, job records, retention, test vectors, the rules → module → test table |
| `docs/sql/12_focus_performance.md` and `sql/programmability/06_evaluation.sql` | `focus.Evaluation`, `EvaluationEvidence`, `EvaluationHead`, `TeamShiftPerformance`, `JobOutcome`, `JobName`; `usp_AppendEvaluation`, `usp_UpsertTeamShiftPerformance`, `vCurrentEvaluation`, `vEvaluationHistory` |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` — D-25, D-26, D-27, DEC-19…DEC-26, DEC-31…DEC-33, OD-16; lessons L-01, L-05, L-22–L-24, L-28–L-30, L-40, L-42 | Decisions, open questions and what went wrong before |
| `docs/reference/03_POLICY_REGISTRY.md` — `score.*`, `performance.*`, `disruption.*` | Weights, bands, rounding, statuses, retention days, targets |
| `docs/reference/15_SCORING_POLICY_DECISION.md` — §4 and §5 (adopted, normative here); §6 (proposals: `tools/` only) | Why D-27 stays; the swap watch, plan executability, tier copy and property tests this stage builds; what must not enter `focus/` |
| `docs/reference/16_SCORING_LAB_TESTING_GUIDE.md` — §3 and §4 | The candidate definitions SC0–SC9 that `tools/scoring_lab/candidates.py` holds, and their expected axiom results |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — A57–A60, A84–A86, A97, A129–A131 | Cases to observe |

## 3. Inputs you can rely on

From stage 21, for every team-shift whose credit window has closed (as of a knowledge time): plan of record and stand-in
flag; goal units with statuses/reasons; amendment units; approved relief (union); off-plan facts with reasons; OOS facts
with classification and affected planned spm; coverage reasons of the latest observation run; pending-claim counts. From
stage 07: the org chart admitted with each source run (each team's members name a superintendent over time). From stage
01: the grading policy (`grading-demo-v1`) with authority labels.

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/performance/score.py` | `components(unit_facts, offplan, oos, policy) -> Components` (B0, B, E, D, Cp, U, Uc, O and `oos_affected` as `Fraction`, reasons); `pooled(components_iterable) -> Components`; `ratios(components) -> Ratios | None`; `period_reasons(rows) -> tuple[str, ...]` (stage 24 consumes these three — P-02 of `12_GRIDIRON.md`); `formula(B, E, Cp, Uc, O, policy) -> FormulaResult`; `round_half_up(x: Fraction, decimals: int) -> Decimal`; `grade_for(score, policy) -> str`; `score_policy_errors(policy) -> list[str]`; `status_and_score(components, policy) -> (status, score, grade, reasons)`; `pooled(members) -> Components`; `aggregate(evaluations, policy) -> Evaluation`; `evaluate_shift(team, shift, as_of, services) -> Evaluation`; `evaluate_all(services, as_of) -> list[Evaluation]`; `canonical(team, shift) -> Evaluation` (reads the stored revision); `personal_grade_refusal(...)`. **The only place a score is computed.** |
| `focus/performance/history.py` | `append(evaluation)` — revision n+1 superseding n only when evidence, goal set or policy changed (calls `usp_AppendEvaluation`). |
| `focus/performance/rollup.py` | `record(evaluation) -> TeamShiftRow`; `job_rows(evaluation) -> list[JobOutcomeRow]`; `rollup(level, key, period, start, end, scope)`; `summarize(rows, policy)` (official + labeled partial); `spread(rows)`; `job_patterns(...)`; superintendent attribution as of the shift start. Constants: `LEVELS = (team, superintendent, business_unit)`, `PERIODS = (shift, day, week, rolling30, month, quarter, year, custom)`, `MAX_DAYS = 400`, `DEFAULT_TARGET = 80`, node `UNASSIGNED`. |
| `focus/performance/details.py` | Evidence retention: `DEFAULT_KEEP_DAYS = 90`, `MIN_KEEP_DAYS = 7`; report by default, `--apply` purges through `focus.usp_PurgeEvaluationEvidence` only for evidence whose team-shift job record carries the current evaluation; writes a `focus.RetentionRun` receipt. |
| `focus/web/performance_api.py` (read service; routes in stage 26) | The operations `get_performance`, `get_performance_history`, `get_performance_rollup`, `get_performance_jobs` with exactly the params and `data` keys of `docs/reference/11_UI_AND_API.md` §7.6 (`/performance?shift_id&team`, `/performance/history?team`, `/performance/rollup?level&node&period&date&shift&by&target&from&to`, `/performance/jobs?level&node&period&date&shift&group&outcome&limit&from&to`) — all from `vCurrentEvaluation`, `EvaluationEvidence` (drill-down ≤ 90 days), `TeamShiftPerformance`, `JobOutcome`, `JobName`; components (incl. `base`, `final`, `attainment_a`, `adherence_h`) always returned beside the score. |
| CLI | `python -m focus.cli evaluate --scope K [--as-of T] [--team T --shift-id S]`; `python -m focus.cli performance-ledger --scope K --from D --to D` (rebuild rows and job records from stored evaluations, idempotent); `python -m focus.cli performance-details --scope K [--apply]`. |
| `focus/performance/diagnostics.py` | The scoring diagnostics of `15` §5.2–§5.3, exact `Fraction`s: `swap_watch(unit_facts, offplan) -> SwapWatch` (missed_unexcused, missed_no_reason, missed_no_reason_MUST, possible_swap, possible_swap_MUST), `pooled_swap(items) -> SwapWatch` (sums first), `swap_flags(series) -> flags` (`SWAP_WATCH` when possible-swap > 0.05 of Uc over ≥ 5 team-shifts of a team in a period; `SWAP_WATCH_MUST` when MUST possible-swap > 0.02 of D_MUST), `executability(rows) -> Executability` (adherence_pooled, unexcused_shortfall_share, excused_share by cause and causing team, done_before_shift_share), `repeat_miss_jobs(job_rows, as_of)` (≥ 3 distinct team-shifts in 14 days), `plan_quality_alarm(fleet_series)` (unexcused shortfall > 0.10 on 2 consecutive shifts). Thresholds are diagnostic constants in this module, never policy; `score.py` never imports it. |
| `tests/unit/test_score_properties.py` | SP-A4: property-based tests (Hypothesis, exact `Fraction`s, D 30–3,000 spm) of SP-P1 … SP-P11 against `score.py`, plus the regressions of `15` §5.4. |
| `tools/scoring_lab/candidates.py` (outside `focus/`) | The scoring candidates SC0–SC9 of `16` §3 as pure functions over extended components; SC0 delegates to `score.formula`. Stage 30 builds the rest of the lab around it. |
| `tools/calibrate_scores.py` (outside `focus/`) | Read-only analysis: spread, flips, weight grid `WS = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0)`, band sets, `swap_watch` (imported from `focus.performance.diagnostics`, one definition), `stale_plans`, `by_shift_number`, `weekly`, supervisor grade check. Never writes a score; outputs stay in company storage on real data. |
| `tools/right_work_score.py` (outside `focus/`) | The owner's what-if scorer: `--variant dec33 --rho 0.30|0.50` (full DEC-33, candidate SC4) and `--variant must-only --w-m 0.30` (SP-B3, candidate SC2), both imported from `tools/scoring_lab/candidates.py`. With flat tiers and ρ = 0.80, or w_M = 0.80, it must reproduce the stored canonical score for every team-shift. Nothing that grades, stores or shows a score reads it. |
| Pipeline step | `evaluate` (role `evaluator`) after `collect_observations`, writing each new revision, its light row and its job record in one unit of work. |

### 4.1 Data contracts (exact names; stages 23, 24, 26 and 30 depend on them)

```python
@dataclass(frozen=True)
class Components:            # exact standard person-minutes; None = unknown (never 0)
    B0: Fraction; B: Fraction; E: Fraction; D: Fraction; Cp: Fraction
    U: Fraction | None; Uc: Fraction | None; O: Fraction | None
    oos_affected: Fraction | None   # exact planned spm affected by out-of-sequence starts (before the O rate);
                                    # stored in ComponentsPayload; Gridiron's DISCIPLINE reads it via ratios()
    reasons: tuple[str, ...]  # unknown/neutral reasons collected while building

@dataclass(frozen=True)
class Ratios:                # the only ratios any consumer may show or rate on (Gridiron never divides components)
    attainment: Fraction     # A = min(1, (Cp + Uc) / D)
    adherence: Fraction      # H = min(1, Cp / D)
    oos_affected_share: Fraction   # min(1, oos_affected / D)

def ratios(c: Components) -> Ratios | None: ...       # None when D = 0 (neutral) or any input is unknown
def period_reasons(rows) -> tuple[str, ...]: ...      # the strict official-result reasons of a period
                                                      # (SHIFTS_NOT_SCORED: k of n, MIXED_POLICY, COMPONENT_UNKNOWN);
                                                      # moved here from the rollup so rollups and Gridiron share it

@dataclass(frozen=True)
class FormulaResult:
    A: Fraction; H: Fraction; base: Fraction; final: Fraction   # exact
    score: Decimal; grade: str                                    # the only rounded values

@dataclass(frozen=True)
class Evaluation:
    evaluation_id: str; scope_key: str; series_key: str; kind: Literal["GOAL", "AGGREGATE"]; revision: int
    supersedes: str | None; goal_id: str | None; team: str | None; shift_id: str | None
    cutoff_utc: datetime; knowledge_time_utc: datetime
    policy_id: str; policy_sha: str; policy_status: Literal["DEMONSTRATION", "OFFICIAL"]
    goal_set_sha: str; evidence_sha: str
    status: Literal["official", "demonstration", "neutral", "unknown"]; score: Decimal | None; grade: str | None
    components: Components; result: FormulaResult | None; status_reasons: tuple[str, ...]
    label: str                 # "DEMONSTRATION — not an approved labor grade" until OD-16
```

The payload stored in `focus.Evaluation.Payload` is the canonical JSON (stage 02 rules) of `Evaluation` with every
`Fraction` written as the string `"n/d"` and every `Decimal` as a string; display columns (`B0Display` … `ODisplay`,
`Score`) are derived from it and never read back into a computation. The evaluator calls the procedures with exactly the
JSON shapes documented in the header of `sql/programmability/06_evaluation.sql`:

| Procedure argument | Shape (keys) | Built by |
| --- | --- | --- |
| `@TeamShiftRowJson` (`usp_AppendEvaluation`) / `@RowJson` (`usp_UpsertTeamShiftPerformance`) | object: `scope_key, team, shift_id, production_day, shift_number, window_start_utc, window_end_utc, superintendent, superintendent_note, business_unit, status, evaluation_id, revision, goal_id, plan_of_record_id, plan_finalized_after_shift_start, policy_sha, b0, b, e, d, cp, u, uc, o, score, grade, hours_worked, hours_available, loss_by_cause_b64, components_b64, evaluated_at_utc` | `rollup.record` |
| `@JobOutcomesJson` | array of `seq, unit_id, soi, job_id, line_number, phase_kind, phase_ordinal, minutes, outcome, origin, out_of_sequence, causes, priority_tier` (`unit_id` = the earning unit of a planned unit, null for unplanned work) | `rollup.job_rows` |
| `@EvidencePayloadGzip` | gzip of the canonical evidence JSON (unit facts, relief, off-plan, OOS, coverage, pending claims); `@EvidenceSha` = SHA-256 of the **uncompressed** bytes (the procedure re-checks it through `DECOMPRESS`) | `history.append` |

Binary columns inside JSON travel base64 (`*_b64`); never convert an `nvarchar` to `varbinary` (UTF-16 bytes break the
hash, L-51).

## 5. Rules

1. MUST compute every score only in `focus/performance/score.py`; a guard test fails if another module contains
   `score.attainment_weight` (except `focus/policy.py`) or if a second `def formula(` exists under `focus/`. SQL, the
   browser, Gridiron and reports read stored evaluations. (C52, C67)
2. MUST score a team-shift (or a pooled group), never a person; personal grades stay disabled unless a separately approved
   personal policy exists (`PERSONAL_GRADES_DISABLED` / `PERSONAL_GRADES_UNAPPROVED`). (C52)
3. MUST compute components exactly as `docs/reference/08_SCORING_AND_PERFORMANCE.md` §2 and §9 define, on `Fraction`
   standard person-minutes: B0 (original units), B (+ approved additions), E (approved relief still missed at the cutoff +
   `DONE_BEFORE_SHIFT`), D = B − E, Cp (credited units), U (off-plan output), Uc (U minus off-plan work started out of
   sequence by choice), O = `score.oos_rate` × affected planned spm of discretionary violations, once per unit. (C52, C39)
4. MUST apply the D-27 formula: with D > 0, A = min(1, (Cp + Uc)/D), H = min(1, Cp/D),
   final = clamp(100·(0.80·A + 0.20·H) − 100·O/D, 0, 100), rounded half-up to one decimal **once, after every sum**;
   grade by the policy bands (demo A 90, B 80, C 70, D 60, else F). Weights come from the policy (`owner_decision`);
   bands are `demo_default`. (C52)
5. MUST return **neutral** (no score) when B = 0 (`NO_PLAN`) or D ≤ 0 (`ALL_EXCUSED`), and **unknown** (no score) for
   any coverage gap, UNKNOWN or PENDING unit, unknown U/Uc/O, invalid policy, or a member evaluated before Uc existed
   (`OFFPLAN_CREDIT_UNKNOWN`). Never a zero; never redistribute components to invent a score. (C52)
6. MUST label every evaluation DEMONSTRATION unless the grading policy is OFFICIAL **with** the owner's approval reference
   (`score.policy_approval_ref`, OD-16); never self-approve. (C52)
7. MUST keep `NO_REASON_ON_RECORD` informational: it never changes a score; extra work is credited whatever the team
   missed. (C53)
8. MUST append evaluation revisions (never update): a new revision only when evidence, goal set or policy changed; the
   series head moves by optimistic version; identical inputs are a no-op. (C52)
9. MUST write, in the same unit of work as each GOAL revision, the team-shift's light row (all eight components incl.
   Uc, status, policy hash, plan of record, stand-in flag) and its job record; the record MUST add up: planned minutes = B,
   done = Cp, excused = E, unplanned = U. (C54, C55)
10. MUST attribute each team-shift to the superintendent most of the team's members name at the shift start in the source
    run's org chart (flag a split; `UNASSIGNED` when none) and keep that attribution fixed at first write. (C54)
11. MUST compute any group (team, superintendent, business unit) over any period (shift, day, ISO week, rolling 30 days,
    month, quarter, year, custom ≤ 400 days) by summing exact components and applying the formula once; the official
    result is unknown while any member is unscored, with a labeled partial beside it; members under different policy hashes
    are `MIXED_POLICY`; unknown member components are `COMPONENT_UNKNOWN`. (C54)
12. MUST report the team spread for superintendent and business-unit groups (per-team scores, at/above target 80, lowest,
    highest, range, grade counts). (C54)
13. MUST keep the job record and the evaluation forever and purge per-unit evidence only after
    `performance.evidence_retention_days` (90) and only when the job record carries the current evaluation; surfaces then
    show `DETAILS_EXPIRED`. (C55)
14. MUST store hours worked, hours available and loss by cause and causing team on the light row when the feeds exist —
    and MUST NOT read them in any score until the owner decides DEC-32. (C54)
15. MUST check scope before any read: a team must be in the caller's scope; a superintendent or business unit opens only
    when every team in it is in scope (`OUT_OF_SCOPE`). (C54)
16. MUST make the floor simulation (stage 30) call `score.formula` / `status_and_score` — no second formula. (C67)
17. MUST copy each planned unit's frozen dependency tier from the goal payload (stage 19) into the job record
    (`JobOutcome.PriorityTier`; null with `TIER_UNKNOWN` when the goal has none) and never recompute it. No score reads a
    tier: a static guard fails if `score.py` references `tier`. (SP-A1, A128)
18. MUST compute the swap watch and plan executability (`diagnostics.py`, `15` §5.2–§5.3) for every evaluated team-shift
    and every rollup, and return them in the `diagnostics` object of `get_performance` and `get_performance_rollup`
    (`11` §7.6). They never change a score, a status or a policy hash, and no response carries a rank field. (SP-A2, SP-A3;
    A129, A130)
19. MUST keep every proposal of `15` Part B (SP-B1 … SP-B3) and every scoring-lab candidate other than SC0 out of
    `focus/` until the owner decides OD-21; they live only in `tools/`. (SP-A4 guards the properties of what is in
    `focus/`, A131.)

## 6. Algorithms and data flow

### 6.1 Components and status

```python
def components(units, offplan, oos, policy) -> Components:
    B0 = sum(u.spm for u in units if u.origin == "ORIGINAL")
    B  = B0 + sum(u.spm for u in units if u.origin == "AMENDMENT")
    Cp = sum(u.spm for u in units if u.status == "EARNED")
    E  = sum(u.spm for u in units if (u.status == "MISSED" and u.relieved) or u.status == "DONE_BEFORE_SHIFT")
    reasons = []
    if any(u.status == "PENDING" for u in units):  reasons.append("WINDOW_OPEN")
    if any(u.status == "UNKNOWN" for u in units):  reasons.append(f"UNKNOWN_DISPOSITION: {n} unit(s)")
    U  = None if any(f.spm is None for f in offplan) else sum(f.spm for f in offplan)        # OFFPLAN_EFFORT_UNKNOWN
    Uc = None if any(f.reason == "OOS_CLASSIFICATION_UNKNOWN" for f in offplan) \
         else sum(f.spm for f in offplan if f.reason != "OUT_OF_SEQUENCE_BY_CHOICE")          # OFFPLAN_OOS_CLASSIFICATION_UNKNOWN
    O  = None if any(v.planned and v.discretionary is None for v in oos) \
         else policy.oos_rate * sum(v.affected_spm for v in oos if v.planned and v.discretionary and v.charged_once)
    oos_affected = None if any(v.planned and v.discretionary is None for v in oos) \
         else sum(v.affected_spm for v in oos if v.planned and v.discretionary and v.charged_once)
    return Components(B0, B, E, B - E, Cp, U, Uc, O, oos_affected, reasons)

def status_and_score(c, policy, coverage_reasons):
    reasons = c.reasons + coverage_reasons + score_policy_errors(policy)
    if not reasons and c.D > 0 and c.Uc is None: reasons.append("OFFPLAN_CREDIT_UNKNOWN")
    if reasons:        return "unknown", None, None, reasons
    if c.B == 0:       return "neutral", None, None, ["NO_PLAN"]
    if c.D <= 0:       return "neutral", None, None, ["ALL_EXCUSED"]
    r = formula(c.B, c.E, c.Cp, c.Uc, c.O, policy)
    status = "official" if policy.status == "OFFICIAL" and policy.approval_ref else "demonstration"
    return status, r.score, r.grade, []
```

`formula` and `round_half_up` exactly as `08_SCORING_AND_PERFORMANCE.md` §9 (half away from zero on the exact rational):

```python
def formula(B, E, Cp, Uc, O, policy) -> FormulaResult:          # only called with D > 0 and every input known
    D  = B - E
    wa = Fraction(policy.attainment_weight); wh = Fraction(policy.adherence_weight)   # "0.80"/"0.20" strings, exact
    A  = min(Fraction(1), (Cp + Uc) / D)
    H  = min(Fraction(1), Cp / D)
    base  = 100 * (wa * A + wh * H)
    final = min(Fraction(policy.shift_cap), max(Fraction(0), base - 100 * O / D))   # clamp [0, 100]
    score = round_half_up(final, policy.round_decimals)                              # the ONLY rounding
    return FormulaResult(A, H, base, final, score, grade_for(score, policy))

def round_half_up(x: Fraction, decimals: int) -> Decimal:        # x >= 0 after the clamp
    scaled = x * 10**decimals
    q, r = divmod(scaled.numerator, scaled.denominator)
    if 2 * r >= scaled.denominator: q += 1
    return Decimal(q).scaleb(-decimals)

def grade_for(score: Decimal, policy) -> str:                    # bands on the displayed score
    for letter, floor in policy.bands:                           # [["A",90],["B",80],["C",70],["D",60]], descending
        if score >= Decimal(floor): return letter
    return "F"

def score_policy_errors(policy) -> list[str]:
    errors = []
    if Fraction(policy.attainment_weight) + Fraction(policy.adherence_weight) != 1: errors.append("SCORE_POLICY_INVALID: weights")
    if not 0 <= Fraction(policy.oos_rate) <= 1:                                     errors.append("SCORE_POLICY_INVALID: oos_rate")
    if [f for _, f in policy.bands] != sorted({f for _, f in policy.bands}, reverse=True): errors.append("SCORE_POLICY_INVALID: bands")
    if policy.rounding != "HALF_UP_ONCE_AFTER_SUMS" or policy.shift_cap != 100:   errors.append("SCORE_POLICY_INVALID: rounding")
    if policy.status == "OFFICIAL" and not policy.approval_ref:                     errors.append("SCORE_POLICY_UNAPPROVED")
    if policy.personal_grades_enabled:                                              errors.append("SCORE_POLICY_INVALID: personal")
    return errors                                                 # taxonomy checks live in disruption.py (POLICY_TAXONOMY_MISMATCH)
```

A weight is never a binary float: `Fraction("0.80")` is exactly 4/5. Reading a weight with `float()` is a defect.

### 6.1a Worked examples (assert every one; they are the stage's contract)

| Inputs (spm) | Work | Score |
| --- | --- | --- |
| B 600 (ten one-hour jobs), Cp 480, Uc 240 | A = min(1, 720/600) = 1; H = 480/600 = 4/5; 100·(4/5 + 1/5·4/5) | **96.0** A |
| same, the two missed jobs excused (E 120) | D 480; A = 1; H = 1 | **100.0** A |
| same, no extra work | A = H = 4/5 | **80.0** B |
| B 1,000, E 100, Cp 720, U = Uc 80 | D 900; A = 800/900 = 8/9; H = 720/900 = 4/5; 100·(4/5·8/9 + 1/5·4/5) = 87.11… | **87.1** B |
| B 200, Cp 200, planned OOS affected 200 | O = 1/10·200 = 20; 100 − 100·20/200 | **90.0** A |
| two team-shifts D 400/Cp 200 and D 100/Cp 100 | pooled D 500, Cp 300 → A = H = 3/5 | **60.0** (never the 75 average) |
| B 200, Cp 0, U 0 | A = H = 0 | **0.0** F (no free 20 or 30 points, L-01) |
| an equal swap of x planned minutes for x unplanned while A < 1 | score = 100·(Cp + 4/5·Uc)/D, so the swap costs exactly 20·x/D points | L-04 |

### 6.2 Evaluation ids and series

- Series key: `GOAL:<team>:<shift id>:<grading policy key>` for a team-shift; `AGG:<level>:<key>:<period>:<start>:<end>`
  for an aggregate.
- Evaluation id: `EVL-sha256(scope, series, cutoff, policy hash, goal-set hash, evidence hash)`.
- Evidence: canonical JSON of every unit fact, relief summary, off-plan facts, OOS facts, coverage, pending claims →
  gzip → `focus.EvaluationEvidence` (stored once by hash).

### 6.3 One evaluation step

```text
for team_shift in closed_team_shifts(as_of):                      # credit deadline passed
    goal = registry.goal_of_record(team, shift)                     # None -> NO_OBLIGATION_PLAN (neutral)
    c = components(unit_facts, offplan, oos, policy); status... = status_and_score(c, policy, coverage)
    evaluation = Evaluation(series, revision = current + 1, ...)    # exact rationals in payload, display decimals
    row = rollup.record(evaluation, superintendent_as_of(shift.start))
    jobs = rollup.job_rows(evaluation)                              # adds up to B / Cp / E / U
    usp_AppendEvaluation(..., TeamShiftRowJson=row, JobOutcomesJson=jobs)   # no-op if unchanged
also: team-shifts with only off-plan output and no goal -> neutral NO_OBLIGATION_PLAN evaluation; jobs listed `no_plan`
```

### 6.4 Rollups

```python
def rollup(level, key, period, start, end, scope):
    rows = team_shift_rows(level, key, production_days(period, start, end))    # SELECT by day range; ≤ 400 days
    scored = [r for r in rows if r.status in ("official", "demonstration", "neutral")]
    pooled_c = pooled(exact_components(r) for r in rows)                      # sums; U/Uc/O None if any member None
    official = status_and_score(pooled_c, policy, mixed_policy_and_unscored_reasons(rows))
    partial  = status_and_score(pooled(exact_components(r) for r in scored), policy, []) if len(scored) < len(rows) else None
    return Rollup(official, partial_labeled(partial, missing=len(rows) - len(scored)), spread(rows) if level != "team" else None)
```

Superintendent as of the shift start: from the org chart admitted with the source run (each member's superintendent over
time; the team reports to the superintendent most members name at the shift start; a tie or split is flagged in
`SuperintendentNote`).

### 6.4a Periods, production days and stored aggregates

- A team-shift belongs to the **production day** stage 10 assigned to its shift (stored as `ProductionDay` on the light
  row); a night shift that crosses midnight belongs to the production day it starts on. Rollups select rows by
  `ProductionDay` (site calendar dates), never by UTC timestamps.
- `day` = one production day; `week` = the ISO week (Monday–Sunday) containing `date`; `rolling30` = the 30 calendar
  days ending on `date` inclusive; `month`, `quarter`, `year` = the calendar period containing `date`; `custom` =
  `from`…`to` inclusive, at most `performance.rollup_max_custom_days` (400) days, else `PERIOD_TOO_LONG`; `shift`
  narrows any period to S1, S2 or S3.
- `by` (`shift`/`day`/`week`/`month`/`quarter`) returns a `series[]` of the same pooled computation per sub-period;
  `children[]` lists the next level down (business unit → superintendents → teams), each pooled the same way.
- Aggregates are computed on read. A closed period is stored as an `AGGREGATE` evaluation (series
  `AGG:<level>:<node>:<period>:<start>:<end>`) only when a report freezes it (`performance-ledger --freeze-period`), so a
  later correction shows up as revision 2 of that series instead of silently changing a published figure. An
  `AGGREGATE` revision never carries a team-shift row (`usp_AppendEvaluation` refuses one with error 51808).

### 6.5 Evidence retention

```text
eligible = evidence rows with PurgeEligibleAtUtc <= now
           AND every GOAL evaluation using them is the current head of its series
           AND the team-shift's JobOutcome rows carry that evaluation
report counts by default; with --apply call focus.usp_PurgeEvaluationEvidence (sets SESSION_CONTEXT focus_retention)
write focus.RetentionRun (Kind EVALUATION_EVIDENCE) with counts and kept-because reasons
```

## 7. SQL Server objects

| Object | Use |
| --- | --- |
| `focus.Evaluation`, `focus.EvaluationEvidence`, `focus.EvaluationHead` | Revisions (append-only), evidence by hash (purgeable after 90 days only through the retention procedure), series heads |
| `focus.TeamShiftPerformance` | Light row per team-shift: exact `ComponentsPayload` + display decimals, superintendent fixed at first write, plan of record, DEC-32 fields (unread) |
| `focus.JobOutcome`, `focus.JobName` | Permanent job record (adds up to the score), one description per SOI |
| `focus.usp_AppendEvaluation` | Lock per series, expected head version, revision sequence, no-op on unchanged inputs, evidence once, row + job record in the same transaction |
| `focus.usp_UpsertTeamShiftPerformance` | Never regresses a revision; keeps attribution; checks the job record adds up |
| `focus.vCurrentEvaluation`, `focus.vEvaluationHistory` | The read projections every surface uses (`DetailsExpired` flag after the purge) |
| `focus.usp_PurgeEvaluationEvidence` (`09_retention.sql`) | The only DELETE path for evidence (role `focus_retention`) |

Nothing computes, pools or rounds a score in SQL. Rollup queries select rows by production day and group; Python sums the
exact components and applies the formula once.

## 8. Failure behavior and reason codes

- Status reasons (unknown): `WINDOW_OPEN`, `UNKNOWN_DISPOSITION`, `OFFPLAN_EFFORT_UNKNOWN`,
  `OFFPLAN_OOS_CLASSIFICATION_UNKNOWN`, `OOS_CLASSIFICATION_UNKNOWN`, `OFFPLAN_CREDIT_UNKNOWN`,
  `COVERAGE_<FEED>_<STATUS>`, `COVERAGE_<FEED>_BEHIND`, `OBSERVATIONS_NOT_COLLECTED`, `SCORE_POLICY_UNAPPROVED`,
  `SCORE_POLICY_INVALID`. Neutral: `NO_OBLIGATION_PLAN`, `NO_PLAN`, `ALL_EXCUSED`. Notes: `CLAIMS_PENDING_REVIEW: n`.
- Rollups: `SHIFTS_NOT_SCORED: k of n`, `MIXED_POLICY`, `COMPONENT_UNKNOWN`, `MEMBER_UNKNOWN`, `OUT_OF_SCOPE`,
  `PERIOD_TOO_LONG` (> 400 days).
- Retention: `KEEP_DAYS_TOO_SHORT` (< 7), `DETAILS_EXPIRED` on reads.
- Storage (`usp_AppendEvaluation` / `usp_UpsertTeamShiftPerformance`, numbers 51800–51849; the repository maps each to
  a typed exception):

| Number | Code | Meaning | What the evaluator does |
| --- | --- | --- | --- |
| 51800 | `EVALUATION_SERIES_LOCK_UNAVAILABLE` | `sp_getapplock` on the series did not return within 10 s | retry the step (bounded, 3 attempts) |
| 51801 | `HEAD_MOVED` | the head version is not the expected one | re-read the head, recompute the revision, retry (bounded) |
| 51802 | `REVISION_SEQUENCE` | revision ≠ head revision + 1, or supersedes ≠ the current head | defect: fail the step, keep the head |
| 51803 | `PAYLOAD_SHA_MISMATCH` | payload bytes do not hash to `@ContentSha` | defect (canonical bytes) |
| 51804 | `EVIDENCE_SHA_MISMATCH` | `DECOMPRESS(evidence)` does not hash to `@EvidenceSha` | defect |
| 51805 | `EVALUATION_ID_CONFLICT` | the id exists with other content | defect (id derivation) |
| 51807 | `KEEP_DAYS_TOO_SHORT` | evidence retention < 7 days | policy defect |
| 51808 | `ROW_FOR_AGGREGATE` | an AGGREGATE revision sent with a team-shift row or job record | defect |
| 51809 | `ROW_REQUIRED` | a new GOAL revision sent without its team-shift row | defect |
| 51810 | `ROW_EVALUATION_MISMATCH` | the row does not describe the evaluation it carries | defect |
| 51812 | `JOB_RECORD_DOES_NOT_ADD_UP` | job rows ≠ B / Cp / E / U | defect: everything rolls back |
| 51813 | `TEAM_SHIFT_ROW_INVALID` | the row JSON lacks `evaluation_id` or `components_b64` | defect |
| 51821 | evidence guard | an UPDATE/DELETE of `EvaluationEvidence` outside the purge procedure | defect or tampering: alert |

  A no-op (identical evidence, goal set and policy) returns `Appended = 0` and is not an error.

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_s14_examples_under_d27` | B 200, E 0: Cp 100 → 50.0; Cp 100 + Uc 100 → 90.0; Cp 0 → 0.0 (never a free 20/30); plus vectors V1, V5, V6, V8 | A57 |
| `test_relief_neutral_and_unknown` | B 200, E 100, Cp 100 → 100.0 with B0 kept; B 200, E 200 → neutral; no plan → neutral; missing feed → unknown, no score | A58 |
| `test_pooled_aggregate_is_60_not_the_average_75` | D 400/Cp 200 + D 100/Cp 100 → 60.0; team, superintendent, business-unit and history surfaces return the same number | A59 |
| `test_oos_charge_is_separate_and_once` | B 200, Cp 200, planned OOS affected 200 → O 20, 90.0, Cp 200; the same unit twice → charged once; off-plan OOS by choice → no Uc and no second charge; XP and economics unaffected | A60 |
| `test_owner_example_and_worked_example` | Ten one-hour jobs, 8 done + 4 unplanned → 96.0 / 100.0 (excused) / 80.0 (no extra); B 1,000, E 100, Cp 720, U 80 → 87.1 B; variants 80.0, 88.9, 86.0, 100.0; missed unit without claim → `NO_REASON_ON_RECORD`, score unchanged | A84 |
| `test_rounding_only_after_sums_and_bands` | 89.95 → 90.0 A; 89.94 → 89.9 B; 59.9 → F; intermediate values never rounded | A57 |
| `test_official_status_needs_an_applicable_policy_receipt` | Policy OFFICIAL without approval ref → unknown `SCORE_POLICY_UNAPPROVED`; DEMONSTRATION → demonstration | A58 |
| `test_personal_grades_stay_disabled` | Request a person's grade → `PERSONAL_GRADES_DISABLED` | A58 |
| `test_superintendent_week_rollup_strict_and_partial` | ISO week with one unscored team-shift → official unknown `SHIFTS_NOT_SCORED: 1 of n` and a labeled partial; two policy hashes → `MIXED_POLICY`; spread lists per-team scores and the range | A85 |
| `test_superintendent_fixed_at_first_write` | A correction changes the components; the org chart changed meanwhile → numbers change, superintendent does not | A85 |
| `test_every_level_and_period_equals_the_pooled_canonical_evaluation` | For shift/day/week/rolling30/month/quarter/year/custom → rollup equals `score.aggregate` of the same members | A85 |
| `test_job_record_adds_up_to_its_score` | Planned minutes = B, done = Cp, excused = E, unplanned = U for every evaluation; `no_plan` rows only on neutral NO_OBLIGATION_PLAN team-shifts | A86 |
| `test_evidence_purged_after_90_days_only_with_job_record` | Evidence 91 days old with job record → purged, `DETAILS_EXPIRED`; without job record → kept; 30 days → kept | A86 |
| `test_revisions_append_only_when_evidence_changes` | Re-evaluate with identical inputs → no new revision; a late void → revision 2 superseding 1; revision 1 still readable in history | A86 |
| `test_simulation_scores_with_the_canonical_formula` | Simulator team-shift rows equal `score.formula` on the same unit facts | A97 |
| `test_only_score_py_computes_a_score` | Static guard over `focus/` (see rule 1) | A97 |
| `test_ratios_and_period_reasons_are_the_shared_api` | GIVEN D 400, Cp 348, Uc 24, oos_affected 12 THEN `ratios` = (attainment 372/400, adherence 348/400, oos share 12/400) exactly; D = 0 or an unknown Uc → `None`; `period_reasons` of a period with 1 of 3 shifts unscored → `SHIFTS_NOT_SCORED: 1 of 3`; the rollup and Gridiron import the same functions | C52, C54 |
| `test_right_work_tool_reproduces_the_canonical_score_at_todays_settings` | Flat tiers, ρ = 0.80 → equal to every stored score | — |
| `test_evaluation_sql_round_trip` | On a disposable SQL Server 2022: append, replay, HEAD_MOVED race, job record mismatch refused and rolled back | A86 |
| `test_property_more_planned_work_never_lowers_the_score` (hypothesis) | Move minutes from missed to earned → score never decreases | A57 |
| `test_property_extra_work_never_lowers_and_idling_never_wins` (hypothesis) | Add Uc ≥ 0 → score never decreases; with A < 1 each extra minute adds exactly 80/D points | A84 |
| `test_property_swap_costs_twenty_percent` (hypothesis) | Replace x planned minutes with x unplanned while A < 1 → score falls by exactly 20·x/D before rounding | A84 |
| `test_property_score_bounded_and_rounded_once` (hypothesis) | 0 ≤ score ≤ 100; `round_half_up` applied once; recomputing from the stored exact components reproduces the stored score | A57 |
| `test_property_pooling_is_order_independent` (hypothesis) | Any permutation or grouping of members → identical pooled score | A59 |
| `test_weights_are_exact_fractions` | Policy weights `"0.80"`/`"0.20"` → `Fraction(4, 5)`/`Fraction(1, 5)`; a float weight is rejected | A57 |
| `test_rollup_periods_use_production_days` | A night shift starting 22:40 on Sunday belongs to that ISO week; rolling30 includes exactly 30 calendar days; custom 401 days → `PERIOD_TOO_LONG` | A85 |
| `test_api_returns_components_beside_every_score` | `/performance`, `/performance/rollup` and `/performance/history` return the §7.6 keys; partial is labeled and never in `official` | A85 |
| `test_job_record_copies_frozen_tier` and `test_no_score_reads_tier` | Job rows carry the goal's tier exactly; static guard: `score.py` never references `tier` | A128 |
| `test_swap_watch_definitions` | The worked example of `15` §5.2 (Σ D 2,000, Σ Uc 400, per-shift overlaps 0, 60, 0, 40, 20) → possible swap 120, 30% of Uc → `SWAP_WATCH`, 6% of D | A129 |
| `test_swap_ignores_claimed_misses`, `test_swap_must_restricted_to_must_units`, `test_swap_pooled_by_sums` | A claimed miss (approved or not) never counts; MUST values use MUST units only; pooled values are sums first | A129 |
| `test_swap_never_changes_score` and `test_no_rank_fields` | Scores before and after computing diagnostics are byte-identical; no score, swap or executability response has a rank field | A129 |
| `test_plan_executability_values`, `test_loss_by_causing_team_from_claim_origin`, `test_repeat_miss_jobs_threshold`, `test_alarm_two_consecutive_shifts`, `test_executability_changes_no_score` | Three-team fixture → exact shares; loss by the claim's `OriginTeam`; 3 team-shifts in 14 days → candidate, 2 → not; alarm only on two consecutive shifts over 0.10 | A130 |
| `test_prop_*` in `tests/unit/test_score_properties.py` | SP-P1 … SP-P11 hold for `score.py` on random components; SP-P5 on the base score; SP-P10's ratio equals `score.attainment_weight` | A131 |
| `test_overrun_never_auto_excused` | `disruption.overrun_auto_excuse = NEVER` refuses automatic relief for `DURATION_OVERRUN` | A131 |
| `test_candidates_sc0_equals_score_py` and `test_right_work_variants_reproduce_canonical_at_flat_settings` | SC0 equals `score.formula` on V1–V25; `--variant dec33` with flat tiers and ρ 0.80 and `--variant must-only` with w_M 0.80 equal every stored score | A131 |

## 10. Lessons from the first build

- **L-01:** the manual's adherence term `H = Cp/(Cp+U)` gave 30 free points to any team with no off-plan work and ranked
  the most productive simulated floor below a floor that did nothing extra (97.88 vs 98.63). D-27 replaced it.
- **L-05:** the first build of D-27 made extra work cover misses with no reason on record before crediting any; the owner's
  example removed that the same day. Every extra job is credited; a miss costs its own points.
- **L-28:** when D-27 added Uc, every earlier stored evaluation and row pooled as unknown until re-evaluated, and the weight
  change produced `MIXED_POLICY`. Store every component from day one; batch policy changes at period boundaries
  (Monday 00:00 site time or month start).
- **L-29:** sums before division, exact fractions, round once — the pooled example is 60, not the 75 average.
- **L-30:** the first simulation scored with an invented 0.6/0.4 formula, served stored grades from a local DB and skipped
  `status_and_score`. One formula, guarded by a test.
- **L-40:** acceptance figures went stale after the rule change (demo scores 80.9/97.7/61.5, pooled 77.6 from the pre-D-27
  formula). Re-run and re-record acceptance after any scoring change.
- **L-42:** relief shrinks the denominator (1,800 planned, 1,400 relieved, 400 done → 100.0). Always show the components;
  relief only from an independent reviewer.
- **L-22/L-23:** the synthetic floor cannot set grade bands (every band set gave nearly all A); real pilot data must, after
  late plans are prevented. Bands stay demonstration values.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_score_facts.py tests/unit/test_scoring_explained.py \
    tests/unit/test_goal_of_record_per_shift.py tests/integration/test_performance_rollup.py \
    tests/integration/test_lifecycle_excusals.py tests/unit/test_score_properties.py tests/unit/test_diagnostics.py
python -m focus.cli evaluate --scope DEMO --as-of 2026-10-26T20:00:00Z
python -m focus.cli performance-ledger --scope DEMO --from 2026-10-26 --to 2026-10-27
python -m focus.cli performance-details --scope DEMO            # report only
SQLCMD=... FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh  # disposable SQL Server 2022
```

Pass when every vector of `08_SCORING_AND_PERFORMANCE.md` §15 is asserted and green, the ledger rebuild is idempotent,
SQL and fixture repositories agree, the guard test proves one formula, every SP-P property holds, and the diagnostics
reproduce the worked examples of `15` §5.2–§5.3. Save `evidence/22/REPORT.md` (case results A57–A60, A84–A86, A97,
A128 (tier copy), A129–A131 with expected and observed values) and set stage 22 to `fixture_verified`. Official grades remain
blocked on OD-16; say so.

## 12. Do not

- Do not compute, round or pool a score anywhere but `score.py` — not in SQL, the browser, Gridiron or a report module.
- Do not average percentages across team-shifts or teams; sum minutes first.
- Do not show a grade without its components; do not show a partial as the official number.
- Do not grade a person, rank teams by throughput/points/output per hour, or grade on delivery cost or late days.
- Do not label anything OFFICIAL without the owner's approval receipt.
- Do not delete an evaluation, a light row or a job record; purge only per-unit evidence, only through the procedure.
- Do not build DEC-20/23/24/25/26/31/32/33 rule changes or the proposals SP-B1 … SP-B3 (OD-21) without the owner; build
  DEC-24 (b) switched off only. Diagnostics are not rule changes: they change no score.

## 13. Hand-off to the next stage

Stage 23 (recognition) receives the stored evaluations, unit facts with frozen recognition values and the badge inputs.
Stage 24 (Gridiron) reads only `focus.vCurrentEvaluation`, `focus.TeamShiftPerformance`, `focus.JobOutcome` and the
recognition stream — never the formula's inputs, never a recomputation. Stage 26 serves the performance read API from the
same objects; stage 27 renders one shared performance partial in iOS and Classic.
