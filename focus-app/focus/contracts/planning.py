"""Candidate plans, independent validation and immutable publication records."""

from __future__ import annotations

from base64 import b64decode
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from typing import Literal

from focus.codec import Record, content_sha256, require_hashes
from focus.ids import JobKey, PersonKey, PhaseKey, PoolKey, digest_id, require_id
from focus.plan_wire import candidate_chunks
from focus.timebase import Interval
from focus.units import ElapsedMinutes

Purpose = Literal["EXECUTABLE", "FORECAST", "SCENARIO"]
DutyKind = Literal["WORK", "TRAVEL", "TOOL", "WAIT", "OTHER", "CARRY_IN"]


@dataclass(frozen=True, slots=True)
class CrewRole(Record):
    person: PersonKey
    role: str
    qualification_sha: str
    availability_id: str

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.availability_id, "AVL")
        require_hashes(self.qualification_sha)


@dataclass(frozen=True, slots=True)
class Assignment(Record):
    """One active segment. The phase key identifies the whole phase (P02-08)."""

    id: str
    phase: PhaseKey
    segment: int
    start: datetime
    end: datetime
    shift_id: str
    pool: PoolKey
    crew: tuple[CrewRole, ...]
    purpose: Purpose
    release_ids: tuple[str, ...]
    duration_estimate_id: str | None
    conditional_reasons: tuple[str, ...]

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "ASG")
        Interval(self.start, self.end)
        if self.segment < 1 or self.phase.kind == "RELEASE":
            raise ValueError("SEGMENT_INVALID")
        if not self.crew or len({member.person for member in self.crew}) != len(self.crew):
            raise ValueError("CREW_SIZE_MISMATCH")
        if self.duration_estimate_id is not None:
            require_id(self.duration_estimate_id, "DUR")


@dataclass(frozen=True, slots=True)
class Duty(Record):
    """One person's elapsed time. P02-18 keeps CARRY_IN on the emitted duty."""

    person: PersonKey
    start: datetime
    end: datetime
    kind: DutyKind
    from_line: int | None
    to_line: int | None
    assignment_id: str | None
    regular_minutes: ElapsedMinutes
    ot_minutes: ElapsedMinutes
    shift_id: str

    def __post_init__(self):
        Record.__post_init__(self)
        Interval(self.start, self.end)
        if self.assignment_id is not None:
            require_id(self.assignment_id, "ASG")
        if self.regular_minutes < 0 or self.ot_minutes < 0:
            raise ValueError("NEGATIVE_DUTY_MINUTES")
        if self.kind == "TRAVEL" and (self.to_line is None or self.from_line == self.to_line):
            raise ValueError("INVALID_TRAVEL_LINES")


@dataclass(frozen=True, slots=True)
class CommitmentResult:
    """One incumbent assignment's audited outcome, shared with detached validation."""

    phase: str
    job: str
    incumbent_assignment_id: str
    day_offset: int
    outcome: str
    attempt1: str
    attempt2: str
    reason: str
    new_assignment_id: str | None


# An in-process request to derive both identifiers. No wire value can carry this identity.
_DERIVE_CANDIDATE = object()


@dataclass(frozen=True, slots=True)
class CandidatePlan(Record):
    """CND is the digest of the canonical candidate payload before id and sha are attached."""

    __hash_exclude__ = ("id", "sha")
    __hash_chunks__ = staticmethod(candidate_chunks)

    id: str
    snapshot_id: str
    purpose: Purpose
    mode: Literal["FULL_SOLVE", "REPAIR"]
    assignments: tuple[Assignment, ...]
    duties: tuple[Duty, ...]
    dispositions: tuple[object, ...]
    aircraft_outcomes: tuple[object, ...]
    commitment_results: tuple[object, ...]
    objective_key: tuple[object, ...]
    receipt: Mapping[str, object]
    global_optimality_proven: bool
    sha: str

    @classmethod
    def _seal(cls, **unsigned):
        """Create a new candidate without hashing its pre-normalization inputs."""
        return cls(id=_DERIVE_CANDIDATE, sha=_DERIVE_CANDIDATE, **unsigned)

    def __post_init__(self):
        derive = self.id is self.sha is _DERIVE_CANDIDATE
        if derive:
            # These two strings are excluded from the payload. All other fields,
            # including opaque nested records, follow the normal conversion path.
            object.__setattr__(self, "id", "")
            object.__setattr__(self, "sha", "")
        Record.__post_init__(self)
        if not derive:
            require_id(self.id, "CND")
        require_id(self.snapshot_id, "SNP")
        if not derive and self.id != "CND-" + self.sha:
            raise ValueError("CANDIDATE_HASH_MISMATCH")
        digest = content_sha256(self, stream=True)
        if derive:
            object.__setattr__(self, "sha", digest)
            object.__setattr__(self, "id", "CND-" + digest)
            require_id(self.id, "CND")
        if self.sha != digest:
            raise ValueError("CANDIDATE_HASH_MISMATCH")


@dataclass(frozen=True, slots=True)
class CheckCoverage(Record):
    items: int
    status: Literal["CHECKED", "VACUOUS", "SKIPPED"]
    required: bool
    reason: str

    def __post_init__(self):
        Record.__post_init__(self)
        if (
            self.items < 0
            or (self.status == "VACUOUS" and self.items)
            or (self.status == "CHECKED" and not self.items)
        ):
            raise ValueError("INVALID_CHECK_COUNT")
        if self.status == "SKIPPED" and not self.reason:
            raise ValueError("MISSING_SKIP_REASON")


@dataclass(frozen=True, slots=True)
class ValidationViolation(Record):
    check: str
    code: str
    entity_kind: Literal["JOB", "PHASE", "ASSIGNMENT", "PERSON", "POOL", "AIRCRAFT", "PLAN", "EDGE"]
    entity_id: str
    detail: str


@dataclass(frozen=True, slots=True)
class ValidationReceipt(Record):
    """P02-19. Coverage records describe checks run by the independent validator."""

    id: str
    candidate_id: str
    stage_id: str | None
    kind: Literal["PATH", "FINAL", "DETACHED", "READBACK", "DISPATCH"]
    snapshot_sha: str
    policy_sha: str
    plan_sha: str
    content_sha: str
    validator_version: str
    check_counts: Mapping[str, int]
    coverage: Mapping[str, CheckCoverage]
    violations: tuple[ValidationViolation, ...]
    required_skips: int
    valid: bool

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "VAL")
        require_id(self.candidate_id, "CND")
        require_hashes(self.snapshot_sha, self.policy_sha, self.plan_sha, self.content_sha)
        if self.stage_id is not None:
            require_id(self.stage_id, "STG")
        elif self.kind == "READBACK":
            raise ValueError("MISSING_READBACK_STAGE")
        counts = {check: item.items for check, item in self.coverage.items()}
        if not counts or counts != self.check_counts:
            raise ValueError("COVERAGE_MISMATCH")
        skips = sum(item.required and item.status == "SKIPPED" for item in self.coverage.values())
        if self.required_skips != skips or self.valid != (not skips and not self.violations):
            raise ValueError("INCONSISTENT_VALIDATION_RESULT")


@dataclass(frozen=True, slots=True)
class PublishedPlan(Record):
    id: str
    stage_id: str
    candidate_id: str
    readback_validation_id: str
    scope: str
    purpose: Literal["EXECUTABLE", "FORECAST"]
    content_sha: str
    key_id: str
    signature: str  # Base64 of exact signed bytes.
    projection_manifest_sha: str
    accepted_by: str
    accepted_at: datetime

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "PLN")
        require_id(self.stage_id, "STG")
        require_id(self.candidate_id, "CND")
        require_id(self.readback_validation_id, "VAL")
        require_hashes(self.content_sha, self.projection_manifest_sha)
        if not b64decode(self.signature, validate=True):
            raise ValueError("EMPTY_SIGNATURE")


@dataclass(frozen=True, slots=True)
class EarningUnit(Record):
    """Exact standard person-minutes and the dependency tier frozen at publication."""

    id: str
    job: JobKey
    phase: PhaseKey
    segment: int | None
    standard_person_minutes: Fraction
    gate_basis: Literal["actual_cs_gate", "baseline_proxy", "already_grace_adjusted_proxy"] | None
    effective_gate_date: date | None
    behind_factor: Fraction | None
    recognition_value: Fraction | None
    tier: Literal["MUST", "PLAN", "FILL"] | None
    tier_reason: str
    tier_rule_version: str

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "UNIT")
        if self.phase.job != self.job or self.phase.kind == "RELEASE":
            raise ValueError("INVALID_EARNING_PHASE")
        if self.segment is not None and self.segment < 1:
            raise ValueError("SEGMENT_INVALID")
        if self.standard_person_minutes <= 0:
            raise ValueError("NONPOSITIVE_STANDARD_EFFORT")
        if self.behind_factor is not None and (
            self.effective_gate_date is None or not 0 <= self.behind_factor <= 1
        ):
            raise ValueError("INVALID_BEHIND_FACTOR")


@dataclass(frozen=True, slots=True)
class FrozenGoal(Record):
    """R03-11. The plan binds planning policy, grading_policy_id binds recognition."""

    id: str
    plan_id: str
    team: str
    shift_id: str
    window: Interval
    ot_window: Interval | None
    units: tuple[EarningUnit, ...]
    b0: Fraction
    membership_sha: str
    grading_policy_id: str

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.plan_id, "PLN")
        require_id(self.grading_policy_id, "POL")
        require_hashes(self.membership_sha)
        if self.id != digest_id("GOAL", (self.plan_id, self.team, self.shift_id)):
            raise ValueError("GOAL_ID_MISMATCH")
        if self.ot_window is not None and self.ot_window.start != self.window.end:
            raise ValueError("INVALID_OT_WINDOW")
        if len({unit.id for unit in self.units}) != len(self.units):
            raise ValueError("DUPLICATE_EARNING_UNIT")
        for unit in self.units:
            if unit.id != digest_id("UNIT", (self.id, unit.phase.id, unit.segment)):
                raise ValueError("UNIT_ID_MISMATCH")
        if self.b0 != sum(unit.standard_person_minutes for unit in self.units):
            raise ValueError("GOAL_EFFORT_MISMATCH")
