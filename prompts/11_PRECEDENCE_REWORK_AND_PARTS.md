# Prompt 11 — Precedence, rework and part releases

> Stage 11 of 31 · Needs: 06 (admitted census, statuses, captured datasets, reason accumulator), 08 (job identity and
> requirement census, unchanged here), 09 (in-progress remaining work), 10 (site zone, cutoff minute, local-date helpers) ·
> Produces: `focus/data/graph.py` (job-level topology: `build_topology`, `instantiate_template`, `bridge_frontier`,
> `resolve_rework`, `in_progress_holds`, `tarjan_scc`, `topological_order`, `attach_part_releases`, `propagate`,
> `materialize`, `edge_floors`, `edge_holds`, `anchor_minute`), `focus/data/parts.py` (`root_chain`, `apply_events`,
> `build_parts`, `release_floor`), the snapshot sections `edges`, `rework_links`, `shortages`, `release_milestones` and the
> projection rows `focus.SnapshotEdge`, `focus.SnapshotReworkLink`, `focus.SnapshotReleaseMilestone`,
> `focus.SnapshotPartShortage` (plus the graph columns of `focus.SnapshotJob`) ·
> Requirement IDs: C01, C02, C03, C04, C25, C26, C38 · Acceptance cases: A25, A26, A27, A28, A29, A30 (plus A229–A232
> proposed in §9)

## 1. Why this stage matters

An aircraft line is a network of thousands of jobs. The model template (`FOCUS_PNET_DAG`, ~295,000 rows live) says which
job must finish or start before which other job, with a signed lag; rework repairs (NC/PU/CI) must be released before the
job they repair can proceed; and a missing part holds the job it is used on **and every job above it** in the parent
chain until the part is physically received. A plan that breaks one of these gates is either unbuildable on the floor
or unsafe. A plan that invents a gate that does not exist, or drops one that does, is wrong in a way nobody notices until
the shift starts.

The first build had five defects here that a production rebuild must not repeat: an advisory duplicate row could erase a
hard edge (dedupe ignored hardness); a FORECAST plan failed validation for placing work behind a reopened part although
FORECAST is allowed to use conditional floors; part ECD floors were computed in the dataset's UTC zone (20:00 the evening
before on the floor); disposition propagation ignored concurrency partners; and cycles that ran through a completed job
quarantined schedulable work. Each has a rule and a test below.

This stage builds the **job-level topology**: typed edges between job *sides* (`S` = start, `F` = finish), rework links,
part-release milestones, cycles, in-progress holds and disposition propagation. Stage 12 expands every job into its
phases (WORK segments, IP_QA, FINAL_QA, OTHER_BUYOFF, RELEASE) and calls `materialize` from this stage to turn job sides
into phase nodes. Keeping topology and phases apart is what lets each be tested exactly.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` groups **G03, G07, G08, G09, G22**; §6 interactions 2, 5, 6, 10 | The constraint groups this stage owns and the interactions you must regression-test |
| `docs/reference/09_DATA_SOURCES.md` §2.3–2.4 (exact matching, site-local dates), §4.1 `master_task_list` (`PARENT_SOI`, `ACT_START`, `ACT_COMP`, statuses), §4.2 `pnet_dag`, `neo_graph_rework`, `rework_classification`, §4.3 `work_progress`, §4.6 `etracs_active`, `etracs_history`, `part_events` | Every input column and its codes |
| `docs/sql/05_focus_snapshot_work.md` — `SnapshotEdge`, `SnapshotReworkLink`, `SnapshotReleaseMilestone`, `SnapshotPartShortage`, `SnapshotJob` | The projection rows you write and their CHECK constraints |
| `docs/reference/03_POLICY_REGISTRY.md` — `edges.*`, `rework.*`, `parts.*`, `scope.status_classes` | Values and authority labels |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` — OD-07, OD-08, OD-13 | Open semantics that change live behavior |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — A25–A30 | Exact acceptance wording |
| `docs/reference/14_SYNTHETIC_FIXTURES.md` §5 (lines 1303–1306) | The fixture jobs your tests and gate use |
| `prompts/15_WHOLE_FLEET_SCHEDULER.md` §4.1, §6.3–6.4; `prompts/18_INDEPENDENT_VALIDATOR.md` V2, V9 | How the engine and the validator consume what you build |

## 3. Inputs you can rely on

- From stage 06: the census — `jobs` keyed by `JOB-` transport id with `JobKey`, `job_index[(line, soi)] → job_id`
  (exact bytes), `status_class[job]` (through `scope.status_classes`), `verified_complete` (TERMINAL_COMPLETE jobs whose
  completion is verified), `parent_of[job] → job | None` (same line only; a `PARENT_SOI` not on the line ends the chain),
  `label(job)` (`"<line>/<SOI>"`), `actual_start`, `actual_complete`, `model` (`MINOR_MODEL_IDENT`), `is_rework`; the
  captured rows of `pnet_dag`, `neo_graph_rework`, `rework_classification` (current batch), `etracs_active` and
  `part_events` (already filtered by the reader: `ObservedAtUtc ≤ cutoff`, latest `SourceRevision` per key, voided
  excluded); dataset ids; run id; cutoff; mode (`fixture` | `live`); the active policy; and the `JobReasons` accumulator
  (per job: `quarantine`, `excluded`, `blocked`, `executable_only`, `conditional`, each an insertion-ordered set of
  `"CODE: detail"` strings).
- From stage 09: `performed_elapsed` / `remaining_elapsed` of IN_PROGRESS jobs (or their `REMAINING_UNKNOWN` block).
- From stage 10: the site zone `shift.timezone`, `local_midnight(date, zone)`, the cutoff minute.

## 4. Deliverables

### 4.1 `focus/data/graph.py` — job-level topology

```python
class Side(StrEnum):
    START = "S"                      # the job's first OPEN WORK phase (a verified-complete anchor: its COMPLETE RELEASE node)
    FINISH = "F"                     # the job's RELEASE (AND) milestone

SIDES = {"FS": (Side.FINISH, Side.START), "SS": (Side.START, Side.START),
         "FF": (Side.FINISH, Side.FINISH), "SF": (Side.START, Side.FINISH),
         "CONCURRENT": (Side.START, Side.START), "NONCONCURRENT": (Side.START, Side.START)}

@dataclass(frozen=True)
class JobEdge:
    pred_job: str; succ_job: str; line: int
    type: EdgeType                   # FS | SS | FF | SF | CONCURRENT | NONCONCURRENT
    lag_minutes: int                 # signed; NULL source lag = 0; never clamped
    hard: bool
    rule: str                        # SOURCE_PNET | BRIDGED_PNET | REWORK_INJECTED | REWORK_CONTINUATION_HOLD
                                     # | REWORK_CLOSURE_HOLD | REWORK_REOPENED_ROOT
    raw_type: str | None; raw_hard: str | None
    concurrency_mode: str | None     # REQUIRED_OVERLAP | NO_OVERLAP | SAME_START (concurrency types only)
    bridged_task_count: int | None   # BRIDGED_PNET only
    evidence: tuple[EvidenceRef, ...]
    @property
    def sides(self) -> tuple[Side, Side]: return SIDES[self.type.value]

@dataclass(frozen=True)
class ReworkLink:
    line: int; child_job: str; child_soi: str; root_soi: str | None; parent_soi: str | None; root_job: str | None
    rework_class: str | None; child_source_status: str | None
    link_status: str                 # LINKED | QUARANTINED | UNRESOLVED
    injection_basis: str             # REWORK_INJECTED | REWORK_CONTINUATION_HOLD | REWORK_CLOSURE_HOLD | REWORK_REOPENED_ROOT | NONE
    defect_origin_team: str | None; reasons: tuple[str, ...]; evidence: tuple[EvidenceRef, ...]

@dataclass(frozen=True)
class Diagnostic:                    # becomes a focus.ReadinessGap row (Effect INFO unless stated)
    code: str; scope: str; entity_key: str | None; line: int | None; detail: str; effect: str = "INFO"

@dataclass(frozen=True)
class Topology:
    edges: tuple[JobEdge, ...]                              # every instantiated edge, hard and advisory, sorted by key
    rework_links: tuple[ReworkLink, ...]
    hard_preds: Mapping[str, frozenset[str]]                # job → hard FS/SS/FF/SF predecessors (template, bridged, rework)
    partners: Mapping[str, frozenset[str]]                  # job → hard concurrency partners it depends on
    edge_types: Mapping[tuple[str, str], frozenset[str]]    # (pred, succ) → hard edge types, every rule included
    cycles: tuple[tuple[str, ...], ...]
    order: tuple[str, ...]                                  # deterministic topological order, cycle members appended sorted
    diagnostics: tuple[Diagnostic, ...]
    counts: Mapping[str, int]       # template_rows, template_absent, template_pred_absent, template_bridged,
                                    # duplicates_merged, hardness_duplicates, advisory_edges, concurrency_edges

def build_topology(census, policy, mode, pnet_rows, neo_rows, classification_rows, reasons: JobReasons,
                   dataset_ids: Mapping[str, str], run_id: str) -> Topology: ...
def instantiate_template(census, policy, mode, pnet_rows, reasons, evidence) -> tuple[list[JobEdge], list[Diagnostic], dict]: ...
def bridge_frontier(line: int, model: str | None, soi: str, template_in, carried, memo) -> list[Frontier]: ...
def resolve_rework(census, policy, neo_rows, classification_rows, hard_preds, reasons, evidence
                   ) -> tuple[list[JobEdge], list[ReworkLink], list[Diagnostic]]: ...
def in_progress_holds(census, hard_preds, edge_types) -> list[Diagnostic]: ...
def tarjan_scc(nodes: Iterable[str], adj: Mapping[str, Iterable[str]]) -> list[list[str]]: ...   # iterative, sorted output
def topological_order(nodes: Iterable[str], adj: Mapping[str, Iterable[str]]) -> list[str]: ...  # Kahn + min-heap
def attach_part_releases(parts: "PartsBuild", census, reasons: JobReasons) -> tuple["PartLink", ...]: ...
def propagate(topology: Topology, reasons: JobReasons, anchors: frozenset[str], labels) -> JobReasons: ...

class PhaseIndex(Protocol):          # implemented by stage 12
    def start_node(self, job_id: str) -> str: ...      # PHS id of the first OPEN WORK phase; anchor → COMPLETE RELEASE node
    def finish_node(self, job_id: str) -> str: ...     # PHS id of the RELEASE (AND) milestone

def materialize(topology: Topology, part_links: Iterable["PartLink"], index: PhaseIndex,
                chain_edges: Iterable[Edge]) -> tuple[Edge, ...]: ...          # node-level edges, sorted by id
def edge_floors(etype: str, lag: int, pred_start: int, pred_end: int) -> tuple[int | None, int | None]: ...
def edge_holds(etype: str, lag: int, pred: tuple[int, int], succ: tuple[int, int]) -> bool: ...
def anchor_minute(job, cutoff_minute: int) -> int: ...  # min(ceil_minute(ACT_COMP), cutoff); cutoff when ACT_COMP is NULL
```

`materialize` emits the canonical `Edge` of stage 02 with node ids (`pred`, `succ` = a `PHS-` phase id or a `REL-`
milestone id), `basis` = the stage-02 category (`TEMPLATE` for SOURCE_PNET/BRIDGED_PNET, `REWORK` for REWORK_*, `PART`
for PART_RELEASE, `QA` for QA_PARALLEL_BRANCH/AND_RELEASE, `SEGMENT` for PHASE_CHAIN) and **`rule`** = the fine-grained
value persisted in `focus.SnapshotEdge.Basis`. Edge id = `digest_id("EDG", (pred_node, succ_node, type, lag, rule))`;
hardness is **not** part of the identity (it is merged, R11.4).

### 4.2 `focus/data/parts.py` — shortages and part-release milestones

```python
@dataclass(frozen=True)
class PartEvent:
    key: str; revision: int; record_id: int
    kind: str                         # RECEIVED | DELETED | REOPENED | ETA (others → INFO PART_EVENT_KIND_UNKNOWN, ignored)
    effective_at: datetime; observed_at: datetime; evidence: str | None

@dataclass(frozen=True)
class ReleaseMilestone:               # stage-02 contract; MilestoneId = digest_id("REL", ("PART", line, record_id))
    id: str; native_key: str          # native_key "R:PART:<RECORD_ID>"
    kind: str                         # PART (QA, REWORK, ENGINEERING reserved for future sources)
    line: int; label: str             # "Part <ITEM_NUMBER or RECORD_ID> for <job label>"
    status: str                       # CONFIRMED | CONDITIONAL | REVOKED | UNKNOWN
    precision: str                    # TIMESTAMP | DATE | NONE
    forecast_at: datetime | None      # the floor (CONFIRMED: = ready_at)
    ready_at: datetime | None         # CONFIRMED only
    reopened_at: datetime | None      # REVOKED, or UNKNOWN after a reopen with no ETA/ECD
    scope_keys: tuple[str, ...]       # used-on job + ancestors through PARENT_SOI, verified-complete jobs removed
    reasons: tuple[str, ...]; evidence: tuple[EvidenceRef, ...]; record_id: int

@dataclass(frozen=True)
class Shortage:                       # one per active FOCUS_ETRACS_ACTIVE row, always kept
    record_id: int; line: int; item_number: str | None; used_on: str | None; used_on_job: str | None
    root_job: str | None; scope_keys: tuple[str, ...]
    status: str                       # LINKED | RECEIVED | REOPENED | UNKNOWN_ECD | UNRESOLVED_USED_ON
    ecd: date | None; eta_at: datetime | None; received_at: datetime | None; reopened_at: datetime | None
    release_id: str | None; source_reason_code: str | None; source_team: str | None; created: date | None
    reasons: tuple[str, ...]; evidence: EvidenceRef

@dataclass(frozen=True)
class PartLink: milestone_id: str; job_id: str            # milestone → job start, FS 0 hard, rule PART_RELEASE

@dataclass(frozen=True)
class PartsBuild:
    shortages: tuple[Shortage, ...]; releases: tuple[ReleaseMilestone, ...]
    line_unresolved: Mapping[int, tuple[str, ...]]        # line → reasons (blank or unmatched USED_ON)
    diagnostics: tuple[Diagnostic, ...]

def root_chain(job: str, parent_of: Mapping[str, str | None]) -> tuple[list[str], bool]: ...   # (chain incl. job, cyclic)
def apply_events(events: Sequence[PartEvent]) -> EventState: ...     # received_at, confirmed_by, reopened_at, eta_at, reasons
def build_parts(rows, events, census, policy, site_zone: str, cutoff: datetime, dataset_ids, run_id) -> PartsBuild: ...
def release_floor(m: ReleaseMilestone, purpose: str) -> tuple[int | None, bool, str]: ...
    # (floor minute or None, conditional?, reason) — the engine's EngineContext.release_floor (stage 15) delegates here
```

### 4.3 Snapshot sections and projection rows

- Snapshot payload (`PlanningSnapshot`, stage 02): `edges` (node-level, produced by `materialize` in stage 12),
  `rework_links`, `shortages`, `release_milestones`, and the topology diagnostics as `readiness_gaps` (INFO). Add
  `rework_links` to the stage-02 contract if it is not there (record it in the decisions register).
- Projection rows (your mappers in `focus/data/work_projection.py`, the one S05 writer completed in prompt 12 §4.4 and
  called by stage 06's projection step): `focus.SnapshotEdge` (every node-level edge, hard and advisory,
  with `RawRelationshipType`, `RawIsHard`, `ConcurrencyMode`, `BridgedTaskCount`, `EvidenceRefsJson`),
  `focus.SnapshotReworkLink` (one row per child key whose child is in the census), `focus.SnapshotReleaseMilestone` (one
  per linked shortage, with `NativeKey`), `focus.SnapshotPartShortage` (one per active shortage row, null ECD and blank
  USED_ON included), and on `focus.SnapshotJob`: `RootSoi`, `ReworkClass`, `DefectOriginTeam` (beside stage 06's
  census values `ParentSoi`, `IsRework`) and the disposition columns `Disposition`, `FirstReasonCode`, `ReasonsJson`,
  `ExecutableEligible`, `ExecutableOnlyReasonsJson`, `ConditionalReasonsJson` (final values, after `propagate`; the full
  column ownership table is prompt 12 §4.4).
- Column map. `SnapshotEdge`: `EdgeId`, `FromNodeId`, `ToNodeId`, `EdgeType`, `LagMinutes`, `IsHard`, `Basis` ← `Edge.id`,
  `pred`, `succ`, `type`, `lag_minutes`, `hard`, `rule`; `FromJobId`/`ToJobId` ← the jobs owning the nodes (NULL from a
  milestone); `LineNumber`; `RawRelationshipType`, `RawIsHard`, `ConcurrencyMode`, `BridgedTaskCount`, `EvidenceRefsJson`
  ← the `JobEdge`. `SnapshotReworkLink` ← `ReworkLink` (`ChildJobId`, `ChildSoi`, `RootSoi`, `ParentSoi`, `RootJobId`,
  `ReworkClass`, `ChildSourceStatus`, `LinkStatus`, `InjectionBasis`, `DefectOriginTeam`, `ReasonsJson`, `EvidenceRef`).
  `SnapshotReleaseMilestone` ← `ReleaseMilestone` (`MilestoneId`, `NativeKey`, `Kind`, `LineNumber`, `Label`,
  `ReleaseStatus`, `FloorPrecision`, `ForecastFloorUtc`, `ReadyAtUtc`, `ReopenedAtUtc`, `SourceRecordId`,
  `ScopeJobIdsJson`, `ReasonCodesJson`, `EvidenceRefsJson`). `SnapshotPartShortage` ← `Shortage` (`RecordId`, `LineNumber`,
  `ItemNumber`, `UsedOnSoi`, `UsedOnJobId`, `RootJobId`, `ScopeJobCount`, `ShortageStatus`, `EcdDate`, `EtaUtc`,
  `ReceivedAtUtc`, `ReopenedAtUtc`, `ReleaseMilestoneId`, `SourceReasonCode`, `SourceTeam`, `CreatedDate`,
  `ReasonCodesJson`, `SourceEvidenceRef`).
- Read-only readiness queries (parameterized, bounded, allowlisted; they read source tables and never write):
  `queries/graph/template_edge_profile.sql` (per `RELATIONSHIP_TYPE` × `IS_HARD`: edges, negative lags, null lags, self
  edges, rows missing model effectivity, latest load), `queries/graph/rework_linkage.sql` (per NEO row:
  `PARENT_NOT_IN_MASTER`, `PARENT_IS_ITSELF_REWORK`, `REVERSED_PAIR`, snapshot time), `queries/parts/shortage_profile.sql`
  (per line: active shortages, null ECD, blank USED_ON, USED_ON not in the line census **both exact and trimmed** — FOCUS
  matches exactly, so the two counts expose whitespace defects — past-ECD rows, latest load).

## 5. Rules

**Typed template precedence (C01)**

- **R11.1 (C01)** Map `RELATIONSHIP_TYPE` through `edges.relationship_map` (exact text; manual_specified):
  `FINISH <= START` → FS, `START <= START` → SS, `FINISH <= FINISH` → FF, `START <= FINISH` → SF, `CONCURRENT`,
  `NON-CONCURRENT` → NONCONCURRENT; `IS_HARD` through `edges.hard_flag_map` (`Y` → HARD, `N` → ADVISORY). Equations on
  hard edges, with the **signed** lag (`OFFSET_MINUTES`, NULL = 0, negative kept, never clamped): FS
  `pred.finish + lag ≤ succ.start`; SS `pred.start + lag ≤ succ.start`; FF `pred.finish + lag ≤ succ.finish`; SF
  `pred.start + lag ≤ succ.finish`. A job's start is its first OPEN WORK phase; its finish is its RELEASE (AND) milestone.
- **R11.2 (C01)** A template row is instantiated **per line**, only where the line carries the successor SOI and (for a
  direct edge) the predecessor SOI — exact byte match on `(line, SOI)` — and model effectivity matches:
  `PRED_MINOR_MODEL` / `SUC_MINOR_MODEL`, when both it and the job's `MINOR_MODEL_IDENT` are known and differ, exclude the
  edge on that line; NULL on either side matches. Never a cross-join; an edge never crosses lines.
- **R11.3 (C01)** Per instantiated edge, in this order: successor on the line → effectivity → self edge (predecessor job
  = successor job → successor quarantined `CYCLE_SELF_EDGE`) → hardness (NULL/unmapped → successor quarantined
  `EDGE_HARDNESS_UNKNOWN`) → type (NULL/unmapped on a hard edge → successor quarantined `EDGE_TYPE_UNSUPPORTED`; on an
  advisory edge → INFO `EDGE_TYPE_UNSUPPORTED_ADVISORY`, not instantiated) → lag (not an integer → successor quarantined
  `EDGE_LAG_INVALID`; never read as 0) → duplicate merge (R11.4) → concurrency (R11.7) → edge (`rule` SOURCE_PNET).
- **R11.4 (C01)** Rows identical on `(pred job, succ job, type, lag)` form **one** edge. It is HARD if **any** of the rows
  is HARD; when the rows disagree on hardness record INFO `EDGE_HARDNESS_DUPLICATE` (scope JOB, the successor). The edge
  keeps every row's evidence ordinal. Row order never changes the result (the first build kept whichever row came first,
  so an advisory row read first erased a hard edge — `09_DATA_SOURCES.md` §10 DC-15).
- **R11.5 (C01)** Advisory edges (`N`, `edges.advisory_mandatory = false`) are kept in the snapshot and projection with
  `IsHard = 0` for explanations; they are never enforced, never in `hard_preds`, never propagate, never feed cycle
  detection. Rework, part and phase/QA gates are hard regardless of any template flag. If the policy makes advisory
  edges mandatory, they become hard everywhere (one switch, no per-edge exceptions).
- **R11.6 (C01)** Bridging customer options: when line `L` carries the successor but not the predecessor, the edge is
  bridged to the predecessor's **nearest carried ancestors** through tasks `L` does not carry. A missing task takes no
  time and is never "done" and never dropped. For each path the composed relation joins the ancestor's side of the first
  edge with the successor's side of the last edge (`(F,S)` → FS, `(S,S)` → SS, `(F,F)` → FF, `(S,F)` → SF), the lags are
  **summed**, and the bridged edge is hard only if **every** edge on the path is hard. Among paths with the same
  (ancestor, side, hardness) the **binding path is the one with the largest summed lag**. Every edge on a path must pass
  the line's model effectivity. Only FS/SS/FF/SF edges with known hardness can be bridged; any other edge on a path →
  INFO `EDGE_NOT_BRIDGEABLE` and that path contributes nothing. A cycle through missing tasks contributes nothing. Rule
  BRIDGED_PNET, `BridgedTaskCount` = number of uncarried tasks on the binding path, evidence = every row on it.
- **R11.7 (C01; G08, OD-07)** `CONCURRENT` / `NONCONCURRENT` link the two **start** sides under the admitted modes
  `edges.concurrent_mode` (fixture `REQUIRED_OVERLAP`) and `edges.nonconcurrent_mode` (fixture `NO_OVERLAP`), both
  open_decision. With the template successor as the dependent job and the predecessor as its partner: REQUIRED_OVERLAP
  `partner.start + lag ≤ succ.start < partner.finish`; NO_OVERLAP `partner.finish + lag ≤ succ.start`; SAME_START
  `succ.start = partner.start + lag`. A mode outside these three → both jobs quarantined `CONCURRENCY_MODE_UNADMITTED`.
  **Live mode** while the key's authority is `open_decision`: a **hard** concurrency edge quarantines **both** jobs
  `CONCURRENCY_SEMANTICS_UNRESOLVED: hard <raw type> meaning not admitted (OD-07)` and no edge is emitted. Concurrency
  edges are not precedence (they are not in `hard_preds` and not in cycle detection) but the dependent job does depend on
  its partner: they propagate dispositions (R11.20) and the decoder treats the partner as a readiness dependency.
- **R11.8 (C01)** Cycles: run Tarjan SCC (iterative) on `hard_preds` **after** rework injection, with edges into a
  verified-complete anchor excluded (R11.9). Every job of a component of size > 1, or with a self loop, is quarantined
  `CYCLE: hard precedence cycle among <labels> (no edge deleted)`; components are stored in the snapshot. **No edge is
  ever deleted** to make the graph acyclic.
- **R11.9 (C01)** Verified-complete jobs are **anchors**: never rescheduled; they satisfy every outgoing edge at
  `anchor_minute = min(ceil_minute(ACT_COMP), cutoff)` (cutoff when `ACT_COMP` is NULL). Edges **into** an anchor are kept
  for display and audit but constrain nothing (they are excluded from cycle detection and propagation). A predecessor
  that is missing, unknown or unplaced **never** satisfies an edge — absence is not completion.

**In-progress successors (C38)**

- **R11.10 (C38)** An IN_PROGRESS job keeps **every** incoming hard edge. For each incomplete hard predecessor:
  type FS or SS → INFO `SEQUENCE_VIOLATION` ("started at <ACT_START or an unrecorded time> while hard predecessor
  <label> was incomplete; recorded, never legalized") and INFO `IN_PROGRESS_CONTINUATION_HOLD` — the job's **remaining**
  work (its first OPEN WORK phase onward) waits for the predecessor per the edge equation; type FF or SF → INFO
  `IN_PROGRESS_CLOSURE_HOLD` — only its RELEASE waits; continuation of its remaining work is not prohibited. Every rule
  that adds a hard edge (template, bridged, rework) records its type in `edge_types`, so the check sees all of them. The
  job's history (`ACT_START`, performed minutes) is kept; it is never backdated, never restarted from zero (remaining =
  sourced `REMAINING_ELAPSED_MINUTES`, stage 09) and never legalized by marking the predecessor out of sequence.

**Rework topology (C02)**

- **R11.11 (C02)** Resolve one link per key `(line, child SOI)` over the **union** of `rework_classification` and
  `neo_graph_rework` keys. The child must be a census job on the line (else INFO `REWORK_CHILD_NOT_IN_CENSUS`, no link).
  Root = the classification `ROOT_SOI` when non-empty, else the NEO `PARENT_SOI`. When both exist and differ, the
  classification root must lie on the NEO parent's `PARENT_SOI` chain (parent included) — else link QUARANTINED
  `REWORK_LINK_CONFLICT: classification root <r> vs rework parent <p>`. Root not a job on the line → link UNRESOLVED
  `REWORK_ROOT_UNRESOLVED`. Child on the root's chain, or a cyclic chain → QUARANTINED `REWORK_CYCLE: child is an ancestor
  of its root (reversed/cyclic linkage)`. A QUARANTINED or UNRESOLVED link quarantines the child and (when resolved) the
  root with its last reason. Child, parent and root are always on the same line.
- **R11.12 (C02)** Lifecycle: only a status mapped to `TERMINAL_COMPLETE` by `scope.status_classes` is complete (NEO's
  `OPEN` is unmapped, so not complete). When NEO's `CHILD_STATUS` and the census disagree about the child's completion,
  the root becomes executable-only `REWORK_STATUS_CONFLICT: NEO child status <s> disagrees with census <class>`; the
  census's verified lifecycle decides the release.
- **R11.13 (C02)** For an **open** child with a resolved root (all edges hard, lag 0):
  root unstarted → `child.F → root.S` FS, rule REWORK_INJECTED;
  root IN_PROGRESS → policy `rework.started_root_hold` (fixture_default `CONTINUATION`): CONTINUATION → `child.F →
  root.S` FS (root.S is the first OPEN WORK phase of its remaining work), rule REWORK_CONTINUATION_HOLD; CLOSURE →
  `child.F → root.F` **FF**, rule REWORK_CLOSURE_HOLD; any other value → policy rejected at load;
  root verified complete → INFO `ROOT_CLOSURE_REOPENED` and `child.F → s.S` FS for **every hard successor `s` of the
  root**, rule REWORK_REOPENED_ROOT (the root's closure must be re-evidenced; its successors wait for the rework release).
  Each open child adds its own edge — distinct repairs keep their multiplicity; identical evidence collapses because the
  edge id is identical. A complete child adds no edge (`InjectionBasis = NONE`).
- **R11.14 (C02)** `DEFECT_ORIGIN_TEAM` is copied from the classification to the job and the link; it is never filled
  from the executing team and has nothing to do with DAG direction. (An open IS_REWORK job without a classification row
  is already blocked `REWORK_CLASS_UNKNOWN` by stage 09, OD-08.)

**Part shortages and releases (C03, C04, C25, C26)**

- **R11.15 (C25)** Every active `FOCUS_ETRACS_ACTIVE` row is kept as a `Shortage` and a `SnapshotPartShortage` row —
  null ECD and blank `USED_ON` included. An unparseable `ETRAC_ECD` → row note `SOURCE_ROW_INVALID`, ECD unknown.
- **R11.16 (C03)** `USED_ON` NULL or whitespace-only → status `UNRESOLVED_USED_ON` (reason `UNRESOLVED_USED_ON: blank
  USED_ON exposes unresolved affected scope on this line`); non-blank is compared **exactly** (no trim) with the census
  `(LINE_NUMBER, SOI)`; no match → `UNRESOLVED_USED_ON` with `USED_ON_NOT_IN_CENSUS: <used_on> is not a job on line <l>`.
  Either way no milestone is built and **every non-complete job on that line** becomes executable-only
  `MATERIAL_SCOPE_UNRESOLVED` and conditional (`parts.unresolved_used_on = LINE_CONDITIONAL_BLOCK_EXECUTABLE`,
  fixture_default). The same SOI on another line is never affected.
- **R11.17 (C03, C04)** A linked shortage builds one zero-work PART milestone: id `digest_id("REL", ("PART", line,
  record))`, native key `R:PART:<RECORD_ID>`. Scope = the used-on job and every ancestor through `PARENT_SOI` up to the
  root (`root_chain`); a cyclic chain → reason `ROOT_CHAIN_CYCLE`, scope = the jobs visited before the repeat, root
  unresolved. Verified-complete jobs are removed from the scope. One `PartLink` per scope job: milestone → job start, FS
  lag 0, hard, rule PART_RELEASE. Successors further down follow through precedence.
- **R11.18 (C04, C26)** Release status from the shortage's events, applied in `(EffectiveAtUtc, EventKind,
  PartEventKey)` order: `RECEIVED` or `DELETED` → receipt at that instant (`DELETED` adds `SHORTAGE_DELETED`) and clears a
  reopen; `REOPENED` **after** a receipt revokes it (records the reopen instant; a reopen with no prior receipt → INFO
  `PART_REOPEN_WITHOUT_RECEIPT`, no effect); `ETA` → the latest ETA instant. Then:
  receipt present → **CONFIRMED**, `ready_at = forecast_at = ceil_minute(received_at)`, precision TIMESTAMP;
  else ETA → floor `ceil_minute(max(eta, reopened_at))`, precision TIMESTAMP, reason `TIMED_ETA`;
  else ECD → floor `max(end_of_local_date(ECD), ceil_minute(reopened_at))` in the **site zone** (`parts.date_only_floor =
  END_OF_LOCAL_DATE`: the next local midnight), precision DATE, reason `DATE_ONLY_ECD_FLOOR`, plus `PAST_ECD_NOT_RECEIPT`
  when that end-of-day is at or before the cutoff;
  else no floor (precision NONE; reason `UNKNOWN_ECD`).
  Status: CONFIRMED as above; otherwise, when a floor exists, **REVOKED** if a reopen revoked a receipt, else
  **CONDITIONAL**; with no floor, **UNKNOWN** — a reopened receipt with no ETA and no ECD is UNKNOWN too (reasons
  `REOPENED`, `UNKNOWN_ECD`; shortage status `UNKNOWN_ECD`). A future-effective `RECEIVED` (visible at the cut) is a
  confirmed release at that future minute. Dates are site-local (`09_DATA_SOURCES.md` §2.4, DC-03). Policies
  `parts.timestamp_floor = CEIL_MINUTE`, `parts.date_only_floor = END_OF_LOCAL_DATE` and
  `parts.executable_requires_confirmed_receipt = true` are the only supported values; any other value rejects the policy
  at load (`POLICY_VALUE_UNSUPPORTED`).
- **R11.19 (C04, C25, C26)** Job effects for each scope job (`attach_part_releases`):
  CONFIRMED → no reason (the floor is `ready_at` in every purpose);
  CONDITIONAL → executable-only `PART_NOT_RECEIVED: <label> (forecast floor <iso>)` + conditional `conditional part ETA
  <label>`;
  REVOKED → executable-only `SHORTAGE_REOPENED: <label> (receipt revoked <iso>)` and `PART_NOT_RECEIVED` +
  conditional;
  UNKNOWN (a reopened receipt without ETA or ECD included) → **blocked in every plan** `PART_RELEASE_UNKNOWN: <label>
  has no ECD, no ETA and no current receipt`.
  Several shortages on one job: each keeps its own milestone and edge, so the **latest floor binds**; any unknown one
  blocks. A past ECD is **never** a receipt; an `etracs_history` closure date is **never** a receipt. (This purpose
  split is resolution DC-04 of `09_DATA_SOURCES.md` §10: `UNKNOWN_ECD` blocks every plan; `REOPENED` blocks only the
  EXECUTABLE plan; a forecast floor is conditional.)
- **R11.20 (C26)** Own and ancestor shortages apply on every scan, mutation and status: the engine context computes,
  for every phase, the latest own-and-ancestor release floor and status in **one topological pass** (the same pass V9
  uses), and every placement path (seed, redispatch, repair, neighbourhood move, commitment defense) consults it.
  `release_floor(m, purpose)` is the single authority:

  | Status | EXECUTABLE | FORECAST / SCENARIO |
  | --- | --- | --- |
  | CONFIRMED | `(ceil(ready_at), False, "CONFIRMED")` | same |
  | CONDITIONAL | `(None, False, "PART_NOT_RECEIVED: …")` | `(floor, True, "TIMED_ETA" or "DATE_ONLY_ECD_FLOOR")` |
  | REVOKED | `(None, False, "SHORTAGE_REOPENED: …")` | `(floor, True, "REOPENED: …")` |
  | UNKNOWN | `(None, False, "PART_RELEASE_UNKNOWN: …")` | same |

**Disposition propagation**

- **R11.21 (C01, C38)** `propagate` runs **last**, after every job-level reason source (scope, durations, calendar and
  CS, requirements, topology, parts, and the QA/phase checks of stage 12). Over hard precedence predecessors and hard
  concurrency partners — anchors never propagate and never receive — it repeats in `topology.order` until nothing
  changes: a quarantined, excluded or blocked predecessor → successor blocked `PREDECESSOR_NOT_SCHEDULABLE: <label>`;
  otherwise an executable-only predecessor → successor executable-only `PREDECESSOR_NOT_EXECUTABLE: <label>`; a
  conditional predecessor → successor conditional `predecessor <label> is conditional`. Reasons are de-duplicated; the
  result is independent of input row order.

**Validator semantics this stage defines (V2, V9; stage 18 re-implements them independently)**

- **R11.22 (C01, C38)** V2: every hard FS/SS/FF/SF edge between placed nodes holds its equation (`PRECEDENCE_VIOLATION`);
  a placed successor whose non-anchor predecessor is absent from the candidate → `PREDECESSOR_UNRESOLVED` (absence never
  satisfies); an edge endpoint unknown to the snapshot → `UNKNOWN_ENDPOINT`; a placed job of a stored cycle →
  `PRECEDENCE_CYCLE`; a concurrency edge with an unadmitted mode → `CONCURRENCY_MODE_UNSUPPORTED`; a violated mode →
  `CONCURRENCY_VIOLATION`.
- **R11.23 (C25, C26)** V9, per placed phase of job `j`, over `j`'s own milestones and those of its hard-precedence
  ancestors: EXECUTABLE — any non-CONFIRMED milestone → `PART_NOT_RECEIVED` (REVOKED also `PART_RELEASE_BLOCKED`); a start
  before a CONFIRMED `ready_at` → `BEFORE_PART_RELEASE`. FORECAST/SCENARIO — UNKNOWN →
  `PART_RELEASE_BLOCKED`; a start before a CONDITIONAL/REVOKED floor → `BEFORE_PART_FLOOR`; before a CONFIRMED `ready_at` →
  `BEFORE_PART_RELEASE`; a placement under any non-CONFIRMED milestone without the conditional label →
  `PART_CONDITIONAL_UNLABELLED`. Shortage level: a placed job in the scope of an `UNKNOWN_ECD` shortage (any purpose) or a
  `REOPENED` shortage (EXECUTABLE), or on a line with an `UNRESOLVED_USED_ON` shortage in EXECUTABLE →
  `PART_SHORTAGE_BLOCKED`; such a line in FORECAST without the conditional label → `PART_CONDITIONAL_UNLABELLED`.

## 6. Algorithms and data flow

### 6.1 Snapshot build order (stage 06 orchestrates; every step is pure)

1. census and statuses (05/06) → 2. workforce: people, assignments, roster, attendance, team authority (07, step
`workforce`) → 3. qualifications: requirement census, bundles, holdings (08, step `qualifications`) → 4. durations and
remaining work (09) → 5. calendars, shifts, CS facts (10) → 6. pools, availability and activation caps (07, step
`pools` — needs the shifts of 5) → 7. `build_parts` (11) → 8. `build_topology` (11: template, bridging, rework,
in-progress holds, SCC, order) → 9. `attach_part_releases` (11) → 10. phase expansion and QA checks (12) →
11. `materialize` (11, called by 12 with its phase index and chain edges) → 12. `propagate` (11) → 13. economics (14)
→ 14. incumbent (16) → 15. dispositions finalized, payload hashed, projections written (06: S05 by
`work_projection.py`, S06 by `workforce_projection.py` and `eligibility_projection.py`, S07 by the economics writer).

### 6.2 Template instantiation (two passes: collect, then emit)

```python
def instantiate_template(census, policy, mode, rows, reasons, ev):
    rel_map, hard_map = policy.map("edges.relationship_map"), policy.map("edges.hard_flag_map")
    by_soi = census.carriers_by_soi()                       # SOI → [(line, job)], built once (never per row × line)
    template_in = index rows by SUCCESSOR_SOI with (ordinal, pred, type, hardness, lag, pm, sm)   # for bridging
    pending = {}                                            # dedupe key → [rows]
    for ordinal, r in enumerate(rows):
        etype, hardness = rel_map.get(r.RELATIONSHIP_TYPE), hard_map.get(r.IS_HARD)
        for line, succ in by_soi.get(r.SUCCESSOR_SOI, []):
            pred = census.job_index.get((line, r.PREDECESSOR_SOI))
            if pred is None: bridge later (§6.3); continue
            if not effective(r.PRED_MINOR_MODEL, jobs[pred].model) or not effective(r.SUC_MINOR_MODEL, jobs[succ].model): continue
            if pred == succ:            reasons.quarantine(succ, f"CYCLE_SELF_EDGE: {r.PREDECESSOR_SOI}->{r.SUCCESSOR_SOI} line {line}"); continue
            if hardness is None:        reasons.quarantine(succ, f"EDGE_HARDNESS_UNKNOWN: IS_HARD={r.IS_HARD!r} ..."); continue
            hard = hardness == "HARD" or policy.bool("edges.advisory_mandatory")
            if etype is None:
                if hard: reasons.quarantine(succ, "EDGE_TYPE_UNSUPPORTED: ...")
                else:    diag("EDGE_TYPE_UNSUPPORTED_ADVISORY", ...)
                continue
            lag = parse_int_or_none(r.OFFSET_MINUTES, default=0)
            if lag is INVALID:          reasons.quarantine(succ, "EDGE_LAG_INVALID: ..."); continue
            pending.setdefault((pred, succ, etype, lag), []).append((ordinal, hard, r))
    for (pred, succ, etype, lag), group in sorted(pending.items()):
        hard = any(h for _, h, _ in group)                  # R11.4: hard wins, whatever the row order
        if len({h for _, h, _ in group}) > 1: diag("EDGE_HARDNESS_DUPLICATE", succ, ...)
        if etype in ("CONCURRENT", "NONCONCURRENT"):
            key = "edges.concurrent_mode" if etype == "CONCURRENT" else "edges.nonconcurrent_mode"
            mode_value = policy.str(key)
            if mode_value not in ("REQUIRED_OVERLAP", "NO_OVERLAP", "SAME_START"):
                quarantine both "CONCURRENCY_MODE_UNADMITTED"; continue
            if hard and mode == "live" and policy.authority_of(key) == "open_decision":
                quarantine both "CONCURRENCY_SEMANTICS_UNRESOLVED: hard <raw> meaning not admitted (OD-07)"; continue
        emit JobEdge(pred, succ, jobs[succ].line, etype, lag, hard, "SOURCE_PNET", raw_type, raw_hard,
                     mode_value if etype in ("CONCURRENT", "NONCONCURRENT") else None, None,
                     evidence = tuple(ev("pnet_dag", o) for o, _, _ in group))
```

`effective(template_model, job_model)` is `template_model is None or job_model is None or template_model == job_model`.

### 6.3 Bridging frontier (memoized per `(line, SOI)`)

```python
def bridge_frontier(line, model, soi, template_in, carried, memo):
    """Carried ancestors reachable from `soi` (itself not carried on `line`) through uncarried tasks:
       [(ancestor_soi, ancestor_side, summed_lag, all_hard, path_ordinals)]"""
    if (line, soi) in memo: return memo[(line, soi)]
    memo[(line, soi)] = []                                   # a cycle through missing tasks contributes nothing
    best = {}
    for ordinal, pred, etype, hardness, lag, pm, sm in template_in.get(soi, ()):
        if not (effective(pm, model) and effective(sm, model)): continue
        if etype not in ("FS", "SS", "FF", "SF") or hardness is None:
            diag("EDGE_NOT_BRIDGEABLE", ...); continue
        hard = hardness == "HARD" or advisory_mandatory
        reached = [(pred, SIDES[etype][0], 0, True, ())] if line in carried(pred) \
                  else bridge_frontier(line, model, pred, template_in, carried, memo)
        for anc, side, l2, h2, path in reached:
            k = (anc, side, h2 and hard)
            if k not in best or l2 + lag > best[k][0]:       # binding path = largest summed lag
                best[k] = (l2 + lag, path + (ordinal,))
    memo[(line, soi)] = [(a, s, l, h, p) for (a, s, h), (l, p) in sorted(best.items())]
    return memo[(line, soi)]
```

For a row `P → S` (type `t`, lag `y`, hardness `hy`) on a line that carries `S` but not `P`: for every frontier entry
`(A, side, l, h, path)` of `P`, emit one BRIDGED_PNET edge from `A` to `S` of composed type `(side, SIDES[t][1])`, lag
`l + y`, hard `h and hy`, `bridged_task_count = len(path)` (rows on the path minus one = the uncarried tasks between
`A` and `S`), evidence = `path + (row,)`; dedupe on `(A job, S job, type, lag)` like R11.4. Worked example: template `A →(FS, 10, Y)
B →(SS, 5, Y) C`; a line carrying A and C but not B gets **A → C FS lag 15 hard**, `BridgedTaskCount 1`. If `A → B` is
`N`, the bridged edge is advisory. With a second path `A →(FS, 30, Y) B2 →(SS, 0, Y) C` (B2 also uncarried) the binding
edge is FS lag **30** with B2's rows as evidence.

### 6.4 Rework resolution

```python
def resolve_rework(census, policy, neo_rows, cls_rows, hard_preds, reasons, ev):
    hold = policy.str("rework.started_root_hold")            # CONTINUATION | CLOSURE (anything else: policy rejected)
    cls = {(int(r.LINE_NUMBER), r.CHILD_SOI): r for r in cls_rows}
    neo = {(int(r.LINE_NUMBER), r.CHILD_SOI): r for r in neo_rows}
    for line, child_soi in sorted(cls.keys() | neo.keys()):
        child = census.job_index.get((line, child_soi))
        if child is None: diag("REWORK_CHILD_NOT_IN_CENSUS", ...); continue
        c, n = cls.get((line, child_soi)), neo.get((line, child_soi))
        root_soi = c.ROOT_SOI if c and c.ROOT_SOI else (n.PARENT_SOI if n else None)
        root = census.job_index.get((line, root_soi)) if root_soi else None
        status, why = "LINKED", []
        if c and n and c.ROOT_SOI and c.ROOT_SOI != n.PARENT_SOI:
            parent = census.job_index.get((line, n.PARENT_SOI))
            chain = root_chain(parent, census.parent_of)[0] if parent else []
            if root not in chain: status, why = "QUARANTINED", why + [f"REWORK_LINK_CONFLICT: ..."]
        if root is None: status, why = "UNRESOLVED", why + [f"REWORK_ROOT_UNRESOLVED: root {root_soi!r} not on line {line}"]
        else:
            chain, cyclic = root_chain(root, census.parent_of)
            if child in chain or cyclic: status, why = "QUARANTINED", why + ["REWORK_CYCLE: ..."]
        if status != "LINKED":
            for j in (child, root): j and reasons.quarantine(j, why[-1])
            basis = "NONE"
        else:
            if n and n.CHILD_STATUS is not None:
                neo_done = policy.map("scope.status_classes").get(n.CHILD_STATUS) == "TERMINAL_COMPLETE"
                if neo_done != (child in census.verified_complete):
                    reasons.executable_only(root, f"REWORK_STATUS_CONFLICT: ..."); why.append(...)
            basis = "NONE" if child in census.verified_complete else inject(child, root, hold)   # R11.13
        yield ReworkLink(line, child, child_soi, root_soi, n.PARENT_SOI if n else None, root, jobs[child].rework_class,
                         n.CHILD_STATUS if n else None, status, basis, jobs[child].defect_origin_team, tuple(why), ev(...))
```

`inject` emits the R11.13 edge(s) and adds them to `hard_preds` and `edge_types` (REWORK_CLOSURE_HOLD records `FF`;
REWORK_REOPENED_ROOT iterates the root's hard successors **as known after template instantiation**, sorted).

### 6.5 Cycles and order

Iterative Tarjan over the sorted node set and sorted adjacency (no recursion: 300,000 jobs exceed Python's stack).
`topological_order` is Kahn's algorithm with a min-heap on job id; members of cycles never reach in-degree 0 and are
appended in sorted order. Both are deterministic for any input row order.

### 6.6 Part events, statuses and floors (site zone `America/New_York`, cut 2026-10-26T10:00Z)

```python
def build_parts(rows, events, census, policy, zone, cutoff, ds, run):
    by_record = group events by record_id; sort each by (effective_at, kind, key)
    for ordinal, r in enumerate(rows):
        state = apply_events(by_record.get(r.RECORD_ID, []))
        floor, precision, why = None, "NONE", list(state.reasons)
        if state.received_at:   status, ready = "CONFIRMED", ceil_minute(state.received_at); floor, precision = ready, "TIMESTAMP"
        elif state.eta_at:      floor, precision = ceil_minute(max(state.eta_at, state.reopened_at or state.eta_at)), "TIMESTAMP"; why.append("TIMED_ETA")
        elif ecd(r):            floor = max(local_midnight(ecd + 1 day, zone), ceil_minute(state.reopened_at) if state.reopened_at else MIN)
                                precision = "DATE"; why.append("DATE_ONLY_ECD_FLOOR")
                                if local_midnight(ecd + 1 day, zone) <= cutoff: why.append("PAST_ECD_NOT_RECEIPT")
        else:                   why.append("UNKNOWN_ECD")               # no floor (a reopen with no ETA/ECD too)
        status = "CONFIRMED" if state.received_at else ("REVOKED" if state.reopened_at else "CONDITIONAL") if floor else "UNKNOWN"
        resolve USED_ON (R11.16) → UNRESOLVED_USED_ON | linked (R11.17) → milestone + Shortage(status mapped:
            CONFIRMED→RECEIVED, CONDITIONAL→LINKED, REVOKED→REOPENED, UNKNOWN→UNKNOWN_ECD)
```

| Evidence for one shortage | Status / precision | Floor or ready | Reasons |
| --- | --- | --- | --- |
| ECD 2026-10-27, no events | CONDITIONAL / DATE | 2026-10-28T04:00Z | DATE_ONLY_ECD_FLOOR |
| ECD 2026-10-20, no events | CONDITIONAL / DATE | 2026-10-21T04:00Z (before the cut: the job floor still rules) | DATE_ONLY_ECD_FLOOR, PAST_ECD_NOT_RECEIPT |
| ECD 2026-10-31 / ECD 2026-11-01 (DST ends 11-01) | CONDITIONAL / DATE | 2026-11-01T04:00Z / 2026-11-02T05:00Z | DATE_ONLY_ECD_FLOOR |
| ETA effective 2026-10-27T14:15:20-04:00, ECD 2026-10-27 | CONDITIONAL / TIMESTAMP | 2026-10-27T18:16Z (ceiling minute) | TIMED_ETA |
| RECEIVED effective 2026-10-25T15:00:30Z | CONFIRMED / TIMESTAMP | ready 2026-10-25T15:01Z | — |
| DELETED effective 2026-10-25T12:00Z | CONFIRMED / TIMESTAMP | ready 2026-10-25T12:00Z | SHORTAGE_DELETED |
| RECEIVED effective 2026-10-27T16:00Z, observed 2026-10-26T09:00Z | CONFIRMED / TIMESTAMP | ready 2026-10-27T16:00Z (future receipt) | — |
| RECEIVED 10-25T15:00Z, REOPENED 10-25T20:00Z, ECD 2026-10-27 | REVOKED / DATE | 2026-10-28T04:00Z | REOPENED, DATE_ONLY_ECD_FLOOR |
| RECEIVED 10-25T15:00Z, ETA 10-26T08:00Z, REOPENED 10-26T09:07:30Z | REVOKED / TIMESTAMP | 2026-10-26T09:08Z (max(ETA, reopen) ceiled) | REOPENED, TIMED_ETA |
| RECEIVED then REOPENED, no ETA, no ECD | UNKNOWN / NONE (shortage `UNKNOWN_ECD`) | — (blocked in every plan) | REOPENED, UNKNOWN_ECD |
| No ECD, no events | UNKNOWN / NONE | — (blocked in every plan) | UNKNOWN_ECD |
| Fixture 50501: ECD 2026-10-27; RECEIVED effective 2026-10-27T18:15Z observed 18:20Z (after the cut, invisible) | CONDITIONAL / DATE | 2026-10-28T04:00Z | DATE_ONLY_ECD_FLOOR |

### 6.7 Propagation (monotone worklist; terminates because reason sets only grow)

```python
def propagate(topo, reasons, anchors, label):
    deps = {j: sorted((topo.hard_preds.get(j, frozenset()) | topo.partners.get(j, frozenset())) - anchors, key=label)
            for j in topo.order if j not in anchors}
    changed = True
    while changed:
        changed = False
        for j in topo.order:
            for p in deps.get(j, ()):
                if reasons.unschedulable(p):   changed |= reasons.add_blocked(j, f"PREDECESSOR_NOT_SCHEDULABLE: {label(p)}")
                elif reasons.executable_only_any(p): changed |= reasons.add_executable_only(j, f"PREDECESSOR_NOT_EXECUTABLE: {label(p)}")
                if reasons.conditional_any(p): changed |= reasons.add_conditional(j, f"predecessor {label(p)} is conditional")
    return reasons
```

### 6.8 Materialization and edge arithmetic

```python
def materialize(topo, part_links, index, chain_edges):
    out = {e.id: e for e in chain_edges}                     # PHASE_CHAIN, QA_PARALLEL_BRANCH, AND_RELEASE (stage 12)
    for je in topo.edges:
        a = index.finish_node(je.pred_job) if je.sides[0] is Side.FINISH else index.start_node(je.pred_job)
        b = index.finish_node(je.succ_job) if je.sides[1] is Side.FINISH else index.start_node(je.succ_job)
        e = Edge(digest_id("EDG", (a, b, je.type, je.lag_minutes, je.rule)), a, b, je.type, je.lag_minutes, je.hard,
                 category(je.rule), je.rule, je.raw_type, je.evidence)
        out[e.id] = merge_hardness(out.get(e.id), e)         # same identity → one edge, hard wins
    for pl in part_links:
        b = index.start_node(pl.job_id)
        out[...] = Edge(digest_id("EDG", (pl.milestone_id, b, "FS", 0, "PART_RELEASE")), pl.milestone_id, b, "FS", 0, True,
                        "PART", "PART_RELEASE", None, evidence_of(pl.milestone_id))
    return tuple(sorted(out.values(), key=lambda e: e.id))

def edge_floors(t, lag, ps, pe):        # → (start floor, end floor) for the successor
    return {"FS": (pe + lag, None), "SS": (ps + lag, None), "FF": (None, pe + lag), "SF": (None, ps + lag)}[t]
def edge_holds(t, lag, pred, succ):
    left = (pred[1] if t in ("FS", "FF") else pred[0]) + lag
    right = succ[0] if t in ("FS", "SS") else succ[1]
    return left <= right
```

Worked: A finishes at minute 1,000, B starts at 900; C has `A →FS 0→ C` and `B →SS 15→ C` → C may start at
`max(1000, 915) = 1000`. `A →FS −30→ D` lets D start at 970 (overlap allowed; never clamped to 1,000).

### 6.9 Fixture walk-through (codes in brackets are reason prefixes; jobs are fixture short codes, native SOI `DEMO-<line>-<code>`)

| Line | Expected topology and effects |
| --- | --- |
| 1303 | `NC3.F → ROOT3.S` and `PU3.F → ROOT3.S`, FS 0 hard, REWORK_INJECTED (two edges, one per repair); ROOT3 unstarted waits for both children's RELEASE (after their QA); links LINKED with `DefectOriginTeam` PROD-A and SUPPLIER-DEMO |
| 1304 | `PRE4 → ROOT4` FS hard; ROOT4 IN_PROGRESS (performed 40, remaining 60), PRE4 incomplete with earliest 2026-10-28 → INFO SEQUENCE_VIOLATION + IN_PROGRESS_CONTINUATION_HOLD; the edge is kept and ROOT4's remaining 60 minutes start no earlier than PRE4's finish |
| 1305 | Shortage 50501 used on CHILD5 → milestone `R:PART:50501`, scope CHILD5 + ROOT5, CONDITIONAL DATE floor 2026-10-28T04:00Z; CHILD5 and ROOT5 executable-only [PART_NOT_RECEIVED] + conditional; NEXT5 executable-only [PREDECESSOR_NOT_EXECUTABLE] + conditional (propagation) |
| 1306 | Shortage 50502 with blank USED_ON and no ECD → `UNRESOLVED_USED_ON`; every open 1306 job executable-only [MATERIAL_SCOPE_UNRESOLVED] + conditional; an advisory template row on 1306 is recorded (`IsHard 0`) but never enforced; a hard `START <= START` row with lag 15 gives `succ.start ≥ pred.start + 15` |

## 7. SQL Server objects

| Object | Use | Dictionary |
| --- | --- | --- |
| `WEB_APP.FOCUS_PNET_DAG` | read, projection `PREDECESSOR_SOI, SUCCESSOR_SOI, RELATIONSHIP_TYPE, IS_HARD, PRED_MINOR_MODEL, SUC_MINOR_MODEL, ORIGINAL_PRED_JOBNUMBER, ORIGINAL_SUC_JOBNUMBER, OFFSET_MINUTES, LOAD_TIMESTAMP` | `docs/sql/01_source_web_app.md` |
| `WEB_APP.NEO_GRAPH_REWORK` | read, `LINE_NUMBER, PARENT_SOI, CHILD_SOI, CHILD_STATUS, SNAPSHOT_TS` | same |
| `focus_stage.ReworkClassification` | read current batch: `LineNumber, ChildSoi, ReworkClass, RootSoi, DefectOriginTeam, EvidenceRef` | `docs/sql/02_landing_supplemental_feeds.md` |
| `WEB_APP.FOCUS_ETRACS_ACTIVE` | read, `RECORD_ID, LINE_NUMBER, MINOR_MODEL_IDENT, USED_ON, ETRAC_ECD, TEAM, REASON_CODE, ETRAC_CREATED_DT, ITEM_NUMBER, LOAD_TIMESTAMP` | `docs/sql/01_source_web_app.md` |
| `focus_stage.PartEvent` | read: `PartEventKey, SourceRevision, RecordId, EventKind, EffectiveAtUtc, ObservedAtUtc, IsVoided, EvidenceRef` (`ObservedAtUtc <= @CutoffUtc`, latest revision, not voided) | `docs/sql/02_landing_supplemental_feeds.md` |
| `WEB_APP.FOCUS_ETRACS_HISTORY` | row clock only (freshness); rows never read as receipts | `docs/sql/01_source_web_app.md` |
| `focus.SnapshotEdge`, `focus.SnapshotReworkLink`, `focus.SnapshotReleaseMilestone`, `focus.SnapshotPartShortage`, `focus.SnapshotJob` (graph and disposition columns) | write (projection step) | `docs/sql/05_focus_snapshot_work.md` |
| `focus.ReadinessGap` | write topology diagnostics (INFO) | `docs/sql/04_focus_source_runs.md` |

The CHECK constraints are your second line of defence: an edge from a node to itself, a BRIDGED edge without a task
count, a CONFIRMED milestone without `ReadyAtUtc` (or with a reopen), a REVOKED one without `ReopenedAtUtc` or a floor, a shortage
that is unresolved yet carries a milestone, or a LINKED rework link without a root all fail the insert.

## 8. Failure behavior and reason codes

| Code | Scope / effect | Trigger |
| --- | --- | --- |
| `CYCLE_SELF_EDGE`, `EDGE_HARDNESS_UNKNOWN`, `EDGE_TYPE_UNSUPPORTED`, `EDGE_LAG_INVALID` | successor QUARANTINED | R11.3 |
| `CONCURRENCY_SEMANTICS_UNRESOLVED`, `CONCURRENCY_MODE_UNADMITTED` | both jobs QUARANTINED | R11.7 (live OD-07 / bad mode) |
| `CYCLE` | every job of the component QUARANTINED | R11.8 |
| `REWORK_LINK_CONFLICT`, `REWORK_CYCLE` | child and root QUARANTINED | R11.11 |
| `REWORK_ROOT_UNRESOLVED` | child QUARANTINED | R11.11 |
| `REWORK_STATUS_CONFLICT` | root executable-only | R11.12 |
| `PART_RELEASE_UNKNOWN` | scope jobs BLOCKED (every plan) | R11.19 |
| `PART_NOT_RECEIVED`, `SHORTAGE_REOPENED` | scope jobs executable-only + conditional | R11.19 |
| `MATERIAL_SCOPE_UNRESOLVED` | every open job of the line executable-only + conditional | R11.16 |
| `PREDECESSOR_NOT_SCHEDULABLE` / `PREDECESSOR_NOT_EXECUTABLE` | successor BLOCKED / executable-only | R11.21 |
| INFO gaps | `EDGE_HARDNESS_DUPLICATE`, `EDGE_TYPE_UNSUPPORTED_ADVISORY`, `EDGE_NOT_BRIDGEABLE`, `SEQUENCE_VIOLATION`, `IN_PROGRESS_CONTINUATION_HOLD`, `IN_PROGRESS_CLOSURE_HOLD`, `ROOT_CLOSURE_REOPENED`, `REWORK_CHILD_NOT_IN_CENSUS`, `PART_EVENT_RECORD_UNKNOWN`, `PART_EVENT_KIND_UNKNOWN`, `PART_REOPEN_WITHOUT_RECEIPT` | diagnostics; never block |
| Shortage reasons | `UNRESOLVED_USED_ON`, `USED_ON_NOT_IN_CENSUS`, `UNKNOWN_ECD`, `DATE_ONLY_ECD_FLOOR`, `TIMED_ETA`, `PAST_ECD_NOT_RECEIPT`, `SHORTAGE_DELETED`, `REOPENED`, `ROOT_CHAIN_CYCLE`, `SOURCE_ROW_INVALID` | `SnapshotPartShortage.ReasonCodesJson` |
| Group codes in `06_SCHEDULING_CONSTRAINTS.md` | `PART_ETA_UNKNOWN` ≡ `PART_RELEASE_UNKNOWN`; `USED_ON_UNRESOLVED` ≡ `UNRESOLVED_USED_ON`/`MATERIAL_SCOPE_UNRESOLVED`; `PART_REOPENED` ≡ `SHORTAGE_REOPENED` | use the codes of this table in code and data |
| Engine (stage 15) | `PREDECESSOR_UNPLACED`, `PREDECESSOR_CYCLE_OR_UNRESOLVED`, `UNRESOLVED_ENDPOINT`, `CONCURRENCY_UNMET` | decoder deferrals |
| Validator (stage 18) | V2 `PRECEDENCE_VIOLATION`, `PREDECESSOR_UNRESOLVED`, `UNKNOWN_ENDPOINT`, `PRECEDENCE_CYCLE`, `CONCURRENCY_MODE_UNSUPPORTED`, `CONCURRENCY_VIOLATION`; V9 `PART_NOT_RECEIVED`, `BEFORE_PART_RELEASE`, `BEFORE_PART_FLOOR`, `PART_CONDITIONAL_UNLABELLED`, `PART_RELEASE_BLOCKED`, `PART_SHORTAGE_BLOCKED` | R11.22, R11.23 |
| Dispatch (stage 19) | `PREDECESSOR_INCOMPLETE`, `PART_NOT_RECEIVED`, `SHORTAGE_REOPENED` | re-checked at action time |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_typed_equations_and_signed_lag` | FS/SS/FF/SF with lags 0, 15, −30 → `edge_holds`/`edge_floors` match §6.8; −30 never clamped | A25 |
| `test_two_links_to_one_successor` | hard FS from A and hard SS lag 15 from B into C → both enforced; C ≥ max | A25 |
| `test_absent_predecessor_never_satisfies` | A incomplete → B; candidate omits A → V2-rule helper reports `PREDECESSOR_UNRESOLVED`; decoder defers B | A25 |
| `test_self_edge_and_cycle_quarantined_no_deletion` | self edge → `CYCLE_SELF_EDGE`; A→B→C→A hard → all three `CYCLE`, every edge still in `edges` | A25 |
| `test_cycle_through_anchor_is_not_a_cycle` | A (open) → B (verified complete) → A → no `CYCLE`; A schedulable; edge into B kept, constrains nothing | A25 |
| `test_effectivity_and_no_cross_join` | template row with `PRED_MINOR_MODEL` 9 on a line of model 10 → no edge; SOI on two lines → one edge per line, none across | A25 |
| `test_in_progress_keeps_incoming_edge` | ROOT4 fixture → edge kept, INFO SEQUENCE_VIOLATION + CONTINUATION_HOLD, remaining 60 starts ≥ PRE4 finish; no backdating, no restart | A26 |
| `test_in_progress_closure_hold_for_ff` | IN_PROGRESS B with incomplete FF predecessor → `IN_PROGRESS_CLOSURE_HOLD` only | A26 |
| `test_rework_injection_multiplicity` | two open children of an unstarted root → two REWORK_INJECTED edges; repeating a NEO row adds none | A27 |
| `test_started_root_holds` | IN_PROGRESS root, policy CONTINUATION → `child.F → root.S` FS; CLOSURE → `child.F → root.F` FF | A27 |
| `test_rework_conflicts` | reversed pair (child is root's ancestor) → REWORK_CYCLE; classification root off the NEO parent chain → REWORK_LINK_CONFLICT; root missing → UNRESOLVED; no edge deleted | A28 |
| `test_reopened_rework_completion` | root verified complete with an open child → ROOT_CLOSURE_REOPENED + child → each hard successor of the root; NEO says complete, census open → root executable-only REWORK_STATUS_CONFLICT | A28 |
| `test_part_child_to_root_scope_and_line_isolation` | shortage on CHILD5 (line 1305) → CHILD5 + ROOT5 gated; the same SOI on another line untouched; cyclic parent chain → ROOT_CHAIN_CYCLE, used-on job still gated | A29 |
| `test_multiple_shortages_latest_binds_unknown_blocks` | floors 2026-10-28T04:00Z and 2026-10-29T13:30Z → effective 13:30Z; add one UNKNOWN → scope blocked `PART_RELEASE_UNKNOWN` | A29 |
| `test_blank_and_unmatched_used_on` | blank USED_ON and `"CHILD5 "` (trailing space) → UNRESOLVED_USED_ON; every open job of the line executable-only + conditional; the row is kept | A29 |
| `test_part_floor_vectors` | every row of the §6.6 table, both DST dates included | A30 |
| `test_release_floor_by_purpose` | the R11.20 table for each status × purpose | A30 |
| `test_past_ecd_is_never_receipt` | ECD 2026-10-20 → CONDITIONAL + PAST_ECD_NOT_RECEIPT; EXECUTABLE `PART_NOT_RECEIVED` | A30 |
| `test_receipt_then_reopen_reblocks` | receipt → CONFIRMED; reopen → REVOKED: EXECUTABLE blocked `SHORTAGE_REOPENED`; FORECAST at `max(floor, reopen)` with label | A30, A231 |
| `test_hardness_duplicate_hard_wins_any_order` | identical rows Y and N in both orders → one HARD edge, INFO EDGE_HARDNESS_DUPLICATE, same snapshot hash | A229 |
| `test_bridging_vectors` | the §6.3 worked examples (lag 15 hard; advisory when one edge is N; binding lag 30; non-bridgeable type noted) | A230 |
| `test_propagation_order_independent` | shuffle every input row list 20 times (seeded) → identical dispositions and payload hash; a blocked concurrency partner blocks the dependent job | A232 |
| `test_live_concurrency_quarantines_both` | live mode, hard CONCURRENT row, `edges.concurrent_mode` open_decision → both jobs quarantined, no edge | A25 |
| `test_projection_rows_match_payload` (sqlserver) | write the fixture snapshot's edges, links, milestones, shortages → counts and hashes match the manifest; CHECKs reject a CONFIRMED milestone without `ReadyAtUtc` | A229–A232 |

Proposed new acceptance cases:
- **A229 · 11** — Duplicate template rows that differ only in `IS_HARD` form one HARD edge whatever their order
  (`EDGE_HARDNESS_DUPLICATE` recorded).
- **A230 · 11** — A line that does not carry a template task gets the edge bridged to the task's nearest carried
  ancestors: composed type, summed lag, hard only if every edge is hard; the missing task is never treated as done.
- **A231 · 11** — A receipt revoked by a reopen blocks EXECUTABLE work (`SHORTAGE_REOPENED`) but is FORECAST-placeable at
  `max(floor, reopen)` with a conditional label; without an ETA or ECD it is `UNKNOWN_ECD` and blocks every plan (DC-04).
- **A232 · 11** — Disposition propagation follows hard precedence and hard concurrency dependencies and gives identical
  dispositions and snapshot hashes for any input row order.

## 10. Lessons from the first build

1. **Dedupe ignored hardness** (DC-15): the first row read won, so an advisory row read before an identical hard row
   erased the hard edge. Merge, hard wins (R11.4).
2. **V9 blocked FORECAST plans for a reopened shortage** (DC-04) although FORECAST is allowed to use conditional
   floors. The purpose split in R11.19–R11.23 is the resolution; the validator must use it too.
3. **ECD floors used the dataset zone** (DC-03); with the live UTC map a date-only ECD floored at 20:00 the evening
   before. Date-only columns are site-local days (`09_DATA_SOURCES.md` §2.4).
4. **Edge types were recorded only for template edges**, so the in-progress check could not see a rework hold. Record
   every hard edge type (R11.10).
5. **Propagation was one topological pass over precedence only**, so a blocked concurrency partner left its dependent
   job schedulable. Use the worklist (R11.21).
6. **A cycle through a completed job quarantined schedulable work.** Edges into anchors constrain nothing (R11.9).
7. **The readiness SQL trimmed `USED_ON`; the code did not**, so the two counts disagreed silently. Report both (§4.3).
8. **Scale matters here.** ~295,000 template rows live and ~1.26 M node-level edges at 50 aircraft: index carriers per
   SOI once and memoize frontiers per `(line, SOI)`; never loop rows × lines. Record the build time at 50/100/150
   aircraft in the evidence (stage 30 benchmarks the whole pipeline).
9. **Truthiness**: `IS_VOIDED`, `IS_REWORK` and every bit are strict booleans; text `"0"` must never read as true.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_graph_topology.py tests/unit/test_bridging.py tests/unit/test_rework.py tests/unit/test_parts.py tests/unit/test_propagation.py
python -m pytest -q -m sqlserver tests/integration/test_work_projections.py::test_graph_and_parts_projection
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo     # snapshot with the §6.9 topology
python -m focus.cli snapshot-graph --snapshot <id> --line 1305 --json          # edges, milestones, dispositions of one line
```

Expected: all green; the fixture snapshot shows the §6.9 rows exactly (two REWORK_INJECTED edges on 1303, the ROOT4
continuation hold, `R:PART:50501` CONDITIONAL at 2026-10-28T04:00Z, line 1306 `MATERIAL_SCOPE_UNRESOLVED`), no `CYCLE` on
the base fixture, and every projection row count equal to the payload's. Save `evidence/11/REPORT.md` with the commands,
the topology counts (`template_rows`, `template_absent`, `template_pred_absent`, `template_bridged`,
`duplicates_merged`, `hardness_duplicates`), the part floor table (expected vs observed), the build time at the scale
fleets, results for A25–A30 and A229–A232, and the live gaps (OD-07 concurrency, OD-08 classification, part-event
producer). Set stage 11 to `fixture_verified` in `STATUS.json` only when all of that holds.

## 12. Do not

- Do not delete, weaken or reorder an edge to break a cycle, and do not treat a missing or unplaced predecessor as done.
- Do not let an advisory row change a hard edge, or enforce an advisory edge without the policy switch.
- Do not void an in-progress job's incoming edge, backdate it, or restart its work from zero.
- Do not take a past ECD, an `etracs_history` closure or an ETA as a receipt; do not put work behind a non-CONFIRMED part
  into an EXECUTABLE plan.
- Do not trim `USED_ON`, match it across lines, or drop a shortage because it has no ECD or no used-on job.
- Do not cross-join template rows over lines, or bridge across a line that carries the predecessor.
- Do not admit a hard CONCURRENT/NON-CONCURRENT edge in live mode before OD-07 is decided.
- Do not compute release floors, propagation or edge arithmetic anywhere but these two modules.

## 13. Hand-off to the next stage

Stage 12 implements `PhaseIndex` (start/finish nodes per job), passes its chain edges to `materialize`, adds its QA
reasons and then calls `propagate` (§6.1 steps 7–9). Stage 15 builds `EngineContext.preds/succs` from the hard
node-level edges, uses `anchor_minute` for verified anchors, `edge_floors` for start and end floors, `release_floor`
for milestones and the propagated dispositions for `placeability`. Stage 18 re-derives V2 and V9 from the snapshot with
R11.22–R11.23 as its rule text (never importing this module's engine helpers). Stage 19 re-checks predecessors and part
receipts at dispatch (`PREDECESSOR_INCOMPLETE`, `PART_NOT_RECEIVED`, `SHORTAGE_REOPENED`). Stage 27's Supply Chain
view reads `SnapshotPartShortage` and `SnapshotReleaseMilestone`; job detail reads `SnapshotEdge` predecessors and
successors.
