# Prompt 23 — Recognition, XP, badges and progression

> Stage 23 of 31 · **Needs:** 19 (frozen goals with frozen recognition basis), 22 (stored canonical evaluations) ·
> **Produces:** behind-station gate recognition values (frozen at publication, earned once), the idempotent recognition
> stream, team XP and levels, deterministic badges, inflation monitoring, correction revisions ·
> **Requirement IDs:** C31, C33, C39, C61 (consumers) · **Acceptance cases:** A61, A62, A63

## 1. Why this stage matters

Recognition makes good work visible: recovering an aircraft that is behind its station gate, unlocking work other teams
were waiting on, keeping commitments, steady shifts. It is **supplementary**. It never changes a score, never decides
eligibility or crews, never certifies anybody, and never rewards unsafe or off-plan work. It must be impossible to farm:
every award names the exact verified earning units and evidence behind it, is deduplicated, and is reversed by an appended
correction rather than edited. Gridiron (stages 24–25) consumes this stream as evidence, so its integrity carries into the
league.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/08_SCORING_AND_PERFORMANCE.md` §8, §13, §14 | OOS charges live once in O; history appends; team-level only |
| `docs/reference/03_POLICY_REGISTRY.md` — `gate.*`, `recognition.*`, `xp.*`, `badges.*` | Weight 35, cap 5 days, proxy grace 2 days, base divisor 5, level size 1,000, inflation alert 40, badge thresholds |
| `docs/sql/12_focus_performance.md` (`RecognitionEvent`, `BadgeAward`), `docs/sql/09_focus_publication.md` (`GoalUnit` frozen recognition fields) and `sql/programmability/06_evaluation.sql` (`vTeamXp`) | Storage |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` — D-16, D-27, OD-16, OD-19 | Planned OOS work keeps its frozen XP; off-plan output earns no XP; personal policies off |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — A61, A62, A63 | Cases |

## 3. Inputs you can rely on

- Frozen goal units with their **frozen recognition basis** written at acceptance (stage 19): `GateBasis`
  (`actual_cs_gate`, `baseline_proxy`, `already_grace_adjusted_proxy`), `EffectiveGateDate`, `BehindFactorDisplay`,
  `RecognitionValueDisplay` (exact values in the goal payload). The valuation date is the plan's publication date.
- Stored canonical evaluations and unit facts (stage 22): which units were EARNED (verified), when.
- Verified lifecycle facts and the admitted graph (stage 21): which mandatory predecessor releases unlocked which jobs.
- Commitment defense outcomes per accepted plan (stage 16) and excusal decisions (stage 21).

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/analytics/points.py` | `behind_factor(valuation_date, effective_gate_date, policy) -> Fraction | None`; `effective_gate_date(basis, source_gate_date, policy)`; `recognition_value(spm, factor, policy) -> Fraction`; `freeze_recognition(unit, cs_facts, valuation_date, policy)` (called by stage 19 at acceptance). |
| `focus/analytics/progression.py` | `recognition_events(evaluations, unit_facts, graph, commitments, decisions, policy) -> list[RecognitionEvent]` (idempotent, deduplicated); `badge_awards(...) -> list[BadgeAward]`; `team_level(total_xp, policy) -> Level` (level, xp into level, next threshold); `inflation_report(scope, week) -> list[Alert]`; `correction_events(...)` (reversing revisions). |
| Writer | Evaluator role appends `focus.RecognitionEvent` and `focus.BadgeAward` rows (append-only; dedupe key unique) in the same `evaluate` step after each new evaluation revision. |
| Read service | `GET /api/v1/recognition`, `GET /api/v1/progression` (stage 26 routes): per team — XP total (from `focus.vTeamXp`), level and progress (computed in Python), badges, the earning lineage of each award. |
| CLI | `python -m focus.cli recognition --scope K [--team T] [--week YYYY-Www]`. |

## 5. Rules

1. MUST freeze each unit's recognition basis, gate date, behind factor and value **at publication** and earn it **once**,
   only after the unit's **verified** completion credited to its goal. Later refreshes never increase a previous award;
   completed work stops aging. (C33)
2. MUST compute the behind-station factor as
   `min(max(valuation_date − effective_gate_date, 0) / gate.cap_days, 1)` with `gate.cap_days = 5` (calendar days) and
   the value as `base × (1 + gate.weight/100 × factor)` where `base = frozen standard spm / recognition.base_divisor`
   (`gate.weight = 35`, divisor 5). (C33)
3. MUST apply the declared date basis exactly once: `actual_cs_gate` uses the unchanged station gate date (the
   control-station unload date of the unit's station, same source run); `baseline_proxy` adds `gate.proxy_grace_days = 2`
   calendar days once; `already_grace_adjusted_proxy` adds nothing. Day-0 and past gates are real; a future gate gives
   factor 0; a missing gate gives **unavailable** (no bonus, never zero-filled as if on time). (C33)
4. MUST emit only these stream types: `completion_credited`, `gate_recovery`, `dependency_unlocked`, `commitment_kept`,
   `excusal_decided`, `badge_earned`, `correction_applied`. Each has a dedupe key `'<base key>#r<revision>'`, the exact
   earning unit ids, the policy id and evidence references. (C31)
5. MUST award **no XP for off-plan output** (no off-plan farming) and MUST keep planned out-of-sequence work's frozen
   value — the OOS charge lives once, in the score's O, never a second charge in bonus or XP. (C39, C31)
6. MUST credit recognition to **teams**. Personal recognition requires its own approved policy (OD-16 / OD-19) and is off
   by default. (C31)
7. MUST define badges deterministically (§6.3) and name the verified evaluations/events that earned each; a badge never
   implies certification and never feeds eligibility. (C31)
8. MUST make every award idempotent (re-running evaluation, a month transition or a replay creates no duplicate) and
   correct by appending a reversing `correction_applied` revision (negative value allowed only there), keeping history.
   (C31)
9. MUST compute levels as `1 + floor(total_verified_xp / xp.level_size)` (`xp.level_size = 1000`), with progress within
   the level and the next threshold — in Python, from `vTeamXp` sums; no automatic milestone minimum. (C31)
10. MUST monitor inflation: alert when a team receives more than `xp.inflation_alert_awards_per_team_week` (40) awards in
    an ISO week; the alert is reported, never auto-corrected. (C31)
11. MUST show the same values on every surface (iOS, Classic, Arena/recognition panel, Gridiron, API, MCP): they read the
    stored stream; no surface recomputes recognition. (C31, C61)
12. MUST NOT let XP, badges or levels influence the scheduler, the validator, eligibility, crews, scores or Gridiron
    ratings beyond Gridiron's documented, read-only use of the stream as evidence. (C61)

## 6. Algorithms and data flow

### 6.1 Frozen value (at acceptance, stage 19 calls this)

```python
def effective_gate_date(basis, source_gate_date, policy):
    if source_gate_date is None:            return None                       # unavailable
    if basis == "actual_cs_gate":           return source_gate_date
    if basis == "baseline_proxy":           return source_gate_date + timedelta(days=policy.gate_proxy_grace_days)  # once
    if basis == "already_grace_adjusted_proxy": return source_gate_date
    raise UnsupportedBasis(basis)

def behind_factor(valuation_date, gate_date, policy) -> Fraction | None:
    if gate_date is None: return None
    days = max((valuation_date - gate_date).days, 0)
    return min(Fraction(days, policy.gate_cap_days), Fraction(1))

def recognition_value(spm, factor, policy) -> Fraction:
    base = spm / policy.recognition_base_divisor                     # 5
    return base * (1 + Fraction(policy.gate_weight, 100) * (factor or 0))   # factor None -> no bonus, flagged unavailable
```

Ages at the true gate 0, 2, 3, 5, 7 days → factor 0, 0.4, 0.6, 1, 1. Baseline proxy with gate G → effective G + 2 days.

### 6.2 Stream derivation (evaluator, after each new evaluation revision)

| Event | When | Value |
| --- | --- | --- |
| `completion_credited` | A planned unit EARNED (verified, credited to its goal of record) | The unit's frozen base value |
| `gate_recovery` | That unit had a frozen behind factor > 0 | The frozen bonus part `base × 0.35 × factor` |
| `dependency_unlocked` | A verified mandatory predecessor release unlocked previously blocked downstream jobs (same admitted graph revision) | Policy demo value per unlocked job (supplementary) |
| `commitment_kept` | A defended incumbent task kept its slot (KEPT/CREW_CHANGED) and completed in its shift | Policy demo value |
| `excusal_decided` | A decision was recorded for the team (informational, value 0) | 0 |
| `badge_earned` | A badge was awarded | Policy demo value per badge |
| `correction_applied` | A source correction revoked an earlier award (reopen, void, revised evaluation) | Negative of the revoked value |

Dedupe base keys: `completion:<unit id>`, `gate:<unit id>`, `unlock:<release phase id>:<graph revision>`,
`commitment:<plan id>:<incumbent assignment id>`, `excusal:<decision id>`, `badge:<badge>:<team>:<period>`; revision
suffix `#r<n>`.

### 6.3 Badges (deterministic)

| Badge | Condition (all evidence verified and admitted) |
| --- | --- |
| `Recovery` | Verified planned completion of a frozen behind-gate unit (factor > 0). |
| `Firebreak` | A verified mandatory predecessor release unlocks ≥ `badges.firebreak_min_unlocked` (3) distinct downstream, previously blocked jobs in the same admitted graph revision. |
| `CommitmentKeeper` | Every eligible defended original shift unit completed, with no self-caused unreviewed misses and complete evidence. |
| `SteadyShift` | `badges.steady_shift_run` (3) consecutive fully admitted, positive-goal shifts each scoring ≥ `badges.steady_shift_min_score` (90) — demonstration scores, labeled so. |
| `SkillSteward` | Plans preserved a scarce role (a role held by ≤ `badges.skill_steward_max_holders` (2) qualified people) and the associated units completed verified. Never implies certification. |
| `MonthlyChampion` | Highest pooled canonical earned units over an eligible admitted month; tie-break `recognition.monthly_tiebreak = TEAM_ID_ASCENDING`; the award names the real evaluations. |

### 6.4 Levels and inflation

```python
xp = vTeamXp.XpDisplay (exact sum recomputed from the stream payloads for authority)
level = 1 + floor(xp / policy.xp_level_size); into = xp - (level - 1) * size; next_threshold = level * size
alert if awards_in_iso_week(team) > policy.xp_inflation_alert_awards_per_team_week
```

## 7. SQL Server objects

| Object | Use |
| --- | --- |
| `focus.GoalUnit` (`GateBasis`, `EffectiveGateDate`, `BehindFactorDisplay`, `RecognitionValueDisplay`) | Frozen basis per unit (written at acceptance; immutable) |
| `focus.RecognitionEvent` | Append-only stream; `UX_RecognitionEvent_Dedupe (ScopeKey, DedupeKey)`; positive values except `correction_applied` |
| `focus.BadgeAward` | Append-only; revocations append (`Revoked = 1`) |
| `focus.vTeamXp` | Team sums (levels computed in Python) |

Both tables are append-only (generated triggers reject UPDATE/DELETE). The evaluator role inserts; the app reader selects.

## 8. Failure behavior and reason codes

`GATE_UNAVAILABLE` (no gate date in the same run: no bonus, flagged), `UNSUPPORTED_GATE_BASIS`, `AWARD_DUPLICATE`
(dedupe hit: no-op), `AWARD_EVIDENCE_MISSING` (no verified earning unit: no award), `PERSONAL_RECOGNITION_DISABLED`,
`INFLATION_ALERT` (reported). A recognition failure never blocks an evaluation; it is retried on the next evaluate step.

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_gate_factor_ages_and_bases` | Actual gate G at ages 0, 2, 3, 5, 7 → 0, 0.4, 0.6, 1, 1; baseline proxy adds 2 days once; already-adjusted proxy unchanged; future gate → 0; absent gate → unavailable (not 0) | A61 |
| `test_frozen_value_earns_once_and_stops_aging` | Publish a unit with factor 0.4, complete it two days later, refresh on a later date → one award at the frozen value; no increase after completion | A62 |
| `test_correction_appends_a_reversing_revision` | Completion then a source void → `correction_applied` with the negative value; the original award remains in history | A62 |
| `test_no_duplicate_xp_or_badges_on_rerun_and_month_transition` | Evaluate twice and across a month boundary → identical stream; MonthlyChampion awarded once with real evaluation ids | A63 |
| `test_offplan_output_earns_no_xp_and_planned_oos_keeps_frozen_value` | Off-plan completion → no XP; planned unit started OOS by choice → frozen XP kept, the charge only in O | A63 |
| `test_same_values_on_every_surface` | iOS, Classic, Arena panel and the API return identical XP, level and badges from the stored stream | A63 |
| `test_badges_are_deterministic_and_name_their_evidence` | Firebreak with 3 vs 2 unlocked jobs; SteadyShift 3 consecutive ≥ 90 vs a 89.9 break; each award lists its evaluation/event ids | A63 |
| `test_xp_never_feeds_eligibility_crews_or_scores` | Change XP drastically → eligibility, crews, schedules and scores byte-identical | A63 |
| `test_inflation_alert` | 41 awards to one team in an ISO week → alert reported; values unchanged | — |

## 10. Lessons from the first build

- The first simulation had no gate points, streams, XP, badges or levels (SCR A13); runs made before the fix could not
  derive them. Recognition must be computed by the same production rules in every path, including the simulator.
- Badge awards carried no earning unit ids or policy (SCR B20): every award now names its units, evidence and policy.
- The twin did not show behind-station value or date basis (SCR B19): expose the frozen basis everywhere it is shown.
- D-16 (kept): planned OOS work keeps its frozen XP — the OOS charge lives once, in O; off-plan output never earns XP.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_points.py tests/unit/test_progression.py tests/integration/test_recognition.py
python -m focus.cli recognition --scope DEMO --week 2026-W44
```

Pass when A61–A63 are observed with expected and observed values in `evidence/23/REPORT.md`, the stream is byte-identical
on re-run, and SQL and fixture repositories agree. Set stage 23 to `fixture_verified`.

## 12. Do not

- Do not recompute or increase an award after publication; do not age completed work.
- Do not give XP for off-plan output or charge OOS a second time in XP.
- Do not edit or delete an award; append a correction.
- Do not let XP, badges or levels touch eligibility, crews, schedules or scores; do not imply certification.
- Do not award to individuals without an approved personal policy.

## 13. Hand-off to the next stage

Stage 24 (Gridiron) may read `focus.RecognitionEvent`, `focus.BadgeAward` and `focus.vTeamXp` as supplementary,
receipted evidence for team cards — read-only, never as a score, and never recomputing any value. Stages 26–27 render the
recognition and progression panels from the stored stream.
