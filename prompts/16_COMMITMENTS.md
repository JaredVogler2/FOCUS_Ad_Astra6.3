# Prompt 16 — Incumbent defense and delivery commitments

> Stage 16 of 31 · **Needs:** 13 (ledger/crews), 14 (economics), 15 (decoder and comparator) · **Produces:**
> `focus/engine/commitments.py` (incumbent lookup, defended tasks, repair hints, delivery hysteresis), the defense outcome
> recording in the decoder, `DeliveryCommitments` persistence through `focus.usp_RecordDeliveryObservation`, the
> `CommitmentResult` read model, tests · **Requirement IDs:** C23, C24, C28, C29 · **Acceptance cases:** A42, A43, A49, A50

## 1. Why this stage matters

A plan that reshuffles the floor every eight hours is a plan nobody follows. FOCUS therefore keeps two kinds of promise,
and keeps them in two separate ledgers:

1. **Task commitments** — the jobs the previous accepted plan placed in the next three calendar days keep their exact slot
   and crew whenever that is still feasible (attempt 1), else their slot with another full crew (attempt 2), and only then
   move minimally or wait, with the reason shown to the lead. The search can never undo a feasible defended commitment
   to save money.
2. **Delivery commitments** — each aircraft's committed delivery date changes only when the evidence is persistent: small
   jitter (< 2 days) never moves it, bad news (≥ 7 days worse) moves it at once, and anything else needs two distinct
   accepted replans that agree. Safety alerts and raw risk are always shown immediately.

Neither ledger is the frozen goal of a shift (stage 19) and neither is physical carry-in (locked duty, stage 13).

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` G25 and §4 rows `commitment.*`, `forecast.*` | Rules, codes, policy |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` §5 (level 1 and the no-downgrade rule) | How commitments rank above money |
| `prompts/15_WHOLE_FLEET_SCHEDULER.md` §5 R15.6–R15.7, §6.5 | The dispatch classes and the `_defend` mechanics you complete here |
| `docs/sql/10_focus_commitments.md`, `docs/sql/09_focus_publication.md` (`focus.PlanHead`, `focus.PublishedPlan`) | Storage |
| `docs/sql/00_SCHEMA_GUIDE.md` §8 (`04_commitments.sql`: `usp_RecordDeliveryObservation`, `vDeliveryCommitmentState`; `03_publication.sql`: `vIncumbentAtHead`) | Procedures and views |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` A42, A43, A49, A50 | Acceptance wording |

## 3. Inputs you can rely on

- Accepted plans and the plan head per `(ScopeKey, Purpose)` (`focus.PublishedPlan`, `focus.PlanHead`; stage 19 writes
  them — until then the fixture repository's accepted-artifact path, which implements the same protocol).
- The decoder, dispatch classes and comparator from stage 15; `choose_crew(exact_crew=…)` from stage 13.
- The snapshot's cutoff, jobs (with remaining production minutes after written-back progress), phases and dispositions.
- Policy: `commitment.enabled = true`, `commitment.horizon_calendar_days = 3`, `commitment.attempts =
  [EXACT_INCUMBENT, SAME_SLOT_ALTERNATE_CREW]`, `commitment.after_attempts = MINIMAL_AUDITED_MOVE_OR_DEFER`
  (user_requirement / manual_specified); `forecast.hysteresis_days = 2`, `forecast.bad_news_days = 7`
  (user_requirement); `forecast.confirmation_runs = 2`, `forecast.tolerance_days = 1` (manual_specified);
  `forecast.delivery_commitment_purpose = FORECAST` (open_decision OD-14).

## 4. Deliverables

```python
# focus/engine/commitments.py
@dataclass(frozen=True) class IncumbentAssignment: line, soi, phase_kind, ordinal, day: date, shift: int, start_local: str, crew: tuple[str]
@dataclass(frozen=True) class IncumbentPlan: id, scope, purpose, policy_id, previous_cutoff, namespace, origin,
                                             assignments: tuple[IncumbentAssignment], positions: tuple[int | None]
@dataclass(frozen=True) class IncumbentLookup: plan: IncumbentPlan | None, status: str, detail: str
def lookup_incumbent(services, scope, purpose, *, policy_id, cutoff, namespaces) -> IncumbentLookup
@dataclass class Defense: defended: dict[phase_id, DefendedTask]; incumbent_id; other_results: tuple[CommitmentResult];
                          status; detail; plan
def defended_tasks(services, ctx) -> Defense
def defense_for(ctx, plan, *, status, detail) -> Defense
def repair_hints(ctx, plan, defended) -> dict[phase_id, DefendedTask]          # used by stage 17
@dataclass(frozen=True) class CommitmentResult: phase, job, incumbent_assignment_id, day_offset, outcome, attempt1, attempt2, reason, new_assignment_id

# delivery hysteresis
@dataclass(frozen=True) class DeliveryState: line, original_date, current_date, raw_projection, pending_target,
                                             confirmations, counted: tuple[(plan_id, decision)], last_plan_id, in_cohort, alert, risk
@dataclass(frozen=True) class DeliveryEvent: id, line, plan_id, kind, from_date, to_date, version, detail
@dataclass(frozen=True) class Observation: state, decision, detail, events
@dataclass(frozen=True) class HysteresisPolicy: hold_days, bad_news_days, confirmations, tolerance_days   # from_policy()
def observe(state, plan_id, projected: date | None, hp, safety_alert=None, version=0) -> Observation      # pure
class DeliveryCommitments:          # repository-backed (fixture store or SQL procedure)
    def record_accepted_plan(self, plan_id, projections: Mapping[line, date | None], *, rejected=False, safety_alerts=None) -> DeliveryReceipt
    def receipt(self, plan_id) -> DeliveryReceipt | None
    def events(self, line=None) -> list[DeliveryEvent]
```

Decoder changes (in `greedy.py`): the full `_defend` attempt logic, requeue, minimal audited move and outcome recording of
prompt 15 §6.5, plus `_unreached_commitments`. The FINAL candidate carries `commitment_results` for every incumbent
assignment (defended or not).

## 5. Rules

**Task defense**

- **R16.1 (C24)** The incumbent is loaded **only** from the accepted head for the same `(scope, purpose)` through the
  accepted artifact (`focus.vIncumbentAtHead` live; the fixture store's accepted path in fixture mode). Never from process
  memory, a candidate, a stage or "the newest file". Compatibility checks, in order: head exists (`NO_INCUMBENT`); artifact
  exists (`ARTIFACT_MISSING`); scope and purpose match (`INCOMPATIBLE_SCOPE`); policy id equals the active policy
  (`INCOMPATIBLE_POLICY`); the incumbent's cutoff is not after the new snapshot's cutoff (`INCOMPATIBLE_SOURCE`); its person
  namespace is among the snapshot's real-person namespaces (`INCOMPATIBLE_SOURCE`). Incompatible → nothing defended, status
  and reason reported in the receipt. `commitment.enabled = false` → `DISABLED`.
- **R16.2 (C24)** Locate each incumbent assignment in the new snapshot by job `(line, soi)` and by **position** — the
  production minutes still to go in the job from that phase — because written-back progress re-splits a job's remaining
  work and renumbers it from ordinal 0. A position beyond the job's remaining work → `PERFORMED` (done since acceptance).
  Two committed pieces folded into one phase → the earlier slot defends it, the later is `MERGED`. Incumbents without
  positions (fixture) match by ordinal.
- **R16.3 (C24)** Day offset = `(incumbent assignment start date − cutoff local date).days` in the shift timezone. Offsets
  `0 … horizon−1` (0, 1, 2 with horizon 3) are defended; others are `OUT_OF_HORIZON` and freely repacked. A job verified
  complete since acceptance → `COMPLETED`. A phase the snapshot no longer has → `UNSAFE: INCUMBENT_PHASE_MISSING`.
- **R16.4 (C23)** Ready defended commitments are dispatched first (`LEAD_DEFENDED`), then their hard-edge prerequisite cone
  (`LEAD_CONE`), ahead of all other work.
- **R16.5 (C24)** Each defended phase: safety pre-checks (calendar, floor after committed start, no-start rule, concurrency,
  finish fit, CS hard latest) → `UNSAFE` with the specific reason, never forced; then **attempt 1** exact slot + exact full
  crew → `KEPT`; else **attempt 2** same slot + alternate full eligible crew → `CREW_CHANGED`; else requeue at ordinary
  priority and make a **minimal audited move** (nearest slot not before the committed start, then the earliest feasible
  slot) → `MOVED` with the signed minute delta, or `DEFERRED` with the reason. Both attempt results are recorded verbatim.
- **R16.6 (C24)** Whole-crew qualification over the interval, travel, activation cap, parts, CS, predecessors and the
  no-start rule apply to both attempts exactly as to any placement. Safety, parts, expiry, calendar, full-duty and quota
  facts override both attempts immediately with a reason (A43).
- **R16.7 (C24, C43)** No later repair, continuity, neighbourhood or solver candidate may lose or downgrade a commitment
  the current best kept (comparator rule; prompt 15 R15.7). Physical carry-in is not a commitment (it is locked duty); frozen
  goals are independent immutable obligations.
- **R16.8** Every incumbent assignment yields exactly one `CommitmentResult` with outcome in `KEPT, CREW_CHANGED, MOVED,
  DEFERRED, UNSAFE, OUT_OF_HORIZON, COMPLETED, PERFORMED, MERGED` (`PENDING_MOVE` is transient and never persisted). The
  validator's E_COMMITMENT check re-derives each outcome from the placed slot/crew and the incumbent (stage 18).

**Delivery hysteresis**

- **R16.9 (C28)** One state per `(scope, line)`: original date (never changes), current committed date, raw projection,
  pending target, confirmation count, the accepted plan ids already counted, cohort flag, alert, risk.
- **R16.10 (C28, C29)** For each accepted plan of purpose `forecast.delivery_commitment_purpose` (FORECAST; OD-14), the
  projected delivery date of each aircraft is the local (shift timezone) date of its projected finish in that plan
  (unknown finish → projection unknown). Apply `observe` exactly (§6.2): first projection → `ESTABLISHED`; `|delta| < 2` →
  `HOLD` (pending reset; raw risk visible); `delta ≥ 7` → `BAD_NEWS` (changed immediately); otherwise `PENDING` until
  `confirmation_runs` (2) **distinct accepted** replans agree on the target within `tolerance_days` (1) → `CONFIRMED`
  (large improvements wait too); unknown projection → `UNKNOWN` (date held, risk `PROJECTION_UNKNOWN`).
- **R16.11 (C28)** Replayed plans (already counted) change nothing (`REPLAY`, no write); rejected plans never count;
  repeated UI refreshes never count — only distinct accepted plan ids drive confirmations.
- **R16.12 (C29)** Safety alerts are raised immediately as `SAFETY_ALERT` events and never wait for hysteresis.
- **R16.13 (C28)** An aircraft absent from an accepted plan's projections after having a committed date → `COHORT_EXIT`
  event, history kept, `in_cohort = false`; when it returns → `COHORT_REENTRY` event, history restored. Nothing is deleted.
- **R16.14 (C28)** Persistence is atomic per aircraft and plan: the observation (replay key `(ScopeKey, LineNumber,
  AcceptedPlanId)`), its events (dedupe key from plan, line, kind and source version) and the versioned state row are
  written in **one transaction** with an optimistic version check (`focus.usp_RecordDeliveryObservation`); a version
  conflict (THROW 51420) re-reads and re-derives with at most 3 attempts. After all aircraft of a plan are recorded, one
  immutable `focus.DeliveryReceipt` is written; recovery returns that receipt instead of counting the plan again.

## 6. Algorithms and data flow

### 6.1 Defended tasks (`defense_for`)

```text
horizon = policy.commitment.horizon_calendar_days
for each incumbent assignment n (located per R16.2):
    if job verified complete since acceptance:            result COMPLETED ("verified complete since acceptance")
    elif position beyond remaining work:                  result PERFORMED
    elif job or phase missing:                             result UNSAFE ("INCUMBENT_PHASE_MISSING: no matching phase")
    elif offset < 0 or offset >= horizon:                  result OUT_OF_HORIZON ("day offset k is outside 0..horizon-1")
    elif phase already defended by an earlier slot:        result MERGED ("REMAINING_WORK_RESPLIT …")
    else: defended[phase] = DefendedTask(phase, INCA-<sha256(plan id|n)>, shift_id(day, shift), start minute, crew, offset)
```

`start minute` is built from the incumbent's local day, shift number and local start time through the calendar authority
(a shift-3 start after midnight belongs to the next calendar day). Crew ids are rebuilt as `PersonKey(native, namespace).id`.

### 6.2 `observe` (pure; exact)

```python
def observe(state, plan_id, projected, hp, safety_alert=None, version=0):
    if plan_id already in state.counted: return Observation(state, "REPLAY", "accepted plan already counted", ())
    events = []
    if safety_alert and safety_alert != state.alert: events.append(SAFETY_ALERT event)          # never waits
    if projected is None: return done("UNKNOWN", raw_projection=None, risk="PROJECTION_UNKNOWN: …")
    if state.current_date is None:
        events.append(ESTABLISHED); return done("ESTABLISHED", original_date=state.original_date or projected,
                                                current_date=projected, raw_projection=projected, pending_target=None,
                                                confirmations=0, in_cohort=True, risk=None)
    delta = (projected - state.current_date).days
    if abs(delta) < hp.hold_days:
        return done("HOLD", raw_projection=projected, pending_target=None, confirmations=0,
                    risk=f"raw projection {delta:+d} days (held)" if delta else None)
    if delta >= hp.bad_news_days:
        events.append(BAD_NEWS); return done("BAD_NEWS", current_date=projected, raw_projection=projected,
                                             pending_target=None, confirmations=0, risk=None)
    agrees = state.pending_target is not None and abs((projected - state.pending_target).days) <= hp.tolerance_days
    confirmations = state.confirmations + 1 if agrees else 1
    if confirmations >= hp.confirmations:
        events.append(CONFIRMED); return done("CONFIRMED", current_date=projected, raw_projection=projected,
                                              pending_target=None, confirmations=0, risk=None)
    return done("PENDING", raw_projection=projected, pending_target=projected, confirmations=confirmations,
                risk=f"pending {delta:+d} days, {confirmations}/{hp.confirmations} confirmations")
# done(...) appends (plan_id, decision) to counted (bounded history), sets last_plan_id and alert.
```

Event ids: `DEV-<sha256(plan id | line | kind | state version)>` — a replay re-derives the identical id.

### 6.3 Worked hysteresis sequence (A49) — committed date starts at 2026-12-10

| # | Accepted plan | Projection | Delta vs current | Decision | Committed after |
| ---: | --- | --- | ---: | --- | --- |
| 1 | P1 | 2026-12-11 | +1 | HOLD (risk "+1 days (held)") | 2026-12-10 |
| 2 | P2 | 2026-12-12 | +2 | PENDING 1/2, target 12-12 | 2026-12-10 |
| 3 | P3 | 2026-12-13 | +3 (agrees with 12-12 within 1) | CONFIRMED | 2026-12-13 |
| 4 | P4 | 2026-12-19 | +6 | PENDING 1/2, target 12-19 | 2026-12-13 |
| 5 | P5 | 2026-12-20 | +7 | BAD_NEWS (immediate) | 2026-12-20 |
| 6 | P6 | 2026-12-19 | −1 | HOLD | 2026-12-20 |
| 7 | P7 | 2026-12-17 | −3 | PENDING 1/2, target 12-17 | 2026-12-20 |
| 8 | P7 replayed | — | — | REPLAY (no write) | 2026-12-20 |
| 9 | P8 | 2026-12-17 | −3 (agrees) | CONFIRMED | 2026-12-17 |
| 10 | P9 + safety alert | 2026-12-17 | 0 | HOLD + `SAFETY_ALERT` event immediately | 2026-12-17 |

### 6.4 Recording one accepted plan (`DeliveryCommitments.record_accepted_plan`)

```text
if rejected: return DeliveryReceipt(status="REJECTED")                     # never counts
if receipt(plan_id) exists: return it with status "REPLAY"
for line in sorted(projections.keys() ∪ known lines):
    for attempt in 1..3:
        state, version = read(line)                                          # SQL: vDeliveryCommitmentState / row Version
        if plan already counted for this line: break                         # crash replay
        if line not in projections:
            if state.in_cohort and state.current_date: COHORT_EXIT event; in_cohort=false
            else: break
        else:
            obs = observe(state, plan_id, projections[line], hp, alerts.get(line), version)
            if not state.in_cohort and state.current_date: prepend COHORT_REENTRY event; in_cohort=true
        try: usp_RecordDeliveryObservation(scope, line, plan_id, expected_version=version, decision, raw projection,
                                           risk, alert, current/original/pending dates, confirmations, state payload,
                                           observation payload, events JSON, now); break
        except THROW 51420: continue                                        # re-read and re-derive
write focus.DeliveryReceipt(scope, plan_id, aircraft_observed, payload, sha) once
```

The procedure (main agent, `sql/programmability/04_commitments.sql`) returns `ReplayedObservation = 1` without changes
when the observation key exists, inserts the observation, inserts events not already present by `(ScopeKey, DedupeKey)`
into `focus.Event`, inserts or updates `focus.DeliveryCommitment` with `Version = Version + 1` only at the expected version,
and never changes `OriginalDate`.

### 6.5 The incumbent artifact contract (what acceptance must store so defense can work)

The accepted plan payload (stage 19) must carry, for every assignment, the fields `IncumbentPlan` needs — otherwise the next
run cannot defend anything:

| Field | Source | Why |
| --- | --- | --- |
| `line`, `soi`, `phase_kind`, `ordinal` | the assignment's phase identity (native text) | Locate the job and phase in the next snapshot |
| `position` | remaining production minutes of the job from this phase at acceptance | Survive progress write-back re-splits (R16.2) |
| `day`, `shift`, `start_local` | shift start-date label, shift number, local wall-clock start `HH:MM` | Rebuild the exact start through the calendar authority (DST-safe) |
| `crew` | native person ids (BEMS ids as text) | Rebuild `PersonKey(native, namespace)` for attempt 1 |
| `namespace`, `policy_id`, `previous_cutoff`, `scope`, `purpose`, `origin` (LIVE/FIXTURE) | the plan header | Compatibility checks (R16.1) |

The fixture incumbent (`docs/reference/14_SYNTHETIC_FIXTURES.md`: a previous accepted plan with jobs at day offsets 0, 1, 2
and 3 and exact full crews) is recorded through the same accepted-artifact path (`record_accepted_incumbent`, origin
`FIXTURE`) — never injected into the scheduler directly.

### 6.6 What a team lead sees for each outcome (deterministic text, stage 27 renders it)

| Outcome | Template |
| --- | --- |
| `KEPT` | "Kept: same slot <shift> <start>, same crew." |
| `CREW_CHANGED` | "Same slot <shift> <start>, crew changed: <reason from attempt 1, e.g. NOT_QUALIFIED for one member> → alternate full crew." |
| `MOVED` | "Moved <±minutes> to <shift> <start>: <attempt 1 reason>; <attempt 2 reason>." |
| `DEFERRED` | "Not placed: <reason> (both attempts failed: <a1>; <a2>)." |
| `UNSAFE` | "Not placed for safety: <reason, e.g. FLOOR_AFTER_COMMITTED_START — a predecessor, part or station date moved past the committed start>." |
| `OUT_OF_HORIZON` | "Day <k>: outside the 3-day commitment window; re-planned freely." |
| `COMPLETED` / `PERFORMED` / `MERGED` | "Done since the last plan." / "Performed since the last plan." / "Merged into the earlier committed piece." |

Person names never appear in these texts; crew members are referenced by the scoped people projection of the UI.

### 6.7 Where results land

- Task defense outcomes are part of the candidate payload; at acceptance the signer projects them into
  `focus.CommitmentResult` (one row per incumbent assignment, `Ordinal` in deterministic order) and the per-assignment
  `CommitmentOutcome` column of `focus.PlanAssignment` (stage 19).
- Delivery state: `focus.DeliveryCommitment` (head), `focus.DeliveryCommitmentObservation` (one per plan × aircraft),
  `focus.Event` (change events), `focus.DeliveryReceipt` (one per accepted plan).

## 7. SQL Server objects

| Object | Role | Notes |
| --- | --- | --- |
| `focus.vIncumbentAtHead` | read by the scheduler | The accepted head per scope/purpose with policy sha, source run, accepted time and payload |
| `focus.CommitmentResult` | written by the signer projection step | Outcome CHECK must include `PERFORMED` and `MERGED` (see hand-off) |
| `focus.DeliveryCommitment`, `focus.DeliveryCommitmentObservation`, `focus.DeliveryReceipt` | written via `usp_RecordDeliveryObservation` (signer path) | Optimistic version; observation replay key; immutable observations/receipts |
| `focus.Event` | commitment change events (`COMMITMENT_ESTABLISHED`, `COMMITMENT_BAD_NEWS`, `COMMITMENT_CONFIRMED`, `SAFETY_ALERT`, `COHORT_EXIT`, `COHORT_REENTRY`) | Append-only; DedupeKey from the DEV id |
| `focus.vDeliveryCommitmentState` | read by the app and by `record_accepted_plan` | Current row plus the last observation's projection, risk, alert, decision |

## 8. Failure behavior and reason codes

Incumbent: `DISABLED`, `NO_INCUMBENT`, `ARTIFACT_MISSING`, `INCOMPATIBLE_SCOPE`, `INCOMPATIBLE_POLICY`,
`INCOMPATIBLE_SOURCE`, `LOADED`. Defense reasons: `FLOOR_AFTER_COMMITTED_START`, `NO_START_RULE`, `CONCURRENCY_UNMET`,
`FINISH_FIT`, `AFTER_CS_HARD_LATEST`, `POOL_MISSING`, `CALENDAR` (shift no longer eligible), `INCUMBENT_PHASE_MISSING`,
`REMAINING_WORK_RESPLIT`, `SAFETY_OVERRIDE: <cause>`, plus the crew/ledger codes from stage 13 in the attempt texts.
Delivery: `PROJECTION_UNKNOWN`, version conflict 51420 (retried), `REJECTED`, `REPLAY`.

## 9. Tests to write

`tests/unit/test_commitments.py`, `tests/unit/test_hysteresis.py`, `tests/integration/test_incumbent_defense.py`,
`tests/integration/test_delivery_commitments.py` (fixture store and, in CI, the SQL procedure on SQL Server 2022).

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_a42_ready_commitments_dispatched_first` | contested committed jobs at offsets 0/1/2 and an uncommitted competitor → committed placed first in their slots | A42 |
| `test_a42_attempt1_exact_slot_and_crew` | incumbent crew all available → `KEPT`, identical start and crew | A42 |
| `test_a42_attempt2_alternate_full_crew` | one incumbent member absent → `CREW_CHANGED` at the same start with a full eligible crew; attempt 1 text names the absent member's code | A42 |
| `test_a42_day3_is_freely_repacked` | committed job at offset 3 → `OUT_OF_HORIZON`, placed by ordinary priority | A42 |
| `test_a42_minimal_audited_move_then_defer` | slot infeasible for any crew → `MOVED` to the nearest later slot with the signed delta; no feasible slot → `DEFERRED` with reason | A42 |
| `test_a43_only_the_accepted_incumbent_is_used` | a newer *candidate* and a newer file exist → defense uses the accepted head only; fresh process reload gives the same result | A43 |
| `test_a43_safety_overrides_defense` | late part / expired cert / changed calendar → `UNSAFE` with the specific reason, never forced | A43 |
| `test_incumbent_compatibility_checks` | policy changed → `INCOMPATIBLE_POLICY`; incumbent cutoff after snapshot → `INCOMPATIBLE_SOURCE`; nothing defended | A43 |
| `test_progress_resplit_matches_by_position` | written-back progress renumbers remaining work → the committed piece is found by position; a folded piece is `MERGED`; work done since acceptance is `PERFORMED` | C24 |
| `test_no_candidate_may_downgrade_a_kept_commitment` | a cheaper neighbourhood candidate changes a KEPT task's crew → rejected by the comparator | C24 |
| `test_every_incumbent_assignment_has_one_result` | N incumbent assignments → N results, outcomes in the allowed set, `PENDING_MOVE` absent | R16.8 |
| `test_a49_hysteresis_sequence` | the §6.3 table → exact decisions, dates and events | A49 |
| `test_a49_improvements_also_wait` | −3 once → PENDING; −3 again → CONFIRMED | A49 |
| `test_a49_safety_alert_immediate` | alert with delta 0 → `SAFETY_ALERT` event in the same observation | A49 |
| `test_a50_replay_and_reject_do_not_count` | replay P2 → REPLAY, no write, confirmation count unchanged; rejected plan → no state change | A50 |
| `test_a50_cohort_exit_and_reentry_keep_history` | aircraft absent from P4 → COHORT_EXIT; present in P5 → COHORT_REENTRY and history intact | A50 |
| `test_a50_crash_after_event_before_ack_recovers_once` | crash between observation write and receipt → rerun returns the stored receipt; one event per change | A50 |
| `test_version_conflict_rereads_and_rederives` | concurrent writer bumps the version → 51420 → retry derives from the new state; at most 3 attempts | A50 |
| `test_sql_procedure_replay_is_noop` (CI, SQL Server 2022) | call `usp_RecordDeliveryObservation` twice with the same key → second returns `ReplayedObservation = 1`, no rows added | A50 |
| `test_original_date_never_changes` | ESTABLISHED then BAD_NEWS then CONFIRMED → `OriginalDate` equals the first projection throughout (procedure never updates it) | C28 |
| `test_events_dedupe_by_version_derived_id` | the same accepted plan observed twice after a crash → one `focus.Event` row per change (DedupeKey from the DEV id) | A50 |
| `test_unknown_projection_holds_and_shows_risk` | finish unknown in the accepted forecast → decision `UNKNOWN`, committed date held, risk `PROJECTION_UNKNOWN` shown | C28 |
| `test_scopes_are_isolated` | two scopes with the same line number → independent states, versions and receipts | C28 |
| `test_e_commitment_rederives_outcomes` (with stage 18) | candidate reports KEPT for a task whose crew changed → E_COMMITMENT `COMMITMENT_MISREPORTED`; missing result → `COMMITMENT_RESULT_MISSING` | A47 |
| `test_incumbent_artifact_carries_defense_fields` (with stage 19) | accepted plan payload has line, soi, kind, ordinal, position, day, shift, start_local, crew, namespace for every assignment | R16.1 |
| `test_dst_start_rebuilt_from_local_time` | incumbent S1 06:00 on the day after a DST change → defended start = the real 06:00 local instant, not a shifted minute | C24 |

## 10. Lessons from the first build

1. **Positions, not ordinals.** Written-back progress renumbers a job's remaining pieces; matching incumbents by ordinal
   pointed at the wrong piece. Match by remaining production minutes; record `PERFORMED` and `MERGED` honestly.
2. **Feasible commitments first.** Dispatching a failed commitment at its committed priority blocked feasible ones; the
   requeue rule fixed it.
3. **Stability is measurable.** In a 50-aircraft replay, keeping accepted slots was not what cost money — dispatch order
   was (see prompt 17). Defended commitments were unchanged across repair and full solve.
4. **Events without state are lies.** An event written without its state change (crash between them) showed users a
   change that never happened; the one-transaction procedure and outbox acknowledgement fixed it.
5. **Only distinct accepted plans count.** UI refreshes and replays had inflated confirmations in early drafts.
6. **The first build's SQL CHECK on outcomes omitted `PERFORMED` and `MERGED`**, which the code produced; the rebuild's
   schema must include them.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_commitments.py tests/unit/test_hysteresis.py tests/integration/test_incumbent_defense.py tests/integration/test_delivery_commitments.py
python -m focus.cli schedule --source-run <demo run> --policy <id> --purpose EXECUTABLE   # with the fixture incumbent loaded
```

Evidence (`evidence/16/REPORT.md`): the demo's commitment results table (each outcome with both attempt texts), the
§6.3 sequence observed, replay/reject/cohort/crash cases, and the SQL procedure test output from SQL Server 2022. STATUS.json
stage 16 → `fixture_verified`.

## 12. Do not

- Do not load an incumbent from memory, a candidate, a stage or a file timestamp.
- Do not force a defended placement past a safety, part, expiry, calendar, duty or quota fact.
- Do not let any later candidate downgrade a kept commitment.
- Do not count replays, rejected plans or refreshes as confirmations; do not delay bad news or safety alerts.
- Do not delete commitment history when an aircraft leaves the cohort.
- Do not confuse task commitments with frozen goals or with carry-in.

## 13. Hand-off

Stage 17 uses `repair_hints()` and the same defense in repair mode. Stage 18 implements E_COMMITMENT (required on FINAL,
skipped → invalid when the incumbent is not supplied). Stage 19 writes `focus.CommitmentResult` and calls
`record_accepted_plan` on the signer path after each accepted FORECAST plan. Stages 26–27 show outcomes (Team Lead,
Commitments view) and delivery state (Management, Project, Commitments). Schema note for the main agent:
`CK_CommitmentResult_Outcome` must list `PERFORMED` and `MERGED`, and `CK_CommitmentResult_Assignment` must allow them
without a new assignment.
