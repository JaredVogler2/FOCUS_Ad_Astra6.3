"""Immutable source evidence and in-memory planning records (stages 02, 06–12)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from math import ceil
from typing import Literal

from focus.codec import Record, require_hashes
from focus.ids import (
    JobKey,
    PersonKey,
    PhaseKey,
    PhaseKind,
    PoolKey,
    TransportIndex,
    digest_id,
    require_id,
)
from focus.timebase import Interval
from focus.units import ElapsedMinutes, PersonMinutes


@dataclass(frozen=True, slots=True)
class EvidenceRef(Record):
    """Ordinal is zero-based in the original, uncollapsed capture."""

    dataset_id: str
    ordinal: int
    revision: str | int | None
    query_sha: str
    schema_sha: str
    content_sha: str
    source_clock: datetime | None
    source_timezone: str | None
    source_run_id: str

    def __post_init__(self) -> None:
        # The admission readers normally supply exact scalars and an already
        # normalized UTC clock. Check this fixed layout directly in that case.
        # Subclasses, local clocks and type mismatches still need Record's
        # full schema, normalization and error ordering.
        if not (
            type(self) is EvidenceRef
            and type(self.dataset_id) is str
            and type(self.ordinal) is int
            and (self.revision is None or type(self.revision) is str or type(self.revision) is int)
            and type(self.query_sha) is str
            and type(self.schema_sha) is str
            and type(self.content_sha) is str
            and (
                self.source_clock is None
                or (type(self.source_clock) is datetime and self.source_clock.tzinfo is UTC)
            )
            and (self.source_timezone is None or type(self.source_timezone) is str)
            and type(self.source_run_id) is str
        ):
            Record.__post_init__(self)
        require_id(self.dataset_id, "DS")
        require_id(self.source_run_id, "RUN")
        require_hashes(self.query_sha, self.schema_sha, self.content_sha)
        if self.ordinal < 0:
            raise ValueError("INVALID_SOURCE_ORDINAL")


@dataclass(frozen=True, slots=True)
class RequirementBundle(Record):
    groups: tuple[tuple[str, ...], ...]
    role: str
    count: int
    census: Literal["required", "affirmatively_none", "unknown"]
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        # Before crew demand is resolved a job's requirement bundle has count zero.
        if self.count < 0 or (self.census == "required") != bool(self.groups) or not all(self.groups):
            raise ValueError("INVALID_REQUIREMENT_BUNDLE")


@dataclass(frozen=True, slots=True)
class Holding(Record):
    person: str
    cert: str
    status: Literal["ACTIVE", "EXPIRED", "REVOKED", "SUSPENDED", "INACTIVE", "UNKNOWN"]
    valid_from: datetime | None
    valid_to: datetime | None
    revoked_at: datetime | None
    validity: Literal["BOUNDED", "PERPETUAL", "UNKNOWN"]
    start_problem: str | None
    expiry_problem: str | None
    evidence: EvidenceRef | None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.person, "PER")
        problem = self.start_problem is not None or self.expiry_problem is not None
        if self.validity == "UNKNOWN":
            valid = self.valid_to is None and problem
        elif self.validity == "PERPETUAL":
            valid = self.valid_from is not None and self.valid_to is None and not problem
        else:
            valid = (
                self.valid_from is not None
                and self.valid_to is not None
                and self.valid_from < self.valid_to
                and not problem
            )
        if not valid:
            raise ValueError("INCONSISTENT_HOLDING_VALIDITY")


@dataclass(frozen=True, slots=True)
class Availability(Record):
    person: PersonKey
    pool: PoolKey
    intervals: tuple[Interval, ...]
    other_duty: tuple[Interval, ...]
    ot_intervals: tuple[Interval, ...]
    regular_cap: ElapsedMinutes
    ot_cap: ElapsedMinutes
    presence: bool | None
    basis: str
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        if min(self.regular_cap, self.ot_cap) < 0:
            raise ValueError("NEGATIVE_AVAILABILITY_CAP")


@dataclass(frozen=True, slots=True)
class Shift(Record):
    """Stage 10 geometry. The local date labels a shift, UTC minutes bound its windows."""

    id: str
    site: str
    start_date: date
    number: Literal[1, 2, 3]
    start: int
    end: int
    regular_windows: tuple[tuple[int, int], ...]
    protected_windows: tuple[tuple[int, int, str], ...]
    ot_windows: tuple[tuple[int, int], ...]
    nominal_regular: int
    open_minutes: int
    regular_cap: int
    cutoff_coord: int
    cutoff_instant: int
    maximum_ot_minutes: int
    dst_adjusted: bool

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        if self.id != f"{self.site}:{self.start_date.isoformat()}:S{self.number}":
            raise ValueError("SHIFT_ID_MISMATCH")
        if self.end <= self.start or not self.start <= self.cutoff_instant <= self.end:
            raise ValueError("INVALID_SHIFT_BOUNDS")
        # A fall-back night can have more physical minutes than the nominal cap.
        if (
            self.open_minutes != sum(end - start for start, end in self.regular_windows)
            or not 0 <= self.cutoff_coord <= self.regular_cap
            or self.regular_cap > min(self.open_minutes, self.nominal_regular)
            or self.maximum_ot_minutes < 0
        ):
            raise ValueError("INVALID_SHIFT_CAP")
        for windows, previous, limit in (
            (self.regular_windows, self.start, self.end),
            (self.protected_windows, self.start, self.end),
            (self.ot_windows, self.end, None),
        ):
            for start, end, *_ in windows:
                if not previous <= start < end or (limit is not None and end > limit):
                    raise ValueError("INVALID_SHIFT_WINDOW")
                previous = end

    # Local imports keep the wire contracts independent of calendar initialization.
    def coord(self, t: int) -> int:
        from focus.calendar import _coord

        return _coord(self, t)

    def in_regular_window(self, t: int) -> bool:
        return self.next_open(t) == t

    def next_open(self, t: int) -> int | None:
        from focus.calendar import _next_open

        return _next_open(self, t)

    def valid_start(self, t: int) -> bool:
        return self.in_regular_window(t) and self.coord(t) <= self.cutoff_coord

    def latest_start(self) -> int:
        return self.cutoff_instant

    def advance(
        self, start: int, minutes: int, ot_allowed: int = 0
    ) -> tuple[int, tuple[tuple[int, int, bool], ...]] | None:
        from focus.calendar import _advance

        return _advance(self, start, minutes, ot_allowed)

    def contiguous_free(self, t: int, minutes: int, include_ot: bool) -> int | None:
        from focus.calendar import _contiguous_free

        return _contiguous_free(self, t, minutes, include_ot)


@dataclass(frozen=True, slots=True)
class SourceDataset(Record):
    id: str
    run_id: str
    name: str
    source_object: str
    mandatory: bool
    receipt_status: Literal["ROWS", "CERTIFIED_EMPTY", "EMPTY_UNCERTIFIED", "FAILED", "NOT_PROBED"]
    rows_captured: int
    query_sha: str
    schema_sha: str
    content_sha: str
    captured_at: datetime
    source_timezone: str | None
    freshness_hours: Decimal | None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.run_id, "RUN")
        require_hashes(self.query_sha, self.schema_sha, self.content_sha)
        if self.id != digest_id("DS", (self.run_id, self.name)):
            raise ValueError("DATASET_ID_MISMATCH")
        if (
            self.rows_captured < 0
            or (self.receipt_status == "ROWS" and not self.rows_captured)
            or (self.receipt_status in ("CERTIFIED_EMPTY", "EMPTY_UNCERTIFIED") and self.rows_captured)
        ):
            raise ValueError("INCONSISTENT_CAPTURE_COUNT")


@dataclass(frozen=True, slots=True)
class SourceRun(Record):
    id: str
    scope: str
    idempotency_key: str
    mode: Literal["LIVE", "FIXTURE"]
    status: Literal["CAPTURING", "COMPLETE", "REJECTED"]
    cutoff: datetime
    capture_start: datetime
    capture_end: datetime | None
    datasets: tuple[SourceDataset, ...]
    manifest_sha: str | None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        if self.id != digest_id("RUN", (self.scope, self.idempotency_key)):
            raise ValueError("SOURCE_RUN_ID_MISMATCH")
        if self.capture_end is None:
            if self.status != "CAPTURING":
                raise ValueError("MISSING_CAPTURE_END")
        elif self.capture_end < self.capture_start:
            raise ValueError("INVALID_CAPTURE_WINDOW")
        if self.manifest_sha is not None:
            require_hashes(self.manifest_sha)
        elif self.status == "COMPLETE":
            raise ValueError("MISSING_MANIFEST_SHA")
        if len({dataset.name for dataset in self.datasets}) != len(self.datasets):
            raise ValueError("DUPLICATE_DATASET")
        for dataset in self.datasets:
            if dataset.run_id != self.id:
                raise ValueError("DATASET_RUN_MISMATCH")
            if (
                self.status == "COMPLETE"
                and dataset.mandatory
                and dataset.receipt_status not in ("ROWS", "CERTIFIED_EMPTY")
            ):
                raise ValueError("MANDATORY_DATASET_NOT_CAPTURED")


@dataclass(frozen=True, slots=True)
class Job(Record):
    key: JobKey
    status: Literal[
        "TERMINAL_COMPLETE",
        "OPEN",
        "IN_PROGRESS",
        "OPEN_FORECAST_ONLY",
        "BLOCKED_HOLD",
        "BLOCKED_SOURCE",
        "BLOCKED_UNRELEASED",
        "UNKNOWN",
    ]
    team: str | None
    station: str | None
    model: str | None
    customer: str | None
    parent_key: JobKey | None
    rework_class: Literal["NC", "PU", "CI"] | None
    # Raw values include zero or negative standards on blocked jobs.
    flow_standard: ElapsedMinutes | None
    total_mechanics: int | None
    earliest: datetime | None
    actual_start: datetime | None
    actual_complete: datetime | None
    performed_elapsed: ElapsedMinutes | None
    remaining_elapsed: ElapsedMinutes | None
    disposition: Literal["VERIFIED_COMPLETE", "EXCLUDED", "QUARANTINED", "BLOCKED", "ADMITTED"]
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        if self.parent_key is not None and self.key.line != self.parent_key.line:
            raise ValueError("CROSS_LINE_PARENT")
        if self.disposition == "VERIFIED_COMPLETE" and self.status != "TERMINAL_COMPLETE":
            raise ValueError("INVALID_COMPLETION_ANCHOR")
        if (self.performed_elapsed is not None and self.performed_elapsed < 0) or (
            self.remaining_elapsed is not None and self.remaining_elapsed <= 0
        ):
            raise ValueError("INVALID_PROGRESS")


@dataclass(frozen=True, slots=True)
class RoleDemand(Record):
    team: str | None
    role: Literal["MECHANIC", "INSPECTOR"]
    count: int
    bundle: RequirementBundle | None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        if self.count < 0 or (
            self.bundle and (self.role, self.count) != (self.bundle.role, self.bundle.count)
        ):
            raise ValueError("INVALID_ROLE_DEMAND")


@dataclass(frozen=True, slots=True)
class Phase(Record):
    key: PhaseKey
    id: str
    job: str
    line: int
    kind: PhaseKind
    ordinal: int
    sequence_in_job: int
    elapsed_minutes: ElapsedMinutes
    standard_person_minutes: PersonMinutes
    parent_elapsed_minutes: ElapsedMinutes
    role_demands: tuple[RoleDemand, ...]
    status: Literal["OPEN", "COMPLETE"]
    actual_start: datetime | None
    actual_end: datetime | None
    is_parallel_branch: bool
    buyoff_kind: str | None
    hold_after_work_minutes: ElapsedMinutes | None
    hold_evidence: str | None
    retained_crew_from: str | None
    label: str

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        if (self.id, self.job, self.line, self.kind, self.ordinal) != (
            self.key.transport_id,
            self.key.job.transport_id,
            self.key.job.line,
            self.key.kind,
            self.key.ordinal,
        ):
            raise ValueError("PHASE_IDENTITY_MISMATCH")
        if (
            min(
                self.sequence_in_job,
                self.elapsed_minutes,
                self.standard_person_minutes,
                self.parent_elapsed_minutes,
            )
            < 0
        ):
            raise ValueError("NEGATIVE_PHASE_QUANTITY")
        if self.kind == "RELEASE":
            if self.elapsed_minutes or self.standard_person_minutes or self.role_demands:
                raise ValueError("INVALID_RELEASE_PHASE")
        elif self.status == "COMPLETE" or len(self.role_demands) != 1:
            raise ValueError("INVALID_OPEN_PHASE")
        elif self.kind == "WORK":
            if self.role_demands[0].role != "MECHANIC":
                raise ValueError("INVALID_WORK_ROLE")
        elif (
            not self.elapsed_minutes
            or self.role_demands[0].role != "INSPECTOR"
            or self.role_demands[0].count != 1
        ):
            raise ValueError("INVALID_INSPECTION_PHASE")
        if self.is_parallel_branch != (self.kind == "OTHER_BUYOFF") or self.is_parallel_branch != (
            self.buyoff_kind is not None
        ):
            raise ValueError("INVALID_PARALLEL_BRANCH")
        if (self.kind == "IP_QA") != (self.hold_after_work_minutes is not None) or (
            self.hold_after_work_minutes is not None and self.hold_after_work_minutes <= 0
        ):
            raise ValueError("INVALID_HOLD_POSITION")


@dataclass(frozen=True, slots=True)
class Edge(Record):
    """P11-19 retains the raw relationship even when hard and advisory rows merge."""

    id: str
    pred: str
    succ: str
    type: Literal["FS", "SS", "FF", "SF", "CONCURRENT", "NONCONCURRENT"]
    lag_minutes: int
    hard: bool
    basis: Literal["TEMPLATE", "REWORK", "PART", "QA", "SEGMENT"]
    rule: Literal[
        "SOURCE_PNET",
        "BRIDGED_PNET",
        "REWORK_INJECTED",
        "REWORK_CONTINUATION_HOLD",
        "REWORK_CLOSURE_HOLD",
        "REWORK_REOPENED_ROOT",
        "PART_RELEASE",
        "QA_PARALLEL_BRANCH",
        "AND_RELEASE",
        "PHASE_CHAIN",
    ]
    raw_type: str | None
    raw_hard: str | None
    concurrency_mode: Literal["REQUIRED_OVERLAP", "NO_OVERLAP", "SAME_START"] | None
    bridged_task_count: int | None
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.pred, "REL" if self.rule == "PART_RELEASE" else "PHS")
        require_id(self.succ, "PHS")
        if self.pred == self.succ or self.id != digest_id(
            "EDG", (self.pred, self.succ, self.type, self.lag_minutes, self.rule)
        ):
            raise ValueError("INVALID_EDGE_IDENTITY")
        if (self.type in ("CONCURRENT", "NONCONCURRENT")) != (self.concurrency_mode is not None):
            raise ValueError("INVALID_CONCURRENCY_MODE")
        if (self.rule == "BRIDGED_PNET") != (self.bridged_task_count is not None) or (
            self.bridged_task_count is not None and self.bridged_task_count < 1
        ):
            raise ValueError("INVALID_BRIDGE_COUNT")


@dataclass(frozen=True, slots=True)
class ReleaseMilestone(Record):
    """A reopened receipt can have no current floor. Never infer readiness from an ETA."""

    id: str
    native_key: str
    kind: Literal["PART", "QA", "REWORK", "ENGINEERING"]
    line: int
    label: str
    status: Literal["CONFIRMED", "CONDITIONAL", "REVOKED", "UNKNOWN"]
    precision: Literal["TIMESTAMP", "DATE", "NONE"]
    forecast_at: datetime | None
    ready_at: datetime | None
    reopened_at: datetime | None
    scope_keys: tuple[str, ...]
    reasons: tuple[str, ...]
    evidence: tuple[EvidenceRef, ...]
    record_id: int | None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.id, "REL")
        if self.kind == "PART" and (
            self.record_id is None or self.id != digest_id("REL", ("PART", self.line, self.record_id))
        ):
            raise ValueError("PART_ID_MISMATCH")
        if self.status == "CONFIRMED":
            valid = (
                self.ready_at is not None
                and self.forecast_at == self.ready_at
                and self.precision == "TIMESTAMP"
                and self.reopened_at is None
            )
        elif self.status == "UNKNOWN":
            valid = self.forecast_at is None and self.ready_at is None and self.precision == "NONE"
        else:
            valid = (
                self.ready_at is None
                and self.forecast_at is not None
                and self.precision != "NONE"
                and (self.status == "REVOKED") == (self.reopened_at is not None)
                and (self.reopened_at is None or self.forecast_at >= self.reopened_at)
            )
        if not valid:
            raise ValueError("INVALID_RELEASE_FLOOR")


@dataclass(frozen=True, slots=True)
class ReworkLink(Record):
    line: int
    child_job: str
    child_soi: str
    root_soi: str | None
    parent_soi: str | None
    root_job: str | None
    rework_class: Literal["NC", "PU", "CI"] | None
    child_source_status: str | None
    link_status: Literal["LINKED", "QUARANTINED", "UNRESOLVED"]
    injection_basis: Literal[
        "REWORK_INJECTED",
        "REWORK_CONTINUATION_HOLD",
        "REWORK_CLOSURE_HOLD",
        "REWORK_REOPENED_ROOT",
        "NONE",
    ]
    defect_origin_team: str | None
    reasons: tuple[str, ...]
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.child_job, "JOB")
        if self.root_job is not None:
            require_id(self.root_job, "JOB")
        if self.link_status != "LINKED" and self.injection_basis != "NONE":
            raise ValueError("INVALID_REWORK_INJECTION")
        if self.link_status == "LINKED" and self.root_job is None:
            raise ValueError("REWORK_ROOT_UNRESOLVED")


@dataclass(frozen=True, slots=True)
class DurationEstimate(Record):
    """Per-job estimate before phase expansion (P02-16)."""

    job_id: str
    elapsed_minutes: ElapsedMinutes
    precise_elapsed: Fraction
    crew_size: int
    standard_person_minutes: PersonMinutes
    basis: Literal["FLOW_CRITICAL_MINUTES", "REMAINING_ELAPSED", "ELAPSED_ACTIVE_EPISODES"]
    statistic: str | None
    statistic_id: str | None
    group_level: Literal["EXACT", "CLASS_TEAM", "CLASS"] | None
    policy_id: str
    source_hash: str
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.job_id, "JOB")
        require_id(self.policy_id, "POL")
        require_hashes(self.source_hash)
        if self.statistic_id is not None:
            require_id(self.statistic_id, "DUR")
        if self.precise_elapsed <= 0 or self.elapsed_minutes != ceil(self.precise_elapsed):
            raise ValueError("INVALID_ELAPSED_MINUTES")
        if self.crew_size <= 0 or self.standard_person_minutes < 0:
            raise ValueError("INVALID_CREW_EFFORT")


@dataclass(frozen=True, slots=True)
class Unavailable(Record):
    job_id: str
    reasons: tuple[str, ...]
    crew_size: int | None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.job_id, "JOB")
        if not self.reasons or (self.crew_size is not None and self.crew_size < 1):
            raise ValueError("INVALID_UNAVAILABLE_DURATION")


@dataclass(frozen=True, slots=True)
class CSFact(Record):
    """Stage 10 retains source fields even when a station window cannot be admitted."""

    line: int
    station_text: str
    station: int | None
    is_due_station: bool
    status: Literal["ADMITTED", "GAP", "CONFLICT", "POLICY_MISSING"]
    reason: str | None
    load_id: int | None
    active_load_ids: tuple[int, ...]
    mbu: str | None
    load_ref_pos: str | None
    load_offset: int | None
    cs_op_load: date | None
    unload_ref_pos: str | None
    unload_offset: int | None
    cs_op_unload: date | None
    date_mode: Literal["RESOLVED", "OFFSET_FROM_REFERENCE"]
    date_semantics: Literal["CONFIRMED", "UNCONFIRMED"]
    earliest_at: datetime | None
    gate_date: date | None
    hard_latest_at: datetime | None
    due_proxy: date | None
    due_at: datetime | None
    source_dataset_id: str
    source_row_ordinals: tuple[int, ...]

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.source_dataset_id, "DS")
        if any(index < 0 for index in self.source_row_ordinals):
            raise ValueError("INVALID_SOURCE_ORDINAL")
        if self.status == "ADMITTED":
            if self.reason is not None or None in (self.station, self.earliest_at, self.load_id):
                raise ValueError("INCOMPLETE_STATION_WINDOW")
        elif not self.reason:
            raise ValueError("MISSING_STATION_REASON")
        if (not self.is_due_station and self.due_proxy is not None) or (
            self.due_at is not None and self.due_proxy is None
        ):
            raise ValueError("INVALID_DUE_STATION")


@dataclass(frozen=True, slots=True)
class PlanningSnapshot(Record):
    """In-memory view only. Stage 06 hashes the sectioned source payload (P02-14)."""

    id: str
    source_run_id: str
    policy_id: str
    namespace: Literal["LIVE", "FIXTURE", "SCENARIO"]
    census: tuple[object, ...]
    jobs: tuple[Job, ...]
    phases: tuple[Phase, ...]
    edges: tuple[Edge, ...]
    durations: tuple[DurationEstimate | Unavailable, ...]
    role_demands: tuple[RoleDemand, ...]
    requirements: tuple[RequirementBundle, ...]
    holdings: tuple[Holding, ...]
    pools: tuple[object, ...]
    availability: tuple[Availability, ...]
    calendars: tuple[object, ...]
    shifts: tuple[Shift, ...]
    raw_cs_rows: tuple[object, ...]
    cs_facts: tuple[CSFact, ...]
    shortages: tuple[object, ...]
    release_milestones: tuple[ReleaseMilestone, ...]
    rework_links: tuple[ReworkLink, ...]
    economics: tuple[object, ...]
    carry_in: tuple[object, ...]
    incumbent_plan_id: Mapping[str, str | None]
    readiness_gaps: tuple[object, ...]
    transport_index: TransportIndex
    sha: str

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.source_run_id, "RUN")
        require_id(self.policy_id, "POL")
        require_hashes(self.sha)
        if self.id != "SNP-" + self.sha:
            raise ValueError("SNAPSHOT_ID_MISMATCH")
        if self.incumbent_plan_id.keys() != {"EXECUTABLE", "FORECAST"}:
            raise ValueError("MISSING_INCUMBENT_PURPOSE")
        for plan in self.incumbent_plan_id.values():
            if plan is not None:
                require_id(plan, "PLN")
