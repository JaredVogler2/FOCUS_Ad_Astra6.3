"""Exact result records from stages 22 and 23 (P02-20). No score computation here."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from focus.codec import CodecError, Record, content_sha256, decode_canonical, require_hashes
from focus.ids import digest_id, require_id

Grade = Literal["A", "B", "C", "D", "F"]


@dataclass(frozen=True, slots=True)
class Components(Record):
    """Exact standard person-minutes. Unknown measurements remain null."""

    B0: Fraction
    B: Fraction
    E: Fraction
    D: Fraction
    Cp: Fraction
    U: Fraction | None
    Uc: Fraction | None
    O: Fraction | None
    oos_affected: Fraction | None
    reasons: tuple[str, ...]

    @property
    def credited_minutes(self) -> Fraction | None:
        """Uncapped numerator for auditing the published attainment ratio."""
        return None if self.Uc is None else self.Cp + self.Uc

    def __post_init__(self):
        Record.__post_init__(self)
        measures = (
            self.B0,
            self.B,
            self.E,
            self.D,
            self.Cp,
            self.U,
            self.Uc,
            self.O,
            self.oos_affected,
        )
        if any(value < 0 for value in measures if value is not None):
            raise ValueError("NEGATIVE_STANDARD_EFFORT")
        if self.U is not None and self.Uc is not None and self.Uc > self.U:
            raise ValueError("INVALID_OFFPLAN_CREDIT")


@dataclass(frozen=True, slots=True)
class Ratios(Record):
    attainment: Fraction
    adherence: Fraction
    oos_affected_share: Fraction

    def __post_init__(self):
        Record.__post_init__(self)
        if not all(
            0 <= value <= 1 for value in (self.attainment, self.adherence, self.oos_affected_share)
        ):
            raise ValueError("RATIO_OUT_OF_RANGE")


@dataclass(frozen=True, slots=True)
class FormulaResult(Record):
    A: Fraction
    H: Fraction
    base: Fraction
    final: Fraction
    score: Decimal
    grade: Grade

    def __post_init__(self):
        Record.__post_init__(self)
        if not (0 <= self.A <= 1 and 0 <= self.H <= 1 and 0 <= self.score <= 100):
            raise ValueError("SCORE_OUT_OF_RANGE")


@dataclass(frozen=True, slots=True)
class Evaluation(Record):
    evaluation_id: str
    scope_key: str
    series_key: str
    kind: Literal["GOAL", "AGGREGATE"]
    revision: int
    supersedes: str | None
    goal_id: str | None
    team: str | None
    shift_id: str | None
    cutoff_utc: datetime
    knowledge_time_utc: datetime
    policy_id: str
    policy_sha: str
    policy_status: Literal["DEMONSTRATION", "OFFICIAL"]
    goal_set_sha: str
    evidence_sha: str
    status: Literal["official", "demonstration", "neutral", "unknown"]
    score: Decimal | None
    grade: Grade | None
    components: Components
    result: FormulaResult | None
    status_reasons: tuple[str, ...]
    label: str

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.evaluation_id, "EVL")
        require_id(self.policy_id, "POL")
        require_hashes(self.policy_sha, self.goal_set_sha, self.evidence_sha)
        if self.goal_id is not None:
            require_id(self.goal_id, "GOAL")
        if self.supersedes is not None:
            require_id(self.supersedes, "EVL")
        if self.revision < 1 or (self.revision == 1) != (self.supersedes is None):
            raise ValueError("REVISION_CONFLICT")
        if self.kind == "GOAL" and (self.team is None or self.shift_id is None):
            raise ValueError("MISSING_TEAM_SHIFT")
        if self.kind == "AGGREGATE" and (self.goal_id is not None or self.shift_id is not None):
            raise ValueError("INVALID_AGGREGATE_SCOPE")
        if self.status == "official" and self.policy_status != "OFFICIAL":
            raise ValueError("UNAPPROVED_GRADING_POLICY")
        if self.status in ("neutral", "unknown"):
            if self.score is not None or self.grade is not None or self.result is not None:
                raise ValueError("UNSCORED_RESULT_REQUIRED")
        elif self.result is None or (self.score, self.grade) != (self.result.score, self.result.grade):
            raise ValueError("SCORE_TRACE_MISMATCH")


@dataclass(frozen=True, slots=True)
class SwapWatch(Record):
    missed_unexcused: Fraction
    missed_no_reason: Fraction
    missed_no_reason_MUST: Fraction
    possible_swap: Fraction | None
    possible_swap_MUST: Fraction | None
    D: Fraction
    D_MUST: Fraction
    Uc: Fraction | None
    swap_share_of_unplanned: Fraction | None
    swap_share_of_expected: Fraction | None
    swap_share_of_MUST: Fraction | None
    flags: tuple[str, ...] = ()
    flags_by_team: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Executability(Record):
    B: Fraction
    E: Fraction
    D: Fraction
    Cp: Fraction
    done_before_shift: Fraction
    loss_by_cause: Mapping[str, Fraction]
    loss_by_causing_team: Mapping[str, Fraction]
    adherence_pooled: Fraction | None
    unexcused_shortfall_share: Fraction | None
    excused_share: Fraction | None
    excused_share_by_cause: Mapping[str, Fraction]
    excused_share_by_causing_team: Mapping[str, Fraction]
    done_before_shift_share: Fraction | None
    repeat_miss_jobs: tuple[str, ...] | None = None
    plan_quality_alarm: bool | None = None


@dataclass(frozen=True, slots=True)
class PromiseCoverage(Record):
    """Distinct original job commitments with observed in-shift labor."""

    promised: int
    touched: int
    share: Fraction | None

    def __post_init__(self):
        Record.__post_init__(self)
        if not 0 <= self.touched <= self.promised or self.share != (
            Fraction(self.touched, self.promised) if self.promised else None
        ):
            raise ValueError("INVALID_PROMISE_COVERAGE")


@dataclass(frozen=True, slots=True)
class Signal(Record):
    """One observed phase overrun. No employee identifiers or adjustments to grades."""

    job: str
    phase: str
    line: int
    soi: str
    revision: str | None
    phase_kind: Literal["WORK", "IP_QA", "FINAL_QA", "OTHER_BUYOFF"]
    ordinal: int
    status: Literal["COMPLETED", "IN_PROGRESS"]
    standard_elapsed: Fraction | None
    actual_elapsed: Fraction
    gap_elapsed: Fraction | None
    standard_person_minutes: Fraction | None
    actual_person_minutes: Fraction
    gap_person_minutes: Fraction | None

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.job, "JOB")
        require_id(self.phase, "PHS")
        if not (0 < self.actual_elapsed <= self.actual_person_minutes):
            raise ValueError("INVALID_PHASE_ACTUALS")
        for standard, actual, gap in (
            (self.standard_elapsed, self.actual_elapsed, self.gap_elapsed),
            (self.standard_person_minutes, self.actual_person_minutes, self.gap_person_minutes),
        ):
            if standard is None:
                if gap is not None:
                    raise ValueError("MISSING_PHASE_STANDARD")
            elif standard <= 0 or gap != max(0, actual - standard):
                raise ValueError("INVALID_PHASE_GAP")
        if not (self.gap_elapsed or self.gap_person_minutes):
            raise ValueError("NO_PHASE_OVERRUN")


MAX_IE_SIGNALS = 50


@dataclass(frozen=True, slots=True)
class Overruns(Record):
    total: int
    items: tuple[Signal, ...]

    def __post_init__(self):
        Record.__post_init__(self)
        if len(self.items) != min(self.total, MAX_IE_SIGNALS) or len(
            {item.phase for item in self.items}
        ) != len(self.items):
            raise ValueError("INVALID_PHASE_OVERRUNS")


@dataclass(frozen=True, slots=True)
class _LegacyShiftLoss:
    swap: SwapWatch | None
    executability: Executability | None


@dataclass(frozen=True, slots=True)
class _ShiftLoss(_LegacyShiftLoss):
    promises: PromiseCoverage | None


@dataclass(frozen=True, slots=True)
class _ShiftFeedback(_ShiftLoss):
    ie_feedback: Overruns | None


def decode_loss(raw: bytes):
    """Preserve the exact keys of historical evaluations, including omitted diagnostics."""
    try:
        loss = decode_canonical(raw, _ShiftFeedback | _ShiftLoss | _LegacyShiftLoss)
    except CodecError as error:
        if error.code not in ("UNKNOWN_FIELD", "MISSING_FIELD", "TYPE_MISMATCH"):
            raise
        value = decode_canonical(raw, object)
        if isinstance(value, Mapping) and (
            value.keys() == {"swap", "executability"} or "promises" in value or "ie_feedback" in value
        ):
            raise
        return value
    result = {"swap": loss.swap, "executability": loss.executability}
    if isinstance(loss, _ShiftLoss):
        result["promises"] = loss.promises
    if isinstance(loss, _ShiftFeedback):
        result["ie_feedback"] = loss.ie_feedback
    return result


@dataclass(frozen=True, slots=True)
class RecognitionEvent(Record):
    recognition_event_id: str
    scope_key: str
    dedupe_key: str
    base_key: str
    event_type: Literal[
        "completion_credited",
        "gate_recovery",
        "dependency_unlocked",
        "commitment_kept",
        "excusal_decided",
        "badge_earned",
        "correction_applied",
    ]
    team: str
    goal_id: str | None
    value: Fraction
    revision: int
    supersedes: str | None
    policy_id: str
    created_at_utc: datetime
    earning_unit_ids: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    frozen_context: Mapping[str, str]

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.recognition_event_id, "REC")
        require_id(self.policy_id, "POL")
        if self.goal_id is not None:
            require_id(self.goal_id, "GOAL")
        if self.supersedes is not None:
            require_id(self.supersedes, "REC")
        for unit in self.earning_unit_ids:
            require_id(unit, "UNIT")
        if self.event_type == "correction_applied":
            # P23-07. The reversed event already supplies its own #rN suffix.
            if (
                self.revision != 1
                or not self.supersedes
                or self.dedupe_key != self.base_key
                or not self.base_key.startswith("correction:")
                or self.supersedes
                != digest_id("REC", (self.scope_key, self.base_key.removeprefix("correction:")))
                or self.value > 0
            ):
                raise ValueError("INVALID_RECOGNITION_REVERSAL")
        elif (
            self.revision < 1
            or self.dedupe_key != f"{self.base_key}#r{self.revision}"
            or self.supersedes is not None
        ):
            raise ValueError("REVISION_CONFLICT")
        elif self.value < 0:
            raise ValueError("INVALID_RECOGNITION_REVERSAL")
        if self.recognition_event_id != digest_id("REC", (self.scope_key, self.dedupe_key)):
            raise ValueError("REVISION_CONTENT_CONFLICT")


def badge_base_key(badge: str, team: str, period: str) -> str:
    """Reserve space for 'correction:' and '#r2147483647' in BaseKey varchar(240)."""
    key = f"badge:{badge}:{team}:{period}"
    if key.isascii() and len(key) <= 217:
        return key
    return f"badge:{badge}:sha256:{content_sha256((team, period))}"


@dataclass(frozen=True, slots=True)
class BadgeAward(Record):
    badge_award_id: str
    scope_key: str
    dedupe_key: str
    badge: Literal[
        "Recovery", "Firebreak", "CommitmentKeeper", "SteadyShift", "SkillSteward", "MonthlyChampion"
    ]
    team: str
    period: str
    revision: int
    revoked: bool
    supersedes: str | None
    awarded_at_utc: datetime
    earning_evaluation_ids: tuple[str, ...]
    earning_event_ids: tuple[str, ...]

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.badge_award_id, "BDG")
        if self.supersedes is not None:
            require_id(self.supersedes, "BDG")
        for evaluation in self.earning_evaluation_ids:
            require_id(evaluation, "EVL")
        for event in self.earning_event_ids:
            require_id(event, "REC")
        key = f"{badge_base_key(self.badge, self.team, self.period)}#r{self.revision}"
        if (
            self.revision < 1
            or (self.revision == 1) != (self.supersedes is None)
            or (self.revoked and self.revision == 1)
            or self.dedupe_key != key
            or self.badge_award_id != digest_id("BDG", (self.scope_key, key))
        ):
            raise ValueError("REVISION_CONFLICT")
