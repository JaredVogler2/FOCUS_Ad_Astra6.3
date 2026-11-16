# Prompt 21 — Observations: actuals, plan of record, disruptions and excusals

> Stage 21 of 31 · **Needs:** 19 (accepted plans, frozen goals), 20 (pipeline, workers) — and the facts built in 06–13 ·
> **Produces:** the eight observation feeds and their receipts, the append-only application history, the plan of
> record per shift, unit facts, off-plan facts, sequence violations, automatic attribution, reviewed excusals ·
> **Requirement IDs:** C30, C38, C39, C50, C51, C53, C69 · **Acceptance cases:** A26, A54, A55, A56, A82, A83, A99, A128
> (amendment tiers)

## 1. Why this stage matters

A team's score (stage 22) is only as honest as the record of what happened after the plan was published. This stage
builds that record: which planned jobs were verified complete in which shift, which work was done off plan, which jobs
were started out of sequence, and which misses were caused by something outside the team's control and excused by an
independent reviewer. Three things must hold everywhere:

1. **Only verified completion earns.** A reported completion, a terminal status, a cancellation or a job vanishing from
   the census never earns credit.
2. **Missing evidence is unknown, never zero.** An uncertified empty feed is not "no excuses"; it withholds the official
   result.
3. **History is immutable.** Corrections append. A sequence violation is never erased by a later predecessor
   completion. An original goal (B0) never shrinks.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/08_SCORING_AND_PERFORMANCE.md` §2–§8 and §10 | The normative rules this stage implements (plan of record, lifecycle, credit windows, unit statuses, amendments, claims and decisions, OOS, coverage) |
| `docs/reference/09_DATA_SOURCES.md`, section *Observation feeds* | The producer contract of every feed column |
| `docs/sql/02_landing_supplemental_feeds.md` | The `focus_stage` landing tables (`LifecycleEvent`, `ActualInterval`, `DefectEvidence`, `GoalAmendment`, `DisruptionClaim`, `ExcusalDecision`, `AttendanceEvidence`, `HoldingEvidence`) and `focus_stage.ProducerReceipt` |
| `docs/sql/11_focus_observations.md` and `sql/programmability/05_observations.sql` | The application history tables and the procedures you call |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` — D-26, D-27, OD-15, OD-17, DEC-06, DEC-07, DEC-24, DEC-25, DEC-26 and lessons L-02, L-05, L-30–L-32 | Owner decisions, open questions, first-build defects |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — A26, A54–A56, A82, A83, A99 | The cases you must observe |

## 3. Inputs you can rely on

- **Accepted EXECUTABLE plans** with acceptance instants (`focus.PublishedPlan`), **frozen goals and earning units**
  (`focus.FrozenGoal`, `focus.GoalUnit`) and the plan read model (stage 19).
- **The admitted graph** of the plan's snapshot (stage 11): typed hard edges FS/SS/FF/SF, RELEASE nodes, rework links.
- **Person transport ids** from the workforce stage (07): `PersonKey(native_id, namespace)` → `PER-<sha256>`; job ids
  `JobKey(site, program, line, SOI, …)` → `JOB-…`; phase ids `<job id>.<PHASE_KIND>.<PHASE_ORDINAL>` → `PHS-…`.
- **Certification bundles** per job phase (stage 08) and **planned crews** per assignment (stage 19 read model).
- **Shift windows and authorized overtime windows** from the calendar authority (stage 10).
- **The policy registry** (stage 01) with `observations.*`, `lifecycle.*`, `disruption.*` keys (values in
  `docs/reference/03_POLICY_REGISTRY.md`).
- **The worker/pipeline framework** (stage 20) with roles, leases and the outbox.

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/contracts/events.py` | Frozen dataclasses: `LifecycleEvent`, `ActualIntervalFact`, `DefectEvidenceFact`, `AttendanceEvidenceFact`, `HoldingEvidenceFact`, `GoalAmendmentFact`, `DisruptionClaim`, `ExcusalDecision`, `SequenceViolation`, `UnitFact`, `OffplanFact`, `OosFact`, `FeedReceipt`, `QuarantineRow`, `ObservationRunReceipt`. All instants aware UTC; all spm exact `Fraction`. |
| `focus/performance/actuals.py` | `FeedSpec`, `FEEDS` (the eight feeds in processing order), `FixtureObservationReader`, `SqlObservationReader`, one `normalize_<feed>()` per feed, `collect_observations()`, `coverage_reasons()`, `amendment_from_row()`. |
| `focus/performance/lifecycle.py` | `GoalRegistry` (`plan_of_record`, `goal_of_record`, `later_goal_ids`), `phase_lifecycle()`, `select_goal()`, `credit_completions()`, `unit_facts()`, `offplan_facts()`, `derive_sequence_violations()`, `oos_for()`, `derive_disappearances()`. |
| `focus/performance/disruption.py` | `TAXONOMY`, `NOMINALLY_EXCUSABLE`, `taxonomy_errors()`, `admit_claim()`, `admit_decision()`, `effective_claims()`, `effective_decisions()`, `approved_units()`, `explained_units()`, `auto_attribute()`, `culpable_blockers()`. |
| `focus/performance/amendments.py` | `assess_addition()` (the one readiness + crew-feasibility rule shared by the Team Lead proposal list and the command), `amend_goal()`. |
| `focus/data/sql_observations.py` | The SQL repository: calls `focus.usp_AppendEvents`, `usp_AppendActualIntervals`, `usp_AppendDefectEvidence`, `usp_AppendSequenceViolations`, `usp_RecordAmendment`, `usp_RecordClaim`, `usp_RecordExcusalDecision`, `usp_RecordObservationRun`; reads `vObservationCoverage`, `vClaimReviewQueue`. The fixture repository implements the identical protocol under `fixtures/runtime/<scenario>/observations/`. |
| `fixtures/inputs/manufacturing_demo/observations/<feed>.json` | All eight feeds with `dataset`, `schema_version: 1`, `columns` (exactly the `FEEDS` order), `rows`, `receipt` — covering every case in §9. |
| CLI | `python -m focus.cli collect-observations --scope K --as-of T [--mode fixture|live]`; `python -m focus.cli review-queue --scope K`; `python -m focus.cli plan-of-record --scope K --team T --shift-id S`. Each prints a schema-versioned JSON receipt and exits non-zero on error. |
| Commands (service layer; HTTP in stage 26) | `submit_claim`, `decide_excusal`, `propose_amendment` / `amend_goal`, `report_observation` — each with idempotency key, expected version (claims/decisions: the goal's decision count; amendments: the goal's amendment count) and server-derived authority stored under `_server`. |
| Pipeline step | `collect_observations` (role `evaluator`), scheduled after each shift's credit deadline (site-time defaults 15:35, 00:05, 07:05). |

## 5. Rules

**Plan of record (C50)**

1. MUST select each team-shift's plan of record as the last EXECUTABLE plan covering the shift's production day that was
   **finalized** (head moved; `focus.PlanHeadHistory.FinalizedAtUtc`) **at or before** the shift start; if none, the
   first finalized plan covering the day stands in and the team-shift records `PlanFinalizedAfterShiftStart = 1`. Later
   plans are proposals for that shift. A plan that was accepted but never finalized (publication failed or was
   abandoned) is never a plan of record, even though its goals were frozen. (C50)
2. MUST treat a team-shift whose plan of record froze no units for the team as B0 = 0, and a day with no accepted plan as
   `NO_OBLIGATION_PLAN` (neutral; verified work listed as `no_plan`). (C50)

**Lifecycle and credit (C51)**

3. MUST credit only verified `COMPLETED` (whole phase) and verified `PROGRESS` (listed segment units). MUST NOT credit
   `REPORTED_COMPLETION`, `TERMINAL_STATUS`, `CANCELLED`, `DETABBED` or `DISAPPEARED`. (C51)
4. MUST credit a verified completion to exactly one goal: the goal whose shift window contains it, else the goal whose
   authorized overtime window contains it (ties: earliest window start, then goal id). MUST NOT credit early. (C51)
5. MUST mark a unit `DONE_BEFORE_SHIFT` (reason `VERIFIED_COMPLETE_BEFORE_SHIFT_START`) when its phase has a verified
   `COMPLETED` effective before the shift start; it counts in E and is never earned twice. A segment verified early by
   `PROGRESS` earns nothing in the later goal and ends `MISSED`. (C51)
6. MUST derive unit statuses in precedence `EARNED` → `DONE_BEFORE_SHIFT` → `UNKNOWN` → `PENDING` → `MISSED`, and mark a
   missed unit that no claim names `NO_REASON_ON_RECORD` — information only. (C51, C53)
7. MUST classify verified completions outside every credit window as off-plan output of the team-shift whose window
   contains them, with reasons `LATE_FOR_GOAL:<goal>`, `NOT_IN_ANY_GOAL_OF_RECORD`, `STANDARD_EFFORT_UNKNOWN`,
   `TEAM_UNKNOWN`, `OUT_OF_SEQUENCE_BY_CHOICE`, `OOS_CLASSIFICATION_UNKNOWN`. Earning, relief and off-plan sets are
   disjoint. (C51)
8. MUST apply cancellation after verified completion per `lifecycle.cancel_after_verified_completion` and reopen per
   `lifecycle.reopen_after_completion`; terminal status or disappearance without verified completion makes the unit
   `UNKNOWN`. Frozen units are never deleted. (C51)

**Sequence violations (C38, C39)**

9. MUST record a `SequenceViolation` for every actual start before a hard FS/SS predecessor is satisfied and every finish
   before a hard FF predecessor finished, using the plan's admitted graph, keeping the effective time and every incomplete
   prerequisite (AND releases expanded to their incomplete leaves). (C38)
10. MUST classify from facts recorded before the start: `DIRECTED`, `STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR`,
    `FINISHED_WITH_KNOWN_INCOMPLETE_PREDECESSOR`, `RELIED_ON_RECORDED_COMPLETION`, else unclassified (discretionary
    unknown). (C39)
11. MUST keep violations forever; a later predecessor completion never erases one; a voided trigger interval stops the
    charge (`TRIGGER_EVIDENCE_VOIDED`) but keeps the record. A violation MUST NOT legalize continuation — readiness stays
    graph-governed. (C38)

**Disruptions and excusals (C30)**

12. MUST accept exactly the eight causes and treat exactly five as nominally excusable; MUST refuse a policy that changes
    either list (`POLICY_TAXONOMY_MISMATCH`). (C30)
13. MUST treat claims as evidence and relief only as the union of units approved by effective APPROVED decisions whose
    claims are still SUBMITTED, limited to units still missed at the cutoff and capped at their frozen spm. (C30)
14. MUST require evidence on submitted claims of every cause except SAME_TEAM_PREDECESSOR and DURATION_OVERRUN, which need
    notes ≥ `disruption.notes_min_chars` (10). CROSS_TEAM_PREDECESSOR must name another team; SAME_TEAM_PREDECESSOR cannot;
    a REWORK_INJECTION origin team needs cited defect-origin evidence. (C30)
15. MUST allow decisions only by the server-granted `excusal_decider` role, never on a claim the decider reported; MUST
    decide PLAN_CHURN on its own track; MUST record approvals outside the five as exceptions with a substantive reason;
    MUST append appeals (a decision superseded at most once). (C30)
16. MUST NOT excuse a duration overrun automatically (`disruption.overrun_auto_excuse = NEVER`; no 3× allowance). (C30)
17. MUST make automatic attribution produce claims only (SUBMITTED or PROPOSED per §6.6), never decisions or relief, using
    only evidence observed after the plan's source cutoff, and passing blame through RELEASE nodes (`culpable_blockers`).
    Defect origin comes only from explicit defect evidence — never from DAG direction or the executing team. (C30)

**Amendments**

18. MUST accept an amendment only during its shift (refuse `SHIFT_NOT_STARTED`, `SHIFT_ENDED`, `PLAN_NOT_OF_RECORD`;
    the feed quarantines the same), one whole phase, not `ALREADY_IN_GOAL` or `ALREADY_AMENDED`; it raises B and never
    touches B0 or original unit ids. An amendment unit carries dependency tier `PLAN` with reason `AMENDMENT` (its
    successors were not planned around it; `docs/reference/15_SCORING_POLICY_DECISION.md` §5.1; test
    `test_amendment_units_are_plan`, A128). (C50)

**Feeds, receipts, coverage (C69)**

19. MUST read all eight feeds at one as-of, a row being visible when `OBSERVED_AT_UTC` ≤ as-of — and MUST quarantine a
    row whose `OBSERVED_AT_UTC` is missing or malformed on **every** feed (the first build admitted such rows at every
    as-of on three feeds). (C69)
20. MUST give each feed a receipt status from its producer receipt: `ROWS` or `CERTIFIED_EMPTY` (complete) are usable;
    `EMPTY_UNCERTIFIED`, `FAILED`, `NOT_PROBED` are not. MUST cap watermarks at the as-of. (C69)
21. MUST withhold an official evaluation (unknown) when any required feed is unusable or its watermark is behind the
    team-shift's credit deadline: `COVERAGE_<FEED>_<STATUS>` / `COVERAGE_<FEED>_BEHIND`; `OBSERVATIONS_NOT_COLLECTED`
    with no run. Optional feeds never withhold. (C69)
22. MUST make every write idempotent (replay = duplicate; new content under the same key/revision = quarantine
    `REVISION_CONTENT_CONFLICT`, first ingestion stands) and move the observation head LAST by optimistic version,
    forward in as-of time only. (C69)

## 6. Algorithms and data flow

### 6.1 One collection run (`collect_observations`)

```text
as_of = max(now, latest collected observation)          # knowledge time; in fixture replay, the replay point
receipts = read producer receipts (focus_stage.ProducerReceipt) for the eight feeds
for feed in FEEDS (order: lifecycle_events, actual_intervals, defect_evidence, attendance_evidence,
                   holding_evidence, goal_amendments, disruption_claims, excusal_decisions):
    rows = reader.read(feed, as_of)                     # OBSERVED_AT_UTC <= as_of; malformed -> visible, then quarantined
    status = receipt_status(receipts[feed], rows, as_of)
    facts, quarantine = normalize(feed, rows)           # never default a value; stable codes
    append(facts)                                       # usp_Append* / usp_Record*; duplicates counted; conflicts quarantined
derive: sequence violations -> disappearances -> automatic claims (usp_AppendSequenceViolations, usp_RecordClaim)
usp_RecordObservationRun(run, receipts for all 8 feeds, quarantine, expected head version)   # head LAST
emit outbox event observations.collected
```

Processing order matters: a claim may name a unit added by an amendment in the same run; a decision may review a claim
from the same run; automatic claims are created after decisions, so a decision can cite an automatic claim only from an
earlier collection.

### 6.2 Normalization contract (every feed)

- **Keys never change:** no trim, no case-fold. Job id from `JobKey(site, program, LINE_NUMBER, SOI)`; phase id
  `<job id>.<PHASE_KIND>.<PHASE_ORDINAL>`; person id from `PersonKey(PERSON_KEY, namespace)` with the workforce stage's
  native ids. A key that does not resolve is stored but credits nothing (log it as a data-quality finding).
- **Types:** text = JSON string (required text not blank); integers = JSON numbers (`LINE_NUMBER`, `PHASE_ORDINAL` and
  work-reference numbers must be JSON numbers, not text); booleans true/false or Y/N/TRUE/FALSE/1/0 text (JSON numbers
  1/0 rejected); dates ISO; timestamps RFC 3339 with an explicit offset (`NAIVE_DATETIME` otherwise); JSON lists may be
  arrays or text holding one; work references `{line, soi, kind, ordinal[, segment]}` exactly.
- **Clocks:** recorded ≤ observed (`OBSERVED_BEFORE_RECORDED`); effective ≤ recorded for physical kinds
  (`EFFECTIVE_AFTER_RECORDED`); ingested = the run's as-of.
- **Record ids:** `EVT-`/`AIV-` digest (scope, feed, key, revision) for revisioned feeds; key only for the others.
- **Evidence references:** only their SHA-256 is kept inside the record; an absent optional reference is recorded as a
  gap, never invented.

### 6.3 Feed contracts (producer columns, in `FEEDS` order)

| Feed | Columns |
| --- | --- |
| `lifecycle_events` | `SOURCE_EVENT_KEY`, `SOURCE_SEQUENCE`, `SOURCE_REVISION`, `LINE_NUMBER`, `SOI`, `PHASE_KIND`, `PHASE_ORDINAL`, `SEGMENTS`, `KIND`, `PERSON_KEY`, `EFFECTIVE_AT_UTC`, `RECORDED_AT_UTC`, `OBSERVED_AT_UTC`, `VERIFIED`, `VERIFIED_BY`, `DIRECTIVE_REF`, `SUPERSEDES_EVENT_KEY`, `EVIDENCE_REF`, `DETAIL` |
| `actual_intervals` | `SOURCE_EVENT_KEY`, `SOURCE_REVISION`, `LINE_NUMBER`, `SOI`, `PHASE_KIND`, `PHASE_ORDINAL`, `PERSON_KEY`, `START_UTC`, `END_UTC`, `IS_VOIDED`, `OBSERVED_AT_UTC`, `EVIDENCE_REF` |
| `defect_evidence` | `SOURCE_EVENT_KEY`, `LINE_NUMBER`, `SOI`, `ROOT_SOI`, `REWORK_CLASS` (NC/PU/CI), `DEFECT_ORIGIN_TEAM`, `EVIDENCE_REF`, `OBSERVED_AT_UTC` |
| `attendance_evidence` | `SOURCE_EVENT_KEY`, `PERSON_KEY`, `SHIFT_DATE`, `SHIFT_NUMBER`, `PRESENT`, `REASON`, `RECORDED_AT_UTC`, `OBSERVED_AT_UTC`, `EVIDENCE_REF` |
| `holding_evidence` | `SOURCE_EVENT_KEY`, `PERSON_KEY`, `CERT_CODE`, `EVENT` (REVOKED/REINSTATED), `EFFECTIVE_AT_UTC`, `OBSERVED_AT_UTC`, `EVIDENCE_REF` |
| `goal_amendments` | `AMENDMENT_KEY`, `TEAM`, `SHIFT_DATE`, `SHIFT_NUMBER`, `WORK_REF`, `STANDARD_PERSON_MINUTES`, `EFFORT_BASIS`, `FEASIBILITY_REF`, `AUTHORITY`, `DECISION_AT_UTC`, `REASON`, `OBSERVED_AT_UTC` |
| `disruption_claims` | `CLAIM_KEY`, `TEAM`, `SHIFT_DATE`, `SHIFT_NUMBER`, `WORK_REFS`, `CAUSE`, `ORIGIN_TEAM`, `EXECUTING_TEAM`, `EVIDENCE_REFS`, `NOTES`, `STATUS` (SUBMITTED/WITHDRAWN), `REPORTED_BY`, `REPORTED_AT_UTC`, `OBSERVED_AT_UTC`, `SUPERSEDES_CLAIM_KEY` |
| `excusal_decisions` | `DECISION_KEY`, `TEAM`, `SHIFT_DATE`, `SHIFT_NUMBER`, `CLAIM_KEYS`, `APPROVED_WORK_REFS`, `DECISION`, `AUTHORITY`, `AUTHORITY_ROLE`, `DECISION_AT_UTC`, `REASON`, `REVIEW_TRACK`, `SUPERSEDES_DECISION_KEY`, `OBSERVED_AT_UTC` |

Required feeds: `lifecycle_events`, `actual_intervals`, `goal_amendments`, `disruption_claims`, `excusal_decisions`.

### 6.4 Plan of record and goal registry

```python
class GoalRegistry:
    def plan_of_record(self, team: str, shift: ShiftKey) -> PlanOfRecord | None:
        # finalized EXECUTABLE plans only (focus.PlanHeadHistory, Purpose = 'EXECUTABLE'), in finalize order
        plans = [p for p in self.finalized_executable if p.covers(shift.production_day)]
        before = [p for p in plans if p.finalized_at_utc <= shift.start_utc]
        if before:   return PlanOfRecord(before[-1], stand_in=False)
        if plans:    return PlanOfRecord(plans[0], stand_in=True)
        return None
```

The registry is built from finalized plans' frozen goals (`focus.PlanHeadHistory` joined to `focus.FrozenGoal` and the
read model), never by decoding plan payloads in the web process.

### 6.5 Per-phase lifecycle, credit and unit facts

```python
lifecycle = phase_lifecycle(events_for_phase, policy)   # ordered; VOIDED/CORRECTION applied; REOPENED revokes
for completion in lifecycle.verified_completions:        # COMPLETED (whole phase) or PROGRESS (segments)
    goal = select_goal(completion.effective_at, goal_windows_for(team_of_phase))
    if goal and goal.planned(completion.units) and not goal.window.start > completion.effective_at:
        credit(goal, completion.units)                   # each unit once
    else:
        offplan(team_shift_containing(completion.effective_at), completion)
for unit in goal.units:
    status = EARNED if credited(unit, goal) else \
             DONE_BEFORE_SHIFT if lifecycle.completed_at and lifecycle.completed_at < goal.window.start else \
             UNKNOWN if lifecycle.disposition_unknown else \
             PENDING if as_of < goal.credit_deadline else MISSED
```

### 6.6 Automatic attribution (claims only)

| Trigger (after the goal's credit window closes) | Claim | Status |
| --- | --- | --- |
| Planned crew member's latest attendance for the shift `PRESENT = false`, observed after the plan's source cutoff | CAPACITY_SHORTAGE (`ATTENDANCE:<ref>`) | SUBMITTED |
| Cert in the work's bundle REVOKED before the unit's planned end, observed after the cutoff, no REINSTATED between revocation and planned start | SKILL_SHORTAGE (`HOLDING:<ref>`) | SUBMITTED |
| Missed unit blocked by an incomplete predecessor: walk `culpable_blockers` through RELEASE nodes to the late prerequisite | LATE_PART (part milestone) / CROSS_TEAM_PREDECESSOR (other team) | SUBMITTED |
| Blocker is the same team's own work | SAME_TEAM_PREDECESSOR | PROPOSED |
| Rework job worked in the team-shift outside B0 (amendment or off-plan) | REWORK_INJECTION with the defect evidence's origin team | SUBMITTED with evidence, else PROPOSED |
| Actual burn above the phase's frozen standard | DURATION_OVERRUN for the goal's other missed units | PROPOSED |
| Cancelled/detabbed planned unit with no completion | PLAN_CHURN | SUBMITTED |

A correction of the evidence (e.g. a later attendance record) appends a WITHDRAWN revision of the automatic claim. DEC-24
option (b) — evidence-only PLAN_CHURN claims for frozen units a late plan moved out of the shift — is built **switched off**
behind `FOCUS_AUTO_PLAN_CHURN=false`.

### 6.7 Decisions and relief

```python
def approved_units(goal, decisions, claims, unit_facts):
    effective = [d for d in decisions if d.decision == "APPROVED" and not superseded(d)]
    live = {u for d in effective for u in d.approved_units if claim_of(d, u).effective_status == "SUBMITTED"}
    return {u for u in live if unit_facts[u].status == "MISSED"}       # union; earned units never relief
```

## 7. SQL Server objects

| Object | Use |
| --- | --- |
| `focus_stage.LifecycleEvent`, `ActualInterval`, `DefectEvidence`, `AttendanceEvidence`, `HoldingEvidence`, `GoalAmendment`, `DisruptionClaim`, `ExcusalDecision` | Producer landing tables (read only by the evaluator role) |
| `focus_stage.ProducerReceipt` | One receipt row per feed: `Complete`, `CertifiedEmpty`, `CoveredThroughUtc` |
| `focus.Event`, `ActualInterval`, `DefectEvidence`, `SequenceViolation` | Append-only history via `usp_AppendEvents`, `usp_AppendActualIntervals`, `usp_AppendDefectEvidence`, `usp_AppendSequenceViolations` (base64 payload transport, SHA-256 re-check, conflicts returned for quarantine) |
| `focus.GoalAmendment` | `usp_RecordAmendment` (shift-window rule, zero-minute goal for B0 = 0) |
| `focus.DisruptionClaim`, `ClaimUnit` | `usp_RecordClaim` (units must belong to the goal; notes/evidence/origin CHECKs) |
| `focus.ExcusalDecision`, `DecisionClaim`, `DecisionUnit` | `usp_RecordExcusalDecision` (self-review, effective claims, PLAN_CHURN track, units only from reviewed claims, exception flag, supersede once) |
| `focus.ObservationRun`, `ObservationFeedReceipt`, `ObservationQuarantine`, `ObservationHead` | `usp_RecordObservationRun` (all 8 receipts, quarantine, head LAST) |
| `focus.vObservationCoverage`, `focus.vClaimReviewQueue` | Context endpoint and the reviewer's queue |

The evaluator role needs SELECT on the `focus_stage` observation tables and `ProducerReceipt` and EXECUTE on the
procedures above (`sql/programmability/90_roles_and_grants.sql`). Never write these tables with ad-hoc SQL.

## 8. Failure behavior and reason codes

- **Quarantine codes** (row not admitted, retried next collection): `FIELD_REQUIRED`, `TYPE_MISMATCH`, `OUT_OF_RANGE`,
  `EMPTY_KEY`, `BAD_DATE`, `BAD_DATETIME`, `NAIVE_DATETIME`, `BAD_JSON`, `BAD_PHASE_KIND`, `BAD_ORDINAL`, `BAD_SHIFT`,
  `REVISION_CONTENT_CONFLICT`, `DERIVED_ONLY`, `BAD_EVENT_KIND`, `BAD_SEGMENTS`, `SEGMENTS_REQUIRED`,
  `SEGMENTS_UNEXPECTED`, `PHASE_REQUIRED`, `REPORTED_NOT_VERIFIED`, `VERIFIER_REQUIRED`, `DIRECTIVE_UNEXPECTED`,
  `SUPERSEDES_REQUIRED`, `SUPERSEDES_UNEXPECTED`, `OBSERVED_BEFORE_RECORDED`, `EFFECTIVE_AFTER_RECORDED`,
  `EMPTY_INTERVAL`, `BAD_REWORK_CLASS`, `BAD_HOLDING_EVENT`, `ATTENDANCE_EVIDENCE_REQUIRED`, `HOLDING_EVIDENCE_REQUIRED`,
  `FEASIBILITY_REQUIRED`, `ALREADY_IN_GOAL`, `ALREADY_AMENDED`, `GOAL_NOT_FOUND`, `SHIFT_NOT_STARTED`, `SHIFT_ENDED`,
  `NOTES_REQUIRED`, `EVIDENCE_REQUIRED`, `ORIGIN_TEAM_UNEVIDENCED`, `UNIT_NOT_IN_GOAL`, `UNIT_ALREADY_EARNED`,
  `SUPERSEDED_CLAIM_NOT_FOUND`, `BAD_CLAIM_STATUS`, `CLAIMS_ACROSS_GOALS`, `SELF_REVIEW`, `AUTHORITY_NOT_REVIEWER`,
  `REASON_REQUIRED`, `PLAN_CHURN_SEPARATE_REVIEW`, `DECISION_ALREADY_SUPERSEDED`, `POLICY_TAXONOMY_MISMATCH`,
  `VIOLATION_REDERIVATION_DIFFERS`.
- **Feed statuses / reasons:** `FEED_MISSING`, `FEED_INVALID`, `SCHEMA_DRIFT`, `RECEIPT_INVALID`, `RECEIPT_INCOMPLETE`,
  `NOT_INSTALLED`, `QUERY_MISSING`.
- **Commands** additionally refuse `STALE_VERSION`, `PLAN_NOT_OF_RECORD`, `IDEMPOTENCY_CONFLICT`, `FORBIDDEN`,
  `OUT_OF_SCOPE` (an out-of-scope job/phase gets the same 404 as a missing one).
- **Storage errors** from the procedures (51500–51549) are defects in the caller (sha mismatch, broken invariants), not
  data events: fail the step, keep the previous head, and report.

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_plan_of_record_per_shift_with_late_finalize` | Plans finalized 05:55, 14:40, 22:50 → S1 judged on 05:55, S2 on 05:55 (14:40 proposal), S3 on 22:50; a plan accepted 05:58 but finalized 06:02 is not S1's plan of record; an accepted plan never finalized is ignored; a day whose only plan was finalized after S1 started uses it as stand-in with the flag set | A82 |
| `test_credit_window_shift_then_overtime_never_early` | Completion in the shift → credited; in authorized OT → credited; verified whole-phase completion before the start → `DONE_BEFORE_SHIFT` in E; segment verified early by PROGRESS → `MISSED` | A83 |
| `test_job_finished_in_overtime_held_by_next_plan_credits_next_shift` | Shift k's OT completion of work shift k+1 also holds → credited to k+1; k's unit `COMPLETION_CREDITED_ELSEWHERE_OR_LATE` | A83 (DEC-25 today's rule) |
| `test_reported_completion_is_a_claim_never_credit` | `REPORTED_COMPLETION` (and an API report) → no credit; `VERIFIED` true on it → quarantined `REPORTED_NOT_VERIFIED` | A56 |
| `test_cancel_before_completion_earns_nothing_and_stays_in_b0` | CANCELLED before completion → unit stays in B0, reason `WITHDRAWN_WORK_STAYS_IN_B0`; after verified completion → policy decides | A56 |
| `test_terminal_status_and_disappearance_are_unknown` | TERMINAL_STATUS / job vanishes from census, no verified completion → unit UNKNOWN, evaluation unknown, unit not deleted | A56 |
| `test_reopen_revokes_and_late_void_appends` | Completed then REOPENED → credit revoked until reverified; a late VOIDED appends and the next evaluation is a new revision | A56 |
| `test_in_progress_successor_keeps_incomplete_predecessor_and_oos_survives` | B started while hard FS predecessor A incomplete → violation recorded at B's start; A completes later → violation still present; continuation readiness unchanged by any payment | A26 |
| `test_oos_classification_uses_only_facts_known_at_start` | Directive present → DIRECTED; predecessor known incomplete → discretionary; predecessor recorded complete then voided → RELIED_ON_RECORDED_COMPLETION; no classification evidence → unknown | A26 |
| `test_all_eight_causes_duplicate_claims_union_relief` | Two claims and two approvals naming the same unit → relief counts the unit once, capped at its spm; five excusable exact | A54 |
| `test_review_authority_self_review_and_appeals` | Claimant decides → `SELF_REVIEW`; wrong role → `AUTHORITY_NOT_REVIEWER`; appeal supersedes once; second supersede refused | A54 |
| `test_taxonomy_is_exact_and_policy_cannot_redefine_it` | A policy adding a ninth cause or a sixth excusable → `POLICY_TAXONOMY_MISMATCH`, every claim quarantined | A54 |
| `test_notes_and_evidence_rules` | SAME_TEAM_PREDECESSOR with 9-char notes → refused; LATE_PART with no evidence → `EVIDENCE_REQUIRED`; CROSS_TEAM naming own team → refused | A54 |
| `test_defect_origin_explicit_never_from_dag_or_executor` | Rework executed by team X with defect evidence naming team Y and a reversed DAG → origin Y; without evidence → PROPOSED, no origin | A55 |
| `test_no_automatic_overrun_excuse_below_or_above_3x` | Burn 2.9× and 3.1× the standard → DURATION_OVERRUN PROPOSED only; no relief without a decision | A55 |
| `test_call_off_after_cutoff_is_capacity_evidence` | Call-off observed after the plan's source cutoff → SUBMITTED CAPACITY_SHORTAGE citing `ATTENDANCE:`; observed before → ignored; later correction → WITHDRAWN revision | A54 |
| `test_revocation_then_reinstatement_window` | REVOKED before planned end, REINSTATED before planned start → no claim; reinstated after start → claim | A54 |
| `test_blame_walks_through_release_nodes` | Successor waits on a RELEASE fed by another team's late phase → CROSS_TEAM_PREDECESSOR names that team, never "?" | A54 |
| `test_amendment_waits_for_its_shift_and_never_mutates_b0` | Amendment before start → `SHIFT_NOT_STARTED`; after end → `SHIFT_ENDED`; during → B grows, B0 and unit ids unchanged; feed row with decision outside window quarantined | A82 |
| `test_feed_statuses_and_coverage` | Each required feed in ROWS / CERTIFIED_EMPTY / EMPTY_UNCERTIFIED / FAILED / NOT_PROBED, and a watermark behind the credit deadline → only ROWS/CERTIFIED_EMPTY with a current watermark count; others give `COVERAGE_<FEED>_<STATUS>` / `_BEHIND`; optional feeds never withhold | A99 |
| `test_missing_observed_at_is_quarantined_on_every_feed` | A row with no `OBSERVED_AT_UTC` on each of the eight feeds → quarantined, never admitted at every as-of | A99 |
| `test_collection_is_idempotent_and_head_moves_last` | Run twice at the same as-of → identical receipts, no new rows; crash before `usp_RecordObservationRun` → rerun completes, head moves once; earlier as-of → refused | A99 |
| `test_sql_and_fixture_repositories_are_equivalent` | The same fixture collection through both repositories (SQL on a disposable SQL Server 2022) → identical facts, receipts and quarantine | A99 |

Every test asserts source-derived expected values, never the implementation's own helper output.

## 10. Lessons from the first build

- **L-02 (D-26):** freezing all three shifts from the first plan of the day charged plan-following teams twice
  (7,070 spm counted off-plan, 765 spm of misses the plan itself moved). Per-shift plans of record fixed it.
- **Blame through RELEASE nodes (SCR A8):** links run through RELEASE nodes that never get assignments; without walking
  through them every successor looked blocked and all 19 cross-team claims in a 6-aircraft run blamed team "?" and were
  approved. Test it.
- **Completion credited twice (SCR A9):** progress written back only when a whole job finished credited completions
  again in later shifts. One unit is credited once, ever.
- **Write-back clock (SCR A17):** work-progress rows stamped after the next cutoff were dropped by the next admission and
  blocked every in-progress job for a shift. Stamp facts at the load instant of the data they belong to.
- **OOS used only the first blocker and FS edges and charged only at finish (SCR A12):** detect against every unfinished
  hard predecessor by edge type, store at the actual start, charge once by choice, cite directives for DIRECTED.
- **Reinstatement erased the revocation window (SCR B4):** closed revocation windows are kept and checked.
- **Reported observations without scope checks (SCR B8):** a mechanic could report on another team's job. Scope before
  fetch; out-of-scope = 404.
- **Feeds the first build could not certify (DEC-07, OD-15):** live zero-row reads were always `EMPTY_UNCERTIFIED` and
  the receipt table allowed only six feeds; the producer role could insert but not advance its watermark. This rebuild
  has one receipt row per feed (eight observation feeds) in `focus_stage.ProducerReceipt` with UPDATE granted to the
  producer.
- **Live observe-and-evaluate raised `LIVE_OBSERVATIONS_UNAVAILABLE` (DEC-06):** build the live path from day one:
  `collect_observations(as_of = now)` with the SQL reader, then evaluation (stage 22).
- **`OBSERVED_AT_UTC` visibility weakness:** three feeds never re-parsed the column, so a malformed row was admitted at
  every as-of. Rule 19 closes it.
- **UTF-16 payloads:** the first build's procedures converted JSON `nvarchar` to `varbinary`, producing UTF-16 bytes that
  no longer matched the canonical UTF-8 hashes. Pass bytes, or base64 inside JSON, and re-hash in SQL.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_lifecycle.py tests/unit/test_disruption.py tests/unit/test_amendments.py \
    tests/integration/test_observations.py tests/integration/test_lifecycle_excusals.py
python -m focus.cli collect-observations --scope DEMO --as-of 2026-10-26T20:00:00Z --mode fixture
python -m focus.cli review-queue --scope DEMO
SQLCMD=... FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh      # disposable SQL Server 2022
python -m pytest -q tests/integration/test_observations_sql.py        # same scenario through the SQL repository
```

Pass when: every test above is green; the fixture collection reports all eight feeds with the expected statuses and
quarantine rows; a second collection at the same as-of changes nothing; the SQL and fixture repositories produce identical
facts. Save `evidence/21/REPORT.md` (commands, receipts, case results A26, A54–A56, A82, A83, A99 with expected and
observed values, gaps) and set stage 21 to `fixture_verified` in `docs/execution/STATUS.json`. Live remains
`blocked_live` until producers exist for the eight feeds (OD-15) and reviewers are mapped (OD-17) — say so precisely.

## 12. Do not

- Do not credit a reported completion, a terminal status, a cancellation, a detab or a disappearance.
- Do not credit early, credit a unit twice, or let a later plan rewrite a shift's plan of record.
- Do not treat an empty or failed feed as "no excuses" or "no completions".
- Do not grant relief from a claim, an automatic attribution, or a DAG direction; do not excuse an overrun automatically.
- Do not let anyone decide their own claim; do not mix PLAN_CHURN with other causes in one decision.
- Do not delete or edit a history row, a frozen unit or a sequence violation; corrections append.
- Do not compute a score here — stage 22 owns the one formula.
- Do not add `QUALITY_OR_SAFETY_STOP`, `TOOL_OR_EQUIPMENT_DOWN` or the safety-claim hold. They are proposal SP-B1
  (`docs/reference/15_SCORING_POLICY_DECISION.md` §6.1, open decision OD-21a). Until the owner approves, the taxonomy is
  exactly the eight causes; on approval, apply that section's adoption steps as one change set at a period boundary.
- Do not read raw personal details into logs; claims and decisions carry subjects, never names in public artifacts.

## 13. Hand-off to the next stage

Stage 22 receives, per team-shift whose credit window has closed: the plan of record (and stand-in flag), the goal and
its units with statuses and reasons (`EARNED`, `DONE_BEFORE_SHIFT`, `UNKNOWN`, `PENDING`, `MISSED`,
`NO_REASON_ON_RECORD`), approved relief, amendment units, off-plan facts with reasons, OOS facts with classification and
affected planned spm, the coverage reasons from the latest observation run, and pending-claim counts — all through
functions of `focus/performance/lifecycle.py`, `disruption.py` and `actuals.py`, never through SQL scoring.
