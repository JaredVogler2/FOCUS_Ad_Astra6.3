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

### 3.1 Exact inputs

| Object | Columns / fields used | Written by |
| --- | --- | --- |
| `focus.GoalUnit` | `GoalId`, `UnitId`, `JobId`, `PhaseId`, `PhaseKind`, `LineNumber`, `StandardPersonMinutesDisplay`, `GateBasis`, `EffectiveGateDate`, `BehindFactorDisplay`, `RecognitionValueDisplay` (exact values in the goal payload) | stage 19 at acceptance |
| `focus.FrozenGoal` | `GoalId`, `Team`, `ShiftId`, `PlanId` | stage 19 |
| `focus.PublishedPlan` | `AcceptedAtUtc` (the valuation instant), `PlanId` | stage 19 |
| `focus.vCurrentEvaluation`, `focus.Evaluation` + `focus.EvaluationEvidence` | the current and previous revision of each GOAL series; the EARNED unit set inside the evidence | stage 22 |
| `focus.Event` (verified `COMPLETED`, `VOIDED`, `REOPENED`), the admitted graph revision of the source run | mandatory-predecessor releases and the jobs they were the last missing predecessor of | stages 06, 11, 21 |
| `focus.CommitmentResult` | `PlanId`, `Outcome` (`KEPT`, `CREW_CHANGED`), `NewAssignmentId` | stage 16 / 19 |
| `focus.ExcusalDecision` | `DecisionId`, `GoalId`, `Decision` | stage 21 |
| policy `grading-demo-v1` | `gate.weight` 35 (`user_requirement`), `gate.cap_days` 5 (`user_requirement`), `gate.proxy_grace_days` 2 (`user_requirement`), `gate.date_basis` (`fixture_default`), `recognition.base_divisor` 5, `xp.level_size` 1,000, `xp.inflation_alert_awards_per_team_week` 40, `badges.*`, `recognition.monthly_tiebreak` (all `demo_default`), `xp.offplan_earns` false (`manual_specified`), `shift.timezone` (`user_requirement`) | stage 01 |

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/analytics/points.py` | `behind_factor(valuation_date, effective_gate_date, policy) -> Fraction | None`; `effective_gate_date(basis, source_gate_date, policy)`; `recognition_value(spm, factor, policy) -> Fraction`; `freeze_recognition(unit, cs_facts, valuation_date, policy)` (called by stage 19 at acceptance). |
| `focus/analytics/progression.py` | `recognition_events(evaluations, unit_facts, graph, commitments, decisions, policy) -> list[RecognitionEvent]` (idempotent, deduplicated); `badge_awards(...) -> list[BadgeAward]`; `team_level(total_xp, policy) -> Level` (level, xp into level, next threshold); `inflation_report(scope, week) -> list[Alert]`; `correction_events(...)` (reversing revisions). |
| Writer | Evaluator role appends `focus.RecognitionEvent` and `focus.BadgeAward` rows (append-only; dedupe key unique) in the same `evaluate` step after each new evaluation revision. |
| Read service | `GET /api/v1/recognition`, `GET /api/v1/progression` (stage 26 routes): per team — XP total (from `focus.vTeamXp`), level and progress (computed in Python), badges, the earning lineage of each award. |
| CLI | `python -m focus.cli recognition --scope K [--team T] [--week YYYY-Www]`. |

### 4.1 Data contracts

```python
@dataclass(frozen=True)
class RecognitionEvent:
    recognition_event_id: str          # REC-<sha256(scope | dedupe_key)>
    scope_key: str; dedupe_key: str    # "<base key>#r<revision>"
    base_key: str; event_type: str; team: str; goal_id: str | None
    value: Fraction                    # exact; SQL keeps a decimal(19,6) display copy
    revision: int; supersedes: str | None; policy_id: str; created_at_utc: datetime
    earning_unit_ids: tuple[str, ...]; evidence_refs: tuple[str, ...]
    frozen_context: Mapping[str, str]  # gate basis, effective gate date, factor, valuation date (canonical strings)

@dataclass(frozen=True)
class BadgeAward:
    badge_award_id: str                # BDG-<sha256(scope | dedupe_key)>
    scope_key: str; dedupe_key: str; badge: str; team: str; period: str
    revision: int; revoked: bool; supersedes: str | None; awarded_at_utc: datetime
    earning_evaluation_ids: tuple[str, ...]; earning_event_ids: tuple[str, ...]

@dataclass(frozen=True)
class Level:
    level: int; xp: Fraction; into_level: Fraction; next_threshold: int
```

The read operations return exactly the `data` keys of `docs/reference/11_UI_AND_API.md` §7.6: `get_recognition`
(`events[{type, team, value, units, created_at, revision}]`), `get_progression` (`teams[{team, xp, level,
next_threshold, badges}]`, `inflation{awards_per_team_week}`) and the recognition half of `get_arena`
(`recent_events`; standings come from stage 22's pooled computation, never from XP).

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
13. MUST give XP only for verified planned work: `completion_credited` and `gate_recovery` carry value;
    `dependency_unlocked`, `commitment_kept`, `excusal_decided` and `badge_earned` carry **0** — they are listed in
    `xp.zero_value_events` in `grading-demo-v1` (recognition, not points; D-33). Giving any of them a value is a new
    policy revision with a value key (`demo_default`, recorded in the decisions register), never a code constant; an
    event type that is neither valued nor listed is a policy load error. (C31)
14. MUST take the valuation date as the site-local calendar date (`shift.timezone`) of the plan's `AcceptedAtUtc`; a plan
    accepted at 03:10 UTC values its units on the previous New York date. (C33)
15. MUST derive the stream from the **difference between the new evaluation revision and the previous one** (§6.2a):
    a unit newly EARNED is awarded; a unit no longer EARNED gets `correction_applied` for exactly the value awarded;
    a unit earned again after a correction is awarded under the next revision suffix. Nothing else creates or removes
    XP. (C31)
16. MUST value an amendment unit (added during its shift, so absent from the published goal) at its frozen added
    standard minutes / `recognition.base_divisor`, **without** a gate bonus (no basis was frozen at publication), flagged
    `GATE_NOT_FROZEN_FOR_AMENDMENT`. (Rebuild default D-33 in `04_DECISIONS_AND_LESSONS.md`.) (C33)
17. MUST label XP, levels and badges DEMONSTRATION while the grading policy is DEMONSTRATION (SteadyShift and
    MonthlyChampion read demonstration scores). (C31)
18. MUST write recognition after the evaluation revision commits, in the evaluator step; a recognition failure never
    rolls back or blocks an evaluation and is retried on the next step (idempotent by dedupe key). (C31)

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

```python
def freeze_recognition(unit, cs_facts, accepted_at_utc, policy) -> FrozenRecognition:   # stage 19, inside acceptance
    valuation = accepted_at_utc.astimezone(ZoneInfo(policy.shift_timezone)).date()
    basis = policy.gate_date_basis.lower()                 # "actual_cs_gate" (fixture_default)
    fact = cs_facts.get((unit.line_number, unit.station_text))   # stage 10 CSFact of the same source run
    gate = fact.gate_date if fact is not None and fact.status == "ADMITTED" else None   # CS_OP_UNLOAD; None -> unavailable
    eff = effective_gate_date(basis, gate, policy)
    factor = behind_factor(valuation, eff, policy)         # None -> GATE_UNAVAILABLE
    return FrozenRecognition(basis=basis, effective_gate_date=eff, behind_factor=factor,
                             value=recognition_value(unit.standard_spm, factor, policy),
                             reasons=("GATE_UNAVAILABLE",) if factor is None else ())
```

Stage 19 writes these four values into `focus.GoalUnit` (`GateBasis`, `EffectiveGateDate`, `BehindFactorDisplay`,
`RecognitionValueDisplay`) and the exact fractions into the goal payload, in the acceptance transaction. Nothing ever
updates them (the goal tables are immutable).

### 6.2 Stream derivation (evaluator, after each new evaluation revision)

| Event | When | Value |
| --- | --- | --- |
| `completion_credited` | A planned unit EARNED (verified, credited to its goal of record) | The unit's frozen base value |
| `gate_recovery` | That unit had a frozen behind factor > 0 | The frozen bonus part `base × 0.35 × factor` |
| `dependency_unlocked` | A verified, EARNED planned completion was the **last missing mandatory (hard) predecessor** of one or more downstream jobs in the same admitted graph revision | 0 (lists the unlocked job ids) |
| `commitment_kept` | A defended incumbent task kept its slot (`KEPT`/`CREW_CHANGED`) and its unit was EARNED in that shift | 0 |
| `excusal_decided` | A decision was recorded for the team (informational, value 0) | 0 |
| `badge_earned` | A badge was awarded (mirrors the `focus.BadgeAward` row) | 0 |
| `correction_applied` | A source correction revoked an earlier award (reopen, void, revised evaluation) | Negative of the revoked value |

Dedupe base keys: `completion:<unit id>`, `gate:<unit id>`, `unlock:<release phase id>:<graph revision>`,
`commitment:<plan id>:<incumbent assignment id>`, `excusal:<decision id>`, `badge:<badge>:<team>:<period>`; revision
suffix `#r<n>`. A correction's key is `correction:<dedupe key of the event it reverses>` (revision 1 always: an event is
reversed at most once).

### 6.2a Deriving the stream from revisions (the only way XP changes)

```python
def recognition_events(prev, new, stream, policy) -> list[RecognitionEvent]:
    out = []
    before = earned_units(prev)            # {unit_id: UnitFact} from the previous revision's evidence ({} for none)
    after  = earned_units(new)             # off-plan output is never a goal unit, so it never appears here
    for uid in sorted(after.keys() - before.keys()):
        u = after[uid]
        n = stream.next_revision(f"completion:{uid}")                       # 1, or n+1 after a correction
        base = u.frozen_spm / policy.recognition_base_divisor
        out.append(event("completion_credited", f"completion:{uid}#r{n}", u, base))
        if u.origin == "ORIGINAL" and u.behind_factor and u.behind_factor > 0:   # frozen at publication
            out.append(event("gate_recovery", f"gate:{uid}#r{n}", u, base * Fraction(policy.gate_weight, 100) * u.behind_factor))
    for uid in sorted(before.keys() - after.keys()):
        for live in stream.unreversed_awards(uid):                           # completion and gate events of that unit
            out.append(event("correction_applied", f"correction:{live.dedupe_key}", live, -live.value,
                             supersedes=live.recognition_event_id))
    return out + unlock_events(new, stream) + commitment_events(new, stream) + excusal_events(new, stream)
```

Insert in one batch; a dedupe-key collision (`UX_RecognitionEvent_Dedupe`) on replay is a no-op, never an error to the
caller. Badges are re-derived for the affected periods after the events (§6.3a).

### 6.3a When each badge is decided

| Badge | Period key | Decided when | Revoked (appended `Revoked = 1` revision) when |
| --- | --- | --- | --- |
| `Recovery` | shift id | the team-shift's revision has ≥ 1 EARNED original unit with frozen factor > 0 | a correction removes the last such unit |
| `Firebreak` | `<release phase id>:<graph revision>` | the release is an EARNED planned unit and was the last missing mandatory predecessor of ≥ 3 distinct jobs | the release is voided or reopened |
| `CommitmentKeeper` | shift id | the team-shift evaluation is final (not `WINDOW_OPEN`, not unknown) and every eligible defended original unit was EARNED, with no unreviewed self-caused miss | a revision breaks the condition |
| `SteadyShift` | shift id of the shift completing the run | over the team's positive-goal team-shifts in shift-start order: neutral ones are skipped, an unknown one defers the decision (`STREAK_DEFERRED_UNKNOWN`), a score < 90 breaks the run; one award per 3 consecutive qualifying shifts (3rd, 6th, …) | a revised score falls below 90 |
| `SkillSteward` | shift id | the plan of record staffed a role held by ≤ 2 qualified people and the units needing it were EARNED | a correction removes those units |
| `MonthlyChampion` | `YYYY-MM` (production days, site time) | the month is closed: every team-shift of every team in scope has a final evaluation (`MONTH_NOT_CLOSED` until then); highest pooled earned planned minutes (sum of Cp); tie → lowest team id | revised evaluations change the winner: revoke, then award the new winner |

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

Awards counted for inflation: the team's `focus.RecognitionEvent` rows other than `excusal_decided` and
`correction_applied`, plus non-revoked `focus.BadgeAward` rows, by the production day of the earning team-shift.

### 6.5 Worked examples (assert every one)

| Case | Work | Result |
| --- | --- | --- |
| Original unit 300 spm, actual gate 2 days before the valuation date | base 300/5 = 60; factor 2/5; bonus 60 × 35/100 × 2/5 = 8.4 | `completion_credited` 60 + `gate_recovery` 8.4 = 68.4 |
| Same unit completed two days later | frozen; completed work stops aging | still 68.4 |
| Source void after completion, then re-completion | `correction_applied` −60 and −8.4 (each supersedes its award); then `completion:<unit>#r2` 60 and `gate:<unit>#r2` 8.4 | team XP 68.4 |
| Baseline proxy gate 20 Oct, valuation 26 Oct | effective gate 22 Oct (+2 once); age 4 → factor 4/5; bonus 60 × 0.35 × 0.8 | 16.8 bonus |
| Gate date missing | base only, `GATE_UNAVAILABLE` flagged | 60, no bonus (not "on time") |
| Amendment unit of 120 added minutes | 120/5, no gate bonus, `GATE_NOT_FROZEN_FOR_AMENDMENT` | 24 |
| Off-plan completion of 200 spm | not a goal unit | 0 XP; nothing in the stream |
| Team XP 2,350 | 1 + floor(2,350/1,000) | level 3, 350 into the level, next threshold 3,000 |
| 41 awards in ISO week 2026-W44 | 41 > 40 | `INFLATION_ALERT` reported; values unchanged |

## 7. SQL Server objects

| Object | Use |
| --- | --- |
| `focus.GoalUnit` (`GateBasis`, `EffectiveGateDate`, `BehindFactorDisplay`, `RecognitionValueDisplay`) | Frozen basis per unit (written at acceptance; immutable) |
| `focus.RecognitionEvent` | Append-only stream; `UX_RecognitionEvent_Dedupe (ScopeKey, DedupeKey)`; positive values except `correction_applied` |
| `focus.BadgeAward` | Append-only; revocations append (`Revoked = 1`) |
| `focus.vTeamXp` | Team sums (levels computed in Python) |

Both tables are append-only (generated triggers reject UPDATE/DELETE). The evaluator role inserts; the app reader and the
Gridiron worker select. The database also enforces: one row per dedupe key (`UX_RecognitionEvent_Dedupe`,
`UX_BadgeAward_Dedupe`); an award reversed at most once (`IX_RecognitionEvent_ReversedOnce`, filtered unique on
`SupersedesRecognitionEventId`); a badge revision superseded at most once (`IX_BadgeAward_SupersededOnce`); negative values
only on `correction_applied` (`CK_RecognitionEvent_Positive`); a revocation is a later revision that names what it revokes
(`CK_BadgeAward_Revocation`). The repository's two lookups, both served by `IX_RecognitionEvent_Base`:

```sql
-- next revision of a base key (1 when none)
SELECT ISNULL(MAX(Revision), 0) + 1 FROM focus.RecognitionEvent WHERE ScopeKey = @scope AND BaseKey = @base;
-- awards of a unit not yet reversed
SELECT r.RecognitionEventId, r.DedupeKey, r.ValueDisplay, r.Payload
FROM focus.RecognitionEvent r
WHERE r.ScopeKey = @scope AND r.BaseKey IN (CONCAT('completion:', @unit), CONCAT('gate:', @unit))
  AND NOT EXISTS (SELECT 1 FROM focus.RecognitionEvent c WHERE c.SupersedesRecognitionEventId = r.RecognitionEventId);
```

The exact value of a reversal is read from the original event's payload (exact fraction), never from `ValueDisplay`.

## 8. Failure behavior and reason codes

`GATE_UNAVAILABLE` (no gate date in the same run: no bonus, flagged), `UNSUPPORTED_GATE_BASIS`, `AWARD_DUPLICATE`
(dedupe hit: no-op), `AWARD_EVIDENCE_MISSING` (no verified earning unit: no award), `PERSONAL_RECOGNITION_DISABLED`,
`INFLATION_ALERT` (reported), `GATE_NOT_FROZEN_FOR_AMENDMENT` (base only), `STREAK_DEFERRED_UNKNOWN` (SteadyShift waits
for an unknown evaluation), `MONTH_NOT_CLOSED` (MonthlyChampion waits), `RECOGNITION_POLICY_INVALID` (a value key that is
not a non-negative exact decimal: recognition is skipped and reported; scores are untouched). A recognition failure never
blocks an evaluation; it is retried on the next evaluate step.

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
| `test_stream_is_derived_from_revision_differences` | Revision 2 adds one EARNED unit and drops another → one award and one exact reversing correction; revision 2 replayed → nothing | A62 |
| `test_amendment_unit_earns_base_without_gate_bonus` | Amendment unit 120 minutes completed → 24 XP, `GATE_NOT_FROZEN_FOR_AMENDMENT`, no `gate_recovery` | A62 |
| `test_zero_value_events_carry_no_xp` | GIVEN `dependency_unlocked`, `commitment_kept`, `excusal_decided`, `badge_earned` events and `xp.zero_value_events` listing them THEN each carries 0 XP; removing one from the list without a value key fails policy load | A62 (D-33) |
| `test_unlock_requires_last_missing_mandatory_predecessor` | Release completes while another hard predecessor of J is open → J not unlocked; later the other completes → that completion unlocks J | A63 |
| `test_firebreak_needs_an_earned_planned_release` | Off-plan release unlocking 3 jobs → no Firebreak; planned EARNED release unlocking 3 → one award listing the jobs | A63 |
| `test_steady_shift_run_rules` | 90, neutral, 92, 95 → award on the 95 shift; 90, unknown, 91 → deferred until known; 90, 89.9, 95 → broken | A63 |
| `test_monthly_champion_waits_and_breaks_ties` | Open team-shift in the month → `MONTH_NOT_CLOSED`; equal pooled Cp → lowest team id wins; a later revision changes the winner → revoke + award | A63 |
| `test_valuation_date_is_site_local` | `AcceptedAtUtc` 2026-10-27T03:10Z → valuation date 2026-10-26 (America/New_York) | A61 |
| `test_recognition_sql_dedupe_and_append_only` | On SQL Server 2022: the same dedupe key twice → one row; UPDATE/DELETE refused by the generated triggers; a negative value outside `correction_applied` refused by `CK_RecognitionEvent_Positive` | A62 |
| `test_recognition_failure_never_blocks_evaluation` | Make the recognition writer fail → the evaluation revision and its row are stored; the next step writes the stream | A63 |

## 10. Lessons from the first build

- The first simulation had no gate points, streams, XP, badges or levels (SCR A13); runs made before the fix could not
  derive them. Recognition must be computed by the same production rules in every path, including the simulator.
- Badge awards carried no earning unit ids or policy (SCR B20): every award now names its units, evidence and policy.
- The twin did not show behind-station value or date basis (SCR B19): expose the frozen basis everywhere it is shown.
- D-16 (kept): planned OOS work keeps its frozen XP — the OOS charge lives once, in O; off-plan output never earns XP.
- **L-56:** the Gridiron prototype rated individuals from work evidence and averaged player ratings; anything built on
  this stream must stay team-level and pool sums, never averages (stage 24).
- **L-28 / L-40:** every stored value must carry its policy id, and recognition figures recorded before a rule change are
  stale — re-derive and re-record, never patch numbers.
- **L-37:** the badge thresholds and the inflation alert are demonstration values set on synthetic data; say so on every
  surface until pilot data sets them.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_points.py tests/unit/test_progression.py tests/integration/test_recognition.py
python -m focus.cli recognition --scope DEMO --week 2026-W44
SQLCMD=... FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh     # disposable SQL Server 2022: dedupe + append-only
```

Pass when A61–A63 are observed with expected and observed values in `evidence/23/REPORT.md`, the stream is byte-identical
on re-run, and SQL and fixture repositories agree. Set stage 23 to `fixture_verified`.

## 12. Do not

- Do not recompute or increase an award after publication; do not age completed work.
- Do not give XP for off-plan output or charge OOS a second time in XP.
- Do not edit or delete an award; append a correction.
- Do not let XP, badges or levels touch eligibility, crews, schedules or scores; do not imply certification.
- Do not award to individuals without an approved personal policy.
- Do not add the `capacity_recovered` event. It is proposal SP-B2 (`docs/reference/15_SCORING_POLICY_DECISION.md` §6.2,
  open decision OD-21b) and lives only in the scoring lab until the owner approves; on approval, apply that section's
  adoption steps (b1: a zero-value stream event; b2: valued, an explicit exception to `xp.offplan_earns = false`).

## 13. Hand-off to the next stage

Stage 24 (Gridiron) may read `focus.RecognitionEvent`, `focus.BadgeAward` and `focus.vTeamXp` as supplementary,
receipted evidence for team cards — read-only, never as a score, and never recomputing any value. Stages 26–27 render the
recognition and progression panels from the stored stream.
