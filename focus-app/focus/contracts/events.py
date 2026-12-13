"""Lifecycle facts, claims and reviews shared with the observation adapters (P02-23)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from fractions import Fraction
from typing import Literal

from focus.codec import Record, require_hashes
from focus.contracts.planning import EarningUnit
from focus.contracts.runs import EvidenceRef
from focus.contracts.sequence import SequenceViolation as SequenceViolation  # noqa: PLC0414
from focus.ids import JobKey, PersonKey, PhaseKey, digest_id, require_id


@dataclass(frozen=True, slots=True)
class LifecycleEvent(Record):
    id: str
    feed: str | None
    origin: Literal["SOURCE", "REPORTED", "DERIVED"]
    kind: str
    work: PhaseKey | None
    person: PersonKey | None
    effective_at: datetime
    recorded_at: datetime
    observed_at: datetime
    ingested_at: datetime
    source_sequence: int | None
    source_revision: str
    verified: bool
    supersedes: str | None
    evidence: tuple[EvidenceRef, ...]
    source_key: str = ""
    segments: tuple[int, ...] = ()
    verified_by: str | None = None
    directive_sha: str | None = None
    evidence_sha: str | None = None
    detail: str | None = None
    supersedes_key: str | None = None
    job: JobKey | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "EVT")
        if self.supersedes is not None:
            require_id(self.supersedes, "EVT")
        if not self.recorded_at <= self.observed_at <= self.ingested_at:
            raise ValueError("CLOCK_ORDER")
        if self.kind in ("STARTED", "PROGRESS", "COMPLETED") and self.effective_at > self.recorded_at:
            raise ValueError("EFFECTIVE_AFTER_RECORDED")
        if self.verified and (self.origin == "REPORTED" or self.kind == "REPORTED_COMPLETION"):
            raise ValueError("REPORTED_EVENT_VERIFIED")
        if self.kind == "DISAPPEARED" and self.origin != "DERIVED":
            raise ValueError("DISAPPEARED_NOT_DERIVED")


@dataclass(frozen=True, slots=True)
class DisruptionClaim(Record):
    id: str
    goal_id: str
    units: tuple[str, ...]
    cause: str
    status: Literal["PROPOSED", "SUBMITTED", "WITHDRAWN"]
    attribution: Literal["AUTO", "MANUAL"]
    origin_team: str | None
    executing_team: str | None
    notes: str | None
    reported_by: str
    reported_at: datetime
    evidence: tuple[str, ...] = ()
    supersedes: str | None = None
    source_key: str | None = None
    source_revision: str | int = ""
    observed_at: datetime | None = None
    ingested_at: datetime | None = None
    goal_team: str | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "CLM")
        require_id(self.goal_id, "GOAL")
        for unit in self.units:
            require_id(unit, "UNIT")
        if self.status == "PROPOSED" and self.attribution != "AUTO":
            raise ValueError("INVALID_PROPOSAL_ATTRIBUTION")


@dataclass(frozen=True, slots=True)
class ExcusalDecision(Record):
    id: str
    goal_id: str
    claim_ids: tuple[str, ...]
    approved_units: tuple[str, ...]
    decision: Literal["APPROVED", "REJECTED", "PENDING"]
    review_track: Literal["STANDARD", "PLAN_CHURN"]
    authority: str
    authority_role: Literal["excusal_decider"]
    decided_at: datetime
    supersedes: str | None
    reason: str | None = None
    is_exception: bool = False
    unit_claims: tuple[tuple[str, str], ...] = ()
    source_key: str | None = None
    source_revision: str | int = ""
    observed_at: datetime | None = None
    ingested_at: datetime | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "DEC")
        require_id(self.goal_id, "GOAL")
        if self.supersedes is not None:
            require_id(self.supersedes, "DEC")
        for claim in self.claim_ids:
            require_id(claim, "CLM")
        for unit in self.approved_units:
            require_id(unit, "UNIT")
        if self.approved_units and self.decision != "APPROVED":
            raise ValueError("UNAPPROVED_RELIEF")


_REQUIRED = frozenset(
    (
        "lifecycle_events",
        "actual_intervals",
        "goal_amendments",
        "disruption_claims",
        "excusal_decisions",
    )
)
_FEEDS = _REQUIRED | {"defect_evidence", "attendance_evidence", "holding_evidence"}


def _text(value: str, width: int, *, ascii_only: bool = False) -> None:
    if (
        type(value) is not str
        or "\0" in value
        or len(value.encode("utf-16le")) > width * 2
        or (ascii_only and not value.isascii())
    ):
        raise ValueError("INVALID_OBSERVATION_TEXT")


@dataclass(frozen=True, slots=True)
class FeedReceipt(Record):
    feed: str
    status: Literal["ROWS", "CERTIFIED_EMPTY", "EMPTY_UNCERTIFIED", "FAILED", "NOT_PROBED"]
    complete: bool
    rows_seen: int
    admitted: int
    duplicates: int
    quarantined: int
    covered_through_utc: datetime | None
    content_sha: str
    reason: str | None = None

    @property
    def required(self) -> bool:
        return self.feed in _REQUIRED

    def __post_init__(self):
        Record.__post_init__(self)
        require_hashes(self.content_sha)
        if (
            self.feed not in _FEEDS
            or not 0 <= self.rows_seen < 2**31
            or min(self.admitted, self.duplicates, self.quarantined) < 0
            or self.admitted + self.duplicates + self.quarantined > self.rows_seen
            or (self.status in ("ROWS", "CERTIFIED_EMPTY") and not self.complete)
        ):
            raise ValueError("INVALID_FEED_RECEIPT")
        if self.reason is not None:
            _text(self.reason, 400)


@dataclass(frozen=True, slots=True)
class QuarantineRow(Record):
    feed: str
    source_key: str
    source_revision: str
    code: str
    detail: str

    def __post_init__(self):
        Record.__post_init__(self)
        if self.feed not in _FEEDS:
            raise ValueError("INVALID_OBSERVATION_FEED")
        _text(self.source_key, 160)
        _text(self.source_revision, 64)
        _text(self.code, 48, ascii_only=True)
        _text(self.detail, 400)


@dataclass(frozen=True, slots=True)
class ObservationRun(Record):
    scope: str
    as_of: datetime
    mode: Literal["FIXTURE", "LIVE"]
    receipts: tuple[FeedReceipt, ...]
    quarantine: tuple[QuarantineRow, ...] = ()
    graph_snapshot_id: str | None = None

    @property
    def id(self) -> str:
        return digest_id("OBR", (self.scope, self.as_of, self.mode))

    def __post_init__(self):
        Record.__post_init__(self)
        _text(self.scope, 128)
        if self.graph_snapshot_id is not None:
            require_id(self.graph_snapshot_id, "SNP")
        if len({r.feed for r in self.receipts}) != len(self.receipts):
            raise ValueError("RECEIPTS_INCOMPLETE")
        if len({(q.feed, q.source_key, q.source_revision, q.code) for q in self.quarantine}) != len(
            self.quarantine
        ):
            raise ValueError("DUPLICATE_QUARANTINE_KEY")
        # The head's canonical payload and its coverage rows agree even when
        # an upstream receipt claims a watermark later than this collection.
        capped = tuple(
            replace(r, covered_through_utc=self.as_of)
            if r.covered_through_utc and r.covered_through_utc > self.as_of
            else r
            for r in self.receipts
        )
        object.__setattr__(self, "receipts", capped)


ObservationRunReceipt = ObservationRun


@dataclass(frozen=True, slots=True)
class WorkRef(Record):
    phase: PhaseKey
    segment: int | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        if self.segment is not None and not 0 <= self.segment < 2**31:
            raise ValueError("BAD_SEGMENTS")


@dataclass(frozen=True, slots=True)
class _SourceFact(Record):
    id: str
    source_key: str
    observed_at: datetime
    ingested_at: datetime

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, self._prefix)
        if self.observed_at > self.ingested_at:
            raise ValueError("CLOCK_ORDER")


@dataclass(frozen=True, slots=True)
class ActualIntervalFact(_SourceFact):
    _prefix = "AIV"
    source_revision: str
    work: PhaseKey
    person: PersonKey
    start: datetime
    end: datetime
    is_voided: bool
    evidence_sha: str | None

    def __post_init__(self):
        _SourceFact.__post_init__(self)
        if self.start >= self.end:
            raise ValueError("EMPTY_INTERVAL")


@dataclass(frozen=True, slots=True)
class DefectEvidenceFact(_SourceFact):
    _prefix = "DEF"
    job: JobKey
    root_soi: str | None
    rework_class: Literal["NC", "PU", "CI"]
    origin_team: str
    evidence_sha: str


@dataclass(frozen=True, slots=True)
class AttendanceEvidenceFact(_SourceFact):
    _prefix = "EVT"
    person: PersonKey
    shift_id: str
    present: bool
    reason: str | None
    recorded_at: datetime
    evidence_sha: str


@dataclass(frozen=True, slots=True)
class HoldingEvidenceFact(_SourceFact):
    _prefix = "EVT"
    person: PersonKey
    cert_code: str
    event: Literal["REVOKED", "REINSTATED"]
    effective_at: datetime
    evidence_sha: str


@dataclass(frozen=True, slots=True)
class GoalAmendmentFact(_SourceFact):
    _prefix = "AMD"
    team: str
    shift_id: str
    work: PhaseKey
    standard_person_minutes: Fraction
    effort_basis: str
    feasibility_sha: str
    authority: str
    decision_at: datetime
    reason: str
    goal_id: str | None = None
    feasibility_basis: str = "FEED"
    unit: EarningUnit | None = None
    crew: tuple[str, ...] = ()
    start: datetime | None = None
    end: datetime | None = None

    @property
    def phase(self):
        return self.work

    @property
    def decided_at(self):
        return self.decision_at

    @property
    def feasibility_ref(self):
        return self.feasibility_sha


@dataclass(frozen=True, slots=True)
class ClaimFact(_SourceFact):
    _prefix = "CLM"
    team: str
    shift_id: str
    work_refs: tuple[WorkRef, ...]
    cause: str
    origin_team: str | None
    executing_team: str | None
    evidence_shas: tuple[str, ...]
    notes: str | None
    status: Literal["SUBMITTED", "WITHDRAWN"]
    reported_by: str
    reported_at: datetime
    supersedes_key: str | None


@dataclass(frozen=True, slots=True)
class DecisionFact(_SourceFact):
    _prefix = "DEC"
    team: str
    shift_id: str
    claim_keys: tuple[str, ...]
    approved_work_refs: tuple[WorkRef, ...]
    decision: Literal["APPROVED", "REJECTED", "PENDING"]
    authority: str
    authority_role: str
    decision_at: datetime
    reason: str | None
    review_track: str | None
    supersedes_key: str | None


@dataclass(frozen=True, slots=True)
class UnitFact(Record):
    goal_id: str
    unit_id: str
    status: Literal["EARNED", "DONE_BEFORE_SHIFT", "UNKNOWN", "PENDING", "MISSED"]
    standard_person_minutes: Fraction
    reasons: tuple[str, ...]
    event_id: str | None = None
    effective_at: datetime | None = None
    is_added: bool = False
    approved: bool = False


@dataclass(frozen=True, slots=True)
class OffplanFact(Record):
    event_id: str
    phase: PhaseKey
    team: str | None
    shift_id: str | None
    standard_person_minutes: Fraction | None
    reasons: tuple[str, ...]
    credited: bool | None
    effective_at: datetime | None = None
    goal_id: str | None = None
    unit_ids: tuple[str, ...] = ()
    no_plan: bool = False


@dataclass(frozen=True, slots=True)
class OosFact(Record):
    """Allocate an immutable sequence trigger to a planned unit, or to off-plan work."""

    violation_id: str
    work: PhaseKey
    effective_at: datetime
    goal_id: str | None
    unit_id: str | None
    affected_spm: Fraction
    discretionary: bool | None
    charged_once: bool
    classification: str

    @property
    def planned(self):
        return self.goal_id is not None

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.violation_id, "SQV")
        if self.planned:
            require_id(self.goal_id, "GOAL")
            require_id(self.unit_id, "UNIT")
            if self.affected_spm <= 0:
                raise ValueError("NONPOSITIVE_STANDARD_EFFORT")
        elif self.unit_id is not None or self.affected_spm != 0:
            raise ValueError("INVALID_OFFPLAN_CHARGE")
        if self.charged_once and not (self.planned and self.discretionary):
            raise ValueError("INVALID_SEQUENCE_CHARGE")
