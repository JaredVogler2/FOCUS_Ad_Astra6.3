# Prompt 22 — Canonical team-shift scoring, rollups and job outcomes

> Stage 22 of 31 · **Needs:** 21 (observations, unit facts, relief, off-plan and OOS facts, coverage) ·
> **Produces:** `focus/performance/score.py` (the one formula), evaluation revisions, the light team-shift rows, any-group
> any-period rollups, the permanent job record, the 90-day evidence retention, the performance read API ·
> **Requirement IDs:** C31, C39, C52, C53, C54, C55, C67 · **Acceptance cases:** A57, A58, A59, A60, A84, A85, A86, A97

## 1. Why this stage matters

This is the third job FOCUS exists for: **score each team's shift against the plan accepted before that shift started,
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
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — A57–A60, A84–A86, A97 | Cases to observe |

## 3. Inputs you can rely on

From stage 21, for every team-shift whose credit window has closed (as of a knowledge time): plan of record and stand-in
flag; goal units with statuses/reasons; amendment units; approved relief (union); off-plan facts with reasons; OOS facts
with classification and affected planned spm; coverage reasons of the latest observation run; pending-claim counts. From
stage 07: the org chart admitted with each source run (each team's members name a superintendent over time). From stage
01: the grading policy (`grading-demo-v1`) with authority labels.

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/performance/score.py` | `components(unit_facts, offplan, oos, policy) -> Components` (B0, B, E, D, Cp, U, Uc, O as `Fraction`, reasons); `formula(B, E, Cp, Uc, O, policy) -> FormulaResult`; `round_half_up(x: Fraction, decimals: int) -> Decimal`; `grade_for(score, policy) -> str`; `score_policy_errors(policy) -> list[str]`; `status_and_score(components, policy) -> (status, score, grade, reasons)`; `pooled(members) -> Components`; `aggregate(evaluations, policy) -> Evaluation`; `evaluate_shift(team, shift, as_of, services) -> Evaluation`; `evaluate_all(services, as_of) -> list[Evaluation]`; `canonical(team, shift) -> Evaluation` (reads the stored revision); `personal_grade_refusal(...)`. **The only place a score is computed.** |
| `focus/performance/history.py` | `append(evaluation)` — revision n+1 superseding n only when evidence, goal set or policy changed (calls `usp_AppendEvaluation`). |
| `focus/performance/rollup.py` | `record(evaluation) -> TeamShiftRow`; `job_rows(evaluation) -> list[JobOutcomeRow]`; `rollup(level, key, period, start, end, scope)`; `summarize(rows, policy)` (official + labeled partial); `spread(rows)`; `job_patterns(...)`; superintendent attribution as of the shift start. Constants: `LEVELS = (team, superintendent, business_unit)`, `PERIODS = (shift, day, week, rolling30, month, quarter, year, custom)`, `MAX_DAYS = 400`, `DEFAULT_TARGET = 80`, node `UNASSIGNED`. |
| `focus/performance/details.py` | Evidence retention: `DEFAULT_KEEP_DAYS = 90`, `MIN_KEEP_DAYS = 7`; report by default, `--apply` purges through `focus.usp_PurgeEvaluationEvidence` only for evidence whose team-shift job record carries the current evaluation; writes a `focus.RetentionRun` receipt. |
| `focus/web/performance_api.py` (read service; routes in stage 26) | `GET /api/v1/performance` (one team-shift or the caller's teams), `/performance/history`, `/performance/rollup?level=&key=&period=&start=&end=`, `/performance/jobs?…` — all from `vCurrentEvaluation`, `TeamShiftPerformance`, `JobOutcome`, `JobName`; components always returned beside the score. |
| CLI | `python -m focus.cli evaluate --scope K [--as-of T] [--team T --shift-id S]`; `python -m focus.cli performance-ledger --scope K --from D --to D` (rebuild rows and job records from stored evaluations, idempotent); `python -m focus.cli performance-details --scope K [--apply]`. |
| `tools/calibrate_scores.py` (outside `focus/`) | Read-only analysis: spread, flips, weight grid `WS = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0)`, band sets, `swap_watch`, `stale_plans`, `by_shift_number`, `weekly`, supervisor grade check. Never writes a score; outputs stay in company storage on real data. |
| `tools/right_work_score.py` (outside `focus/`) | The DEC-33 proposal for the owner (tiers MUST/PLAN/FILL, credit ρ); with flat tiers and ρ = 0.80 it must reproduce the stored canonical score for every team-shift. Nothing that grades, stores or shows a score reads it. |
| Pipeline step | `evaluate` (role `evaluator`) after `collect_observations`, writing each new revision, its light row and its job record in one unit of work. |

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
    return Components(B0, B, E, B - E, Cp, U, Uc, O, reasons)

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

`formula` and `round_half_up` exactly as `08_SCORING_AND_PERFORMANCE.md` §9 (half away from zero on the exact rational).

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
- Storage (`usp_AppendEvaluation` 51800–51849): `HEAD_MOVED` → re-read and retry (bounded); `REVISION_SEQUENCE`,
  `PAYLOAD_SHA_MISMATCH`, `EVIDENCE_SHA_MISMATCH`, `JOB_RECORD_DOES_NOT_ADD_UP`, `ROW_EVALUATION_MISMATCH` → defects:
  fail the step, keep the previous head, report.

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
| `test_right_work_tool_reproduces_the_canonical_score_at_todays_settings` | Flat tiers, ρ = 0.80 → equal to every stored score | — |
| `test_evaluation_sql_round_trip` | On a disposable SQL Server 2022: append, replay, HEAD_MOVED race, job record mismatch refused and rolled back | A86 |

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
    tests/integration/test_lifecycle_excusals.py
python -m focus.cli evaluate --scope DEMO --as-of 2026-10-26T20:00:00Z
python -m focus.cli performance-ledger --scope DEMO --from 2026-10-26 --to 2026-10-27
python -m focus.cli performance-details --scope DEMO            # report only
SQLCMD=... FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh  # disposable SQL Server 2022
```

Pass when every vector of `08_SCORING_AND_PERFORMANCE.md` §15 is asserted and green, the ledger rebuild is idempotent,
SQL and fixture repositories agree, and the guard test proves one formula. Save `evidence/22/REPORT.md` (case results
A57–A60, A84–A86, A97 with expected and observed values) and set stage 22 to `fixture_verified`. Official grades remain
blocked on OD-16; say so.

## 12. Do not

- Do not compute, round or pool a score anywhere but `score.py` — not in SQL, the browser, Gridiron or a report module.
- Do not average percentages across team-shifts or teams; sum minutes first.
- Do not show a grade without its components; do not show a partial as the official number.
- Do not grade a person, rank teams by throughput/points/output per hour, or grade on delivery cost or late days.
- Do not label anything OFFICIAL without the owner's approval receipt.
- Do not delete an evaluation, a light row or a job record; purge only per-unit evidence, only through the procedure.
- Do not build DEC-20/23/24/25/26/31/32/33 rule changes without the owner; build DEC-24 (b) switched off only.

## 13. Hand-off to the next stage

Stage 23 (recognition) receives the stored evaluations, unit facts with frozen recognition values and the badge inputs.
Stage 24 (Gridiron) reads only `focus.vCurrentEvaluation`, `focus.TeamShiftPerformance`, `focus.JobOutcome` and the
recognition stream — never the formula's inputs, never a recomputation. Stage 26 serves the performance read API from the
same objects; stage 27 renders one shared performance partial in iOS and Classic.
