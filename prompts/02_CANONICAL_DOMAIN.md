# Prompt 02 — Canonical domain: identity, time, money, serialization and deterministic ids

> Stage 02 of 31 · Needs: 01 · Produces: `focus/domain.py`, `focus/ids.py`, `focus/timebase.py`, `focus/money.py`,
> `focus/codec.py`, `focus/reasons.py`, `focus/contracts/{runs,planning,events,evaluation}.py`, unit tests ·
> Requirement IDs: C60 (and the identity/units foundations of C01–C70) · Acceptance cases: A04, A90 (domain part)

## 1. Why this stage matters

Every later stage exchanges the same facts: jobs, phases, people, pools, intervals, money, plans, goals, events and
evaluations. If two modules disagree about units (person-minutes vs elapsed minutes), identity (the same shop order on
two aircraft) or time (local vs UTC, DST), the scheduler, validator, scoring and dashboards silently diverge. The first
build fixed this with one immutable domain model, exact money and canonical hashing; it then lost consistency between
its code ids (digest strings) and its SQL ids (`uniqueidentifier`). This stage builds the one domain model and the one
id scheme used everywhere, including SQL.

## 2. Read first

- `docs/reference/02_ARCHITECTURE.md` (module map) and `docs/reference/04_DECISIONS_AND_LESSONS.md` D-04 … D-08, R-04.
- `docs/sql/00_SCHEMA_GUIDE.md` §3 (conventions) and §4 (id prefixes).
- `docs/reference/05_ECONOMIC_OBJECTIVE.md` §4 (exact money) and `docs/reference/10_PIPELINE_AND_OPERATIONS.md`
  (shift clock and time zone).

## 3. Inputs you can rely on

Stage 01's package skeleton, policy registry loader and test harness. No database is needed in this stage.

## 4. Deliverables

| Module | Contents |
| --- | --- |
| `focus/domain.py` | Frozen dataclasses (`@dataclass(frozen=True, slots=True)`) for every contract in §6.1, with `__post_init__` validation. |
| `focus/ids.py` | `digest_id(prefix, identity) -> str`, the prefix registry, `IdCollisionError`, transport-id index (`TransportIndex`). |
| `focus/timebase.py` | `to_minute(dt) -> int`, `from_minute(m) -> datetime`, `ceil_minute(dt)`, `local_to_utc(date, hh_mm, tz)`, `next_local_midnight(date, tz)`, `start_of_local_day(date, tz)`, `Interval`. |
| `focus/money.py` | `cents_from_decimal_string(s) -> Fraction`, `Money` helpers, `format_usd(Fraction)` (display only, half-up). |
| `focus/codec.py` | `canonical_bytes(obj) -> bytes`, `decode_canonical(b, schema) -> obj`, `content_sha256(obj) -> str`, `Envelope`, schema registry with `schema_version`. |
| `focus/reasons.py` | The registry of stable reason codes (namespaced, documented), `RuleDecision`. |
| `focus/contracts/*.py` | Typed protocols (interfaces) for repositories and services named in §6.4. |
| `tests/unit/test_domain_*.py` | The tests of §9. |

## 5. Rules

1. **MUST** represent every instant as an aware UTC `datetime`; constructing a domain object with a naive datetime
   raises `NaiveDatetimeError`. Intervals are half-open `[start, end)` with `start < end` (C60 foundation).
2. **MUST** convert instants once to **integer minutes since the Unix epoch** inside the engine (`to_minute`). A source
   timestamp with seconds becomes a "not before" floor by **ceiling** to the minute (D-04). DST is handled by actual
   instants: local shift boundaries are built independently with `zoneinfo` and converted to UTC — never a packed
   1,440- or 1,470-minute day.
3. **MUST** keep person effort and elapsed minutes in different fields and different types where practical
   (`PersonMinutes`, `ElapsedMinutes` NewTypes); a function that multiplies elapsed by crew size states it in its name.
4. **MUST** represent money as integer cents or `fractions.Fraction` cents. Floats are rejected by the codec. A source
   decimal string (`decimal(19,4)` dollars) converts exactly: `Fraction(Decimal(s)) * 100`. Display rounding (half-up to
   the cent or dollar) happens only at presentation (D-05, C42).
5. **MUST** keep company native keys byte-for-byte: no `strip`, `casefold`, suffix removal or numeric coercion as an
   implicit join rule. An omitted source revision is `None`, never `""` or a fabricated value (D-07).
6. **MUST** derive every FOCUS id deterministically: `PREFIX-` + lowercase hex SHA-256 of the canonical encoding of the
   identity tuple (or of the canonical payload for immutable artifacts). Ids are `str` of at most 80 characters and match
   `^[A-Z]{2,5}-[0-9a-f]{64}$`. The same input always yields the same id; construction detects collisions (two different
   identities mapping to one id) and raises (C60, A90).
7. **MUST** keep the same SOI on two lines, or in two revisions, as two distinct `JobKey`s and two distinct transport ids
   everywhere (A04).
8. **MUST** serialize canonically: UTF-8, `sort_keys=True`, `separators=(",", ":")`, `ensure_ascii=False`,
   `allow_nan=False`; `Decimal` as a string; `Fraction` as `{"num": n, "den": d}` reduced with `den > 0`; `date` as
   `YYYY-MM-DD`; `datetime` as RFC 3339 UTC with `Z` and the source precision preserved (microseconds only when present).
   Decoding rejects duplicate keys, unknown fields (per schema), non-finite numbers and floats where exact types are
   declared (D-06).
9. **MUST** hash the canonical payload excluding the record's own hash and signature fields:
   `content_sha256 = sha256(canonical_bytes(payload)).hexdigest()`.
10. **MUST** distinguish *unknown* from *empty* and from *zero* in every contract: `None` means unknown/not applicable;
    an empty tuple means a known empty set; `0` is a known zero.
11. **MUST** make every domain object immutable and every collection a tuple or `frozenset`; mutation happens by
    constructing new objects.
12. **MUST NOT** import Flask, database drivers, the optimizer or any optional package from the domain modules; the domain
    is pure and importable in milliseconds.

## 6. Algorithms and data flow

### 6.1 Contracts (fields are exact; add only fields the reference pages require)

```text
IDENTITY
JobKey(site:str, program:str, line:int, native_id:str, revision:str|None, operation:str|None,
       effective_from:date|None, effective_to:date|None)                       → transport id JOB-…
PhaseKey(job:JobKey, kind: WORK|IP_QA|FINAL_QA|OTHER_BUYOFF|RELEASE, ordinal:int, segment:int|None) → PHS-…
PersonKey(native_id:str, authority_namespace:str)          # never includes team; synthetic people use namespace "virtual:<team>"
PoolKey(site:str, team:str, shift_date:date, shift_number:1|2|3, source_run_id:str)                → POOL-…

BASE
Interval(start:datetime, end:datetime)                                   # aware UTC, start < end, half-open
EvidenceRef(dataset_id, ordinal, revision, query_sha, schema_sha, content_sha, source_clock, source_timezone, source_run_id)
RuleDecision(code:str, status: allowed|denied|unknown, reason:str, evidence:tuple[EvidenceRef,...])
Policy(id, key, revision, scope, purpose, status, values: Mapping[str, PolicyValue], sha)   # PolicyValue(value, unit, authority, ref)
RequirementBundle(groups: tuple[tuple[str,...],...], role:str, count:int, census: required|affirmatively_none|unknown, evidence)
Holding(person, cert, status, valid_from:datetime|None, valid_to:datetime|None, revoked_at:datetime|None, parse_status, evidence)
Availability(person, pool, intervals:tuple[Interval,...], other_duty, ot_intervals, regular_cap, ot_cap, presence, basis, evidence)
Shift(id, site, shift_date, number, bounds:Interval, regular_windows, protected_windows, ot_windows,
      regular_minutes, ot_minutes, no_start_after:datetime, calendar_revision)

SOURCE
SourceDataset(id, run_id, name, source_object, mandatory, receipt_status, rows_captured, query_sha, schema_sha,
              content_sha, captured_at, source_timezone, freshness_hours)
SourceRun(id, scope, idempotency_key, mode, status: CAPTURING|COMPLETE|REJECTED, cutoff, capture_start, capture_end,
          datasets, manifest_sha)
PlanningSnapshot(id, source_run_id, policy_id, namespace, census, jobs, phases, edges, durations, role_demands,
                 requirements, holdings, pools, availability, calendars, shifts, raw_cs_rows, cs_facts, shortages,
                 release_milestones, rework_links, economics, carry_in, incumbent_plan_id, readiness_gaps, transport_index, sha)

WORK / GRAPH
Job(key, status, team, station, model, customer, parent_key, rework_class, flow_standard, total_mechanics,
    earliest, actual_start, actual_complete, performed_elapsed, remaining_elapsed, disposition, reasons)
Phase(key:PhaseKey, id, job, line, kind: WORK|IP_QA|FINAL_QA|OTHER_BUYOFF|RELEASE, ordinal, sequence_in_job,
      elapsed_minutes, standard_person_minutes, parent_elapsed_minutes, role_demands, status: OPEN|COMPLETE,
      actual_start, actual_end, is_parallel_branch, buyoff_kind, hold_after_work_minutes, hold_evidence,
      retained_crew_from, label)                      # full contract: prompt 12 §4
Edge(id, pred:NodeId, succ:NodeId, type: FS|SS|FF|SF|CONCURRENT|NONCONCURRENT, lag_minutes:int, hard:bool,
     basis: TEMPLATE|REWORK|PART|QA|SEGMENT, rule:str, raw_type:str|None, evidence)
     # NodeId = a PHS- phase id or a REL- release-milestone id; rule = SOURCE_PNET | BRIDGED_PNET | REWORK_INJECTED |
     # REWORK_CONTINUATION_HOLD | REWORK_CLOSURE_HOLD | REWORK_REOPENED_ROOT | PART_RELEASE | QA_PARALLEL_BRANCH |
     # AND_RELEASE | PHASE_CHAIN (persisted in focus.SnapshotEdge.Basis); id = digest_id("EDG", (pred, succ, type, lag, rule))
     # — hardness is merged, not identity (prompt 11 §4.1)
ReleaseMilestone(id, kind: PART|QA|REWORK|ENGINEERING, scope_keys, forecast_at, ready_at,
                 status: unknown|conditional|confirmed|revoked, precision: TIMESTAMP|DATE, evidence)
                 # id REL-…; a REVOKED milestone blocks again (DC-04: an unknown date blocks every plan; a reopened
                 # part blocks the EXECUTABLE plan only; reopened with no ETA/ECD → UNKNOWN_ECD)
ReworkLink(line, child_job, child_soi, root_soi, parent_soi, root_job, rework_class, child_source_status,
           link_status: LINKED|QUARANTINED|UNRESOLVED, injection_basis: REWORK_INJECTED|REWORK_CONTINUATION_HOLD|
           REWORK_CLOSURE_HOLD|REWORK_REOPENED_ROOT|NONE, defect_origin_team, reasons, evidence)   # prompt 11 §4
DurationEstimate(phase, elapsed_minutes, standard_person_minutes, basis, statistic, n, crew_profile, method, policy_id)
CSFacts(line, station, mbu, load_id, earliest_at, gate_date, hard_latest_at, due_proxy_at, raw_fields, semantics_status, evidence)

PLAN
CrewRole(person, role, qualification_sha, availability_id)
Assignment(id, phase, segment, start, end, shift_id, pool, crew:tuple[CrewRole,...], purpose, release_ids,
           duration_estimate_id, conditional_reasons)
Duty(person, start, end, kind: WORK|TRAVEL|TOOL|WAIT|OTHER|CARRY_IN, from_line, to_line, assignment_id,
     regular_minutes, ot_minutes, shift_id)
CandidatePlan(id, snapshot_id, purpose: EXECUTABLE|FORECAST|SCENARIO, mode: FULL_SOLVE|REPAIR, assignments, duties,
              dispositions, aircraft_outcomes, commitment_results, objective_key, receipt, global_optimality_proven:bool, sha)
ValidationReceipt(id, candidate_id, kind, snapshot_sha, policy_sha, content_sha, validator_version, checks, violations,
                  required_skips, valid)
PublishedPlan(id, stage_id, candidate_id, readback_validation_id, scope, purpose, content_sha, key_id, signature,
              projection_manifest_sha, accepted_by, accepted_at)
FrozenGoal(id, plan_id, team, shift_id, window, ot_window, units:tuple[EarningUnit,...], b0, membership_sha)
EarningUnit(id, job, phase, segment, standard_person_minutes, gate_basis, effective_gate_date, behind_factor, recognition_value)

EVENTS / EVALUATION
LifecycleEvent(id, feed, origin: SOURCE|REPORTED|DERIVED, kind, work, person, effective_at, recorded_at, observed_at,
               ingested_at, source_sequence, source_revision, verified, supersedes, evidence)
DisruptionClaim(id, goal_id, units, cause, status, attribution, origin_team, executing_team, notes, reported_by, reported_at)
ExcusalDecision(id, goal_id, claim_ids, approved_units, decision, review_track, authority, authority_role, decided_at, supersedes)
Evaluation(id, series, kind: GOAL|AGGREGATE, revision, cutoff, knowledge_time, policy_id, components, status, score, grade, reasons)
RecognitionEvent(id, dedupe_key, type, team, goal_id, units, value, revision, supersedes, policy_id)
```

### 6.2 Deterministic ids

```python
def digest_id(prefix: str, identity: object) -> str:
    if prefix not in PREFIXES:                       # registry from docs/sql/00_SCHEMA_GUIDE.md §4 (+ Gridiron's)
        raise UnknownIdPrefix(prefix)
    return f"{prefix}-{hashlib.sha256(canonical_bytes(identity)).hexdigest()}"
```

Identity tuples are documented next to each contract (e.g. `RUN` = `(scope, idempotency_key)`, `CND` = canonical
candidate payload, `GOAL` = `(plan_id, team, shift_id)`, `UNIT` = `(goal_id, phase_id, segment)`). `TransportIndex`
maps transport ids ↔ native keys for one snapshot and raises `IdCollisionError` when two keys produce one id.

### 6.3 Time helpers

```python
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
def to_minute(dt):    _require_aware(dt); return (dt - EPOCH) // timedelta(minutes=1)           # floor for instants on minute boundaries
def ceil_minute(dt):  m = to_minute(dt); return m + (1 if dt != from_minute(m) else 0)          # "not before" floors
def local_to_utc(d, hh_mm, tz):   return datetime.combine(d, time.fromisoformat(hh_mm), ZoneInfo(tz)).astimezone(UTC)
def next_local_midnight(d, tz):   return datetime.combine(d + timedelta(days=1), time(0), ZoneInfo(tz)).astimezone(UTC)
def start_of_local_day(d, tz):    return datetime.combine(d, time(0), ZoneInfo(tz)).astimezone(UTC)
```

`next_local_midnight(d)` returns the local midnight that **ends** day `d`; `start_of_local_day(d)` returns the local
midnight that **begins** it. Use them deliberately, always in the plant zone (`America/New_York` via policy
`shift.timezone`, never UTC):

| Date-only fact | Instant | Why |
| --- | --- | --- |
| Part ECD (forecast arrival date) | `next_local_midnight(ecd)` | Conservative: the part may arrive any time that day (`11_PRECEDENCE_REWORK_AND_PARTS`). |
| CS earliest (load) date | `start_of_local_day(load_date)` | Work is authorized from that date (subject to OD-05 date semantics). |
| Delivery due | `next_local_midnight(CS744_unload_date + 2 days)` | Owner decision OD-06/D-31: the end of that local day. Unload 2026-03-08 → due 2026-03-11 00:00 America/New_York = 2026-03-11T04:00:00Z (A74). |
| Certificate expiry (inclusive) | `next_local_midnight(expiry_date)` as exclusive `valid_to` | A cert valid through a date covers all shifts that end by that local midnight (`07_CERTIFICATION_AND_ELIGIBILITY`). | Ambiguous and nonexistent local times around DST follow `zoneinfo`'s `fold=0`
rule and are covered by tests.

### 6.4 Service protocols (implemented in later stages, declared here)

`Eligibility.check(person, role, phase, interval, snapshot) -> RuleDecision` · `Calendar.eligible(line, shift, snapshot)
-> RuleDecision` · `Graph.release_requirements(phase, snapshot)` · `Duration.resolve(phase, policy, snapshot)` ·
`DutyLedger.try_insert/remove/swap(...) -> MutationResult` · `CrewSelector.find_full_crew(...) -> Crew | Reasons` ·
`EconomicsRegistry.derive_priority_weights(completions) -> dict[int, WeightRecord]` · `EconomicsEvaluator.evaluate(plan,
snapshot)` · `MaxOptimizer.optimize(snapshot, budget, incumbent) -> CandidatePlan` · `IndependentValidator.validate(snapshot,
plan, purpose) -> ValidationReceipt` · `Publication.stage/readback/accept/finalize` · `Dispatch.check(action, current)` ·
`Performance.evaluate(goals, events, decisions, cutoff, policy) -> Evaluation` · repository protocols for every table
family in `docs/sql/INDEX.md` (one interface, a fixture implementation and a SQL implementation in stage 04).

## 7. SQL Server objects

None created here, but ids, types and units must map exactly onto the SQL conventions: ids → `varchar(80)`; instants →
`datetime2(6)` UTC; dates → `date`; exact quantities → canonical payloads with `…Display` decimal projections; payload
bytes → `PayloadGzip`/`Payload` with `ContentSha` over the uncompressed canonical bytes.

## 8. Failure behavior and reason codes

`NAIVE_DATETIME`, `INTERVAL_EMPTY_OR_REVERSED`, `NONFINITE_NUMBER`, `FLOAT_NOT_ALLOWED`, `DUPLICATE_JSON_KEY`,
`UNKNOWN_FIELD`, `SCHEMA_VERSION_UNSUPPORTED`, `ID_COLLISION`, `UNKNOWN_ID_PREFIX`, `NATIVE_KEY_ALTERED`. Each is a typed
exception carrying the code; nothing is silently coerced.

## 9. Tests to write

- `test_same_soi_two_lines_two_keys` — GIVEN SOI `DEMO-ORDER01` on lines 1301 and 1302 WHEN keyed THEN two JobKeys, two
  transport ids, and both survive a canonical round trip (A04).
- `test_revision_omission_is_preserved` — GIVEN a job with revision `None` and one with `""` THEN different keys; no fabricated revision.
- `test_digest_ids_are_deterministic` — GIVEN the same identity twice THEN the same id; GIVEN a different identity THEN a different id (A90).
- `test_transport_index_detects_collision` — GIVEN a forced collision via a stub hash THEN `IdCollisionError`.
- `test_canonical_bytes_are_stable` — GIVEN dicts with different insertion order THEN identical bytes and sha.
- `test_decode_rejects_duplicates_unknown_fields_and_nan` — duplicate key, unknown field, `NaN`, float in an exact field → errors.
- `test_fraction_and_decimal_encoding` — `Fraction(5828243, 1440)` ⇄ `{"num":5828243,"den":1440}`; `Decimal("58282.4300")` ⇄ `"58282.4300"`.
- `test_money_from_decimal_string_is_exact` — `"58282.43"` → `Fraction(5828243, 1)` cents; never a float.
- `test_naive_datetime_rejected` and `test_interval_half_open`.
- `test_dst_shift_boundaries` — S1 06:00 local on 2026-03-08 and 2026-11-01 convert to the correct UTC instants; S3 on
  2026-03-07 (23:00 → 06:00 across the spring change) has 6 physical hours, not 7.
- `test_due_instant_end_of_local_day` — unload 2026-03-08 → due 2026-03-11T04:00:00Z; unload 2026-10-28 → due 2026-10-31T04:00:00Z (A74).
- `test_ceil_minute_floors` — 10:00:00 → 600-minute boundary unchanged; 10:00:01 → next minute.
- `test_domain_import_is_pure` — importing `focus.domain`, `focus.codec`, `focus.ids` does not import Flask or a DB driver.

## 10. Lessons from the first build

- Code ids were prefixed digests while SQL used `uniqueidentifier`; the live adapter needed a mapping layer that never
  got built. Here ids are one format everywhere (R-04).
- Converting `nvarchar` JSON to `varbinary` in SQL stored UTF-16 bytes, so stored payload hashes could never match the
  canonical UTF-8 bytes. Payloads cross into SQL as base64 of the exact canonical bytes (see `sql/programmability/03`).
- A packed synthetic day length was proposed once to simplify shift math; it breaks on every DST change. Use real instants.
- "Unknown" and "zero" were conflated in early economics code; the objective then preferred plans that hid aircraft.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_domain_*.py
python -c "import time,importlib;t=time.time();importlib.import_module('focus.domain');print(round(time.time()-t,3))"   # well under 0.5 s
python tools/check_imports.py --pure focus.domain focus.codec focus.ids focus.timebase focus.money
```

All pass; evidence records the canonical sha of a reference object (commit it as a golden value), the DST test outputs
and the A04/A90 results. Mark stage 02 `fixture_verified`.

## 12. Do not

- Do not use `float` for money, durations or scores anywhere.
- Do not use `uuid4()` for any FOCUS id.
- Do not normalize native keys "to make joins work"; report the mismatch instead.
- Do not add convenience defaults to contracts (a default of `0` for an unknown quantity is a defect).

## 13. Hand-off

Stage 03 builds the runtime on these contracts; stage 04 maps them onto SQL Server tables with exactly these id, time and
payload conventions.
