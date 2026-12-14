# 08 — Scoring and performance: how a team's shift is judged

> **December 14, 2026 update.** [A-93 through A-96](../../focus-app/docs/execution/DECISIONS.md) supersede the v1 demonstration weights, deduction basis and review process. The [current demonstration](../../focus-app/docs/execution/PERFORMANCE_GRADING.md) uses 60/40 and automatic relief. Historical studies retain their original policies.

> **Original v1 specification.** Stages 21 (observations and excusals), 22 (canonical score, rollups, job records), 23
> (recognition) and every surface that shows a score implement exactly this page. **The score is computed in one
> place — `focus/performance/score.py` — and nowhere else**: not in SQL, not in a browser, not in Gridiron, not in a
> report script inside `focus/`. Where the first build's manual (S14: 70/30, `H = Cp/(Cp+U)`) or its older reports
> disagree with this page, this page wins: it carries the owner's decisions D-25, D-26 and D-27.

## 1. The owner's requirements, in the owner's words

| Date | Decision | Words |
| --- | --- | --- |
| 2026-11-02 | D-26 | The scheduler runs before every shift, three times a day, as a global optimization through delivery. "A planned job in shift 1 which isn't done in shift 1 is not adhered to. At the end of shift 1, a new scheduler runs to set shift 2 plan. That job should appear or may not appear in shift 2 plan due to constraints." |
| 2026-11-02 | Adherence | "Adherence should be counted if the same job is worked as what's in the plan. We do not need to judge against when it was started and/or completed vs plan." |
| 2026-11-02 | Off-plan work | "I don't want work done that wasn't on plan to be worth zero. They should not count toward adherence however." |
| 2026-11-02 | D-25 | Performance over any period, by team, superintendent and business unit, with the jobs behind each score kept; per-job evidence kept 90 days. |
| 2026-11-10 | D-27 | "The teams should get credit because they burned energy getting the work done, but it shouldn't be as rewarded as working the right jobs. If they aren't rewarded they would rather sit stagnant than work ahead, and that isn't acceptable." Example: "If there are 10 jobs scheduled and they do 8 of them and 4 others not on plan, they should get full credit for the [8] then some credit for the 4. They may lose points for the 2 scheduled they missed." Rate confirmed: **80%**. |

## 2. Vocabulary

| Term | Meaning |
| --- | --- |
| Team-shift | One production team on one shift. **A score is only ever for a team-shift (or a pooled group of them), never for a person.** |
| Shift id | `<site>:<shift start date>:S<n>`, e.g. `DEMO:2026-10-26:S1`. Shift 3 is labeled by its 23:00 start date. |
| Shift window | `[shift start, shift end)` as UTC instants built from the site calendar (S1 06:00–14:30, S2 14:30–23:00, S3 23:00–06:00 America/New_York; wall lengths 510/510/420 min). |
| Authorized overtime window | `[shift end, credit deadline)`, at most 60 minutes, only when overtime is authorized. It overlaps the next shift's first hour. |
| Credit deadline | End of the authorized overtime window, or the shift end when no overtime is authorized. |
| Plan of record | The finalized EXECUTABLE plan a team-shift is judged against (§3). |
| Goal (frozen goal) | The team-shift's obligation in its plan of record: a set of **earning units**, frozen at acceptance (`focus.FrozenGoal`, `focus.GoalUnit`). Never shrinks. |
| Earning unit | One planned phase (or one explicit time segment of a split phase) with its frozen **standard person-minutes** (spm). Partial credit exists only through explicit segment units, never from clock burn. |
| spm | Standard person-minutes — the only scoring unit. Today's basis is `duration.standard_effort_basis = ELAPSED_TIMES_CREW` (scheduled elapsed × crew; a schedule estimate, not an engineered labor standard). A 3-person crew on 100 elapsed minutes is one unit of 300 spm, never three units. |
| B0 | Σ spm of the goal's original units. |
| B | B0 + Σ spm of approved, feasible emergency additions made during the shift (§6). |
| E | Excused spm: units relieved by an approved excusal decision and still missed at the cutoff, **plus** units `DONE_BEFORE_SHIFT`. |
| D | Expected = B − E. |
| Cp | Verified planned completion: spm of goal units credited by verified completion in the shift window or its authorized overtime window, each unit once. |
| U | Verified off-plan output: spm of verified completions that fall in no goal's credit window, counted for the team-shift whose window contains them. |
| Uc | Credited off-plan output (D-27): U minus off-plan work started out of sequence by choice. |
| O | Out-of-sequence charge: `score.oos_rate` (0.10) × planned spm of units with a discretionary sequence violation, once per unit. |

## 3. Which plan a shift is judged against (D-26)

```
plans = finalized EXECUTABLE plans (focus.PlanHeadHistory, Purpose = 'EXECUTABLE') whose goals cover the shift's
        production day, in finalize order
before = [p for p in plans if p.finalized_at_utc <= shift.start]
plan_of_record = before[-1] if before else (plans[0] if plans else None)
stand_in = (not before) and bool(plans)         # stored as TeamShiftPerformance.PlanFinalizedAfterShiftStart
```

- Plans accepted later than the plan of record are **proposals** for that shift. Their new work counts only through an
  approved, feasible amendment (B grows; B0 never changes).
- A team-shift whose plan of record froze no units for the team has B0 = 0 (neutral unless amendments add work).
- No accepted plan covers the day → `NO_OBLIGATION_PLAN`; the team-shift is neutral (no score) and its verified work is
  recorded as `no_plan` in the job record.
- Why: before D-26 the first plan of a day froze all three shifts, so shifts 2 and 3 were judged against the morning
  plan while the floor worked newer ones. Measured on the same simulated floor: plan-following work counted off-plan fell
  from 2,335 spm to 0; units missed because a predecessor was unfinished fell from 16,800 to 635 spm; mean team-shift
  score 98.6 → 99.8.
- **Late acceptance matters.** A plan accepted after its shift starts is only a proposal for that shift. With 30% of
  shift-2/3 plans accepted late, the p95 unexcused shortfall doubled (6% → 13%) and cross-team relief rose 25–28×.
  Acceptance timing is therefore part of the 20-minute pre-shift window (D-28), and the stale-plan share is reported.

**Example (A82).** Plans accepted 05:55, 14:40 and 22:50 on one day (S1 06:00, S2 14:30, S3 23:00): S1 → 05:55;
S2 → 05:55 (14:40 is a proposal for S2); S3 → 22:50.

## 4. What counts as done — lifecycle rules

Facts come from the `lifecycle_events` feed (landing `focus_stage.LifecycleEvent`, history `focus.Event`), replayed in
effective-time order (ties: source sequence, then revision).

| Kind | Effect |
| --- | --- |
| `STARTED` | Actual start (used for sequence checks). |
| `PROGRESS` | **Verified** completion of the segment units listed in `SEGMENTS`. Unverified PROGRESS earns nothing. |
| `COMPLETED` | **Verified** physical completion of the whole phase; credits that phase's units in exactly one goal. |
| `REPORTED_COMPLETION` | Always a claim (`Verified = 0`), **never credit** — including reports made through `POST /api/v1/reported-observations`. |
| `CANCELLED`, `DETABBED` | Before completion: earn nothing; the unit stays in B0 (`WITHDRAWN_WORK_STAYS_IN_B0`). After verified completion: policy `lifecycle.cancel_after_verified_completion` (fixture `PRIOR_VERIFIED_COMPLETION_EARNS`). |
| `TERMINAL_STATUS` | Without verified completion the disposition is **UNKNOWN** → the evaluation is unknown; the unit is never deleted. |
| `REOPENED` | Revokes credit until verified again (`lifecycle.reopen_after_completion = REOPEN_REVOKES_UNTIL_REVERIFIED`). |
| `VOIDED`, `CORRECTION` | Revise the fact named in `SUPERSEDES_EVENT_KEY`. |
| `SEQUENCE_VIOLATION`, `OOS_DISCRETIONARY` | Source-asserted facts used as evidence for §8. |
| `DISAPPEARED` | Derived by FOCUS when planned work's job leaves the admitted census; a feed may not send it. Disposition UNKNOWN. |

Facts are append-only: a replay is a counted duplicate; new content under the same key and revision is
`REVISION_CONTENT_CONFLICT` and the first ingestion stands; corrections come only as a higher revision or a VOIDED /
CORRECTION fact. Four clocks are kept: effective ≤ recorded ≤ observed ≤ ingested. As-known replays filter by the
ingestion time (the collection's as-of).

## 5. Credit windows and unit statuses

**Which goal a verified completion credits** (`lifecycle.select_goal`):

1. the goal whose **shift window** contains the completion instant;
2. otherwise the goal whose **authorized overtime window** contains it (ties: earliest window start, then goal id);
3. **never early**: a completion before a goal's shift starts earns nothing in that goal. It credits the goal whose
   window contains it if that goal planned the work; otherwise it is off-plan output there. The later goal holds its unit
   as `DONE_BEFORE_SHIFT`.

Earning, relief and off-plan sets are disjoint; a unit is never credited twice. Because shift windows come before
overtime windows, a job finished in shift k's overtime that shift k+1's plan also holds is credited to k+1 (DEC-25 is
open on whether to change this).

**Unit statuses** (precedence order, `lifecycle.unit_facts`):

| Status | When | Counts in |
| --- | --- | --- |
| `EARNED` | A verified completion or verified segment credited to this goal | Cp |
| `DONE_BEFORE_SHIFT` | The phase has a verified `COMPLETED` effective before the shift started (reason `VERIFIED_COMPLETE_BEFORE_SHIFT_START`). Whole-phase only: a segment verified early by PROGRESS earns nothing here and ends `MISSED`. | E |
| `UNKNOWN` | Disposition unknown (terminal status or disappearance without verified completion) | evaluation UNKNOWN |
| `PENDING` | The credit window is still open at the as-of | evaluation UNKNOWN (`WINDOW_OPEN`) |
| `MISSED` | None of the above after the credit deadline | E only if an approved decision relieves it |

Unit reasons: `VERIFIED_COMPLETE_BEFORE_SHIFT_START`, `COMPLETION_CREDITED_ELSEWHERE_OR_LATE`,
`WITHDRAWN_WORK_STAYS_IN_B0`, `NO_REASON_ON_RECORD` (a missed unit with no approved relief that no claim names —
**information only; it changes no score**).

**Off-plan reasons** (`lifecycle._offplan`): `LATE_FOR_GOAL:<goal>` (completed after the credit deadline of a goal that
planned it; spm = its not-yet-credited units), `NOT_IN_ANY_GOAL_OF_RECORD` (includes work pulled ahead of a later shift's
plan), `STANDARD_EFFORT_UNKNOWN` (no sourced standard → U unknown), `TEAM_UNKNOWN`, `OUT_OF_SEQUENCE_BY_CHOICE`
(discretionary violation → no Uc credit), `OOS_CLASSIFICATION_UNKNOWN` (credit unknown).

**The cutoff gap.** The next plan is cut 15–20 minutes before the shift ends. Work finished after the cut counts once,
in its own shift; the next goal holds it as `DONE_BEFORE_SHIFT`. Measured: 0.8–4.7% of goal minutes at 10 aircraft,
0.4% at 50.

## 6. Amendments (approved emergency additions)

- Accepted **only during the shift**, once its plan of record is fixed: the command refuses `SHIFT_NOT_STARTED` before
  the start, `SHIFT_ENDED` at or after the end, and `PLAN_NOT_OF_RECORD`; the `goal_amendments` feed applies the same
  window rule to `DECISION_AT_UTC` (quarantine). The Team Lead view lists no addition before the shift starts.
- One whole phase per amendment (no segment), not already an original unit (`ALREADY_IN_GOAL`) or already added
  (`ALREADY_AMENDED`). Bases: `ASSIGNED_IN_ACCEPTED_PLAN` (dispatched in an accepted plan) or `QUALIFIED_POOL_HEADROOM`
  (qualified spare capacity after planned duties), both checked by the one readiness and crew-feasibility rule
  `amendments.assess_addition`; feed rows are producer-asserted (`FEED`) and need a non-empty `FEASIBILITY_REF`.
- An amendment raises B by its spm; the added unit can earn like a planned unit; B0 and original unit ids never change.
  An amendment is never relief. A B0 = 0 team-shift still receives additions (a zero-minute goal row is created).
- **Open (DEC-26):** an approved addition raises what is expected, so a team that is behind can score lower for an
  approved extra job than for the same job unapproved (expected 2,100, done 1,800, one 300-spm job: approved 87.5,
  unapproved and credited 97.1). Until the owner decides, additions stay obligations.

## 7. Disruptions, claims and reviewed excusals

**Taxonomy — exactly eight causes, five nominally excusable** (user requirement; a policy that changes the lists is
refused, `POLICY_TAXONOMY_MISMATCH`):

| Cause | Nominally excusable | Evidence on a submitted claim | Notes |
| --- | --- | --- | --- |
| `LATE_PART` | yes | required | |
| `CROSS_TEAM_PREDECESSOR` | yes | required; must name another team as origin | |
| `SAME_TEAM_PREDECESSOR` | no | — | ≥ 10 characters |
| `CAPACITY_SHORTAGE` | yes | required | |
| `SKILL_SHORTAGE` | yes | required | |
| `DURATION_OVERRUN` | no | — | ≥ 10 characters; **never** excused automatically (no 3× allowance) |
| `REWORK_INJECTION` | yes | required; origin team only from cited defect-origin evidence | |
| `PLAN_CHURN` | no | required | reviewed on its own track |

**Claims are evidence, never relief.** Relief exists only after a reviewed decision. Pending claims add only the note
`CLAIMS_PENDING_REVIEW: n`.

**Automatic attribution** (after the credit window closes; proposes or submits claims, never decides):

| Evidence | Claim | Status |
| --- | --- | --- |
| A planned crew member's latest attendance record for the shift is `PRESENT = false`, observed **after** the plan's source cutoff | `CAPACITY_SHORTAGE`, cites `ATTENDANCE:<ref>` | SUBMITTED |
| A certificate in the work's bundle `REVOKED` before the unit's planned end, observed after the cutoff, not reinstated before the planned start | `SKILL_SHORTAGE`, cites `HOLDING:<ref>` | SUBMITTED |
| A blocking predecessor, walked through RELEASE nodes to its own late prerequisite (`culpable_blockers`) | `LATE_PART` / `CROSS_TEAM_PREDECESSOR` | SUBMITTED |
| The blocker is the same team's own work | `SAME_TEAM_PREDECESSOR` | PROPOSED (a person must add notes) |
| A rework job worked in the team-shift outside B0 with defect-origin evidence | `REWORK_INJECTION` with that origin | SUBMITTED (PROPOSED without evidence) |
| Burn above a phase's frozen standard | `DURATION_OVERRUN` | PROPOSED |
| Cancelled/detabbed planned work with no completion | `PLAN_CHURN` | SUBMITTED |

Evidence the plan already knew (observed at or before the plan's source cutoff) is ignored. Blame passing through
RELEASE nodes is mandatory: the first build's links ran through RELEASE nodes that never got assignments, so successors
looked blocked and all 19 cross-team claims in a 6-aircraft run blamed team "?" and were approved.

**Decisions.**

- Only an authority holding the server-granted role `excusal_decider` (policy `disruption.reviewer_roles`) may decide,
  never on a claim they reported (`SELF_REVIEW`; `disruption.self_review_allowed = false`). Live mapping of reviewer
  identities is OD-17.
- PLAN_CHURN claims are decided on their own track, never mixed with other causes (`PLAN_CHURN_SEPARATE_REVIEW`).
- APPROVED relieves at least one unit, all named by the reviewed claims and not earned (`UNIT_ALREADY_EARNED`);
  REJECTED and PENDING relieve none. Approving a cause outside the five is a recorded **exception** with a substantive
  reason (≥ 10 characters); a REJECTED decision also needs ≥ 10 characters.
- Appeals append a superseding decision; a decision is superseded at most once; history stays.
- **Relief = the union** of units approved by effective APPROVED decisions whose reviewed claims are still SUBMITTED,
  limited to units still missed at the cutoff, capped at their frozen spm. Duplicate and overlapping claims and approvals
  never multiply relief.
- Why relief needs an independent reviewer: relief shrinks the denominator. 1,800 planned, 1,400 relieved, 400 done
  scores 100.0. That is right only when relief is independent — hence the reviewer role, the self-review ban, and the
  rule that the grade is always shown beside its components.

## 8. Out-of-sequence facts and the charge

- **Detection:** an actual start (STARTED, the earliest actual interval start, or implied by completion) before a hard
  FS/SS predecessor is satisfied in the admitted graph, or a finish before a hard FF predecessor finished, is a
  `SequenceViolation`. The record keeps the effective time and the incomplete prerequisites (AND releases expanded to
  their incomplete leaves). It is **permanent**: later predecessor completion never erases it.
- **Classification** uses only facts recorded before the start: `DIRECTED` (explicit directive; not discretionary),
  `STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR` / `FINISHED_WITH_KNOWN_INCOMPLETE_PREDECESSOR` (discretionary),
  `RELIED_ON_RECORDED_COMPLETION` (a later void/reopen exposed the gap; not discretionary), else unclassified
  (`IsDiscretionary` NULL → the affected charge or credit is unknown).
- **Charge:** a discretionary violation on **planned** work is charged once per unit to the goal `select_goal` picks for
  its effective time: `O = score.oos_rate × affected planned spm` (0.10). Cp is unchanged. A violation on **off-plan**
  work earns that work no credit (it is excluded from Uc) and draws **no second numeric charge**. An out-of-sequence start
  made before the shift that planned the work charges no goal (that work is off-plan where it happened). XP and economics
  never subtract O again. A voided trigger interval stops the charge (`TRIGGER_EVIDENCE_VOIDED`) but keeps the record.
- **Separation:** readiness and dispatch stay graph-governed; an OOS record or payment never legalizes unsafe
  continuation.

## 9. The formula (D-27)

```python
def formula(B, E, Cp, Uc, O, policy):            # all exact Fractions, standard person-minutes
    D = B - E
    if D <= 0:
        return NEUTRAL                            # no score, no grade
    A = min(1, (Cp + Uc) / D)                     # output attainment: planned done + credited extra
    H = min(1, Cp / D)                            # plan adherence: planned jobs done; no timing test
    base = 100 * (wA * A + wH * H)                # wA = score.attainment_weight = 0.80, wH = score.adherence_weight = 0.20
    final = min(100, max(0, base - 100 * O / D))  # once-only OOS charge as a share of expected
    score = round_half_up(final, 1)               # exact half-away-from-zero on the rational, ONCE, at the very end
    grade = first band with score >= threshold else "F"   # demo bands A 90, B 80, C 70, D 60
```

- **Equivalent form:** `100 × (Cp + wA × min(Uc, D − Cp)) / D − 100·O/D`. Below the cap a planned minute earns `100/D`
  points and a credited extra minute `80/D`. Without extra work the base is `100·Cp/D` for any weights.
- **Consequences the owner chose:** extra work never lowers a score; a team is never better off idle than working
  ahead; the last 20% comes only from planned jobs; a missed planned job costs points on its own unless excused; one
  shift's score stops at 100 and extra minutes beyond it count when shifts are pooled.
- **Rounding:** `round_half_up` exactly: 89.95 → 90.0; 89.94 → 89.9. Bands apply to the displayed one-decimal value:
  90.0 → A, 89.9 → B, 80.0 → B, 70.0 → C, 60.0 → D, 59.9 → F.
- **Policy validity** (`score_policy_errors`): weights non-negative and sum to 1; `oos_rate` in [0, 1]; bands strictly
  descending; `policy_status` ∈ {DEMONSTRATION, OFFICIAL}; OFFICIAL without `score.policy_approval_ref` →
  `SCORE_POLICY_UNAPPROVED`; otherwise `SCORE_POLICY_INVALID`. An invalid policy makes the result unknown.

**Status and score** (`status_and_score`) — never a zero for missing data:

| Condition | Status | Score |
| --- | --- | --- |
| Any reason (coverage gap, UNKNOWN unit, open window, unknown U/Uc/O, invalid policy, member evaluated before D-27 → `OFFPLAN_CREDIT_UNKNOWN`) | `unknown` | none |
| B = 0 → `NO_PLAN: no frozen obligation`; or D ≤ 0 → `ALL_EXCUSED` (relief or done-before-shift covers every obligation) | `neutral` | none |
| Otherwise, policy OFFICIAL with approval receipt | `official` | formula |
| Otherwise | `demonstration` | formula |

Components are never redistributed to invent a score. Status reasons used: `NO_OBLIGATION_PLAN`, `NO_PLAN`,
`ALL_EXCUSED`, `WINDOW_OPEN`, `UNKNOWN_DISPOSITION`, `OFFPLAN_EFFORT_UNKNOWN`, `OFFPLAN_OOS_CLASSIFICATION_UNKNOWN`,
`OOS_CLASSIFICATION_UNKNOWN`, `OFFPLAN_CREDIT_UNKNOWN`, `COVERAGE_<FEED>_<STATUS>`, `COVERAGE_<FEED>_BEHIND`,
`OBSERVATIONS_NOT_COLLECTED`, `SCORE_POLICY_UNAPPROVED`, `SCORE_POLICY_INVALID`, notes `CLAIMS_PENDING_REVIEW: n`.

## 10. Coverage: when a result is withheld

Eight observation feeds land in `focus_stage` and are collected together at one as-of:

| Feed | Landing table | Required for an evaluation |
| --- | --- | --- |
| `lifecycle_events` | `focus_stage.LifecycleEvent` | yes |
| `actual_intervals` | `focus_stage.ActualInterval` | yes |
| `goal_amendments` | `focus_stage.GoalAmendment` | yes — a certified-empty receipt when there are none (a missing feed cannot be told apart from "no amendments") |
| `disruption_claims` | `focus_stage.DisruptionClaim` | yes |
| `excusal_decisions` | `focus_stage.ExcusalDecision` | yes |
| `defect_evidence` | `focus_stage.DefectEvidence` | no (optional evidence) |
| `attendance_evidence` | `focus_stage.AttendanceEvidence` | no |
| `holding_evidence` | `focus_stage.HoldingEvidence` | no |

Each feed's completeness comes from its producer receipt (`focus_stage.ProducerReceipt`: `Feed`, `Complete`,
`CertifiedEmpty`, `CoveredThroughUtc`, …). Feed statuses: `ROWS` and `CERTIFIED_EMPTY` (complete receipt) are usable;
`EMPTY_UNCERTIFIED`, `FAILED`, `NOT_PROBED` are not. **An empty table without a receipt is unknown, never "zero
excuses".** Every required feed must be usable **and** its watermark (capped at the as-of — a receipt never covers the
future) must reach the team-shift's credit deadline; otherwise the evaluation is unknown with `COVERAGE_<FEED>_<STATUS>`
or `COVERAGE_<FEED>_BEHIND`. With no collection at all: `OBSERVATIONS_NOT_COLLECTED`. Optional feeds never withhold an
evaluation. A collection older than `observations.max_feed_age_hours` (24) is labeled STALE in `/api/v1/context` (the
label does not change evaluations).

## 11. Any group, any period (D-25)

- **One light row per team-shift** (`focus.TeamShiftPerformance`, ~200 bytes) carries the current revision's exact
  components (B0, B, E, D, Cp, U, Uc, O in `ComponentsPayload`), status, policy hash, plan of record, and the
  **superintendent the team reported to at the shift start** (the one most members name in the source run's org chart;
  a split is flagged; fixed at first write — corrections change numbers, never attribution; no superintendent →
  `UNASSIGNED`).
- **Levels:** team, superintendent, business unit. **Periods:** shift, day, ISO week, rolling 30 days, month, quarter,
  year, custom (≤ 400 days).
- **Pooling:** sum the exact components of every team-shift in the group and period, then apply the formula **once**
  (`score.pooled` / `score.aggregate`). A team counts in proportion to its planned work. D400/Cp200 + D100/Cp100 = **60**,
  never the 75 average. Extra minutes beyond one shift's expected work count in the pooled period.
- **Strict official result with a labeled partial:** the official period result is unknown while any team-shift in it
  is unscored (`SHIFTS_NOT_SCORED: k of n`); beside it, a partial score of the scored team-shifts is shown with how many
  are missing — **never** as the official number. Members with unknown U/Uc/O make the pooled result unknown
  (`COMPONENT_UNKNOWN`); members under different grading-policy hashes are `MIXED_POLICY` (batch policy changes at
  period boundaries).
- **Team spread** (superintendent and business unit): each team's own score, how many are at or above the target
  (80), the lowest, the highest, the range and the grade counts — so one large team cannot hide the others.
- Grade a team over **five days or more** (a 2% shortfall is found 99.7% of the time over 5 days, 82% in one shift);
  one shift is feedback. No-change bands measured on the synthetic floor: team shift ±3.5 points, team day ±1.9, team
  5 days ±1.0.
- Scope rule: a team is checked against the caller's scope before any read; a superintendent or business unit opens only
  when every team in it is in scope.

## 12. The jobs behind each score (D-25)

`focus.JobOutcome` keeps, permanently and compactly (~107 rows per team-shift at 50 aircraft, < 0.2 GB/year), one row
per planned unit and per unplanned completion of each team-shift evaluation revision: SOI (shared across aircraft),
aircraft line, phase, spm, outcome (`done`, `missed`, `excused`, `open`, `unplanned`, `no_plan`), origin (`planned`,
`added`), out-of-sequence flag, every cause on record (claims proposed or submitted, `DONE_BEFORE_SHIFT`,
`NO_REASON_ON_RECORD`) and the dependency tier frozen at acceptance (reported only). **A record adds up to its score:**
planned minutes = B, done = Cp, excused = E, unplanned = U (`usp_UpsertTeamShiftPerformance` refuses one that does not).
Job descriptions are kept once per SOI (`focus.JobName`). This answers which jobs made a score and which jobs miss,
aircraft after aircraft (`job_patterns`; job-level adherence `done / (done + missed)` in minutes, unknown while any job is
open; excused work is not expected; unplanned work never enters it).

## 13. Revisions, history and retention

- A score is never edited. A correction appends revision n+1 superseding n — and only when the evidence, goal set or
  policy changed (`usp_AppendEvaluation`; identical inputs are a no-op). Every surface reads the current revision
  (`focus.vCurrentEvaluation`); history surfaces read every revision (`focus.vEvaluationHistory`).
- Per-unit evidence (`focus.EvaluationEvidence`, ~58 KB per team-shift) is purged after the owner's **90 days**
  (`performance.evidence_retention_days`, minimum 7) and only once the team-shift's job record carries the current
  evaluation; the evaluation (~1.2 KB), the light row and the job record are kept forever. Surfaces then show
  `DETAILS_EXPIRED`. Recognition and badges keep what they awarded.
- Stored records written before a component existed pool as unknown until re-evaluated (lesson: when D-27 added Uc,
  older rows became `OFFPLAN_CREDIT_UNKNOWN` / `COMPONENT_UNKNOWN`). Every component is stored from day one.

## 14. What the score is, and is not, for

- **Team-level only.** Personal grades are disabled (`score.personal_grades_enabled = false`) unless the owner adopts a
  separate personal policy with its own approval (`PERSONAL_GRADES_DISABLED` / `PERSONAL_GRADES_UNAPPROVED`). Gridiron
  player cards are policy-gated for the same reason (OD-19).
- **DEMONSTRATION until approved.** `score.policy_status = DEMONSTRATION`; an OFFICIAL grade needs the owner's approval
  receipt (`score.policy_approval_ref`, OD-16) — never self-approved. Bands 90/80/70/60 are demonstration values; the
  starting proposal for real bands is tolerances on unexcused shortfall (A ≤ 2%, B ≤ 5%, C ≤ 10%, D ≤ 20% → 98/95/90/80),
  set on pilot data (DEC-23).
- **Not a personnel measure.** No metric here is suitable for personnel decisions. Pilot data (teams dispatched from
  FOCUS's accepted plan) — not shadow data — is needed before any grade counts (DEC-19).
- **Never grade a team or a shift on delivery cost or late days** (correlation of a shift's missed minutes with the
  forecast's late-day change was 0.26; forecasts moved −4.2 to +5.4 late days per shift for other reasons).
- **Never rank teams by throughput, summed job points or output per available hour**: on equal teams they follow head
  count (repeat correlation 0.99, size 1.00) and plan load (0.97), and found a 10%-worse team only 61% of the time in 14
  days.
- **Always show the components** (B0, B, E, D, Cp, U, Uc, O, A, H) beside a grade.

## 15. Test vectors (the rebuild must reproduce all of these exactly)

| # | Inputs (spm) | Expected |
| --- | --- | --- |
| V1 | B 200, Cp 200 | 100.0 |
| V2 | B 200, Cp 100 | **50.0** (65 under the superseded 70/30) |
| V3 | B 200, Cp 100, U = Uc 100 | **90.0** (50 before) |
| V4 | as V3, the missed unit has no claim | 90.0 and `NO_REASON_ON_RECORD` on the unit |
| V5 | B 200, Cp 100, Uc 50 | 70.0 |
| V6 | B 200, Cp 200, Uc 100 | 100.0 (a shift's score stops at 100; the 100 extra spm count when shifts are pooled) |
| V7 | B 200, Cp 0, U 0 | 0.0 (never a free 20 or 30) |
| V8 | B 200, Cp 0, Uc 400 | 80.0 (extra work alone never earns the adherence share) |
| V9 | B 200, E 100, Cp 100 | 100.0, B0 preserved |
| V10 | B 200, E 200, Cp 0 | neutral (no score) |
| V11 | no plan | neutral; missing evidence → unknown |
| V12 | B 200, Cp 200, planned OOS affected 200 | O 20 → 90.0; Cp stays 200 |
| V13 | pooled D 400/Cp 200 + D 100/Cp 100 | **60.0**, not 75.0 |
| V14 | pooled (B 200, Cp 200, Uc 50) + (B 200, Cp 150) | 97.5 (87.5 without the credit) |
| V15 | owner's example: 10 one-hour planned jobs, 8 done + 4 unplanned | **96.0** unexcused; **100.0** with the 2 misses excused; **80.0** without extra work |
| V16 | worked example: B 1,000, E 100 (approved late part), Cp 720, U 80 | 0.8 × 800/900 + 0.2 × 720/900 → **87.1 (B)** |
| V17 | V16 without extra work | 80.0 |
| V18 | V16 with the 80 minutes as planned work (Cp 800) | 88.9 |
| V19 | V16 with one 100-spm planned job started out of sequence by choice | charge 10/900 → **86.0** |
| V20 | 900 expected done + 100 extra | 100.0 (97.0 before D-27) |
| V21 | owner's example (D = 600): 60 credited extra minutes vs 60 planned minutes, below the cap | +8 points vs +10 points |
| V22 | rounding | 89.95 → 90.0 (A); 89.94 → 89.9 (B); 59.9 → F |
| V23 | DEC-26 illustration (expected 2,100, done 1,800, one 300-spm job) | approved addition 87.5; unapproved credited 97.1 |
| V24 | off-plan work started out of sequence by choice | earns no Uc; no second numeric charge |
| V25 | unclassified off-plan violation | evaluation unknown (`OFFPLAN_OOS_CLASSIFICATION_UNKNOWN`) |

## 16. Not built — owner decisions pending (do not build without the owner)

| Id | Question | Default in force |
| --- | --- | --- |
| DEC-20 | Swap watch: unplanned work done in place of planned work. Report "possible swap" minutes (unplanned minutes beside planned work missed with no reason on record); if > ~5% of unplanned minutes and supervisors confirm, the owner decides. | Reported as a diagnostic beside the score (SP-A2, `15` §5.2) and in the calibration tool; changes no score |
| DEC-23 | Grade bands from pilot data (tolerance set with flip rate ≤ 5%; supervisors agree within one grade for ≥ 9 in 10). | 90/80/70/60, DEMONSTRATION |
| DEC-24 | Late-plan protection: (a) status quo; (b) automatic evidence-only `PLAN_CHURN` claims for frozen units a late plan moved out (behind `FOCUS_AUTO_PLAN_CHURN=false`); (c) stale-plan shifts neutral; (d) score against a late plan accepted within N minutes. | Status quo; build (b) switched off |
| DEC-25 | Overtime credit to the crew that completed it (`DONE_IN_PREVIOUS_OVERTIME` relief) — only if > 1% of goal minutes. | Shift window before OT window |
| DEC-26 | Approved additions: count as planned work done without raising expected? | Obligations (raise B) |
| DEC-31 | Weight points by criticality (points = spm × (1 + k × criticality))? Measured effect: 0.05 points mean at k = 1. | Reported only |
| DEC-32 | Which measures beside the score (labor efficiency, work beyond plan, loss by cause and owner). | Score only; hours and loss-by-cause stored on the row, unread |
| DEC-33 | Right-work score: lower credit for work in place of planned work (ρ 0.30 with DEC-26 b, 0.50 without) and dependency tiers MUST/PLAN/FILL (2/1/½). Proposal lives in `tools/right_work_score.py`, outside `focus/`. | 80%, no tiers; tier frozen per unit and reported only |
| OD-16 | OFFICIAL score policy approval; personal-grade policy. | DEMONSTRATION; personal grades disabled |
| OD-21 | Scoring proposals of `15` §6: SP-B1 (safety, quality and tool-down stops excusable; a pending safety claim holds the evaluation unknown), SP-B2 (`capacity_recovered` recognition), SP-B3 (lower credit w_M for extra work matched to a missed MUST unit). | None adopted; the proposals live only in `tools/` and the scoring lab |

The scoring policy decision record (`15_SCORING_POLICY_DECISION.md`) confirms D-27 and records why. It adopts diagnostics
that change no score (R-16: dependency tiers, swap watch, plan executability, guardrail tests) and sends SP-B1 … SP-B3 to
the owner as OD-21. Any change to the score is first measured by the scoring lab (`16_SCORING_LAB_TESTING_GUIDE.md`).

## 17. Rules → module → test

| # | Rule | Module (function) | Tests (acceptance cases) |
| --- | --- | --- | --- |
| 1 | Team-shift only; personal grades disabled | `performance/score.py` (`evaluate_shift`, `personal_grade_refusal`) | A58, `test_personal_grades_stay_disabled_without_their_own_policy` |
| 2 | Plan of record per shift (D-26) | `performance/lifecycle.py` (`GoalRegistry.plan_of_record`) | A82 |
| 3 | Only verified completion earns | `performance/lifecycle.py` (`phase_lifecycle`) | A56 |
| 4 | Credit window: shift, then OT; never early | `performance/lifecycle.py` (`select_goal`) | A83 |
| 5 | `DONE_BEFORE_SHIFT` in E, never earned twice | `lifecycle.unit_facts`; `score.components` | A83 |
| 6 | Claims are evidence; reviewed relief only; 8/5 taxonomy; union relief; no self-review | `performance/disruption.py` (`admit_decision`, `approved_units`, `effective_decisions`, `taxonomy_errors`) | A54 |
| 7 | Automatic attribution proposes only; no 3× overrun excuse; defect origin explicit | `performance/disruption.py` (`auto_attribute`, `culpable_blockers`) | A55 |
| 8 | Amendments only during the shift; B grows, B0 never | `performance/amendments.py` (`assess_addition`, `amend_goal`); `actuals.amendment_from_row` | A58, A82 |
| 9 | Extra work credited at 80% unless OOS by choice | `lifecycle._offplan`; `score.components` | A84, V24, V25 |
| 10 | `NO_REASON_ON_RECORD` is information only | `disruption.explained_units`; `lifecycle.unit_facts` | A84 |
| 11 | Once-only discretionary OOS charge | `lifecycle.derive_sequence_violations`, `oos_for`; `score.components` | A26, A60 |
| 12 | Formula, exact fractions, round once, bands | `score.formula`, `round_half_up`, `grade_for` | A57, A59, A84 |
| 13 | Neutral / unknown never zero | `score.status_and_score`; `actuals.coverage_reasons` | A58, A99 |
| 14 | DEMONSTRATION until the owner's receipt | `score.score_policy_errors`, `status_and_score` | A58 |
| 15 | Append-only revisions | `performance/history.py` (`append`) | A56, A62 |
| 16 | Pool any group/period; partial labeled; spread | `score.pooled`, `score.aggregate`; `performance/rollup.py` (`summarize`, `rollup`, `spread`) | A59, A85 |
| 17 | Job record adds up; evidence 90 days | `rollup.job_rows`; `performance/details.py` | A86 |
| 18 | The simulation uses the same formula | `focus/sim/execute.py` calls `score.formula` / `status_and_score` | A97 |
| 19 | Coverage of the eight feeds | `performance/actuals.py` (`collect_observations`, `coverage_reasons`) | A99 |
| 20 | Dependency tier computed before serialization, frozen in the signed payload, copied to the job record, read by no score (SP-A1) | `valuation/priority.py` (`unit_tiers`); `publication/goals.py`; `rollup.job_rows` | A128 |
| 21 | Swap watch and plan executability are diagnostics beside the score, never ranked (SP-A2, SP-A3) | `performance/diagnostics.py` | A129, A130 |
| 22 | The incentive properties SP-P1 … SP-P11 hold for the formula (SP-A4) | `tests/unit/test_score_properties.py` against `score.py` | A131 |

A guard test fails the build if any module other than `focus/performance/score.py` (and `focus/policy.py`, which loads
the weights) contains `score.attainment_weight`, or if more than one `def formula(` exists under `focus/`.

## 18. SQL objects

| Object | Role |
| --- | --- |
| `focus.FrozenGoal`, `focus.GoalUnit` (S09) | Goals and earning units, frozen at acceptance |
| `focus.ObservationRun`, `ObservationFeedReceipt`, `ObservationQuarantine`, `ObservationHead`, view `vObservationCoverage` (S11) | One collection per as-of, receipts for all eight feeds, quarantine, head |
| `focus.Event`, `ActualInterval`, `DefectEvidence`, `GoalAmendment`, `DisruptionClaim`, `ClaimUnit`, `ExcusalDecision`, `DecisionClaim`, `DecisionUnit`, `SequenceViolation`, view `vClaimReviewQueue` (S11) | Append-only application history |
| `focus.Evaluation`, `EvaluationEvidence`, `EvaluationHead`, views `vCurrentEvaluation`, `vEvaluationHistory` (S12) | Canonical revisions and their evidence |
| `focus.TeamShiftPerformance`, `JobOutcome`, `JobName` (S12) | Light rows and the job record behind any rollup |
| `focus.RecognitionEvent`, `BadgeAward`, view `vTeamXp` (S12) | Supplementary recognition (stage 23) |
| Procedures (`sql/programmability/05_observations.sql`, `06_evaluation.sql`) | `usp_AppendEvents`, `usp_AppendActualIntervals`, `usp_AppendDefectEvidence`, `usp_AppendSequenceViolations`, `usp_RecordAmendment`, `usp_RecordClaim`, `usp_RecordExcusalDecision`, `usp_RecordObservationRun`, `usp_AppendEvaluation`, `usp_UpsertTeamShiftPerformance` |

Invariants the database enforces even if application code is wrong (each refusal is a defect to report, never retried
silently): payload bytes must hash to their declared SHA-256 (51505, 51514, 51519, 51536, 51803, 51804); a claimant never
decides their own claim (51522); approved units come only from the reviewed claims (51526, plus
`FK_DecisionUnit_ClaimUnit`); `PLAN_CHURN` is decided on its own track (51524); an approved non-excusable cause is a
flagged exception (51527); an amendment is recorded only during its shift (51531, 51532); an observation run records
exactly eight receipts and its head only moves forward (51504, 51503); a new GOAL revision carries its team-shift row
(51809) and its job record must add up to B / Cp / E / U (51812); history tables reject UPDATE and DELETE through the
generated lifecycle triggers, and evaluation evidence may be deleted only inside the purge procedure (51821).

Every column is documented in `docs/sql/11_focus_observations.md` and `docs/sql/12_focus_performance.md`.
