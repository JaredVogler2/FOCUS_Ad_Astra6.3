# Prompt 07 — Workforce: people, teams, org chart, pools, availability, team inference

> Stage 07 of 31 · Needs: 06 (admitted source runs, the admission-step and projection framework, the derived-dataset
> hook) · Produces: `focus/data/team_inference.py` (derived dataset `team_inference` through the SQL procedure
> `focus.usp_InferMechanicTeams`), `focus/data/workforce.py` (people, effective assignments, roster, attendance,
> leave, overtime, carry-in, conflicts, team authority; admission step `workforce`), `focus/data/org.py` (D-25 org
> chart), `focus/data/pools.py` (pure pools, availability, activation caps; admission step `pools`),
> `focus/simulation/pools.py` (virtual MHE/PSC/TST support), `focus/data/workforce_projection.py` (S06 workforce
> projections), CLI `workforce pools|person|inference`, tests · Requirement IDs: C06, C07, C17, C35 · Acceptance cases:
> A08, A09, A10, A37, A64, A241, A242, A247, A250

## 1. Why this stage matters

FOCUS schedules named people. Every crew the engine books must come from **the** pure pool of the job's team for that
shift and day, and the pool must contain exactly the people who are rostered there, assigned there at the shift start,
not on leave, not marked absent, and — for executable plans — admitted by the attendance rules. If a pool contains a
person twice, a person who is also in another team's pool, an inferred "nominal" member treated as present, or a
synthetic support person in an executable plan, then the plan promises work the floor cannot do. If the activation cap
is computed on the wrong denominator, the 85% rule the owner set is silently broken.

The first build computed team inference in SQL that no code ever executed, read the **previous** run's inference into a
new snapshot, stored UTF-16 payloads, raised `ASSIGNMENT_FEED_EMPTY` only for a literally empty table, built pools for
past days, and described the activation cap as a simultaneity limit in its docs while the code capped distinct
activated people. This stage builds the workforce side exactly once, from the admitted run, with every rule owned by
one module and proved on SQL Server.

## 2. Read first (exact files and sections in this repository)

| Read | Why |
| --- | --- |
| `docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md` §0–§2, §5, §6, §7, §9, §11.6–§11.7, §12, §13 | The normative rules this stage implements (people, inference, conflicts, pools, caps, virtual support) |
| `docs/reference/09_DATA_SOURCES.md` §2.3 (identity), §2.4 (time, as-of visibility), §4.3 `clock_observations`, §4.8–§4.9 | Capture rules, person keys, zones, feed semantics and gap codes of every dataset used here |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` §1, G15, G19, G24 | Capabilities per purpose; the constraint groups this stage feeds |
| `docs/reference/03_POLICY_REGISTRY.md` rows `workforce.*`, `activation.*`, `support.*`, `shift.timezone`, `shift.maximum_ot_minutes`, `qualifications.projection_horizon_days` (new) | Values and authority labels; code reads them from the registry, never from this prompt |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` A08, A09, A10, A37, A64 and `07_CERTIFICATION_AND_ELIGIBILITY.md` §12 (A241, A242, A247, A250) | Exact acceptance wording |
| `docs/sql/06_focus_snapshot_workforce.md` (generated) and `schema/tables/06_focus_snapshot_workforce.yaml` | Every S06 table, column and CHECK constraint you write |
| `sql/programmability/07_workforce_eligibility.sql`, `sql/tests/07_eligibility_test.sql` | The team-inference procedure and views (already written and engine-verified: install them, do not rewrite them) |
| `prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md` §4 (modules), §6.2 (capture order, derived datasets), §6.4 (admission), §6.9 (projections) | The framework you register with |
| `prompts/02_CANONICAL_DOMAIN.md` §6.1–§6.3 | `PersonKey`, `PoolKey`, `Availability`, `digest_id`, time helpers |
| `prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md` §4 (`Shift`, `build_shift`, `shifts_between`) | The shift geometry the pools step consumes (built later; see §6.1) |

## 3. Inputs you can rely on (from earlier stages)

- **Stage 02:** `PersonKey(native_id, authority_namespace)`, `PoolKey(site, team, shift_date, shift_number,
  source_run_id)`, `digest_id(prefix, identity)` with prefixes `PER`, `POOL` (and `AVL`, registered in
  `docs/sql/00_SCHEMA_GUIDE.md` §4), `Purpose` (`EXECUTABLE`, `FORECAST`, `SCENARIO`), integer UTC minutes,
  `start_of_local_day`, `next_local_midnight`, canonical JSON and SHA-256.
- **Stage 04:** the SQL and fixture repository protocol, the migration runner that installs `sql/ddl/*.sql` and
  `sql/programmability/*.sql` (including `07_workforce_eligibility.sql`), the roles of `schema/roles.yaml`
  (`focus_source_worker` has `EXECUTE` on `focus.usp_Infer*`; `focus.TeamInference` is written only by the procedure).
- **Stage 05:** dataset registry, readers with explicit projections, the census (`job_index`, job team), timezone policy
  (`FOCUS_SOURCE_TIMEZONE_MAP_JSON` per dataset, `SOURCE_TIMEZONE_POLICY_MISSING`), strict value parsing
  (`BAD_BOOLEAN`, `SOURCE_ROW_INVALID`).
- **Stage 06:** `acquire_admit`, `register_derived_dataset(name, producer)`, `AdmissionContext` (captures, census, policy,
  tz, cutoff, mode, book, gaps, sections), `AdmissionStep` (`name`, `order`, `requires`, `apply`), `StepResult`,
  `DispositionBook.flag_executable_only`, `Gap`, `register_projection` / `register_columns`, the projection manifest,
  `SourceDataset` storage and readback hashing.

## 4. Deliverables (modules, functions, tables, CLI commands, endpoints — exact names)

### 4.1 `focus/data/team_inference.py` — the derived dataset `team_inference` (C07)

```python
ALGORITHM_VERSION = "S07-plurality-v2"

@dataclass(frozen=True)
class InferenceRow:
    person_key: str; inferred_team: str | None; basis: str            # LABOR_PLURALITY | DEPT_FALLBACK | UNKNOWN
    evidence_count: int; total_evidence_count: int; teamless_evidence_count: int
    effort_minutes: Decimal; top_share: Decimal | None; is_tie: bool
    runner_up_team: str | None; runner_up_count: int | None
    window_start: datetime; window_end: datetime; first_evidence: datetime | None; last_evidence: datetime | None
    acctg_dept_cd: str | None; evidence_covered_through: datetime | None
    legacy_team: str | None; legacy_source: str | None; algorithm_version: str; evidence_sha: str

def produce_team_inference(store, run: RunHandle, policy: Policy) -> DerivedCapture: ...   # registered at import
def canonical_readback_text(rows: Sequence[InferenceRow]) -> str: ...                   # docs/reference/07 §5.6
def readback_sha(rows: Sequence[InferenceRow]) -> str: ...                              # sha256(utf-8(text)) hex
def reference_inference(observations, hr_rows, dept_refs, legacy_rows, *, cutoff: datetime,
                        cutoff_local_date: date, window_days: int, covered_through: datetime | None
                        ) -> list[InferenceRow]: ...                                   # pure Python mirror (fixture store + contract)
```

`register_derived_dataset("team_inference", produce_team_inference)` runs when the module is imported by the
acquisition registry. The **SQL store** executes the procedure (§6.2); the **fixture store** has no SQL Server and calls
`reference_inference` on the run's stored captures. Both must produce identical rows and the identical digest for the
same inputs (adapter parity, A100).

### 4.2 `focus/data/workforce.py` — admission step `workforce` (order 7)

```python
@dataclass(frozen=True) class Person:            id: str; key: PersonKey; bems_id: str; namespace: str; origin: str
                                                 synthetic: bool; purpose_scope: str; sources: frozenset[str]   # ROSTER|ASSIGNMENT|INFERENCE|ATTENDANCE|VIRTUAL
@dataclass(frozen=True) class EffectiveAssignment: person: str; seq: int; team: str; role: str; superintendent: str | None
                                                 start: datetime; end: datetime | None; source_timezone: str
                                                 raw_from: datetime; raw_to: datetime | None; basis: str
@dataclass(frozen=True) class RosterSpan:         person: str; seq: int; team: str; shift_number: int; role: str | None
                                                 site: str | None; from_date: date; to_date: date | None; evidence: str | None
@dataclass(frozen=True) class AttendanceMark:     person: str; day: date; shift_number: int; present: bool
                                                 hours: Decimal | None; source: str; loaded_at: datetime
@dataclass(frozen=True) class LeaveMark:          person: str; day: date; shift_number: int; evidence: str | None
@dataclass(frozen=True) class LockedDuty:         id: str; person: str; start: datetime; end: datetime; kind: str
                                                 line: int | None; evidence: str | None            # carry-in and non-leave exceptions
@dataclass(frozen=True) class OtAuthorization:    team: str; shift_number: int; from_date: date; to_date: date
                                                 minutes: int; authority: str | None; evidence: str | None
@dataclass(frozen=True) class WorkforceConflict:  person: str; seq: int; code: str; shift_date: date | None
                                                 shift_number: int | None; detail: str
@dataclass(frozen=True) class TeamAuthority:      person: str; inferred_team: str | None; inference_basis: str | None
                                                 is_tie: bool; is_stale: bool; effective_team: str | None
                                                 effective_basis: str; review_reason: str | None
@dataclass(frozen=True) class WorkforceFacts:     people: Mapping[str, Person]; by_native: Mapping[tuple[str, str], str]
                                                 assignments: tuple[EffectiveAssignment, ...]; roster: tuple[RosterSpan, ...]
                                                 attendance: Mapping[tuple[date, int, str], AttendanceMark]
                                                 attendance_days: frozenset[date]; leave: frozenset[tuple[str, date, int]]
                                                 locked_duty: tuple[LockedDuty, ...]; ot: tuple[OtAuthorization, ...]
                                                 base_conflicts: Mapping[str, tuple[WorkforceConflict, ...]]   # ASSIGNMENT_/ROSTER_CONFLICT
                                                 inference: Mapping[str, InferenceRow]
                                                 org_chart: tuple[OrgChartEntry, ...]; production_day: date; notes: tuple[Note, ...]

class WorkforceStep:            # AdmissionStep
    name = "workforce"; order = 7; requires: tuple[str, ...] = ()
    def apply(self, ctx: AdmissionContext) -> StepResult: ...          # section "workforce" → WorkforceFacts

def active_assignment(facts: WorkforceFacts, person: str, instant: datetime) -> EffectiveAssignment | None: ...
```

The `workforce` section holds only facts that need no shift geometry. Conflicts that need shift-start instants
(`ROSTER_ASSIGNMENT_MISMATCH`), the final conflict set, the `WORKFORCE_CONFLICT` gaps and the team-authority labels
(which depend on the final conflict set) are produced by `PoolsStep` (§4.4).

### 4.3 `focus/data/org.py` — the org chart (D-25)

```python
@dataclass(frozen=True) class OrgChartEntry: team: str; seq: int; start: datetime; end: datetime | None
                                             superintendent: str | None; members_naming_top: int; members_total: int
                                             status: str; detail: str | None      # OK | MIXED_SUPERINTENDENT | NO_SUPERINTENDENT
def build_org_chart(assignments: Sequence[EffectiveAssignment]) -> tuple[OrgChartEntry, ...]: ...
def superintendent_at(chart: Sequence[OrgChartEntry], team: str, instant: datetime) -> tuple[str | None, str]: ...  # (name|None, status)
```

### 4.4 `focus/data/pools.py` — admission step `pools` (order 11)

```python
class ShiftLike(Protocol):      # satisfied by stage 10's focus.calendar.Shift
    id: str; site: str; start_date: date; number: int; start: int; end: int
    regular_windows: tuple[tuple[int, int], ...]; ot_windows: tuple[tuple[int, int], ...]; regular_cap: int

class RequirementsView(Protocol):   # satisfied by stage 08's qualifications facts
    def required_codes(self) -> Mapping[str, frozenset[str]]: ...       # job id -> codes of its REQUIRED bundle

@dataclass(frozen=True) class PoolMember: person: str; pool_id: str; shift_id: str; availability_id: str
                                          how: str; basis: str; admitted_presence: bool; executable: bool; forecast: bool
                                          regular_windows: tuple[tuple[int, int], ...]; regular_cap: int
                                          ot_window: tuple[int, int] | None; ot_cap: int; evidence: str
@dataclass(frozen=True) class Pool:       id: str; key: PoolKey; shift_id: str; team: str; is_production_day: bool
                                          members: tuple[str, ...]                                  # sorted, distinct, not excluded
                                          purpose_members: Mapping[Purpose, frozenset[str]]
                                          cap_denominator_n: Mapping[Purpose, int]; activation_cap: Mapping[Purpose, int]
                                          excluded: tuple[tuple[str, str, str | None], ...]          # (person, LEAVE|ABSENT, evidence)
                                          unknown_availability: int; basis: str; synthetic: bool
class PoolBook:
    def pool_for(self, team: str, shift: ShiftLike) -> Pool | None: ...          # exact team bytes, same date and number — nothing else
    def members(self, pool_id: str, purpose: Purpose) -> frozenset[str]: ...     # SCENARIO uses FORECAST membership
    def member(self, pool_id: str, person: str) -> PoolMember | None: ...
    def person_pool(self, person: str, shift_id: str) -> str | None: ...        # at most one pool per person per shift
    def pools(self) -> tuple[Pool, ...]: ...                                     # sorted (start date, shift number, team bytes)

@dataclass(frozen=True) class PoolsResult: book: PoolBook; support: VirtualSupport
                                           conflicts: Mapping[str, tuple[WorkforceConflict, ...]]    # final: base ∪ mismatches
                                           authority: Mapping[str, TeamAuthority]                    # labels (§6.5)
                                           gaps: tuple[Gap, ...]; executable_only: tuple[tuple[str, str], ...]; notes: tuple[Note, ...]

def activation_cap(n: int, numerator: int, denominator: int) -> int: ...        # (numerator * n) // denominator; n < 0 → ValueError
def roster_assignment_mismatches(facts: WorkforceFacts, shifts: Sequence[ShiftLike]) -> Mapping[str, tuple[WorkforceConflict, ...]]: ...
def team_authority(facts: WorkforceFacts, conflicts, policy: Policy, cutoff: datetime) -> Mapping[str, TeamAuthority]: ...
def build_pools(facts: WorkforceFacts, shifts: Sequence[ShiftLike], horizon_end: date | None,
                requirements: RequirementsView, census, policy: Policy, *, cutoff: datetime, run_id: str,
                site: str) -> PoolsResult: ...
def eligibility_projection_end(cutoff: datetime, policy: Policy) -> datetime: ...   # cutoff + qualifications.projection_horizon_days

class PoolsStep:                # AdmissionStep
    name = "pools"; order = 11; requires = ("workforce", "qualifications", "calendars_cs")
    def apply(self, ctx: AdmissionContext) -> StepResult: ...          # section "pools" → PoolsResult
```

### 4.5 `focus/simulation/pools.py` — virtual support (C35)

```python
@dataclass(frozen=True) class VirtualSupport: people: tuple[Person, ...]                  # 10 per configured team and shift number
                                              union_codes: Mapping[str, frozenset[str]]   # team -> codes (stage 08 makes the holdings)
                                              validity: tuple[datetime, datetime]         # [start_of_local_day(first), next_local_midnight(last))
def build_virtual_support(job_teams: Mapping[str, str], required_codes: Mapping[str, frozenset[str]],
                          first_day: date, last_day: date, policy: Policy) -> VirtualSupport: ...
def merge_virtual_pools(book: PoolBook, support: VirtualSupport, shifts: Sequence[ShiftLike], *, run_id: str,
                        site: str, policy: Policy) -> PoolBook: ...
def is_synthetic_person(person: Person) -> bool: ...    # origin SYNTHETIC_VIRTUAL or synthetic or namespace "virtual:*" or FORECAST_ONLY
def support_resource_flags(book: PoolBook, census, policy: Policy) -> list[tuple[str, str]]: ...   # (job id, reason)
```

### 4.6 `focus/data/workforce_projection.py` — S06 workforce projections

Registers (stage 06 framework) and provides every NOT NULL column of: `focus.SnapshotPerson` (real and synthetic
people), `focus.SnapshotTeamAuthority`, `focus.SnapshotPersonAssignment`, `focus.SnapshotRosterSpan`,
`focus.SnapshotAttendanceMark`, `focus.SnapshotWorkforceConflict`, `focus.SnapshotOrgChartEntry`, `focus.SnapshotPool`,
`focus.SnapshotPoolMember`, `focus.SnapshotPoolExclusion` and `focus.SnapshotWorkforceNote` (notes collected from the
sections `workforce`, `pools` and `qualifications`, numbered after sorting by dataset, code and entity key bytes).
`SnapshotWorkforceConflict`, `SnapshotPerson.IsConflicted` and `SnapshotTeamAuthority` read the **final** conflict set
and labels of the `pools` section (they are deferred until `PoolsStep` runs).
`SnapshotPool.EligibilityProjected` is 1 only when stage 08's `focus.SnapshotQualification` provider is registered and
the shift starts before `eligibility_projection_end(cutoff, policy)`.

### 4.7 SQL (already in the repository — install and exercise, do not rewrite)

`focus.usp_InferMechanicTeams`, `focus.vTeamInferenceAtHead` (`sql/programmability/07_workforce_eligibility.sql`);
the S06 tables (`sql/ddl/06_focus_snapshot_workforce.sql`, generated); `sql/tests/07_eligibility_test.sql`.

### 4.8 CLI

| Command | Output (keys only, never names) | Exit |
| --- | --- | --- |
| `python -m focus.cli workforce pools --snapshot SNP-… [--date YYYY-MM-DD] [--team T] [--json]` | per pool: team, date, shift, N and cap per purpose, basis, excluded (person key, reason), unknown availability | 0; 2 bad input; 3 unavailable |
| `python -m focus.cli workforce person --snapshot SNP-… --person <native key> [--json]` | memberships per shift (how, basis, purposes, OT cap), conflicts, team authority | 0; 2 unknown person |
| `python -m focus.cli workforce inference --run RUN-… [--json]` | rows by basis, ties, stale flag, `@ResultSha` recomputed from the stored dataset | 0; 1 digest mismatch |

## 5. Rules (numbered, normative MUST / MUST NOT, each tagged with its requirement ID)

**Team inference (C07)**

1. **R07.1 (C07)** MUST compute team inference only with `focus.usp_InferMechanicTeams`, inside the run being captured
   (`Status = 'CAPTURING'`), after `clock_observations` is stored. The snapshot of run R MUST carry R's own rows; reading
   the head's (previous) inference is a defect.
2. **R07.2 (C07)** MUST call it with `@CutoffLocalDate` = the cut's date in `shift.timezone`, `@WindowDays` =
   `workforce.inference_window_days` and `@AlgorithmVersion` = `ALGORITHM_VERSION`; MUST store the procedure's result set
   as dataset `team_inference` and MUST recompute `readback_sha(rows)` and compare it with `@ResultSha` (mismatch →
   capture `FAILED`, `DATASET_HASH_MISMATCH`).
3. **R07.3 (C07)** MUST NOT run the producer when `clock_observations` is not `ROWS` or `CERTIFIED_EMPTY`: `team_inference`
   is then `NOT_PROBED` with gap `DATASET_NOT_PROBED` (detail names the dependency) — never a department-only result that
   looks complete.
4. **R07.4 (C07)** Inference is a **label**: it MUST NOT create membership, change an availability basis, assert presence
   or override an effective assignment (`workforce.assignment_overrides_inference` must be true; a different value is
   refused at policy load).
5. **R07.5 (C07)** A label is **stale** when `EvidenceCoveredThroughUtc` is NULL or more than
   `workforce.inference_stale_after_days` before the cut (strictly greater); one INFO gap `TEAM_INFERENCE_STALE` when any
   label is stale. `workforce.inference_tie_break` must equal `TEAM_NAME_ASCENDING` (the procedure's order).

**People, assignments, roster, conflicts (C06)**

6. **R07.6 (C06)** People come only from roster, person map (any row), the run's inference, attendance (any day) and
   virtual support. `PersonId = digest_id("PER", (namespace, native_id))`; namespace `BEMS` live, `fixture-demo` in
   fixtures, `virtual:<team>` for synthetic people. Numeric source keys become decimal text without leading zeros; a
   text key equal to a numeric key only after stripping zeros → note `PERSON_KEY_NUMERIC_MISMATCH`, never matched.
7. **R07.7 (C06)** Effective assignments: `IN_SCOPE` strict bit; `[EFFECTIVE_FROM, EFFECTIVE_TO)` converted with the
   dataset's declared zone (missing → `SOURCE_TIMEZONE_POLICY_MISSING`, nothing admitted); NULL team → note
   `TEAM_UNKNOWN` (person scope) and the row is not admitted; exact repeats collapse.
8. **R07.8 (C06)** Roster spans: current batch of the producer receipt; shift ∈ {1, 2, 3} (else gap
   `ROSTER_SHIFT_UNDEFINED`, row not admitted, not a conflict); NULL team → `ROSTER_TEAM_MISSING`; `Site` not NULL and ≠
   the run scope's site → `ROSTER_SITE_MISMATCH`; dates site-local, to-date exclusive; exact repeats collapse.
9. **R07.9 (C06, A10, A247)** Admission conflicts (`ASSIGNMENT_CONFLICT`, `ROSTER_CONFLICT`, `ROSTER_ASSIGNMENT_MISMATCH`,
   reference §5.3) MUST exclude the person from every pool on every day and raise one `WORKFORCE_CONFLICT` gap per person;
   no conflict is ever "resolved" by row order or recency.
10. **R07.10 (C06)** `ASSIGNMENT_FEED_EMPTY` (`BLOCKS_EXECUTABLE`) when the person map has no in-scope row;
    `ATTENDANCE_FEED_EMPTY` (`BLOCKS_EXECUTABLE`, scope TEAM per affected team, detail names the day) for every day on or
    before the production day that has a pool but no attendance row (normally the production day; also the previous day
    when its S3 is open at the cut).
11. **R07.11 (C06)** Attendance: visible when `LOAD_TIMESTAMP` ≤ cut; `PRESENT` strict bit; `PRESENT = 0` excludes the
    person from that shift's pool (`ABSENT`); a missing row is never an absence. `LEAVE` (exact) excludes the person
    (checked before attendance). Other exception kinds with both local times → `LockedDuty(kind=OTHER)`; without both →
    note `AVAILABILITY_EXCEPTION_UNUSABLE`.

**Pools and availability (C06, C17)**

12. **R07.12 (C06, A250)** Pools exist for every rostered team and every configured virtual team, for every shift built
    by the calendar authority that ends after the cut (shift end or OT window end), through the latest admitted calendar
    date; no admitted calendar → `HORIZON_UNKNOWN` (no pools). Past shifts are not pools.
13. **R07.13 (C06)** Membership and basis follow reference §6.2 **in that order**; the roster is the only way into a pool;
    membership is decided at the shift's start instant; the pool's team is the roster team. `pool_for(team, shift)` is the
    only lookup — there is no other team, shift or day (no borrowing).
14. **R07.14 (C06)** EXECUTABLE members: basis ∈ `workforce.executable_availability_bases`, not synthetic, and (day after the
    production day or the attendance feed has a row for that day). FORECAST members: basis ∈
    `workforce.forecast_availability_bases`. Assigned people on an empty attendance day count in
    `unknown_availability`, never in N.
15. **R07.15 (C17, A37)** `N(purpose) = len(purpose_members[purpose])` (distinct, admitted, not excluded) and
    `cap = activation_cap(N, activation.fraction_numerator, activation.fraction_denominator)`; no minimum-one
    (`activation.minimum_one_exception` must be false, `true` is refused at policy load), no second derate.
16. **R07.16 (C06)** Availability per member: the shift's open regular windows, `regular_cap`, OT = min(60, max of the
    covering authorizations for (team, shift number, date), `DATE_TO` inclusive) only when the shift has an OT window
    (`OT_MINUTES_CAPPED` note above 60; never a sum; no row → 0); `availability_id = digest_id("AVL", (pool_id, person))`.
17. **R07.17 (C06)** A person is in at most one pool per shift; violating it is a programming error (`POOL_DOUBLE_MEMBERSHIP`)
    and the database rejects it (`UX_SnapshotPoolMember_OnePoolPerShift`).

**Virtual support (C35)**

18. **R07.18 (C35, A64)** Exactly `support.virtual_people_per_team_shift` (10) synthetic people per team in
    `support.virtual_teams` and shift number, the same identities every day, namespace `virtual:<team>`, origin
    `SYNTHETIC_VIRTUAL`, `FORECAST_ONLY`, OT 0; union codes per reference §7 (`support.virtual_cert_union` must be true).
19. **R07.19 (C35, A64)** Synthetic people MUST NOT be EXECUTABLE members anywhere; `is_synthetic_person` decides by
    evidence (origin, flag, namespace, purpose scope), never by a payload claim such as `mock_data=false`.
20. **R07.20 (C35)** A job of a virtual team with no real executable member in any pool of that team → executable-only
    `SUPPORT_RESOURCE_UNAVAILABLE` plus conditional label `VIRTUAL_SUPPORT_POOL`; it stays in the inventory.

**Org chart, privacy, determinism**

21. **R07.21** The org chart follows reference §5.8 and is read only by the evaluator (prompt 22); the planner never reads it.
22. **R07.22** No display name, superintendent name or person key appears in a gap detail, log line or receipt except
    as keys where the reference allows; names only in scoped views (prompt 26).
23. **R07.23** Every step is pure and deterministic: identical captures and policy produce identical sections, ids,
    notes and projection bytes (A90).

## 6. Algorithms and data flow (pseudo-code, formulas, worked examples)

### 6.1 Where this stage runs

| When | What | Needs |
| --- | --- | --- |
| capture (CAPTURING run) | derived dataset `team_inference` after `clock_observations` | the run, policy |
| admission order 7 | `WorkforceStep` → section `workforce` | captures, census, inference rows |
| admission order 11 | `PoolsStep` → section `pools` (final conflicts and their gaps, team-authority labels, pools, availability, virtual support, executable-only flags) | `workforce`, stage 08's `qualifications` (order 8), stage 10's `calendars_cs` (order 10) |
| projection | `workforce_projection.py` providers | the snapshot |

Build order versus run order: this prompt is built before stages 08 and 10. Until they exist, `PoolsStep` is registered
but its `requires` are absent: it returns no section and no gap, and the pool tables are listed as deferred in the
projection manifest (prompt 06 §6.9). Your tests drive `build_pools` directly with `tests/support/shifts.py`
(`fixture_shift(day, number)`: the stage-10 `Shift` fields of `ShiftLike` for S1 06:00–14:30, S2 14:30–23:00, S3
23:00–06:00 America/New_York, one 60-minute OT window after the wall end of S1/S2) and a dict-backed `RequirementsView`.
Stage 10's gate re-runs `test_pools_*` with `focus.calendar.build_shift`; stage 08's gate re-runs them with real
requirements.

### 6.2 Capturing `team_inference`

```python
def produce_team_inference(store, run, policy):
    clock = run.capture_status("clock_observations")
    if clock not in ("ROWS", "CERTIFIED_EMPTY"):
        return DerivedCapture.not_probed(f"DEPENDENCY clock_observations {clock}")          # gap DATASET_NOT_PROBED
    local_date = run.cutoff.astimezone(ZoneInfo(policy["shift.timezone"])).date()
    rows, rows_written, result_sha = store.run_team_inference(                               # SQL: EXEC focus.usp_InferMechanicTeams
        run.id, local_date, policy["workforce.inference_window_days"], ALGORITHM_VERSION)    # fixture: reference_inference(...)
    if len(rows) != rows_written or readback_sha(rows) != result_sha:
        return DerivedCapture.failed("DATASET_HASH_MISMATCH: team_inference readback differs from @ResultSha")
    return DerivedCapture.rows(rows, receipt={"derived": True, "procedure": "focus.usp_InferMechanicTeams",
                                              "algorithm": ALGORITHM_VERSION, "result_sha": result_sha,
                                              "cutoff_local_date": local_date.isoformat()})  # zero rows → CERTIFIED_EMPTY
```

SQL store implementation (pyodbc): `EXEC focus.usp_InferMechanicTeams ?, ?, ?, ?, ? OUTPUT, ? OUTPUT` through the
`SET NOCOUNT ON; DECLARE … ; EXEC …; SELECT @rows, @sha` pattern of stage 04 (fetch the result set first, then the
output values). Map SQL errors: 51204 → `TEAM_INFERENCE_RUN_NOT_CAPTURING` (a programming error: the producer runs
only while CAPTURING), 51205 → retry once after 2 s then `FAILED`, 51206 → capture `FAILED` with
`TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS` (a producer data problem to report, never auto-merged).

The procedure's semantics are normative in reference §5.5 and proved by `sql/tests/07_eligibility_test.sql`;
`reference_inference` mirrors them exactly (latest visible revision with numeric-over-text ranking, voids, window
`[cut − days, cut)`, trimming, BIN2 team order, count plurality, running-max union effort rounded half away from zero to
6 dp, `TopShare` to 8 dp, department fallback with EFFDT ≤ local date, exact active status, ambiguity → none).

### 6.3 People universe and assignments (inside `WorkforceStep.apply`)

```python
natives = roster.PersonKey ∪ person_map.BEMS_ID (every row) ∪ inference.PERSON_KEY ∪ attendance.BEMS_ID (any day)
namespace = "fixture-demo" if ctx.mode == "FIXTURE" else "BEMS"
people = {digest_id("PER", (namespace, n)): Person(..., origin="FIXTURE_DEMO" if fixture else "SOURCE")}
for row in person_map where row.IN_SCOPE is True:                         # strict bit; text "0" was rejected at capture
    if row.TEAM is None: note("person_team_map", "TEAM_UNKNOWN", row.BEMS_ID); continue
    spec = (to_utc(row.EFFECTIVE_FROM, tz["person_team_map"]), to_utc(row.EFFECTIVE_TO, ...), row.TEAM, row.ROLE)
    dedupe exact specs; keep superintendent per spec (first row in source order)
for person: for each pair of specs overlapping and differing in (team, role):
    conflict(person, "ASSIGNMENT_CONFLICT", f"overlapping {t1}/{r1} and {t2}/{r2}")
```

Overlap of `[a1, b1)` and `[a2, b2)` (None = unbounded): `(b1 is None or a2 < b1) and (b2 is None or a1 < b2)`.

### 6.4 Roster agreement and conflicts

```python
for person, specs in roster_by_person:                        # (from, to, team, shift, role), exact repeats collapsed
    overlapping specs differing in (team, shift) → ROSTER_CONFLICT "overlapping {T1} S{n1} and {T2} S{n2}"
for every shift σ of the pools horizon, every admitted roster span covering σ.start_date with σ.number:
    a = active in-scope assignments of that person at σ.start (instant)
    if any(x.team != span.team for x in a): ROSTER_ASSIGNMENT_MISMATCH "roster {T} vs assignment {A} at {date} S{n}"
```

The agreement check needs shift instants, so `PoolsStep` runs it first (`roster_assignment_mismatches`), unions the result
with `facts.base_conflicts` into `PoolsResult.conflicts`, raises one `WORKFORCE_CONFLICT` gap per conflicted person
(detail = sorted distinct problems) and only then builds pools — a conflicted person is in no pool on any day.

### 6.5 Team authority (labels only; `team_authority`, called by `PoolsStep` after the final conflict set exists)

```python
row = inference.get(person.bems_id)                         # same run, exact key bytes
stale = row is not None and (row.evidence_covered_through is None or
        cutoff - row.evidence_covered_through > timedelta(days=policy["workforce.inference_stale_after_days"]))
if conflicted(person):            effective, basis = None, "CONFLICTED"
elif a := active_assignment(person, cutoff): effective, basis = a.team, "EFFECTIVE_ASSIGNMENT"
elif row and row.inferred_team and not stale: effective, basis = row.inferred_team, "INFERRED_NOMINAL"
else:                             effective, basis = None, "NONE"
review = first of: CONFLICTED (conflicted), TIE (row.is_tie), STALE (stale), NO_EFFECTIVE_TEAM (effective is None),
         ASSIGNMENT_DISAGREES_WITH_INFERENCE (basis EFFECTIVE_ASSIGNMENT and row.inferred_team not in (None, effective))
```

### 6.6 Building pools (`build_pools`)

```python
prod_day = local_date(cutoff)
for σ in shifts if max(σ.end, max(e for _, e in σ.ot_windows, default=σ.end)) > to_minute(cutoff):   # ends after the cut
    teams = {span.team for span in roster covering (σ.start_date, σ.number)}
    for team in sorted(teams, key=utf16_bytes):
        key = PoolKey(site, team, σ.start_date, σ.number, run_id); pool_id = digest_id("POOL", key)
        members, excluded = [], []
        for person in sorted(persons rostered for (team, σ.start_date, σ.number), key=bytes):
            if conflicted(person): continue                                              # §6.2 row 1
            if (person, σ.start_date, σ.number) in leave: excluded.append((person, "LEAVE")); continue
            mark = attendance.get((σ.start_date, σ.number, person))
            if mark and not mark.present: excluded.append((person, "ABSENT")); continue
            if active_assignment(person, instant(σ.start)): how = "ASSIGNED"
            elif (row := inference.get(person)) and row.inferred_team == team and not stale(row): how = "INFERRED"
            else: how = "ROSTER_ONLY"
            basis = ("INFERRED_NOMINAL" if how != "ASSIGNED" else
                     "ATTENDANCE_CONFIRMED" if mark and mark.present else "SCHEDULED_ROSTER")
            day_ok = σ.start_date > prod_day or σ.start_date in attendance_days
            executable = basis in exec_bases and day_ok                       # synthetic people never reach here
            if basis in exec_bases and not day_ok: unknown_availability += 1
            members.append(PoolMember(..., executable=executable, forecast=basis in forecast_bases,
                                      ot_cap=ot_minutes(team, σ), availability_id=digest_id("AVL", (pool_id, person))))
        n = {EXECUTABLE: count(executable), FORECAST: count(forecast)}
        pool = Pool(..., cap_denominator_n=n, activation_cap={p: activation_cap(v, 85, 100) for p, v in n.items()},
                    basis="ROSTER+ATTENDANCE" if σ.start_date == prod_day else "ROSTER")
then: book = merge_virtual_pools(book, build_virtual_support(...), shifts, ...)
      flags = support_resource_flags(book, census, policy)      # → ctx.book.flag_executable_only(job, reason)
```

`ot_minutes(team, σ)` = `min(shift.maximum_ot_minutes, max(a.minutes for a in ot if a.team == team and a.shift_number ==
σ.number and a.from_date ≤ σ.start_date ≤ a.to_date))` when `σ.ot_windows` is non-empty, else 0; the OT window of the
member is `(σ.ot_windows[0][0], σ.ot_windows[0][0] + ot_cap)`.

### 6.7 Virtual support

```python
first_day, last_day = earliest pool start date, latest admitted calendar date
for team in policy["support.virtual_teams"]:
    codes = ⋃ required_codes[job] for job with job_teams[job] == team (exact bytes)    # REQUIRED bundles only
    for n in (1, 2, 3): for i in 1..policy["support.virtual_people_per_team_shift"]:
        Person(key=PersonKey(f"VIRTUAL-{team}-S{n}-{i:02d}", f"virtual:{team}"), origin="SYNTHETIC_VIRTUAL",
               synthetic=True, purpose_scope="FORECAST_ONLY", sources={"VIRTUAL"})
validity = (start_of_local_day(first_day, tz), next_local_midnight(last_day, tz))
for σ in projected shifts, team in virtual teams:
    the 10 of (team, σ.number) become FORECAST members with basis SYNTHETIC, ot_cap 0
    pool exists → forecast ∪ 10, executable unchanged, basis += "+SYNTHETIC_VIRTUAL_SUPPORT", synthetic = True
    else       → new pool: N_exec 0 cap 0, N_forecast 10 cap 8, basis "SYNTHETIC_VIRTUAL_SUPPORT"
```

### 6.8 Worked examples (assert exactly)

- **Caps (A37).** N = 0, 1, 2, 3, 4, 7, 8, 10, 20 → 0, 0, 1, 2, 3, 5, 6, 8, 17. A pool with 10 roster rows of which two
  are exact duplicates of one person and one is marked absent → N = 8, cap 6.
- **Fixture pools.** PROD-A 2026-10-26 S1: 7 members, executable/forecast caps 5/5, basis `ROSTER+ATTENDANCE`, excluded
  `DEMO-A1-03:ABSENT`; PROD-A 2026-10-28 S1: 7, caps 5/5, excluded `DEMO-A1-06:LEAVE`; PROD-A S3: 4, caps 3; PROD-B each
  shift 4, caps 3; QA S3: 2, cap 1; MHE/PSC/TST every shift: executable 0/0, forecast 10/8.
- **Assignment boundary (A09).** Assignment to PROD-B effective 2026-10-27T06:00 local; S1 starts 06:00 → that S1 pool is
  PROD-B's (the roster must agree, else `ROSTER_ASSIGNMENT_MISMATCH`); effective 06:01 → it is not. An absent assigned
  person is excluded even when inference agrees; a rostered person with no assignment is `INFERRED_NOMINAL` (forecast
  only) whether inference agrees or not.
- **Conflict (A10).** Two in-scope rows PROD-A/MECH and PROD-B/MECH overlapping one hour → `ASSIGNMENT_CONFLICT`; the
  person is in no pool on any day; identical repeated rows → one assignment, no conflict.
- **Open S3 (A250).** Cut 2026-10-26T09:40Z (05:40 local): the S3 that started 2026-10-25 23:00 local ends 06:00 → it is
  a pool (date 2026-10-25; its attendance day is 2026-10-25); S1 of 2026-10-25 is not.
- **Inference (A08, A242).** The contract table of reference §11.7, run through both the SQL procedure and
  `reference_inference`, gives identical rows and digest.

## 7. SQL Server objects (tables/views/procedures used, with docs/sql links)

| Object | Use | Docs |
| --- | --- | --- |
| `focus.usp_InferMechanicTeams` | EXECUTE from the source worker during capture (51201–51207; result set = readback) | `sql/programmability/07_workforce_eligibility.sql`, reference §5.5 |
| `focus.TeamInference` | written only by the procedure; sealed with the run (51250); purged by retention | `docs/sql/06_focus_snapshot_workforce.md` |
| `focus.vTeamInferenceAtHead` | app reads (Standards/Staffing team-authority review) | reference §9.2 |
| `focus_stage.ClockObservation`, `ShiftRoster`, `AvailabilityException`, `OvertimeAuthorization`, `CarryIn`, `PeopleDirectory`, `ProducerReceipt` | captured by stage 06 readers | `docs/sql/02_landing_supplemental_feeds.md` |
| `WEB_APP.FOCUS_PERSON_TEAM_MAP`, `FOCUS_ATTENDANCE_SHIFT`, `FOCUS_MECH_TEAM_INFERRED`, `FOCUS_DEPT_TEAM_SKILL_REF`, `IE787.BERT_DAILY` | captured by stage 06 readers; the last three are read by the procedure | `docs/sql/01_source_web_app.md` |
| `focus.SnapshotPerson`, `SnapshotTeamAuthority`, `SnapshotPersonAssignment`, `SnapshotRosterSpan`, `SnapshotAttendanceMark`, `SnapshotWorkforceConflict`, `SnapshotOrgChartEntry`, `SnapshotPool`, `SnapshotPoolMember`, `SnapshotPoolExclusion`, `SnapshotWorkforceNote` | written by `workforce_projection.py` in the snapshot transaction | `docs/sql/06_focus_snapshot_workforce.md` |

Constraints you must satisfy (and that catch bugs): `CK_SnapshotPool_Caps` (cap = floor), `CK_SnapshotPool_Counts`,
`UX_SnapshotPoolMember_OnePoolPerShift`, `CK_SnapshotPoolMember_Basis` / `_Exec` / `_Ot`, `CK_SnapshotPerson_Origin`,
`CK_SnapshotWorkforceConflict_Shift`, `CK_TeamInference_*`.

## 8. Failure behavior and reason codes

| Code | Scope / effect | Raised when |
| --- | --- | --- |
| `DATASET_NOT_PROBED` (team_inference) | DATASET, INFO for forecast labels | clock feed not captured (R07.3) |
| `DATASET_HASH_MISMATCH` | capture FAILED | readback digest ≠ `@ResultSha` |
| `TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS` (51206) | capture FAILED | case/trailing-space twins in clock keys |
| `TEAM_INFERENCE_STALE` | RUN, INFO | any stale label |
| `WORKFORCE_CONFLICT` (`ASSIGNMENT_CONFLICT`, `ROSTER_CONFLICT`, `ROSTER_ASSIGNMENT_MISMATCH`) | PERSON, INFO; person in no pool | §6.3–§6.4 |
| `ASSIGNMENT_FEED_EMPTY` | RUN, BLOCKS_EXECUTABLE | no in-scope person-map row |
| `ATTENDANCE_FEED_EMPTY` | TEAM, BLOCKS_EXECUTABLE | no attendance row for a pooled day on or before the production day |
| `HORIZON_UNKNOWN` | RUN, BLOCKS_ALL_PLANS | no admitted calendar (no pools) |
| `ROSTER_SHIFT_UNDEFINED` | PERSON, BLOCKS_EXECUTABLE | roster shift ∉ {1, 2, 3} |
| `SUPPORT_RESOURCE_UNAVAILABLE` (+ `VIRTUAL_SUPPORT_POOL`) | JOB, executable-only | §6.7 |
| `SOURCE_TIMEZONE_POLICY_MISSING` | DATASET | person map without a declared zone |
| notes: `TEAM_UNKNOWN`, `ROSTER_TEAM_MISSING`, `ROSTER_SITE_MISMATCH`, `PERSON_KEY_NUMERIC_MISMATCH`, `AVAILABILITY_EXCEPTION_UNUSABLE`, `OT_MINUTES_CAPPED`, `CARRY_IN_PERSON_UNKNOWN`, `CARRY_IN_KIND_UNKNOWN` | `SnapshotWorkforceNote` | row-level problems (keys only) |
| `POOL_DOUBLE_MEMBERSHIP`, `POLICY_VALUE_FORBIDDEN` | programming / policy-load errors | R07.17, R07.4, R07.15 |

A failed optional workforce dataset never rejects the run: it withholds exactly the facts it supplies (no
attendance → nobody executable on that day; no roster → no pools; no person map → no executable members).

## 9. Tests to write (named, GIVEN/WHEN/THEN, mapped to acceptance cases)

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_a08_inference_contract_sql_equals_reference` | the reference §11.7 inputs WHEN run through `usp_InferMechanicTeams` (SQL store) and `reference_inference` (fixture store) THEN identical rows and `readback_sha`; 7600/7602/7603 have no row | A08, A242 |
| `test_a08_tie_breaks_by_team_code_point_with_flags` | 2:2 PROD-A/PROD-B THEN PROD-A, tie, runner-up PROD-B 2, top share 0.50000000, window = [cut − 30 d, cut) | A08 |
| `test_a08_department_fallback_labeled_and_persisted` | no evidence, active dept mapped to `' QA '` THEN DEPT_FALLBACK `QA`, count 0, top share NULL; stored in `focus.TeamInference` and read via `vTeamInferenceAtHead` after promotion | A08 |
| `test_a241_inference_is_same_run_and_sealed` | a run computes inference while CAPTURING THEN its snapshot's labels come from that run; recomputation gives the same digest; after completion re-EXEC → 51204, DELETE → 51250 | A241 |
| `test_a241_producer_skipped_without_clock_feed` | `clock_observations` FAILED THEN `team_inference` NOT_PROBED with `DATASET_NOT_PROBED` and no DEPT_FALLBACK-only result | A241 |
| `test_a242_leading_zero_key_not_matched` | clock key `'0012345'`, HR int 12345 THEN two separate keys, note `PERSON_KEY_NUMERIC_MISMATCH`, no merge | A242 |
| `test_a09_assignment_overrides_inference_at_exact_instant` | inferred PROD-A, assignment to PROD-B effective at S1 start THEN PROD-B pool, basis per attendance; effective one minute later THEN not | A09 |
| `test_a09_inference_never_asserts_presence` | roster + matching inference, no assignment THEN `INFERRED`, `INFERRED_NOMINAL`, forecast only; absent assigned person excluded even when inference agrees | A09 |
| `test_a10_true_repeats_deduplicated_conflicts_excluded` | identical roster rows twice THEN one member; overlapping PROD-A/PROD-B assignments THEN `ASSIGNMENT_CONFLICT`, in no pool on any day, one `WORKFORCE_CONFLICT` gap | A10, A247 |
| `test_a247_feed_with_only_out_of_scope_rows_is_empty` | person map with rows all `IN_SCOPE = 0` THEN `ASSIGNMENT_FEED_EMPTY`, no executable member | A247 |
| `test_roster_assignment_mismatch_at_shift_start` | roster PROD-A S1, assignment PROD-B active at 06:00 THEN `ROSTER_ASSIGNMENT_MISMATCH` naming date and shift | A247 |
| `test_a37_caps_on_deduplicated_admitted_denominator` | N = 0, 1, 2, 10 (+ duplicate and absent rows) THEN caps 0, 0, 1, 8; minimum-one policy `true` refused at load | A37 |
| `test_empty_attendance_day_makes_nobody_executable` | production day with no attendance rows THEN executable N 0, `ATTENDANCE_FEED_EMPTY`, `unknown_availability` = assigned count; tomorrow still executable from roster + assignment | A37, C06 |
| `test_present_text_zero_is_not_present` | a fixture `PRESENT` value `"0"` THEN capture `BAD_BOOLEAN` (stage 05), never present | C06 |
| `test_leave_checked_before_attendance` | LEAVE and PRESENT 1 for the same shift THEN excluded `LEAVE` | C06 |
| `test_a250_pools_only_for_shifts_ending_after_cut` | cut at 05:40 local THEN yesterday's S3 is a pool, yesterday's S1/S2 are not; no past pool rows projected | A250 |
| `test_ot_is_max_of_covering_rows_capped_at_60` | two authorizations 30 and 90 THEN OT 60 with `OT_MINUTES_CAPPED`; no row THEN 0; shift without OT window THEN 0 | C06 |
| `test_a64_exactly_ten_virtual_people_union_certs_forecast_only` | MHE/PSC/TST configured THEN 10 per team and shift number, union codes MHE {MHE-OP}, TST {TST-1}, PSC {}; executable N 0, forecast cap 8; same ids every day | A64 |
| `test_a64_spoofed_mock_flag_cannot_make_synthetic_executable` | a payload claiming `mock_data=false` on a virtual person THEN `is_synthetic_person` true; never an executable member; SQL insert of such a member fails `CK_SnapshotPoolMember_Basis` | A64 |
| `test_support_resource_unavailable_flag` | a TST job with no real TST executable member THEN executable-only `SUPPORT_RESOURCE_UNAVAILABLE`, still in the inventory | A64 |
| `test_no_borrowing_pool_lookup_is_exact` | `pool_for("PROD-A ", shift)` (trailing space) THEN None; another date/number THEN None | C06 |
| `test_org_chart_mixed_and_missing_superintendent` | members name A×5, B×2 THEN A, `MIXED_SUPERINTENDENT`, detail counts; no names THEN `NO_SUPERINTENDENT` | D-25 |
| `test_workforce_projection_round_trip_sqlserver` (marker `sqlserver`) | the fixture snapshot WHEN projected and verified THEN every S06 workforce table's rows/SHA match the manifest; CHECKs pass | C59 |
| `test_sql_eligibility_test_file_passes` (marker `sqlserver`) | `tools/verify_sql_server.sh` THEN `07_eligibility_test.sql` prints all PASS lines | A08, A241 |
| `test_determinism_of_sections_and_ids` | admit the same captures twice THEN byte-identical `workforce` and `pools` sections and projection SHA | A90 |

## 10. Lessons from the first build (what went wrong and what to do instead)

1. **Inference SQL that never ran.** The procedure existed but no code executed it, and the read query took the head's
   previous run → compute it inside the CAPTURING run through the derived-dataset hook and test it on the engine.
2. **Grants that could not work.** The source role had INSERT only, while the script deleted, selected and took
   app locks → EXECUTE only, ownership chaining, readback as a result set (`schema/roles.yaml` grants `focus.usp_Infer*`).
3. **UTF-16 payloads** (`CONVERT(varbinary, nvarchar)`) → UTF-8 via a `_UTF8` collation, SHA-256 checked in tests.
4. **Hand-entered fixture inference** (top share 0.9 with no runner-up) → fixture inference is computed by the mirror,
   contract-tested against the SQL procedure.
5. **Silent capacity loss.** `ASSIGNMENT_FEED_EMPTY` only for zero rows; a map with only out-of-scope rows produced no gap
   and no executable people → raise it whenever no in-scope row exists.
6. **Past-day pools** reported N and caps for days that cannot receive work → pools only for shifts ending after the cut.
7. **Docs described a simultaneity cap**; the code (correctly) capped distinct activated people → one definition
   everywhere (reference §6.5), tested at the ledger (prompt 13) and V8.
8. **Six declared policy keys were never read** (tie-break, window, overrides, union, …) → every key is read; rule-fixed
   values are refused when changed.
9. **A NULL team became `""` or `"None"`** and silently formed a team → not admitted, with a note.
10. **Truthiness** read `'0'` as present → strict bits from capture onward.

## 11. Acceptance gate (commands, expected results, evidence to save, STATUS.json update)

```bash
python -m pytest -q tests/unit/test_workforce.py tests/unit/test_pools.py tests/unit/test_team_inference.py tests/unit/test_org.py tests/unit/test_virtual_support.py
python -m pytest -q -m sqlserver tests/integration/test_team_inference_sql.py tests/integration/test_workforce_projection_sql.py
SQLCMD="docker exec -i focus-mssql /opt/mssql-tools18/bin/sqlcmd" FOCUS_VERIFY_PASSWORD='…' tools/verify_sql_server.sh
python -m focus.cli acquire --mode fixture --cutoff 2026-10-26T09:40:00Z --idempotency-key gate-07
python -m focus.cli workforce pools --snapshot <snapshot id> --date 2026-10-26 --json
python -m focus.cli workforce inference --run <run id> --json
```

Expected: all tests green; the verify script prints every `07_eligibility_test.sql` PASS line and `OK`; the fixture run
has `team_inference` captured with a matching digest; the pools of §6.8 (once stage 10 is present; before that the pool
tables are listed as deferred and `test_pools_*` pass on stub shifts). Save to `evidence/07/REPORT.md`: commands and
outputs, the inference contract table (expected vs observed), the pool/cap table, the A08/A09/A10/A37/A64/A241/A242/A247/A250
results, the projection manifest excerpt, and what is blocked live (OD-10: no assignment/attendance rows; OD-04: no OT).
Set stage 07 to `fixture_verified` in `STATUS.json` only when all of that is true; `live_verified` needs live feeds.

## 12. Do not

- Do not compute team inference in Python for production, and never read another run's inference into a snapshot.
- Do not let inference, the department fallback, the people directory, HR tables or the eligibility matrix put anyone in
  a pool or mark anyone present.
- Do not borrow a person across team, shift or day, and do not "repair" a conflict by picking the latest row.
- Do not count duplicates, excluded people, unknown availability, candidate lists or synthetic people (executable) in N.
- Do not add a minimum of one to a cap or derate minutes by 15%.
- Do not create pools for shifts that ended before the cut, or for a team without roster rows (except virtual teams).
- Do not trim, case-fold or pad native keys outside the documented inference-label trimming; compare bytes in SQL.
- Do not write names into gaps, notes, logs or receipts.

## 13. Hand-off to the next stage

Stage 08 receives the `workforce` section (people, `by_native` for holdings and carry-in gating, inference labels) and
implements `RequirementsView.required_codes()` on its `qualifications` facts; it materializes virtual-support holdings
from `VirtualSupport.union_codes` and `validity`, and writes the eligibility projection for pools with
`EligibilityProjected = 1`. Stage 10 provides `Shift` objects and the calendar horizon (`calendars_cs`) so `PoolsStep`
runs for real and re-runs `test_pools_*`. Stage 13 builds `EngineContext.pool_members`, `pool_for`, person windows,
pool caps (`pool.activation_cap[ctx.purpose]`, N = `pool.cap_denominator_n[ctx.purpose]`) and locked duty from
`PoolBook`, `PoolMember` and `WorkforceFacts.locked_duty`. Stage 18 re-derives pools and N from the snapshot (V5, V8)
without reading stored caps; stage 19 rechecks pool membership at dispatch (`ATTENDANCE_WITHDRAWN`); stage 22 attributes
team-shifts with `superintendent_at`; stages 26–27 read the S06 tables and `vTeamInferenceAtHead`.
