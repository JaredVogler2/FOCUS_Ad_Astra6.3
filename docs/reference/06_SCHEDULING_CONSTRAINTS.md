# 06 — Scheduling constraints, their authorities and their proofs

> **Status: normative.** This page lists every constraint the scheduler enforces, where each one's facts come from,
> the single module that owns the rule, the reason codes it raises, the independent validator check that proves it,
> and how it differs between FORECAST and EXECUTABLE plans. Prompts 07–19 implement it; prompt 18's validator proves it.
>
> **Comparator order.** How two *feasible* candidates are ranked is defined only in
> [`05_ECONOMIC_OBJECTIVE.md` §5](05_ECONOMIC_OBJECTIVE.md#5-the-comparator--how-two-candidate-schedules-are-compared)
> (feasibility → commitments → fewer cost-unknown aircraft → exact controllable dollars → travel+wait → overtime, then
> crew changes → phases unplaced for capacity → signature). The first build's `SCHEDULING_CONSTRAINTS.md` put the
> deferred-phase count ahead of dollars; that order is **superseded** (its own tests pinned
> `test_money_outranks_the_deferred_count`). No constraint on this page is ever traded for a better comparator level.

Constraint groups are numbered **G00–G32** (the first build called them C00–C32; they are renumbered here so they
never collide with the requirement IDs C01–C70 of [`13_ACCEPTANCE_CATALOG.md`](13_ACCEPTANCE_CATALOG.md)).

## 1. Capabilities: what each kind of plan may use

Every candidate carries exactly one purpose. The capability rules below apply to every group.

| Capability | Allowed inputs | Never allowed | Validator |
| --- | --- | --- | --- |
| Complete inventory | Every census job, including blocked, quarantined and excluded jobs, each with exactly one disposition and a reason. | Silent exclusion; a fixed line cap; a "top 50". | E_INVENTORY |
| `FORECAST` | Conditional part ETAs at precision-aware floors; virtual MHE/PSC/TST support pools (exactly 10 synthetic people per configured team/shift); inferred nominal availability; scheduled roster. Every such fact is labeled conditional on the assignment. | Claiming a part is received or a named mechanic is present. | E_CAPABILITY, V9 |
| `SCENARIO` | Same as FORECAST, inside an isolated namespace copied from an immutable snapshot, with typed allowlisted changes. | Writing source/plan heads, goals, commitments, actuals or official grades; being staged or published (`PURPOSE_NOT_PUBLISHABLE`). | E_CAPABILITY |
| `EXECUTABLE` | Real named people with admitted roster/attendance availability (`workforce.executable_availability_bases` = ATTENDANCE_CONFIRMED, SCHEDULED_ROSTER), confirmed part releases, known requirements, sourced QA hold locations, confirmed CS date semantics. | Synthetic or virtual people; conditional ETAs; unknown requirement census; inferred nominal capacity. | E_CAPABILITY, V5, V9 |
| Current dispatch | An accepted EXECUTABLE plan rechecked against current certs, attendance, graph, QA, parts, calendar, CS and source freshness (`dispatch.max_source_age_hours`). | Treating a stale accepted plan as executable. | DISPATCH receipt (prompt 19) |

Inferred home team is nominal forecast evidence, never attendance. A conditional ETA is never physical receipt.

## 2. One rule authority per concern (D-02)

The scheduler (seed, redispatch, repair, search, solver import), the validator, the serializer and the UI **consume**
these modules; none of them re-implements a rule with different units.

| Concern | Authority module | Consumed through |
| --- | --- | --- |
| Shift geometry, calendars, no-start cutoff, OT windows, DST | `focus/calendar.py` | `build_shift`, `Shift.next_open/valid_start/advance/cutoff_instant`, `coverage_gaps` |
| Eligibility (certs × person × interval) | `focus/eligibility.py` | `Eligibility.check`, `HoldingIndex`, `qualifies(person, bundle, start, end)` |
| Graph (typed edges, rework injection, part milestones, cycles) | `focus/data/graph.py` | `build_graph`, `release_requirements`, `release_floor` |
| Durations and crew demand | `focus/data/durations.py` (+ `duration_gauge.py`) | `resolve(job, policy, snapshot) -> DurationEstimate \| Unavailable` |
| Duty accounting (overlap, transfers, budgets, activation, tools) | `focus/engine/ledger.py` (+ `travel.py`) | `DutyLedger.plan/commit/remove/transaction` |
| Crew choice | `focus/engine/crew_selection.py` | `choose_crew` |
| Economics | `focus/economics/` | `EconomicsRegistry`, evaluator (see `05_ECONOMIC_OBJECTIVE.md` §13) |
| Commitments | `focus/engine/commitments.py` | `defended_tasks`, `repair_hints`, `observe` |
| Independent validation | `focus/validation/` | `validate(snapshot, policy, plan, kind)` — never imports `focus.engine`; reimplements duty reconstruction in `validation/duty.py` and shares only `focus.calendar.build_shift` |

Integer UTC minutes since the Unix epoch inside the engine (D-04); intervals half-open `[start, end)`; source
timestamps with seconds become "not before" floors by ceiling to the minute. Person-minutes (effort) and elapsed
minutes are different fields and are never multiplied twice.

## 3. The constraint groups

Each group gives: **Rule** · **Inputs** (dataset ids from [`09_DATA_SOURCES.md`](09_DATA_SOURCES.md)) · **Authority** ·
**Reason codes** · **Proof** (validator check) · **FORECAST vs EXECUTABLE** · **Requirements** (C-IDs).

### G00 — Complete WIP and scope
- **Rule.** The fleet is every aircraft line with any non-complete work at the cut (D-32). Every census job — open,
  in-progress, completed anchors, blocked, quarantined, excluded — gets exactly one documented disposition
  (`SCHEDULED, BLOCKED, QUARANTINED, EXCLUDED, VERIFIED_COMPLETE, CONDITIONAL, DEFERRED`). A narrower scope needs an
  explicit source-backed scope receipt. Unsupported statuses are quarantined, never dropped.
- **Inputs.** `master_task_list`, `scope_receipt`. **Authority.** `focus/data/scope.py`, `snapshot_builder.py`.
- **Codes.** `STATUS_UNSUPPORTED`, `SCOPE_RECEIPT_MISSING`, `EXCLUDED_BY_RECEIPT`. **Proof.** E_INVENTORY
  (`INVENTORY_MISSING`, `INVENTORY_DUPLICATE`, `INVENTORY_UNKNOWN_JOB`, `DISPOSITION_CONFLICT`, `DEFERRED_WITHOUT_REASON`).
- **Purpose.** Same census in both; dispositions differ (a job behind an unreceived part is `CONDITIONAL` in FORECAST,
  `BLOCKED` in EXECUTABLE). **Requirements.** C46, (A03, A78).

### G01 — Lossless identity and revisions
- **Rule.** `JobKey(site, program, line, native_id, revision, operation, effectivity)` keeps native text byte-for-byte;
  transport ids are SHA-256 digests (`JOB-…`, `PHS-…`, `PER-…`) mapped reversibly; construction rejects collisions. The
  same SOI on two lines or in two revisions is two jobs. No trim, case-fold or suffix removal as a join rule.
- **Inputs.** All datasets. **Authority.** `focus/domain.py`, `focus/data/scope.py`.
- **Codes.** `IDENTITY_COLLISION`, `REVISION_CONFLICT`. **Proof.** V1 (`IDENTITY_MISMATCH`, `UNKNOWN_PHASE`), E_LINEAGE.
- **Requirements.** C60, (A04, A90).

### G02 — Source cut, freshness and timezone
- **Rule.** One source-run cutoff; each dataset's naive datetimes converted only by its declared timezone policy;
  captures within `admission.max_capture_skew_minutes` (30, fixture_default); per-dataset age limits
  `admission.max_source_age_hours` (18–240 h, fixture_default); no hot query after the snapshot; dispatch rechecks
  current facts.
- **Inputs.** All datasets and capture receipts. **Authority.** `focus/data/acquisition.py`, `sourcetime.py`,
  `freshness.py`, `publication/dispatch.py`.
- **Codes.** `SOURCE_TIMEZONE_POLICY_MISSING`, `SOURCE_STALE`, `SOURCE_CLOCK_UNKNOWN`, `CAPTURE_SKEW`, `SCHEMA_DRIFT`.
- **Proof.** E_LINEAGE (`SNAPSHOT_HASH_MISMATCH`, `SOURCE_RUN_MISMATCH`). **Purpose.** Stale/skewed/unknown-clock data
  fails EXECUTABLE plans; FORECAST may proceed with the gap reported. **Requirements.** C12, C44.

### G03 — Status, completion anchors and remaining work
- **Rule.** Terminal COMPLETE jobs with verified completion are anchors (satisfied, never re-scheduled). IN_PROGRESS
  needs sourced performed/remaining elapsed — never a fictitious full restart, never backdating. PREVIEW/FORECASTED
  are forecast-only where admitted (`scope.status_classes`, open_decision OD-13).
- **Inputs.** `master_task_list`, `work_progress`. **Authority.** `focus/data/scope.py`, `focus/data/graph.py`.
- **Codes.** `REMAINING_WORK_UNKNOWN`, `COMPLETION_UNVERIFIED`, `STATUS_FORECAST_ONLY`. **Proof.** V1
  (`COMPLETE_PHASE_REPLANNED`, `WORK_NOT_CONSERVED`, restart-fiction mutation). **Requirements.** C38.

### G04 — Phase model and conservation
- **Rule.** A job expands into `WORK` segments, `IP_QA` holds, `FINAL_QA`, `OTHER_BUYOFF` branches and one zero-work
  `RELEASE` (AND) milestone; successors depend on RELEASE. Work longer than `duration.max_segment_minutes` (240,
  fixture_default) splits into chained segments whose elapsed and standard effort sum back to the parent. Every segment
  is positive.
- **Inputs.** `flow_budget`, `buyoff_plan`, `inspection_holds`, `inspection_standards`, `work_progress`.
- **Authority.** `focus/data/graph.py`. **Codes.** `SEGMENT_INVALID`, `PARENT_NOT_CONSERVED`, `RELEASE_HAS_CREW`.
- **Proof.** V1. **Requirements.** C10, C11.

### G05 — Exact baseline duration and crew demand
- **Rule.** Duration = `CRITICAL_FLOW_MINUTES` keyed by exact `(LINE_NUMBER, JOB_NUMBER)`. Crew demand =
  `TOTAL_MECHANICS`, the number of mechanics that must be on the job **at once** (owner decision OD-01, 2026-10-31) —
  never PRIMARY alone, never clamped or defaulted to 1. Standard person effort = elapsed × crew.
- **Inputs.** `flow_budget`. **Authority.** `focus/data/durations.py`, `duration_gauge.py`.
- **Codes.** `STANDARD_MISSING`, `STANDARD_INVALID`, `FLOW_CREW_INVALID` (0/null/negative), `FLOW_CONFLICT`,
  `FLOW_SEMANTICS_<value>` (any non-SIMULTANEOUS policy blocks every job). **Proof.** V1 (`ESTIMATE_MISMATCH`),
  V5 (`CREW_SIZE_MISMATCH`, `CREW_DEMAND_UNAVAILABLE`). **Requirements.** C08, C14, (A15).

### G06 — Rework elapsed estimation
- **Rule.** NC/PU/CI durations = P75 (policy `duration.default_statistic`) of comparable verified-complete elapsed-active
  episodes: latest revision per clock event, voids removed, running-MAX interval union (gaps kept, no caps, no drops),
  active elapsed separate from person effort and cycle, minimum sample 30, stale after 365 days, ceiling to the minute
  after the statistic. Group fallback exact `(class, team, model, crew)` → `(class, team)` → `(class)`. Never a flat 60,
  never effort ÷ crew, never `FOCUS_ACTUAL_LABOR` person-effort as elapsed.
- **Inputs.** `rework_classification`, `duration_episodes` (`clock_observations` feed the duration-stats report only).
- **Authority.** `focus/data/durations.py`, `duration_gauge.py`. **Codes.** `DURATION_UNAVAILABLE`,
  `REWORK_CLASS_UNKNOWN` (open IS_REWORK without a class source, OD-08). **Proof.** V1. **Requirements.** C08, C09,
  (A16–A18).

### G07 — Typed hard precedence
- **Rule.** `FINISH <= START` → FS (`pred.end + lag ≤ succ.start`); `START <= START` → SS; `FINISH <= FINISH` → FF
  (`pred.end + lag ≤ succ.end`); `START <= FINISH` → SF. Signed `OFFSET_MINUTES` preserved (negative lag never clamped).
  `IS_HARD = Y` enforced; `N` advisory unless policy makes it mandatory. Manufacturing, rework, parts and QA gates are
  hard regardless of the template flag. Verified-complete anchors satisfy; an unknown or missing predecessor never
  does. Cycles are detected (SCC) and reported; no edge is ever deleted to make a DAG. Template edges are instantiated
  only where job and line effectivity match.
- **Inputs.** `pnet_dag`, `neo_graph_rework`. **Authority.** `focus/data/graph.py`; placement floors in the decoder.
- **Codes.** `PREDECESSOR_UNPLACED`, `PREDECESSOR_CYCLE_OR_UNRESOLVED`, `CYCLE_DETECTED` (quarantine),
  `UNRESOLVED_ENDPOINT`. **Proof.** V2 (`PRECEDENCE_VIOLATION`, `PREDECESSOR_UNRESOLVED`, `UNKNOWN_ENDPOINT`,
  `PRECEDENCE_CYCLE`). **Requirements.** C01, (A25).

### G08 — Concurrency relationships
- **Rule.** `CONCURRENT` / `NON-CONCURRENT` source labels are not self-defining. Admitted policy modes:
  `REQUIRED_OVERLAP` (start with or after the partner and before it ends), `NO_OVERLAP` (start after the partner ends),
  `SAME_START`. Fixture meaning `edges.concurrent_mode = REQUIRED_OVERLAP`, `edges.nonconcurrent_mode = NO_OVERLAP`
  (open_decision OD-07). Live: a hard concurrent/non-concurrent edge without an owner decision quarantines both jobs.
- **Authority.** `focus/data/graph.py`; decoder `_concurrency`. **Codes.** `CONCURRENCY_UNMET`,
  `CONCURRENCY_MODE_UNADMITTED`. **Proof.** V2 (`CONCURRENCY_VIOLATION`). **Requirements.** C01.

### G09 — Rework topology
- **Rule.** For each unfinished NC/PU/CI child linked to a same-line root: inject child final release → unstarted root
  start; keep every downstream release; dedupe identical evidence edges but keep the multiplicity of distinct child
  repairs. A root already started keeps its actual history and gets a continuation/closure hold. Reversed, cyclic or
  unresolved parent linkage quarantines the affected jobs. Defect origin (who caused it) is independent of DAG direction.
- **Inputs.** `neo_graph_rework`, `rework_classification`. **Authority.** `focus/data/graph.py`.
- **Codes.** `REWORK_LINK_CONFLICT`, `REWORK_ROOT_UNRESOLVED`. **Proof.** V2. **Requirements.** C02, (A27, A28).

### G10 — Per-line operating calendar
- **Rule.** One admitted active generation per line (`calendar.generation_selector = SINGLE_ACTIVE_LOAD`), dense
  bounded dates; `WORKING` eligible; `WEEKEND`/`NONWORKING` ineligible; a working Saturday allowed; a weekday holiday
  denied; missing dates, holes and dates outside the bounds blocked — never a weekday fallback, never an automatic
  extension (`optimizer.horizon = CALENDAR_BOUNDS`). S1/S2 need date d working; S3 is allowed when d is working, and on a
  nonworking d only when the same line's d+1 is evidenced working. Coverage gaps: `CALENDAR_NO_DAYS_LEFT`,
  `CALENDAR_ENDS_BEFORE_DUE` (a line whose calendar ends at or before its due can never be planned late, so its
  lateness is never costed — FOCUS still never adds a day).
- **Inputs.** `cday_op_plan`. **Authority.** `focus/calendar.py`. **Codes.** `CALENDAR_NOT_ADMITTED`,
  `CALENDAR_DATE_UNKNOWN`, `OUTSIDE_CALENDAR_BOUNDS`, `NONWORKING_DAY`, `S3_NONWORKING`, `CALENDAR_NO_DAYS_LEFT`,
  `CALENDAR_ENDS_BEFORE_DUE`. **Proof.** V3. **Requirements.** C13, C16, C58, (A19–A21, A88).

### G11 — Physical shift windows, breaks, DST
- **Rule.** S1 06:00, S2 14:30, S3 23:00 America/New_York (user_requirement), labeled by start date; wall 510/510/420
  minutes (manual_specified); regular budgets 430/430/340 (user_requirement); protected PRE 15 / BREAK 20 / LUNCH 30 /
  POST 15 at fixture offsets (fixture_default); authorized OT window after the wall end (`shift.ot_window`), at most 60
  minutes per person per shift counted once (user_requirement). Local start and end are built independently, then
  converted to UTC; DST changes real elapsed time; regular minutes capped at min(nominal, open physical minutes)
  (fixture policy). Never a packed 1,440/1,470-minute day.
- **Inputs.** policy `shift.*`, `shift_roster`, `attendance_shift`, `availability_exceptions`, `ot_authorizations`.
- **Authority.** `focus/calendar.py`, `focus/data/workforce.py`. **Codes.** `SHIFT_UNKNOWN`,
  `SEGMENT_OUTSIDE_SHIFT_WINDOWS`, `OT_NOT_AUTHORIZED`, `OT_EXCEEDS_MAXIMUM`. **Proof.** V4, V7.
  **Requirements.** C15, (A21).

### G12 — No-start cutoff, earliest and latest
- **Rule.** No new start after the effective regular coordinate `regular_minutes − 30` mapped through the open windows
  (equality allowed; cutoff + 1 rejected); OT never moves the cutoff; finish fit is checked separately. No start before
  the source cutoff, the job's sourced earliest (`FIRST_AVAILABLE`), the same-run CS earliest; no end after a CS hard
  latest where policy declares one (`cs.hard_latest = NONE` today). Carry-in continuation follows its explicit physical
  policy; in-progress work never gets a blanket exemption.
- **Inputs.** `master_task_list.FIRST_AVAILABLE`, `cs_windows`, `cday_op_plan`, policy. **Authority.**
  `focus/calendar.py`; `EngineContext.job_floor/job_latest`. **Codes.** `NO_START_CUTOFF`, `BEFORE_CUTOFF`,
  `BEFORE_JOB_EARLIEST`, `BEFORE_CS_EARLIEST`, `AFTER_CS_HARD_LATEST`. **Proof.** V4, E_CS.
  **Requirements.** C12, C19, (A22, A23).

### G13 — Whole crew, simultaneously
- **Rule.** A WORK phase demanding N people gets exactly N distinct people of the demanded role for every active
  segment, or waits. No demand clamp to available heads, no anonymous fallback, no fake person, no cross-team loan, no
  duplicate id. Each role slot is a distinct person unless an explicit role policy allows one person for two genuinely
  non-simultaneous phases.
- **Inputs.** `flow_budget`, pools, requirements. **Authority.** `focus/engine/crew_selection.py`, `ledger.py`.
- **Codes.** `CREW_DEMAND_UNAVAILABLE`, `CREW_SIZE_MISMATCH`, `CREW_DUPLICATE_PERSON`, `CREW_UNQUALIFIED`,
  `CREW_UNAVAILABLE`, `CREW_SEARCH_BOUND`, `NO_FEASIBLE_CREW`. **Proof.** V5. **Purpose.** EXECUTABLE needs rostered,
  assigned, present, qualified people. **Requirements.** C06, C14, (A34).

### G14 — Certification over the whole interval
- **Rule.** Every crew member individually holds the full applicable AND-bundle (at least one approved OR alternative
  per group) from raw holdings, valid from start to end of the proposed interval (status, expiry, suspension,
  revocation; inclusive expiry → next local midnight exclusive). A union across insufficient people never qualifies.
  No requirement rows ≠ cert-free: an affirmative requirement census is required (OD-09). The eligibility matrix's
  ELIGIBLE/PCT/SUBSTITUTION labels grant nothing. Details: [`07_CERTIFICATION_AND_ELIGIBILITY.md`](07_CERTIFICATION_AND_ELIGIBILITY.md).
- **Inputs.** `soi_cert_requirements`, `cert_course_map`, `mechanic_certs`, `requirement_census`,
  `requirement_alternatives`, `holding_events`. **Authority.** `focus/eligibility.py`. **Codes.** `NOT_QUALIFIED`,
  `REQUIREMENTS_UNKNOWN`, `CERT_EXPIRES_DURING_WORK`, `CERT_REVOKED`, `CERT_NOT_YET_VALID`, `CERT_DATE_MALFORMED`.
- **Proof.** V5 (`NOT_QUALIFIED`, `REQUIREMENTS_UNKNOWN`, `CERT_EVIDENCE_FORGED`). **Requirements.** C05, C34, (A12–A14).

### G15 — People, teams and pure pools
- **Rule.** `PoolKey = (site, team, shift start date, shift number, source run)`; members are distinct admitted people
  (true duplicates deduplicated; overlapping conflicting memberships fail admission). A person is never borrowed from
  another team or shift. Effective assignment overrides inference at its exact instant; inference never asserts
  presence. Details: [`07_CERTIFICATION_AND_ELIGIBILITY.md`](07_CERTIFICATION_AND_ELIGIBILITY.md).
- **Inputs.** `person_team_map`, `attendance_shift`, `shift_roster`, `availability_exceptions`, `team_inference`,
  `mech_team_inferred`, `dept_team_skill_ref`, `people_directory`. **Authority.** `focus/data/workforce.py`.
- **Codes.** `NOT_POOL_MEMBER`, `POOL_MISSING`, `POOL_MISMATCH`, `MEMBERSHIP_CONFLICT`, `NO_AVAILABILITY`.
- **Proof.** V5 (`NOT_POOL_MEMBER`, `POOL_KEY_MISMATCH`, `CANDIDATE_ONLY_ROSTER`, `NO_AVAILABILITY`).
- **Purpose.** EXECUTABLE needs ATTENDANCE_CONFIRMED or SCHEDULED_ROSTER; FORECAST also admits INFERRED_NOMINAL and
  SYNTHETIC. Live attendance/assignment feeds are empty today (OD-10): live EXECUTABLE crews are unready.
- **Requirements.** C06, C07, (A08–A11).

### G16 — One person, one duty at a time (across shift labels)
- **Rule.** No person is in two places at once — WORK, TRAVEL, TOOL, WAIT, OTHER and locked actual carry-in — checked
  on physical UTC minutes regardless of shift or day labels. Physical history is never rewritten.
- **Inputs.** `carry_in`, `attendance_shift`, roster, actuals. **Authority.** `focus/engine/ledger.py`
  (`_check_cross_shift`, `_derive`), `validation/duty.py`. **Codes.** `PERSON_OVERLAP`. **Proof.** V6.
  **Requirements.** C18, (A36).

### G17 — Transfers between aircraft
- **Rule.** Every crew member reserves a transfer for each consecutive change of aircraft inside a shift: same aircraft
  0 minutes, changed aircraft 15 minutes (fixture_default; OD-11 for live travel metrics); **A → B → A is two
  transfers** (never a visited-aircraft set). A transfer is a contiguous slot of open time after the previous duty that
  ends no later than the next duty starts; it never crosses a protected break. The first located duty of a shift starts
  at its muster point (`travel.shift_start_origin = MUSTER_AT_FIRST_ASSIGNMENT`); after a duty with unknown location the
  next aircraft needs `travel.unknown_origin_minutes` (15), and with no such policy the transfer is impossible. Insert,
  remove and swap re-derive **both** neighbouring transfers for every affected person, atomically.
- **Inputs.** assigned lines, policy `travel.*`. **Authority.** `focus/engine/travel.py`, `ledger.py`.
- **Codes.** `TRAVEL_INFEASIBLE`, `TRAVEL_ORIGIN_UNKNOWN`. **Proof.** V7 (`TRANSFER_MISSING`, `TRAVEL_ORIGIN_UNKNOWN`).
- **Requirements.** C20, C21, (A39, A40).

### G18 — Complete duty budget: regular + authorized overtime
- **Rule.** WORK + TRAVEL + TOOL + WAIT + OTHER inside admitted regular windows ≤ the regular cap; inside authorized OT
  windows ≤ the OT cap (≤ 60, only with authorization; none → OT 0); each minute counted once; duty outside admitted
  windows rejected. Two people travelling together consume two person-transfers but one elapsed arrival — never conflate.
  Worked: S1 work 420 + two 15-minute transfers = 450 → 430 regular + 20 OT, valid only with authorized OT; 490 valid
  only inside authorized intervals; 491 rejected.
- **Inputs.** shift/OT policy, `ot_authorizations`, `availability_exceptions`, `carry_in`. **Authority.**
  `focus/engine/ledger.py`. **Codes.** `REGULAR_CAP`, `OT_CAP`, `OUTSIDE_ADMITTED_WINDOW`. **Proof.** V4, V7.
  **Requirements.** C15, C18, (A35, A36).

### G19 — 85% activation cap
- **Rule.** For each pure pool with N distinct admitted available members, distinct activated people
  ≤ `(85 × N) // 100` (`activation.fraction_numerator/denominator`, user_requirement). N = 0/1/2/10 → caps 0/0/1/8. No
  minimum-one exception (`activation.minimum_one_exception = false`), no duplicate/absent/synthetic denominator boost, no
  second 15% minute derate. Activated = union of people holding counted duty (`activation.counted_duty_kinds` = WORK,
  TRAVEL, TOOL, WAIT, OTHER) in that pool's day/shift; reusing an active person adds no head.
- **Inputs.** pools, availability, policy. **Authority.** `focus/engine/ledger.py` (`cap_problem`).
- **Codes.** `ACTIVATION_CAP`. **Proof.** V8 (recomputes N; never trusts the stored cap). **Requirements.** C17, (A37, A38).

### G20 — Tools and shared auxiliary resources
- **Rule.** When a phase has a sourced tool requirement, reserve interval capacity in the tool calendar; no
  overbooking; no fictional unlimited inventory. Default `tools.reservation_policy = NONE_UNLESS_SOURCED`: without a
  source the tool check is a documented missing capability (readiness gap), never proof of capacity.
- **Authority.** `focus/engine/ledger.py` (`ToolCalendar`). **Codes.** `TOOL_UNKNOWN`, `TOOL_UNAVAILABLE`.
- **Proof.** V6 tool overlap when mapped; `NOT_APPLICABLE` (vacuous, reported) without a source.

### G21 — Quality: in-process, final and other buyoffs
- **Rule.** In-process QA = **45 minutes TOTAL** across sourced hold locations (allocations sum exactly to 45; never 45
  per hold; no midpoint insertion without a location → `IP_HOLD_UNKNOWN_LOCATION`, blocked in every plan); a separate
  **final 45-minute** QA after all production and IP phases; other required buyoffs are parallel branches (e.g. ODA
  20 from `FOCUS_INSPECTION_STANDARDS`, else `qa.other_buyoff_minutes` 20) feeding one AND `RELEASE`; FS means ≥, not
  forced immediacy. Inspectors are a defined QA team/cert group (`qa.inspector_team = QA`, `[["QA"]]`), one distinct
  person per inspection, never production people, never an unlimited or empty-cert pool. Production crew during IP:
  `qa.crew_during_ip = RELEASE` (fixture) or `WAIT` (booked atomically with the inspector). Embedded inspection minutes
  carved once (`QA_RECONCILIATION_INVALID`). Worked: WORK 100 with holds after 40 and 80 → WORK 40 → IP 20 → WORK 40 →
  IP 25 → WORK 20 → FINAL 45 → AND release.
- **Inputs.** `buyoff_plan`, `inspection_counts` (cross-check only), `inspection_standards`, `inspection_holds`, QA
  workforce. **Authority.** `focus/data/graph.py`, `inspections.py`, crew selection. **Codes.**
  `IP_HOLD_UNKNOWN_LOCATION`, `IP_HOLD_ALLOCATION_MISMATCH`, `IP_HOLD_STATUS_UNKNOWN`, `QA_RECONCILIATION_INVALID`.
- **Proof.** V1, V2 (AND release), V5 (QA pool). **Requirements.** C10, C11, (A31–A33).

### G22 — Parts and shortage releases
- **Rule.** Every active shortage is kept (null ECD and blank USED_ON are gaps). Used-on resolves through exact line,
  order and effectivity and the child-to-root chain; the root and its affected descendants succeed all applicable
  zero-work part milestones; the latest applicable release applies; any unknown required release keeps the work
  blocked/conditional. Timestamp ETA → ceiling minute floor; date-only ECD → end of the local ECD date
  (`parts.date_only_floor = END_OF_LOCAL_DATE`). A past ECD is never receipt. EXECUTABLE requires confirmed physical
  receipt and no reopen (`parts.executable_requires_confirmed_receipt = true`); FORECAST uses the floor and labels the
  assignment conditional. Own and ancestor shortages apply on every scan, mutation and status.
- **Inputs.** `etracs_active`, `part_events` (`etracs_history` freshness only). **Authority.** `focus/data/parts.py`,
  `graph.py`. **Codes.** `PART_NOT_RECEIVED`, `PART_ETA_UNKNOWN`, `USED_ON_UNRESOLVED`, `PART_REOPENED`.
- **Proof.** V9 (`PART_NOT_RECEIVED`, `BEFORE_PART_RELEASE`, `BEFORE_PART_FLOOR`, `PART_CONDITIONAL_UNLABELLED`,
  `PART_RELEASE_BLOCKED`, `PART_SHORTAGE_BLOCKED`). **Requirements.** C03, C04, C25, C26, (A29, A30).

### G23 — Control-station windows
- **Rule.** Same-run active `FOCUS_CS_WINDOWS` rows only (mandatory dataset of the source run); exact line/station/MBU
  grain; one active load per line/station (`cs.generation_selector = SINGLE_ACTIVE_LOAD`); signed offsets and reference
  positions preserved; date basis `cs.date_mode = RESOLVED` (open_decision OD-05; live jobs stay out of EXECUTABLE plans
  with `CS_DATE_SEMANTICS_UNCONFIRMED` until decided); earliest permitted start is feasibility; station gate is
  recognition pressure; delivery due is economics (CS744 unload + 2 days, see `05_ECONOMIC_OBJECTIVE.md`). No guessed
  MAX(load), no widening across stations, no filling from the line calendar.
- **Inputs.** `cs_windows`, `cday_op_plan`, policy. **Authority.** `focus/data/cs_windows.py`. **Codes.**
  `CS_WINDOW_GAP`, `CS_LOAD_CONFLICT`, `CS_DATE_SEMANTICS_UNCONFIRMED`. **Proof.** V4, E_CS (`CS_FACT_MISSING`,
  `CS_FACT_NOT_ADMITTED`, `CS_FACT_FOREIGN_RUN`, `CS_RAW_ROW_MISSING`, `CS_RAW_FIELD_MISMATCH`). **Requirements.** C12,
  (A23, A24).

### G24 — Virtual support pools (forecast only)
- **Rule.** Only configured MHE/PSC/TST nonproduction planning teams get exactly 10 distinct virtual people per team and
  shift holding the union of that team's required certifications, with an immutable synthetic origin, namespace and
  purpose. FORECAST and SCENARIO may use them (labeled); EXECUTABLE rejects them by origin evidence even when a
  `mock_data=false` flag is spoofed. Unavailable real support capacity is a readiness gap, never a reason to drop support
  tasks from the inventory.
- **Authority.** `focus/simulation/pools.py`, `snapshot_builder.py`. **Codes.** `VIRTUAL_SUPPORT_POOL` (conditional
  label), `SYNTHETIC_IN_EXECUTABLE`. **Proof.** V5, E_CAPABILITY. **Requirements.** C35, (A64).

### G25 — Incumbent task defense
- **Rule.** Incumbent loaded only from the accepted head of the same scope/purpose/policy whose cutoff is not after the
  snapshot cutoff. Within `commitment.horizon_calendar_days` = 3 (day offsets 0, 1, 2), each committed task gets attempt 1
  (exact day/shift/start, exact full crew), attempt 2 (same slot, alternate full eligible crew), then a minimal audited
  move or a deferral with a visible reason. Feasible commitments are dispatched first, then their prerequisite cone.
  Safety, parts, expiry, calendar, full-duty and quota facts override both attempts. A later candidate may never lose or
  downgrade a commitment the current best kept. Day 3 and later are freely repacked. Prompt 16.
- **Authority.** `focus/engine/commitments.py`, decoder `_defend`. **Codes.** outcomes `KEPT, CREW_CHANGED, MOVED,
  DEFERRED, UNSAFE, OUT_OF_HORIZON, COMPLETED, PERFORMED, MERGED`; reasons `FLOOR_AFTER_COMMITTED_START`,
  `NO_START_RULE`, `FINISH_FIT`, `CONCURRENCY_UNMET`, `INCUMBENT_PHASE_MISSING`, `SAFETY_OVERRIDE`.
- **Proof.** E_COMMITMENT (skipped → invalid when the incumbent is not supplied). **Requirements.** C23, C24, (A42, A43).

### G26 — Frozen shift goals
- **Rule.** Each team-shift's obligation (B0) is frozen with the accepted EXECUTABLE plan; the shift is judged against
  the plan finalized at or before its start (D-26; `focus.PlanHeadHistory.FinalizedAtUtc`). Plans finalized later never
  rewrite it. No obligation is inferred from
  model predictions. Prompts 19 and 21–22.
- **Authority.** `focus/publication/`, `focus/performance/lifecycle.py`. **Proof.** E_ARTIFACT (`GOALS_MISMATCH`,
  `GOAL_HASH_MISMATCH`). **Requirements.** C50.

### G27 — Aircraft completion
- **Rule.** An aircraft is finished only when every delivery-scope required job has its RELEASE, including blocked and
  deferred work; verified-complete anchors count as released. One unresolved required job → completion UNKNOWN. A finish
  resting on forecast-only facts is CONDITIONAL. Never the max of the successfully scheduled subset.
- **Authority.** `focus/economics/evaluator.py` (`aircraft_completions`). **Proof.** E_ECONOMICS (`COMPLETION_MISMATCH`).
- **Requirements.** C27, C43.

### G28 — The economic objective
- **Rule.** Exact cents/Fraction; the owner's airline economic proxy rate (D-31); due = CS744 unload + 2 days to end of
  local day; no cap; booked liability is a floor; unknown never zero; weights steer the search only; acceptance compares
  exact complete-candidate cost under the lexicographic order. Fully specified in `05_ECONOMIC_OBJECTIVE.md`.
- **Authority.** `focus/economics/`. **Proof.** E_ECONOMICS (`ECONOMICS_MISMATCH`). **Requirements.** C27, C40–C45.

### G29 — Scenario isolation
- **Rule.** What-ifs run on a copied snapshot in the SCENARIO namespace with typed allowlisted changes; they never write
  source/plan heads, goals, commitments, actuals or evaluations; SCENARIO candidates are never staged.
- **Authority.** `focus/analytics/scenarios.py`, `publication/service.py`. **Codes.** `PURPOSE_NOT_PUBLISHABLE`.
- **Proof.** E_CAPABILITY. **Requirements.** (A65).

### G30 — Source and plan integrity
- **Rule.** A candidate binds snapshot, source run, scope, policy hash, purpose, CS source and canonical bytes;
  acceptance follows stage → exact readback → independent revalidation → sign → accept → head last with optimistic
  versions. Zero violations with a required check skipped is invalid.
- **Authority.** `focus/publication/`, `focus/validation/input.py`. **Proof.** E_LINEAGE, E_ARTIFACT.
- **Requirements.** C37, C59, C60, (A47, A48, A51, A52).

### G31 — Dispatch freshness
- **Rule.** A published EXECUTABLE plan is not automatically still executable. Before an action is released, recheck
  current certs, roster/attendance, QA, graph, parts, source freshness (`dispatch.max_source_age_hours` 24,
  fixture_default), CS and calendar. Adverse evidence blocks the action and records a repair request.
- **Authority.** `focus/publication/dispatch.py` (`assess_action` is the one rule; Team Lead ranking uses it).
- **Codes.** `CERT_REVOKED`, `SHORTAGE_REOPENED`, `PREDECESSOR_INCOMPLETE`, `ATTENDANCE_WITHDRAWN`, `SOURCE_STALE`.
- **Proof.** DISPATCH validation receipt. **Requirements.** C34, C38, (A53).

### G32 — Performance and evaluation after the schedule
- **Rule.** Evaluation uses frozen B0, verified actuals, approved amendments, reviewed excusals and revisions; the
  canonical score, rollups and XP are distinct from optimization and never feed it; individual grading is not approved.
  Fully specified in `08_SCORING_AND_PERFORMANCE.md`.
- **Requirements.** C30–C33, C39, C50–C55.

## 4. Policy values used by the engine

Code reads every value from the active policy revision (`focus.Policy`), never from this table. Authority labels are
defined in [`03_POLICY_REGISTRY.md`](03_POLICY_REGISTRY.md). Values marked fixture_default/open_decision must be
reconfirmed with the owner before live use.

| Key | Value | Authority | Group |
| --- | --- | --- | --- |
| `scope.all_wip`, `scope.default_basis`, `scope.fixed_line_cap` | `true`, `ALL_WIP`, `null` | user_requirement | G00 |
| `scope.status_classes` | COMPLETE→TERMINAL_COMPLETE; AVAILABLE/PLANNED/IDLE→OPEN; IN WORK→IN_PROGRESS; PREVIEW/FORECASTED→OPEN_FORECAST_ONLY; ON HOLD/REVISIONHOLD→BLOCKED_HOLD; FAILPREVIEW→BLOCKED_SOURCE; UNRELEASED→BLOCKED_UNRELEASED | open_decision (OD-13) | G03 |
| `admission.max_capture_skew_minutes` | 30 | fixture_default | G02 |
| `admission.max_source_age_hours` | 18–240 h per dataset | fixture_default | G02 |
| `shift.timezone`, `shift.date_label` | `America/New_York`, `start_date` | user_requirement | G11 |
| `shift.start_local` | 1: 06:00, 2: 14:30, 3: 23:00 | user_requirement | G11 |
| `shift.wall_minutes` | 510 / 510 / 420 | manual_specified | G11 |
| `shift.regular_minutes` | 430 / 430 / 340 | user_requirement | G11, G18 |
| `shift.maximum_ot_minutes` | 60 | user_requirement | G11, G18 |
| `shift.no_start_buffer_minutes` | 30 | user_requirement | G12 |
| `shift.s3_nonworking_requires_next_working` | true | user_requirement | G10 |
| `shift.protected_windows` | PRE 0+15, BREAK 180+20, LUNCH 300+30 (S3: 240+30), POST 495+15 (S3: 405+15) | fixture_default | G11 |
| `shift.ot_window` | after wall end, 60 min | fixture_default | G11 |
| `shift.dst_regular_cap`, `nonexistent_local_time`, `ambiguous_local_time` | MIN_NOMINAL_AND_OPEN_PHYSICAL, SHIFT_FORWARD, FIRST_OCCURRENCE | fixture_default | G11 |
| `calendar.generation_selector`, `calendar.working_statuses`, `calendar.nonworking_statuses` | SINGLE_ACTIVE_LOAD, [WORKING], [WEEKEND, NONWORKING] | fixture_default / manual_specified | G10 |
| `optimizer.horizon` | CALENDAR_BOUNDS | manual_specified | G10 |
| `cs.generation_selector`, `cs.date_mode`, `cs.date_instant`, `cs.hard_latest` | SINGLE_ACTIVE_LOAD, RESOLVED, LOCAL_MIDNIGHT, NONE | fixture_default / open_decision (OD-05) / manual_specified | G23 |
| `edges.concurrent_mode`, `edges.nonconcurrent_mode` | REQUIRED_OVERLAP, NO_OVERLAP | open_decision (OD-07) | G08 |
| `duration.default_statistic` | P75 | user_requirement | G06 |
| `duration.minimum_fixture_sample`, `duration.stale_after_days` | 30, 365 | manual_specified / fixture_default | G06 |
| `duration.max_segment_minutes` | 240 | fixture_default | G04 |
| `qa.total_ip_minutes`, `qa.final_minutes` | 45, 45 | user_requirement | G21 |
| `qa.ip_allocation`, `qa.unknown_hold_location` | SOURCED_HOLD_ALLOCATIONS, BLOCK | manual_specified | G21 |
| `qa.crew_during_ip`, `qa.other_buyoff_minutes`, `qa.inspector_team`, `qa.inspector_cert_groups` | RELEASE, 20, QA, [["QA"]] | fixture_default | G21 |
| `parts.date_only_floor`, `parts.timestamp_floor`, `parts.executable_requires_confirmed_receipt` | END_OF_LOCAL_DATE, CEIL_MINUTE, true | manual_specified | G22 |
| `travel.same_aircraft_minutes`, `travel.changed_aircraft_minutes`, `travel.unknown_origin_minutes` | 0, 15, 15 | fixture_default (OD-11) | G17 |
| `travel.shift_start_origin`, `travel.allow_during_protected_windows` | MUSTER_AT_FIRST_ASSIGNMENT, false | fixture_default / manual_specified | G17 |
| `activation.fraction_numerator`, `activation.fraction_denominator` | 85, 100 | user_requirement | G19 |
| `activation.minimum_one_exception` | false | manual_specified | G19 |
| `activation.counted_duty_kinds` | WORK, TRAVEL, TOOL, WAIT, OTHER | fixture_default | G19 |
| `crew.rare_holders_max` | 2 | fixture_default | G13 (crew preference) |
| `tools.reservation_policy` | NONE_UNLESS_SOURCED | fixture_default | G20 |
| `workforce.executable_availability_bases` | ATTENDANCE_CONFIRMED, SCHEDULED_ROSTER | fixture_default | G15 |
| `workforce.forecast_availability_bases` | + INFERRED_NOMINAL, SYNTHETIC | fixture_default | G15, G24 |
| `support.virtual_people_per_team_shift` | 10 | user_requirement | G24 |
| `commitment.enabled`, `commitment.horizon_calendar_days` | true, 3 | user_requirement | G25 |
| `commitment.attempts`, `commitment.after_attempts` | [EXACT_INCUMBENT, SAME_SLOT_ALTERNATE_CREW], MINIMAL_AUDITED_MOVE_OR_DEFER | user_requirement / manual_specified | G25 |
| `forecast.hysteresis_days`, `forecast.bad_news_days` | 2, 7 | user_requirement | delivery commitments |
| `forecast.confirmation_runs`, `forecast.tolerance_days` | 2, 1 | manual_specified | delivery commitments |
| `forecast.delivery_commitment_purpose` | FORECAST | open_decision (OD-14) | delivery commitments |
| `dispatch.max_source_age_hours` | 24 | fixture_default | G31 |
| `objective.order` | FEASIBILITY, COMMITMENT_DEFENSE, CONTROLLABLE_COST, NVA_MINUTES, OT_AND_CHURN, SCARCITY_AFFINITY_GATE | manual_specified | comparator |
| `economics.monetary_tolerance_cents` | 0 | manual_specified | comparator |
| `optimizer.seed` | 2601027 | manual_specified | determinism |
| `optimizer.budget_seconds`, `optimizer.max_neighborhood_moves`, `optimizer.max_repairs` | 30, 400, 20 (fixture values; production budget is DEC-34) | fixture_default (all three) | search |
| `optimizer.first_pass_budget_share` | 0.5 (new in the rebuild; DEC-34/C66) | fixture_default | search |
| `optimizer.budget_seconds_by_purpose` | {EXECUTABLE: 30, FORECAST: 30} (new; production values DEC-34) | fixture_default | search |
| `solver.enabled`, `solver.budget_seconds`, `solver.max_probes`, `solver.max_memory_mb`, `solver.num_workers` | false, 20, 2, 2048, 1 | user_requirement / fixture_default | optional solver |
| `planning.default_mode`, `planning.full_solve_shifts`, `planning.cutoff_lead_minutes` | auto, [1], 60 | fixture_default | repair (prompt 17) |
| `planning.repair_max_incumbent_age_hours`, `planning.drift_check` | 12, true | fixture_default | repair (prompt 17) |

## 5. The independent validator checks (proof of every group)

| Check | Proves | Groups |
| --- | --- | --- |
| V1 duration/identity | Known phases, identity, segment geometry, work and parent conservation, in-progress remainder, no replanned complete phase, no duplicate assignment | G01, G03–G06, G21 |
| V2 precedence | Every hard typed edge with signed lag, verified anchors, purpose release floors, AND releases, cycles, concurrency | G07–G09, G21, G22 |
| V3 workday | The line's own admitted bounded calendar and the S3 exception | G10 |
| V4 shift fit | Physical windows, breaks, no-start coordinate (equality allowed), cutoff, job and CS earliest, CS hard latest, OT maximum and authorization, truthful regular/OT minutes | G11, G12, G18, G23 |
| V5 full crew | Sourced role demand and requirement status, pure pool, purpose membership (no synthetic in EXECUTABLE), availability, whole-interval cert bundles from raw holdings | G05, G13–G15, G21, G24 |
| V6 non-overlap | Person intervals across shift labels incl. carry-in, work, travel, wait, tools | G16, G20 |
| V7 load | Re-derived both-neighbour transfers; complete duty sum inside admitted regular and authorized OT windows | G17, G18 |
| V8 activation | Distinct activated people ≤ floor(85·N/100) on the recomputed admitted denominator | G19 |
| V9 parts | Own and ancestor part releases; confirmed receipt for EXECUTABLE; precision floor + conditional label for FORECAST | G22 |
| E_INVENTORY | Exactly one disposition per census job; deferrals have causes; scheduled jobs complete and released | G00 |
| E_LINEAGE | Snapshot hash and bindings (snapshot, run, scope, policy, purpose, plan hash, truthful proof) | G01, G02, G30 |
| E_CS | Station facts against the same-run raw rows | G23 |
| E_COMMITMENT | Incumbent outcomes against placed slots and crews, offsets, horizon | G25 |
| E_ECONOMICS | Independent recomputation of completions and costs | G27, G28 |
| E_CAPABILITY | Placeability for the purpose; conditional labels | §1, G24, G29 |
| E_ARTIFACT | Canonical bytes, lineage, CS lineage, graph lineage, obligation dates, frozen goals (DETACHED and READBACK kinds) | G26, G30 |

Full definitions, coverage semantics (`CHECKED`, `VACUOUS`, `SKIPPED`) and the mutation corpus are in
[prompt 18](../../prompts/18_INDEPENDENT_VALIDATOR.md). Every check is required; `GATE_CHECKS` (used on in-search paths)
are all checks except E_COMMITMENT, which is proven on the final plan.

## 6. Constraint interactions every build must regression-test

| # | Interaction | Expected behaviour | Cases |
| ---: | --- | --- | --- |
| 1 | A job with no cert requirement rows | Never scheduled as cert-free without an affirmative requirement census | A14 |
| 2 | An open part with a forecast ECD, including an ECD in the past | Conditional in FORECAST; never in an EXECUTABLE slot until a confirmed receipt | A30 |
| 3 | A named person booked on another aircraft | Cannot join a simultaneous crew; both duty and travel intervals must fit | A34, A36 |
| 4 | Inferred team membership vs attendance | A highly qualified but absent employee is not executable | A09 |
| 5 | Completed predecessor anchor | Anchors successor timing; completed jobs are not rescheduled; a child rework dependency still needs its root relation | A25, A27 |
| 6 | Two links to one successor (hard FS and SS) | Both hold; a cycle or unknown endpoint is never ignored | A25 |
| 7 | TOTAL = 3, PRIMARY = 2 | Still needs 3 simultaneous people | A15, A34 |
| 8 | A segment starting inside the last 30 regular minutes | Rejected even if it could end later; breaks and OT authorization still apply | A22 |
| 9 | Moving work across aircraft | Introduces travel and can change both neighbouring transfers; a failing move rolls back atomically | A39, A40 |
| 10 | One required job deferred for lack of a QA hold location | Aircraft completion unknown even if 99% of work is done | A31, A45 |
| 11 | Changing the calendar load, a CS offset or a source timezone | Changes the derived schedule; the optimizer uses one captured generation | A06, A24 |
| 12 | A cheaper candidate that loses a defended commitment or fails validation | Never accepted | A42, A75 |
| 13 | A forecast using nominal/virtual MHE/PSC/TST | Cannot be published as EXECUTABLE | A64 |
| 14 | No approved terms or due dates | Costs shown unknown; no fictional numbers | A46 |
| 15 | "Zero violations" with a required check skipped | Rejected | A47 |
| 16 | Scenario edits | Never mutate accepted heads, frozen goals, actuals or evaluations | A65 |
| 17 | No tool requirement source | A documented missing capability, never infinite tools | — |
| 18 | Aggregate person-effort from `actual_labor` | Never used as active elapsed rework time | A17 |

## 7. Source → algorithm → proof crosswalk

| Area | Primary datasets | Implementation | Proof |
| --- | --- | --- | --- |
| WIP and identity | master_task_list, scope_receipt | `data/scope.py`, `snapshot_builder.py` | V1, E_INVENTORY |
| Estimates and phases | flow_budget, duration_episodes, QA datasets | `data/durations.py`, `data/graph.py` | V1, V5 |
| DAG and rework | pnet_dag, neo_graph_rework, rework_classification | `data/graph.py`, decoder floors | V2 |
| Calendar and CS | cday_op_plan, cs_windows | `calendar.py`, `data/cs_windows.py` | V3, V4, E_CS |
| People and qualification | roster, person_team_map, attendance_shift, mechanic_certs, requirement datasets, holding_events | `data/workforce.py`, `eligibility.py`, `engine/crew_selection.py` | V5, V6, V8 |
| Duty, travel, OT, tools | carry_in, availability_exceptions, ot_authorizations, tool source | `engine/ledger.py`, `engine/travel.py` | V4, V6, V7, V8 |
| QA and inspection | buyoff_plan, inspection_standards, inspection_holds, QA pools | `data/graph.py`, `data/inspections.py`, crew selection | V1, V5 |
| Parts | etracs_active, part_events | `data/parts.py`, `data/graph.py` | V2, V9 |
| Incumbent and goals | accepted plan, commitment state, frozen goals | `engine/commitments.py`, decoder | E_COMMITMENT, E_ARTIFACT |
| Delay economics | econ_* (7 tables) + rate file, CS744 due | `economics/*` | E_ECONOMICS |
| Publication and dispatch | source run, source head, validated candidate | `publication/*` | E_LINEAGE, E_ARTIFACT, DISPATCH |

## 8. Do-not-change list (for every coding agent, including a workplace port)

- Do not down-scope the fleet to the first N aircraft or to those that can be scheduled.
- Do not change unknown requirements, crews, parts, durations, dates or costs to zero, eligible, present or done.
- Do not mix FORECAST conditional people/parts into EXECUTABLE commitments or dispatch.
- Do not remove hard precedence, QA dependencies, overtime caps, shift breaks, the no-start cutoff, transfers, the
  activation cap or certificate checks for speed. Speed comes from exact shortcuts that are pinned by tests to the rule
  they replace (prompt 13 §10), never from relaxing a rule.
- Do not treat inferred or past team assignment as current attendance.
- Do not let a scheduler feasibility flag stand in for the independent validator, or let the validator import the engine.
- Do not rewrite accepted incumbents, frozen goals, evaluations or physical history.
- Do not claim global optimality for the heuristic (`global_optimality_proven = false`).
- Do not move the economic objective down the comparator order or replace it with a weighted sum.
- A port may change source adapters, query projections and policy values after company approval; the scheduling and
  validation semantics stay identical until a reviewed requirements change is authorized.
