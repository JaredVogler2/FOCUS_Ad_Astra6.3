# Prompt 12 — Quality inspections, buyoffs and the phase model

> Stage 12 of 31 · Needs: 08 (job requirement bundles, the eligibility service, the inspector bundle), 09 (production
> elapsed, crew demand, standard effort, remaining work), 10 (shift geometry the phases are later placed in), 11
> (topology, part links, `materialize`, `propagate`) ·
> Produces: `focus/data/inspections.py` (`read_buyoffs`, `read_standards`, `read_holds`, `build_triggers`,
> `count_crosscheck`, `InspectionTrigger`, `Hold`, `PhaseSpec`, `phase_plan`, `allocate_effort`), the phase part of
> `focus/data/graph.py` (`RoleDemand`, `Phase`, `expand_phases`, `JobPhaseIndex`, `chain_edges`,
> `check_phase_model`), the snapshot sections `phases` and `role_demands`, and `focus/data/work_projection.py` — the one
> writer of all twelve S05 projection tables, owning every column of `focus.SnapshotAircraft` and `focus.SnapshotJob`
> (§4.4) ·
> Requirement IDs: C10, C11 · Acceptance cases: A31, A32, A33 (plus A233–A237 proposed in §9)

## 1. Why this stage matters

Every job becomes a small chain of **phases**: production WORK (split at the sourced in-process inspection points, then
into segments of at most 240 minutes), the in-process inspections (**45 minutes in total** across the job's sourced
hold points — never 45 per hold), one separate **final inspection of 45 minutes** after all production and in-process
work, other required buyoffs (manufacturing, quality, customer, ODA unit member, partner) as **parallel branches**, and
one zero-work **RELEASE (AND)** milestone that waits for all of them. Every successor of the job waits for that RELEASE.
"Finish-to-start" means *at or after*, never "immediately after".

Quality is where silent defaults hurt most. Inventing a hold "at the midpoint" because nobody sourced its location
schedules an inspection that does not exist and skips one that does. Charging 45 minutes per hold doubles inspector load.
Letting a production mechanic stand in for an inspector, or drawing inspectors from an empty or unlimited pool, produces
a plan that cannot be staffed. And one job deferred for lack of a hold location makes its aircraft's completion
**unknown**, even when 99% of the work is done (interaction 10) — that is correct, and it must be visible.

The phase model is also the unit of conservation: the WORK segments of a job must add back exactly to its production
elapsed and its standard effort, and the RELEASE carries no crew. The validator (stage 18) checks both on every plan.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` groups **G04, G21**; §6 interaction 10 | The two groups this stage owns |
| `docs/reference/09_DATA_SOURCES.md` §4.5 (`buyoff_plan`, `inspection_counts`, `inspection_standards`, `inspection_holds`), §4.3 `work_progress` | Every input column and its codes |
| `docs/sql/05_focus_snapshot_work.md` — `SnapshotPhase`, `SnapshotJob` (`FinalQaRequired`, `InProcessQaRequired`, `IpHoldStatus`, `OtherBuyoffsJson`, `StartPhaseId`, `FinishPhaseId`) | Projection rows and their CHECK constraints (shape per phase kind) |
| `docs/sql/02_landing_supplemental_feeds.md` — `focus_stage.InspectionHold` | The hold-location feed (OD-03 producer) |
| `docs/reference/03_POLICY_REGISTRY.md` — `qa.*`, `duration.max_segment_minutes`, `duration.standard_effort_basis` | Values and authority labels |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` — OD-03 (and its correction: unknown hold locations block **every** plan) | Live behavior while the producer is missing |
| `docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md` — inspector bundle and QA pools | How inspectors qualify |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — A31, A32, A33 | Exact acceptance wording |
| `docs/reference/14_SYNTHETIC_FIXTURES.md` §5 line 1303 (`ROOT3`) | The worked example your gate reproduces |
| `prompts/11_PRECEDENCE_REWORK_AND_PARTS.md` §4.1 (`PhaseIndex`, `materialize`, `propagate`), §6.1 (build order); `prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md` §3 (role demands, WAIT duty); `prompts/18_INDEPENDENT_VALIDATOR.md` V1, V2, V5 | Who consumes the phases |

## 3. Inputs you can rely on

- From stage 06: the captured rows of `buyoff_plan`, `inspection_counts`, `inspection_standards` and `inspection_holds`
  (current batch; live `NOT_PROBED` until the OD-03 producer exists), the census (`job_index`, `verified_complete`,
  `status_class`, labels, teams), the cutoff, the mode and the `JobReasons` accumulator.
- From stage 08: each job's `RequirementBundle` (AND groups of OR alternatives, census `required` /
  `affirmatively_none` / `unknown`) and the eligibility service; the inspector bundle comes from policy.
- From stage 09: per job either a `DurationEstimate` (`elapsed_minutes`, `crew_size`, `standard_person_minutes`, `basis`
  ∈ FLOW_CRITICAL_MINUTES | REMAINING_ELAPSED | ELAPSED_ACTIVE_EPISODES) or `Unavailable(reasons, crew_size | None)`; for
  IN_PROGRESS jobs `performed_elapsed` and `remaining_elapsed`.
- From stage 11: the `Topology`, the part links, `materialize(topology, part_links, index, chain_edges)` and
  `propagate(...)` (build order: `prompts/11_PRECEDENCE_REWORK_AND_PARTS.md` §6.1, steps 7–9 are yours).

## 4. Deliverables

### 4.1 `focus/data/inspections.py` — QA facts per job

```python
BUYOFF_KINDS = (("MANUFACTURING_INSP", "MANUFACTURING"), ("QUALITY_INSP", "QUALITY"), ("CC_INSP", "CC"),
                ("ODAUNITMEMBER_INSP", "ODAUNITMEMBER"), ("PARTNER_QT_INSP", "PARTNER_QT"))   # order = branch order

@dataclass(frozen=True)
class Hold:
    sequence: int; after_work_minutes: int; inspector_minutes: int; evidence: str   # evidence default "hold#<ordinal>"

@dataclass(frozen=True)
class InspectionTrigger:
    job_id: str
    has_buyoff_row: bool
    final_required: bool                          # FINAL_QUALITY_INSP > 0
    ip_required: bool                             # IN_PROCESS_QUALITY_INSP > 0
    other_buyoffs: tuple[str, ...]                # kinds with count > 0, BUYOFF_KINDS order
    ip_holds: tuple[Hold, ...]                    # sorted by after_work_minutes, then sequence
    ip_hold_status: str | None                    # None (no buyoff row) | NOT_REQUIRED | SOURCED | UNKNOWN_LOCATION
                                                  # | ALLOCATION_MISMATCH | DUPLICATE_POSITION | POSITION_INVALID
    raw_counts: Mapping[str, int | None]
    evidence: tuple[EvidenceRef, ...]

@dataclass(frozen=True)
class PhaseSpec:
    kind: str                                     # WORK | IP_QA | FINAL_QA | OTHER_BUYOFF
    minutes: int
    label: str
    parallel: bool = False                        # OTHER_BUYOFF only
    buyoff_kind: str | None = None
    hold: Hold | None = None                      # IP_QA only

def read_buyoffs(rows, census, reasons) -> tuple[dict[str, Mapping], list[Diagnostic]]: ...
def read_standards(rows, policy) -> tuple[dict[str, int], dict[str, str], list[Diagnostic]]: ...
    # PARALLEL_BRANCH minutes per kind; kinds whose row is invalid (DURATION_MINUTES <= 0) → reason text
def read_holds(rows, census) -> dict[str, tuple[Hold, ...]]: ...
def build_triggers(buyoffs, holds, census, durations, policy, reasons) -> tuple[dict[str, InspectionTrigger], list[Diagnostic]]: ...
def count_crosscheck(count_rows, buyoffs, census) -> list[Diagnostic]: ...      # INSPECTION_COUNT_MISMATCH (INFO only)
def phase_plan(work_minutes: int, performed: int, basis: str, trigger: InspectionTrigger | None, policy,
               buyoff_minutes: Mapping[str, int]) -> tuple[list[PhaseSpec], list[tuple[str, str]], int]: ...
    # (specs, problems [(effect, "CODE: detail")], carved QA minutes)
def allocate_effort(work_minutes: Sequence[int], total_effort: int, basis: str, crew: int) -> list[int]: ...
```

### 4.2 `focus/data/graph.py` — phases, the phase index and chain edges

```python
@dataclass(frozen=True)
class RoleDemand:                                  # the stage-13 contract: role_demands: tuple[RoleDemand(team, role, count, bundle)]
    team: str; role: str; count: int; bundle: RequirementBundle

@dataclass(frozen=True)
class Phase:
    key: PhaseKey                                  # (JobKey, kind, ordinal, segment=None) → id PHS-…
    id: str; job: str; line: int; kind: str; ordinal: int; sequence_in_job: int
    elapsed_minutes: int; standard_person_minutes: int; parent_elapsed_minutes: int
    role_demands: tuple[RoleDemand, ...]           # WORK: one MECHANIC demand; QA kinds: one INSPECTOR demand; RELEASE: ()
    status: str                                    # OPEN | COMPLETE (the RELEASE node of a verified-complete anchor)
    actual_start: datetime | None; actual_end: datetime | None     # anchors only
    is_parallel_branch: bool; buyoff_kind: str | None
    hold_after_work_minutes: int | None; hold_evidence: str | None
    retained_crew_from: str | None                 # IP_QA under qa.crew_during_ip = WAIT: the preceding WORK phase id
    label: str

class JobPhaseIndex:                               # implements stage 11's PhaseIndex
    def start_node(self, job_id: str) -> str: ...  # first OPEN WORK phase; anchor → its COMPLETE RELEASE node
    def finish_node(self, job_id: str) -> str: ... # the RELEASE (AND) node

def expand_phases(census, durations, requirements, triggers, buyoff_minutes, policy, reasons
                  ) -> tuple[tuple[Phase, ...], JobPhaseIndex, tuple[Edge, ...]]: ...   # phases, index, chain edges
def chain_edges(job_phases: Sequence[Phase]) -> tuple[Edge, ...]: ...                 # PHASE_CHAIN, QA_PARALLEL_BRANCH, AND_RELEASE
def check_phase_model(phases, triggers, durations, policy) -> list[str]: ...           # invariant violations (§6.7)
```

### 4.3 Snapshot sections and projection rows

- Snapshot payload (`PlanningSnapshot`, stage 02): `phases` (every `Phase`), `role_demands` (the index `phase id →
  phase.role_demands`, derived from `phases`, never a second source), and the node-level `edges` returned by
  `materialize` (chain edges + topology edges + part links). Add the `Phase` contract to stage 02 if it is missing and
  record the decision.
- Projection rows (through the writer of §4.4): `focus.SnapshotPhase` (one row per phase; `BlockedReasonsJson` and
  `ConditionalReasonsJson` copied from the job **after** `propagate`) and, on `focus.SnapshotJob`, `FinalQaRequired`,
  `InProcessQaRequired`, `IpHoldStatus`, `OtherBuyoffsJson`, `StartPhaseId`, `FinishPhaseId`.
- Readiness gaps (`focus.ReadinessGap`): the INFO notes of §8 (per job or counted per line) and, in live mode while
  `qa.hold_location_source` is `open_decision`, the POLICY gap `OD-03`.
- Read-only readiness query `queries/quality/inspection_profile.sql`: per buyoff row joined to `FOCUS_INSPECTION_COUNTS`
  aggregated by (line, SOI) — `COUNT_CHECK` ∈ `NO_COUNTS` | `COUNT_ROWS_CONFLICT` (MIN ≠ MAX) | `COUNTS_DISAGREE` |
  `CONSISTENT`, and `IP_HOLD_REQUIREMENT` ∈ `HOLD_LOCATIONS_REQUIRED` (IP count > 0) | `NONE`.

### 4.4 `focus/data/work_projection.py` — the one writer of the twelve S05 tables

This stage is the first at which every S05 fact exists, so it completes the writer. Stages 09–11 add their table
mappers to this module as pure functions; this stage assembles them, owns `focus.SnapshotAircraft` and
`focus.SnapshotJob` rows end to end, and proves that **every column of every S05 table has exactly one source**.

```python
S05_INSERT_ORDER = ("focus.SnapshotAircraft", "focus.SnapshotDurationStatistic", "focus.SnapshotJob",
                    "focus.SnapshotPhase", "focus.SnapshotEdge", "focus.SnapshotReworkLink",
                    "focus.SnapshotReleaseMilestone", "focus.SnapshotPartShortage", "focus.SnapshotDurationEpisode",
                    "focus.SnapshotCalendarDay", "focus.SnapshotShift", "focus.SnapshotControlStationFact")   # FK-safe
COLUMNS: Mapping[str, tuple[str, ...]]          # per table, in DDL order (asserted against schema/tables/05_*.yaml)
def project_work(snapshot: PlanningSnapshot) -> WorkProjection: ...       # pure: {table: tuple[row tuple]}
def manifest(p: WorkProjection) -> dict[str, tuple[int, str]]: ...        # rows and SHA-256 of canonical rows per table
def write_work_projection(conn, p: WorkProjection) -> None: ...           # bulk insert in S05_INSERT_ORDER (stage 04 bulk
                                                                         # path) inside the caller's transaction
```

Stage 06's projection step calls `project_work` → `write_work_projection` → records `manifest` with the snapshot, in one
transaction, **before** `usp_PromoteSourceHead`; projections are written once per snapshot and never updated. Rows:
one `SnapshotAircraft` row per census line (excluded lines included) and one `SnapshotJob` row per census job (anchors and
every disposition included).

| `focus.SnapshotAircraft` columns | Source in the snapshot payload | Stage |
| --- | --- | ---: |
| `SnapshotId`, `LineNumber`, `Site`, `Program` | snapshot id; census line; scope configuration (settings or scope receipt) | 06 |
| `CustomerCode`, `MinorModel` | first non-null `CUSTOMER_CODE` / `MINOR_MODEL_IDENT` of the line's census rows in row order | 06 |
| `SourceRows`, `DuplicateSourceRows`, `CensusJobs`, `StatusCountsJson` | census reconciliation (raw status text → row count, exact text) | 06 |
| `ScopeAdmission`, `ScopeReason` | scope receipt line decision (default `ADMIT`) | 06 |
| `AdmittedOpenJobs`, `VerifiedCompleteJobs`, `BlockedJobs`, `QuarantinedJobs`, `ExcludedJobs` | count of final dispositions (after `propagate`) — they add up to `CensusJobs` | 11 → here |
| `ExecutableOnlyJobs`, `ConditionalJobs` | ADMITTED jobs with at least one executable-only / conditional reason | 11 → here |
| `CalendarStatus`, `CalendarLoadId`, `CalendarMinDate`, `CalendarMaxDate`, `CalendarHoles`, `CalendarConflictDays`, `CalendarRevision` | the line's `LineCalendar` | 10 |
| `Cs744LoadDate`, `Cs744UnloadDate`, `DueProxyDate`, `DueUtc`, `DueState`, `DueUnknownReason` | the line's (line, "744") `CSFact` and `due_instant` | 10 |
| `CoverageGap`, `LastEligibleShiftEndUtc` | `coverage_gaps` | 10 |

| `focus.SnapshotJob` columns | Source in the snapshot payload | Stage |
| --- | --- | ---: |
| `SnapshotId`, `JobId`, `Site`, `Program`, `LineNumber`, `Soi`, `Revision`, `Operation`, `EffectiveFromDate`, `EffectiveToDate` | `JobKey` (NULL revision/operation/effectivity = omitted by the source, never fabricated) | 06 |
| `Description`, `SourceStatus`, `StatusClass`, `Team`, `ControlStation`, `MinorModel`, `CustomerCode`, `ParentSoi`, `IsRework`, `FirstAvailableUtc`, `ActualStartUtc`, `ActualCompleteUtc`, `SourceEvidenceRef` | the census job; a `DUPLICATE_SOURCE_KEY` job carries **no** row values (NULLs, `StatusClass` `UNKNOWN`, evidence = every row ordinal — DC-14) | 06 |
| `RootSoi` | root of the job's `PARENT_SOI` chain (`root_chain`; the job itself without a parent) | 11 |
| `ReworkClass`, `DefectOriginTeam` | `rework_classification` row of the job | 06 / 11 |
| `PerformedElapsedMinutes`, `RemainingElapsedMinutes`, `CriticalFlowMinutes`, `TotalMechanics`, `PrimaryMechanicCount`, `AssistCount`, `TotalLaborMinutes` | work progress and flow standard as sourced | 09 |
| `CrewDemand`, `DurationBasis`, `ScheduledElapsedMinutes`, `StandardPersonMinutes`, `DurationStatisticId`, `DurationGroupLevel` | `DurationEstimate` (or `Unavailable`: NULLs) | 09 |
| `FinalQaRequired`, `InProcessQaRequired`, `IpHoldStatus`, `OtherBuyoffsJson` | `InspectionTrigger` (no buyoff row → 0, 0, NULL, NULL) | 12 |
| `StartPhaseId`, `FinishPhaseId` | `JobPhaseIndex` | 12 |
| `Disposition`, `FirstReasonCode`, `ReasonsJson`, `ExecutableEligible`, `ExecutableOnlyReasonsJson`, `ConditionalReasonsJson` | final `JobReasons` after `propagate`; precedence VERIFIED_COMPLETE > EXCLUDED > QUARANTINED > BLOCKED > ADMITTED; `FirstReasonCode` = the code (text before the first colon) of the first reason of the winning class | 11 → here |

`focus.SnapshotPhase` ← `Phase`: `PhaseId`, `JobId`, `LineNumber`, `PhaseKind`, `Ordinal`, `SequenceInJob`,
`IsParallelBranch`, `BuyoffKind`, `HoldAfterWorkMinutes`, `HoldEvidenceRef`, `ElapsedMinutes`, `StandardPersonMinutes`,
`ParentElapsedMinutes`, `Status`, `Label` from the same-named fields; `CrewDemand`, `RoleCode`, `DemandTeam` from the
phase's single role demand (`count`, `role`, `team`; RELEASE → 0, `NONE`, NULL); `BlockedReasonsJson`,
`ConditionalReasonsJson` from the job's final reasons.

The other ten tables are mapped by the stage that owns their facts: `SnapshotDurationEpisode` and
`SnapshotDurationStatistic` (09 §4.3), `SnapshotCalendarDay`, `SnapshotShift` and `SnapshotControlStationFact` (10 §4.3),
`SnapshotEdge`, `SnapshotReworkLink`, `SnapshotReleaseMilestone` and `SnapshotPartShortage` (11 §4.3), and
`SnapshotPhase` (this stage). Before this stage exists, stages 09–11 exercise their own tables on SQL Server with explicit
test parent rows (`tests/integration/conftest.py::insert_s05_parents`, test data only, never a production default).

## 5. Rules

**Buyoff facts (C10, C11)**

- **R12.1 (C10, C11)** `buyoff_plan` is matched to the census by exact `(LINE_NUMBER, SHOP_ORDER_IDENTIFIER)`. A row for
  no census job → INFO `BUYOFF_JOB_NOT_IN_CENSUS` (counted per line). A census job without a row is planned with **no
  inspections** and flagged INFO `BUYOFF_ROW_MISSING` (one gap per line with the count) so the omission is visible; its
  `IpHoldStatus` is NULL. **This rule awaits the owner's confirmation** — record it as an open question in the decisions
  register and in the stage evidence; do not invent inspections for such jobs, and do not block them, until the owner
  rules. Repeated rows for one job that differ → job blocked `BUYOFF_CONFLICT`; identical repeats collapse.
- **R12.2 (C11)** Counts: NULL or 0 → not required; > 0 → required; negative or not an integer → job blocked
  `BUYOFF_COUNT_INVALID` (the first build read such values as 0). `FINAL_QUALITY_INSP > 0` → exactly **one** FINAL_QA phase
  of `qa.final_minutes` (45 minutes, user_requirement), whatever the count. Each other kind with a count > 0 → exactly one
  OTHER_BUYOFF branch of that kind (count 2 is still one branch). `SHOP_ORDER_STATUS` on this table is kept only.
- **R12.3 (C11)** OTHER_BUYOFF minutes come from the `inspection_standards` row whose `INSPECTION_TYPE` equals the kind
  **exactly** and whose `SCHEDULING_RELATIONSHIP` is exactly `PARALLEL_BRANCH`; `DURATION_MINUTES ≤ 0` → every job
  needing that kind blocked `BUYOFF_STANDARD_INVALID`. A kind with no such row uses `qa.other_buyoff_minutes` (20,
  fixture_default) and records INFO `BUYOFF_STANDARD_DEFAULTED: <kind>` once per run (the first build defaulted
  silently, so a misspelled type was never noticed). `AFTER_WORK_FS` and `TOTAL_ACROSS_HOLDS` rows are display only —
  final and in-process minutes come from policy (45 / 45).
- **R12.4 (C10)** `inspection_counts` is a **cross-check only**: when its final or in-process count differs from the
  buyoff plan, or two of its rows for one job differ, record INFO `INSPECTION_COUNT_MISMATCH` for the job. It never
  creates, removes or locates a phase. (Its freshness still applies like any captured dataset.)

**In-process inspection (C10)**

- **R12.5 (C10)** In-process QA is **45 minutes TOTAL** for the job (`qa.total_ip_minutes`, user_requirement), allocated
  across the job's **sourced** hold points (`qa.ip_allocation = SOURCED_HOLD_ALLOCATIONS`): each hold's
  `INSPECTOR_MINUTES` is its IP_QA phase length and the job's holds must sum **exactly** to 45. Never 45 per hold; never a
  hold inserted at a midpoint or any other invented position (`qa.unknown_hold_location = BLOCK`).
- **R12.6 (C10)** Hold status for a job whose buyoff requires IP, checked in this order (the first failure sets
  `IpHoldStatus`; every failure blocks the job in **every** plan, FORECAST included — the OD-03 correction):
  no hold rows → `UNKNOWN_LOCATION` (`IP_HOLD_UNKNOWN_LOCATION: in-process QA required without a sourced hold location`);
  Σ `INSPECTOR_MINUTES` ≠ 45 → `ALLOCATION_MISMATCH` (`IP_HOLD_ALLOCATION_MISMATCH: holds sum <n>, policy 45`);
  two holds at one `AFTER_WORK_MINUTES` → `DUPLICATE_POSITION`;
  any position not strictly inside `(0, total production minutes)` (performed + remaining for IN_PROGRESS work) →
  `POSITION_INVALID`; otherwise `SOURCED`. Holds of a job whose buyoff requires no IP are not applied (INFO
  `IP_HOLDS_WITHOUT_REQUIREMENT`); an IP count different from the number of holds → INFO `IP_HOLD_COUNT_DIFFERS`.
- **R12.7 (C10, C38)** `AFTER_WORK_MINUTES` is measured in production minutes from the **job** start, inspection time
  excluded. For an IN_PROGRESS job a hold at or before the performed minutes lies in work already done whose inspection
  status is not sourced: the job becomes executable-only `IP_HOLD_STATUS_UNKNOWN: hold at <p> precedes performed <q>` and
  conditional, and that hold is not re-planned; the remaining holds split the remaining work.

**Final inspection, buyoffs and the release (C11)**

- **R12.8 (C11)** FINAL_QA (45 minutes) follows **all** production and in-process phases: the main chain is
  `WORK … (IP_QA, WORK)* … FINAL_QA`. OTHER_BUYOFF branches start after the **last** WORK segment and run beside
  FINAL_QA. One zero-work RELEASE (AND) waits for FINAL_QA (or the last WORK when no final is required) **and** every
  branch. Every successor of the job — template, rework, part-gated or QA — depends on that RELEASE. All chain edges are
  FS, lag 0, hard: `PHASE_CHAIN` between consecutive main-chain phases, `QA_PARALLEL_BRANCH` from the last WORK to each
  branch, `AND_RELEASE` from each branch and from the last main-chain phase to the RELEASE. FS means ≥ — a gap is
  allowed, immediacy is never forced.
- **R12.9 (C10, C11)** Separate minutes: IP (45 total) and FINAL (45) are **90 separate QA minutes** when both are
  required; branch minutes are additional and parallel. Embedded inspection minutes are never double-counted: when
  `qa.standard_includes_inspection_minutes = true` (fixture_default false) the embedded minutes (45 if IP is required + 45
  if final is required) are carved **once** out of a **flow standard** (`basis = FLOW_CRITICAL_MINUTES`); a standard that
  cannot contain them (`work − embedded ≤ 0`) → job blocked `QA_RECONCILIATION_INVALID`; a carve-out records INFO
  `QA_MINUTES_CARVED: <n>`. Remaining minutes (`REMAINING_ELAPSED`) and rework statistics (`ELAPSED_ACTIVE_EPISODES`)
  are measured production time and are never carved.

**Segments and conservation (G04)**

- **R12.10 (C10)** WORK is split first at the sourced hold positions, then every WORK piece longer than
  `duration.max_segment_minutes` (240, fixture_default) is split into `k = ceil(m / 240)` near-equal segments
  (`m // k`, with the first `m % k` segments one minute longer), chained by `PHASE_CHAIN`. Every segment is positive.
- **R12.11 (C14)** Conservation: Σ WORK minutes = the job's production elapsed after any carve-out (its
  `ParentElapsedMinutes`); Σ WORK standard effort = the job's standard effort. Effort per segment follows
  `duration.standard_effort_basis`: `ELAPSED_TIMES_CREW` → segment minutes × crew (recomputed from carved minutes when a
  carve-out applies); `TOTAL_LABOR_MINUTES` → the sourced total labor (mechanic labor, never carved) apportioned
  exactly by segment minutes with the largest-remainder rule (exact fractions; ties to the earlier segment). QA phase
  effort = phase minutes × 1 inspector.
- **R12.12 (C14)** A job whose duration is unavailable (blocked by stage 09) gets one WORK placeholder of 0 minutes
  ("work (duration unavailable)") and its RELEASE, with crew demand = its valid `TOTAL_MECHANICS` or 0 (= unavailable,
  never 1). A verified-complete anchor gets exactly one RELEASE node with status COMPLETE and its actual start/end; it
  is never re-planned. Phases are built for every other job — blocked or not — so the UI can show what the job needs;
  holds are included only when `SOURCED`.

**Crew and inspectors (C10, C11, C14)**

- **R12.13 (C14)** WORK phases demand `RoleDemand(team = job team, role = "MECHANIC", count = crew demand, bundle =
  the job's requirement bundle with that count)`; the crew is `TOTAL_MECHANICS`, simultaneous distinct people (OD-01).
  RELEASE demands nothing (`RELEASE_HAS_CREW` if it ever does).
- **R12.14 (C10, C11)** Every QA phase (IP_QA, FINAL_QA, OTHER_BUYOFF) demands **one** inspector:
  `RoleDemand(team = qa.inspector_team ("QA"), role = "INSPECTOR", count = 1, bundle = qa.inspector_cert_groups
  ([["QA"]]), census required)`. Inspectors come only from the QA team's pool, are distinct people per inspection,
  hold the whole bundle over the whole interval, and are never production people; an empty or missing bundle rejects
  the policy at load (`QA_BUNDLE_EMPTY`); the pool is the real roster, never unlimited.
- **R12.15 (C10)** Production crew during an in-process hold follows `qa.crew_during_ip` (fixture_default `RELEASE`):
  `RELEASE` → the crew is free during the inspection; `WAIT` → each IP_QA phase records `retained_crew_from` (the
  preceding WORK phase) and the decoder books WAIT duty for that crew from the WORK end to the inspection end,
  **atomically** with the inspector (stage 13/15; `WAIT_DUTY_INFEASIBLE` when it cannot). Any other value rejects the
  policy at load.
- **R12.16** Supported policy values only: `qa.ip_allocation = SOURCED_HOLD_ALLOCATIONS`, `qa.unknown_hold_location =
  BLOCK`, `qa.total_ip_minutes`, `qa.final_minutes`, `qa.other_buyoff_minutes` and `duration.max_segment_minutes` > 0;
  anything else → `POLICY_VALUE_UNSUPPORTED` at load.

**Integrity**

- **R12.17 (C10, C11)** Before the snapshot is hashed, `check_phase_model` re-derives the invariants of §6.7; any
  violation is a program defect: the run is rejected `SNAPSHOT_INVARIANT_FAILED: <detail>` — a wrong phase model is never
  admitted.

## 6. Algorithms and data flow

### 6.1 Build steps (inside the snapshot build order of prompt 11 §6.1)

1. `read_standards`, `read_buyoffs`, `read_holds`, `count_crosscheck` → diagnostics and reasons.
2. `build_triggers` → one `InspectionTrigger` per census job (hold status per R12.6, in-progress positions per R12.7).
3. `expand_phases` → phases, `JobPhaseIndex`, chain edges (§6.3–6.5).
4. `graph.materialize(topology, part_links, index, chain_edges)` → node-level edges.
5. `graph.propagate(...)` → final dispositions (stage 11 R11.21); then `check_phase_model` (§6.7); then stage 06's
   projection step runs `project_work` → `write_work_projection` (§4.4) before the source head is promoted.

### 6.2 `phase_plan`

```python
def phase_plan(work_minutes, performed, basis, trigger, policy, buyoff_minutes):
    problems, carved = [], 0
    final_m, max_seg = policy.int("qa.final_minutes"), policy.int("duration.max_segment_minutes")
    if trigger and policy.bool("qa.standard_includes_inspection_minutes") and basis == "FLOW_CRITICAL_MINUTES":
        embedded = (policy.int("qa.total_ip_minutes") if trigger.ip_required else 0) + (final_m if trigger.final_required else 0)
        if work_minutes - embedded <= 0:
            return [PhaseSpec("WORK", work_minutes, "work (QA reconciliation failed)")], \
                   [("BLOCK", f"QA_RECONCILIATION_INVALID: standard {work_minutes} cannot contain {embedded} embedded minutes")], 0
        work_minutes, carved = work_minutes - embedded, embedded
    total, cursor, pieces = performed + work_minutes, performed, []
    holds = trigger.ip_holds if trigger and trigger.ip_required and trigger.ip_hold_status == "SOURCED" else ()
    for h in holds:                                         # sorted by position
        if h.after_work_minutes <= performed:
            problems.append(("EXECUTABLE_ONLY", f"IP_HOLD_STATUS_UNKNOWN: hold at {h.after_work_minutes} precedes performed {performed}"))
            continue
        pieces += [PhaseSpec("WORK", h.after_work_minutes - cursor, "work"),
                   PhaseSpec("IP_QA", h.inspector_minutes, f"in-process hold @{h.after_work_minutes}", hold=h)]
        cursor = h.after_work_minutes
    if total - cursor > 0:
        pieces.append(PhaseSpec("WORK", total - cursor, "work"))
    specs = []
    for p in pieces:
        if p.kind == "WORK" and p.minutes > max_seg:
            k = -(-p.minutes // max_seg); base, extra = divmod(p.minutes, k)
            specs += [PhaseSpec("WORK", base + (1 if i < extra else 0), f"work segment {i + 1}/{k}") for i in range(k)]
        else:
            specs.append(p)
    if trigger and trigger.final_required:
        specs.append(PhaseSpec("FINAL_QA", final_m, "final inspection"))
    for kind in (trigger.other_buyoffs if trigger else ()):
        specs.append(PhaseSpec("OTHER_BUYOFF", buyoff_minutes.get(kind, policy.int("qa.other_buyoff_minutes")),
                               f"{kind} buyoff", parallel=True, buyoff_kind=kind))
    return specs, problems, carved
```

Hold validity (R12.6) is decided in `build_triggers` before `phase_plan` runs, so `phase_plan` only ever sees holds that
are strictly inside the job and sum to 45.

### 6.3 `expand_phases` (per job, deterministic)

```python
for job in census.jobs (sorted by id):
    if job in census.verified_complete:
        one RELEASE phase, status COMPLETE, actual_start = ACT_START, actual_end = ACT_COMP or cutoff, no demands
        index.start = index.finish = that phase; continue
    est = durations.get(job)
    crew = est.crew_size if est else (valid TOTAL_MECHANICS or 0)
    if est is None:  specs = [PhaseSpec("WORK", 0, "work (duration unavailable)")]
    else:            specs, problems, carved = phase_plan(est.elapsed_minutes, performed(job), est.basis, trigger, policy, minutes)
                     add problems to reasons (BLOCK → blocked, EXECUTABLE_ONLY → executable-only + conditional)
    work = [s for s in specs if s.kind == "WORK"]
    efforts = allocate_effort([s.minutes for s in work], effort_reference(est, carved, crew), basis, crew)
    ordinals per kind from 0; sequence: main chain, then branches, then RELEASE
    WORK → RoleDemand(job.team, "MECHANIC", crew, bundle_with_count(requirements[job], crew))
    QA   → RoleDemand(qa.inspector_team, "INSPECTOR", 1, inspector_bundle)
    IP_QA under WAIT → retained_crew_from = id of the WORK phase just before it
    RELEASE → elapsed 0, effort 0, demands ()
    index.start = first WORK phase; index.finish = RELEASE
    chain edges per R12.8
```

`effort_reference` is `Σ carved WORK minutes × crew` under ELAPSED_TIMES_CREW and the sourced total labor under
TOTAL_LABOR_MINUTES; `allocate_effort` returns `[m × crew]` or the largest-remainder apportionment.

### 6.4 Worked example — fixture `1303/ROOT3` (C10, C11; A31, A32)

ROOT3: unstarted, WORK 100 minutes, crew 2, holds after 40 (20 inspector minutes, `FIXTURE-OP-0040`) and after 80 (25,
`FIXTURE-OP-0080`), final required, one ODAUNITMEMBER buyoff (20 minutes from `inspection_standards`).

| Seq | Kind | Ordinal | Minutes | Std effort | Demand | Notes |
| ---: | --- | ---: | ---: | ---: | --- | --- |
| 0 | WORK | 0 | 40 | 80 | 2 × MECHANIC, ROOT3's team, bundle {B} | work |
| 1 | IP_QA | 0 | 20 | 20 | 1 × INSPECTOR, QA, [["QA"]] | in-process hold @40 |
| 2 | WORK | 1 | 40 | 80 | 2 × MECHANIC | work |
| 3 | IP_QA | 1 | 25 | 25 | 1 × INSPECTOR | in-process hold @80 |
| 4 | WORK | 2 | 20 | 40 | 2 × MECHANIC | work |
| 5 | FINAL_QA | 0 | 45 | 45 | 1 × INSPECTOR | final inspection |
| 6 | OTHER_BUYOFF | 0 | 20 | 20 | 1 × INSPECTOR | ODAUNITMEMBER buyoff, parallel |
| 7 | RELEASE | 0 | 0 | 0 | — | RELEASE (AND) |

Edges: `PHASE_CHAIN` W0→IP0→W1→IP1→W2→FINAL; `QA_PARALLEL_BRANCH` W2→ODA; `AND_RELEASE` FINAL→REL and ODA→REL.
Totals: production 40 + 40 + 20 = **100** (conserved), effort 200; IP 20 + 25 = **45** (not 90); IP 45 + FINAL 45 = **90
separate QA minutes**, plus the 20-minute branch in parallel. If W2 ends at minute `t`, FINAL can run `[t, t + 45)` and
ODA `[t, t + 20)` at the earliest, so RELEASE ≥ `t + 45`; if the only inspector is busy until `t + 30`, FINAL and ODA
cannot both use that inspector at once and RELEASE moves later — FS allows the gap. Both successors of ROOT3 depend on
its RELEASE. The rework children NC3 and PU3 gate W0 (ROOT3's start node) through their own RELEASE (stage 11).

### 6.5 More vectors (each is a test)

| Case | Result |
| --- | --- |
| Unstarted WORK 500, crew 3, no IP, final | WORK 167 / 167 / 166 (effort 501 / 501 / 498), FINAL 45, RELEASE; Σ 500, Σ effort 1,500 |
| WORK 100 split 40/40/20, basis TOTAL_LABOR_MINUTES with total labor 101 | raw 40.4 / 40.4 / 20.2 → **41 / 40 / 20** (largest remainder, tie to the earlier) |
| IN_PROGRESS performed 70, remaining 130, crew 2, holds @50 (20) and @120 (25) | hold @50 → executable-only `IP_HOLD_STATUS_UNKNOWN` + conditional, not re-planned; WORK 50, IP 25, WORK 80 (Σ 130) |
| Fixture `1304/ROOT4` (performed 40, remaining 60, crew 2, final) | WORK 60 (effort 120), FINAL 45, RELEASE; start node = that WORK |
| IP required, no hold rows | `UNKNOWN_LOCATION`, blocked in EXECUTABLE **and** FORECAST; no IP_QA phase anywhere |
| Holds 45 + 45 | `ALLOCATION_MISMATCH: holds sum 90, policy 45` (the "45 per hold" error cannot pass) |
| Holds 20 + 25 at the same position 40 | `DUPLICATE_POSITION` |
| Hold at 0 or at 100 on a 100-minute job | `POSITION_INVALID` |
| `qa.standard_includes_inspection_minutes = true`, flow 190, IP + final required | WORK 100 (90 carved), INFO `QA_MINUTES_CARVED: 90`; flow 80 → `QA_RECONCILIATION_INVALID` |
| `FINAL_QUALITY_INSP = 2` | one FINAL_QA of 45 |
| `QUALITY_INSP = −1` | job blocked `BUYOFF_COUNT_INVALID` |
| Kind `PARTNER_QT` with no `PARALLEL_BRANCH` row | branch 20 minutes + INFO `BUYOFF_STANDARD_DEFAULTED: PARTNER_QT` |
| Verified-complete job | one RELEASE, status COMPLETE, actual times, no demands |

### 6.6 Chain edges

```python
def chain_edges(ph):
    main = [p for p in ph if p.kind != "RELEASE" and not p.is_parallel_branch]
    branches = [p for p in ph if p.is_parallel_branch]
    rel = next(p for p in ph if p.kind == "RELEASE")
    last_work = [p for p in main if p.kind == "WORK"][-1]
    out = [edge(a, b, "PHASE_CHAIN") for a, b in zip(main, main[1:])]
    out += [edge(last_work, b, "QA_PARALLEL_BRANCH") for b in branches]
    out += [edge(b, rel, "AND_RELEASE") for b in branches] + [edge(main[-1], rel, "AND_RELEASE")]
    return out          # every edge FS, lag 0, hard; id = digest_id("EDG", (a.id, b.id, "FS", 0, rule))
```

### 6.7 `check_phase_model` invariants (R12.17)

For every non-anchor job with a known duration: every WORK segment `0 < m ≤ max_segment`; Σ WORK = parent elapsed and
parent elapsed + carved = the job's scheduled elapsed; Σ WORK effort = the effort reference; IP required and SOURCED ⇒
Σ IP_QA minutes + Σ minutes of holds skipped by R12.7 = 45; final required ⇔ exactly one FINAL_QA of 45; each required
buyoff kind ⇔ exactly one parallel OTHER_BUYOFF with its minutes; exactly one RELEASE with 0 minutes, 0 effort and no
demand, fed by the last main-chain phase and every branch; WORK demands MECHANIC × crew from the job team; QA demands
INSPECTOR × 1 from `qa.inspector_team` with the policy bundle; anchors have exactly one COMPLETE RELEASE. The same
invariants are the rule text for V1 (`SEGMENT_INVALID`, `WORK_NOT_CONSERVED`, `PARENT_NOT_CONSERVED`,
`RELEASE_HAS_CREW`, `COMPLETE_PHASE_REPLANNED`) and V5 (`ROLE_MISMATCH`, `NOT_POOL_MEMBER`, `NOT_QUALIFIED`,
`CREW_SIZE_MISMATCH`) in stage 18, which re-derives them from the snapshot's raw rows.

## 7. SQL Server objects

| Object | Use | Dictionary |
| --- | --- | --- |
| `WEB_APP.FOCUS_BUYOFF_PLAN` | read, projection `SHOP_ORDER_IDENTIFIER, LINE_NUMBER, SHOP_ORDER_STATUS, MANUFACTURING_INSP, QUALITY_INSP, CC_INSP, ODAUNITMEMBER_INSP, PARTNER_QT_INSP, FINAL_QUALITY_INSP, IN_PROCESS_QUALITY_INSP, LOAD_TIMESTAMP` | `docs/sql/01_source_web_app.md` |
| `WEB_APP.FOCUS_INSPECTION_COUNTS` | read (cross-check only), the seven `…_INSPECTIONS` counts + `LOAD_TIMESTAMP` | same |
| `WEB_APP.FOCUS_INSPECTION_STANDARDS` | read `INSPECTION_TYPE, DURATION_MINUTES, SCHEDULING_RELATIONSHIP, DESCRIPTION` | same |
| `focus_stage.InspectionHold` | read current batch: `LineNumber, Soi, HoldSequence, AfterWorkMinutes, InspectorMinutes, EvidenceRef` | `docs/sql/02_landing_supplemental_feeds.md` |
| `focus.SnapshotPhase`, `focus.SnapshotJob` (QA and endpoint columns) | write (projection step) | `docs/sql/05_focus_snapshot_work.md` |
| `focus.ReadinessGap` | write QA notes and the OD-03 POLICY gap | `docs/sql/04_focus_source_runs.md` |

`CK_SnapshotPhase_Shape` enforces the shape per kind (RELEASE: 0 minutes, 0 effort, crew 0, role NONE; QA kinds: positive
minutes, crew exactly 1, role INSPECTOR; WORK: role MECHANIC), `CK_SnapshotPhase_Buyoff` that only OTHER_BUYOFF rows are
parallel and carry a kind, `CK_SnapshotPhase_Hold` that only IP_QA rows carry a hold position, and
`CK_SnapshotPhase_Status` that only a RELEASE can be COMPLETE. Exercise each with a failing insert.

## 8. Failure behavior and reason codes

| Code | Scope / effect | Trigger |
| --- | --- | --- |
| `IP_HOLD_UNKNOWN_LOCATION`, `IP_HOLD_ALLOCATION_MISMATCH`, `IP_HOLD_DUPLICATE_POSITION`, `IP_HOLD_POSITION_INVALID` | job BLOCKED in every plan | R12.6 |
| `IP_HOLD_STATUS_UNKNOWN` | job executable-only + conditional | R12.7 |
| `QA_RECONCILIATION_INVALID` | job BLOCKED | R12.9 |
| `BUYOFF_COUNT_INVALID`, `BUYOFF_CONFLICT`, `BUYOFF_STANDARD_INVALID` | job BLOCKED | R12.1–R12.3 |
| `PREDECESSOR_NOT_SCHEDULABLE` | successors of a QA-blocked job | stage 11 propagation |
| INFO | `BUYOFF_ROW_MISSING` (per line, with count; planned without inspections — owner confirmation pending), `BUYOFF_JOB_NOT_IN_CENSUS`, `BUYOFF_STANDARD_DEFAULTED`, `INSPECTION_COUNT_MISMATCH`, `IP_HOLDS_WITHOUT_REQUIREMENT`, `IP_HOLD_COUNT_DIFFERS`, `QA_MINUTES_CARVED` | never block |
| `OD-03` (POLICY gap, live) | every IP-required job blocked `IP_HOLD_UNKNOWN_LOCATION` while no producer exists | `qa.hold_location_source` open_decision |
| `QA_BUNDLE_EMPTY`, `POLICY_VALUE_UNSUPPORTED` | policy rejected at load | R12.14–R12.16 |
| `SNAPSHOT_INVARIANT_FAILED` | run REJECTED | R12.17 |
| Engine / ledger (stages 13, 15) | `WAIT_DUTY_INFEASIBLE`; inspector overlap is impossible by the ledger | R12.15 |
| Validator (stage 18) | V1 `SEGMENT_INVALID`, `WORK_NOT_CONSERVED`, `PARENT_NOT_CONSERVED`, `RELEASE_HAS_CREW`, `COMPLETE_PHASE_REPLANNED`; V2 `PRECEDENCE_VIOLATION` on chain and AND edges; V5 `ROLE_MISMATCH`, `NOT_POOL_MEMBER`, `NOT_QUALIFIED`, `CREW_SIZE_MISMATCH` for inspectors | §6.7 |
| Dispatch (stage 19) | `QA_HOLD_OPEN` | an IP or final inspection not complete at action time |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_root3_phase_model` | fixture ROOT3 → exactly the §6.4 table, edges and totals | A31, A32 |
| `test_ip_total_is_45_not_per_hold` | holds 20 + 25 → SOURCED, Σ IP 45; holds 45 + 45 → ALLOCATION_MISMATCH; IP allocations never multiplied by the hold count | A31 |
| `test_no_midpoint_without_location` | IP required, no holds → no IP_QA phase; job blocked in EXECUTABLE and FORECAST placeability | A31 |
| `test_hold_check_order` | mismatch + duplicate together → ALLOCATION_MISMATCH reported first; duplicate alone; position 0 / = total | A31 |
| `test_in_progress_hold_positions` | performed 70 / remaining 130 vector of §6.5 | A31, A26 |
| `test_final_separate_and_release` | IP 45 + FINAL 45 + ODA 20, two successors → 90 separate QA minutes; both successors depend on RELEASE; RELEASE fed by FINAL and ODA | A32 |
| `test_fs_means_at_or_after` | a chain edge holds with a 30-minute gap; `edge_holds` false only when the successor starts before | A32 |
| `test_buyoff_counts_and_standards` | NULL/0 not required; −1 BUYOFF_COUNT_INVALID; count 2 one phase; missing standard → 20 + BUYOFF_STANDARD_DEFAULTED; DURATION 0 → BUYOFF_STANDARD_INVALID | A32, A234 |
| `test_inspection_counts_cross_check_only` | counts disagree → INFO INSPECTION_COUNT_MISMATCH; phases identical with and without the dataset | A234 |
| `test_inspector_demand_contract` | every QA phase demands 1 INSPECTOR from `QA` with [["QA"]]; WORK demands never name the QA team; an empty bundle policy is rejected (`QA_BUNDLE_EMPTY`) | A33 |
| `test_wait_policy_retained_crew` | `qa.crew_during_ip = WAIT` → each IP_QA has `retained_crew_from` = the preceding WORK; `RELEASE` → None; any other value rejected | A33 |
| `test_segment_split_and_effort` | 500 → 167/167/166; TOTAL_LABOR 101 → 41/40/20; every segment positive and ≤ 240 | A233 |
| `test_qa_carve_out_once` | flag true: flow 190 → WORK 100; flow 80 → QA_RECONCILIATION_INVALID; REMAINING_ELAPSED and ELAPSED_ACTIVE_EPISODES never carved | A235 |
| `test_anchor_and_unavailable_phases` | anchor → one COMPLETE RELEASE; unavailable duration → WORK 0 placeholder, crew = valid TOTAL or 0, never 1 | A31 |
| `test_index_and_materialize` | start node = first OPEN WORK (ROOT4: its remaining WORK), finish = RELEASE; NC3 RELEASE → ROOT3 W0 edge after `materialize` | A27 (shared) |
| `test_invariants_reject_bad_model` | monkeypatch a segment to 39 minutes → `SNAPSHOT_INVARIANT_FAILED`, nothing admitted | A236 |
| `test_phase_projection_checks` (sqlserver) | insert an IP_QA row with crew 2, a RELEASE with crew 1, a COMPLETE WORK → each rejected by its CHECK | A236 |
| `test_work_projection_covers_every_column` | parse `schema/tables/05_focus_snapshot_work.yaml` → `COLUMNS` equals each table's column list in order; every column has exactly one mapper; `project_work` on the fixture fills every NOT NULL column | A237 |
| `test_work_projection_round_trip` (sqlserver) | write the fixture snapshot's projection → row counts per table equal the payload (lines, jobs, phases, edges, milestones, shortages, episodes, statistics, days, shifts, facts); `CK_SnapshotAircraft_Census` holds; re-reading and re-hashing equals `manifest` | A237 |

A33's second half — one qualified inspector never booked on two aircraft at once and WAIT duty booked atomically — is
proven by the ledger and decoder; record A33 here as **partial (demand side)** and re-observe it at the stage 15 gate
(`tests/engine/test_qa_inspector_competition.py`: two aircraft need the only inspector at the same minute → the
inspections are sequential, never overlapping; with WAIT the retained crew holds WAIT duty until the inspection ends).

Proposed new acceptance cases:
- **A233 · 12** — Production work longer than 240 minutes splits into near-equal positive segments whose elapsed and
  standard effort add back exactly to the job (largest remainder for apportioned labor).
- **A234 · 12** — A buyoff kind without a `PARALLEL_BRANCH` standard uses the 20-minute default with
  `BUYOFF_STANDARD_DEFAULTED`; a negative count blocks the job (`BUYOFF_COUNT_INVALID`); inspection counts never create,
  remove or move a phase.
- **A235 · 12** — Inspection minutes embedded in a flow standard are carved out exactly once and never from remaining
  or statistic durations; a standard too short to contain them blocks the job (`QA_RECONCILIATION_INVALID`).
- **A236 · 12** — The snapshot builder rejects a phase model that breaks an invariant (IP 45 total, one FINAL 45, one
  crewless RELEASE, conservation) instead of admitting it.
- **A237 · 12** — Every column of the twelve S05 projection tables has exactly one writer; a snapshot's projection
  (one `SnapshotAircraft` row per census line, one `SnapshotJob` row per census job) equals its payload and hashes to
  its manifest.

## 10. Lessons from the first build

1. **45 per hold** is the classic error (A31 exists because of it): allocations must sum to exactly 45, checked first.
2. **OD-03 was understated.** The policy file said an unknown hold location blocks only executable work; the decisions
   register corrected it: it blocks **every** plan, FORECAST included. Use the correction.
3. **Negative or text buyoff counts were read as 0**, silently dropping required inspections. Block them.
4. **A misspelled inspection type silently got the 20-minute default.** Record `BUYOFF_STANDARD_DEFAULTED`.
5. **Repeated buyoff rows: the last one won silently**; a census job without a buyoff row got no QA silently. Block
   conflicts; count missing rows per line.
6. **A `work_progress` row for a job that is not IN WORK made V1 fail every plan** (`PARENT_NOT_CONSERVED`). Stage 09
   ignores such rows (INFO `WORK_PROGRESS_NOT_IN_WORK`); phase expansion and V1 use the same duration authority, so
   their totals cannot drift.
7. **A stale cross-check dataset still blocks EXECUTABLE plans** (freshness applies to every captured dataset even
   though nothing schedules from `inspection_counts`). Tell the producer; do not exempt it silently.
8. **WAIT duty must be booked with the inspector in one transaction**; a half-booked retained crew corrupted person
   budgets in early versions.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_inspections.py tests/unit/test_phase_plan.py tests/unit/test_phase_model.py tests/unit/test_phase_invariants.py tests/unit/test_work_projection.py
python -m pytest -q -m sqlserver tests/integration/test_work_projections.py      # every S05 table, written by work_projection
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo
python -m focus.cli snapshot-graph --snapshot <id> --job 1303/ROOT3 --phases --json
```

Expected: all green; ROOT3's phases, edges and totals exactly as §6.4; ROOT4's start node is its remaining WORK; every
`SnapshotPhase` row satisfies the shape constraints; all twelve S05 tables are written for the fixture snapshot with
row counts equal to the payload; no `SNAPSHOT_INVARIANT_FAILED`. Save `evidence/12/REPORT.md` with
the commands, the ROOT3 table (expected vs observed), the §6.5 vectors, the QA readiness notes, the S05 projection
manifest (rows and hash per table), A31/A32 results, A33 marked *partial (demand side; ledger half at stage 15)*,
A233–A237 results, and the open items (OD-03 hold-location producer, inspector pool ownership, and the owner's
confirmation of the `BUYOFF_ROW_MISSING` rule). Set stage 12 to `fixture_verified` in `STATUS.json` only when all of that holds.

## 12. Do not

- Do not invent a hold position (midpoint or otherwise), charge 45 minutes per hold, or admit holds that do not sum to 45.
- Do not merge the final inspection into the in-process budget or the work standard, or carve embedded minutes twice.
- Do not let a successor depend on anything but the RELEASE, or force "immediately after" on an FS edge.
- Do not give a RELEASE a crew, a WORK segment zero or negative minutes (except the unavailable-duration placeholder of a
  blocked job), or segments that fail to add back to the job.
- Do not draw inspectors from production pools, an empty bundle or an unlimited pool.
- Do not let `inspection_counts` change the phase model.

## 13. Hand-off to the next stage

Stage 13 consumes `Phase.role_demands` (MECHANIC × `TOTAL_MECHANICS`, INSPECTOR × 1 from the QA pool) and
`retained_crew_from` for WAIT duty. Stage 14 computes an aircraft's completion from the RELEASE of every required job:
any required job left unplaced — a missing hold location included — makes the completion and its late cost **unknown**
(interaction 10, A45). Stage 15 builds `EngineContext.phases`, `job_phases`, `preds/succs` from `phases` and the
materialized edges, and places phases inside the stage-10 shift geometry. Stage 18 re-derives the §6.7 invariants for
V1/V2/V5. Stage 19 refuses dispatch while an inspection is open (`QA_HOLD_OPEN`). Stage 27's Quality view and job
detail read `SnapshotPhase`.
