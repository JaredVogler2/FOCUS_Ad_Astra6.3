"""Immutable weekly league values. No data access or policy loading."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from focus.codec import content_sha256


class AttributeCode(StrEnum):
    PLAYBOOK = "PLAYBOOK"
    DRIVE = "DRIVE"
    DISCIPLINE = "DISCIPLINE"
    BALL_SECURITY = "BALL_SECURITY"
    COMEBACK = "COMEBACK"
    SPEED = "SPEED"
    PLAYMAKING = "PLAYMAKING"
    TEAMWORK = "TEAMWORK"


class MeasureCode(StrEnum):
    PLAN_ADHERENCE = "PLAN_ADHERENCE"
    OUTPUT_ATTAINMENT = "OUTPUT_ATTAINMENT"
    SEQUENCE_DISCIPLINE = "SEQUENCE_DISCIPLINE"
    FIRST_PASS_QUALITY = "FIRST_PASS_QUALITY"
    GATE_RECOVERY = "GATE_RECOVERY"
    LABOR_EFFICIENCY = "LABOR_EFFICIENCY"
    FLOW_IMPACT = "FLOW_IMPACT"
    CREW_SUPPORT = "CREW_SUPPORT"


class RatingStatus(StrEnum):
    READY = "READY"
    NEUTRAL = "NEUTRAL"
    UNKNOWN = "UNKNOWN"


class AttributeStatus(StrEnum):
    READY = "READY"
    NEUTRAL = "NEUTRAL"
    UNKNOWN = "UNKNOWN"
    UNAVAILABLE = "UNAVAILABLE"


class PlayerStatus(StrEnum):
    READY = "READY"
    PROVISIONAL = "PROVISIONAL"
    UNKNOWN = "UNKNOWN"
    EXCLUDED = "EXCLUDED"


class LeagueMode(StrEnum):
    FIXTURE = "FIXTURE"
    LIVE_TEAM = "LIVE_TEAM"
    LIVE_PERSONAL = "LIVE_PERSONAL"


class PlayerKind(StrEnum):
    AVATAR = "AVATAR"
    SYNTHETIC_PERSON = "SYNTHETIC_PERSON"
    ENROLLED_PERSON = "ENROLLED_PERSON"


class WeekState(StrEnum):
    UPCOMING = "UPCOMING"
    OPEN = "OPEN"
    RATING_FROZEN = "RATING_FROZEN"
    SIMULATED = "SIMULATED"
    CLOSED = "CLOSED"


class Phase(StrEnum):
    REGULAR = "REGULAR"
    SEMIFINAL = "SEMIFINAL"
    FINAL = "FINAL"


class FeedCode(StrEnum):
    TEAM_SHIFT_PERFORMANCE = "TEAM_SHIFT_PERFORMANCE"
    JOB_OUTCOME = "JOB_OUTCOME"
    DEFECT_EVIDENCE = "DEFECT_EVIDENCE"
    GOAL_UNITS = "GOAL_UNITS"
    CREW_MEMBERSHIP = "CREW_MEMBERSHIP"
    TEAM_MEMBERSHIP = "TEAM_MEMBERSHIP"


class CoverageStatus(StrEnum):
    ROWS = "ROWS"
    CERTIFIED_EMPTY = "CERTIFIED_EMPTY"
    EMPTY_UNCERTIFIED = "EMPTY_UNCERTIFIED"
    NOT_PROBED = "NOT_PROBED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class League:
    id: str
    scope: str
    code: str
    title: str
    mode: LeagueMode
    timezone: str


@dataclass(frozen=True, slots=True)
class Season:
    id: str
    league_id: str
    code: str
    start_iso_week: str
    regular_weeks: int
    playoff_franchises: int
    franchise_count: int
    policy_id: str
    lag_hours: int


@dataclass(frozen=True, slots=True)
class WeekWindow:
    id: str
    season_id: str
    number: int
    phase: Phase
    iso_week: str
    start_utc: datetime
    end_utc: datetime
    cutoff_utc: datetime


@dataclass(frozen=True, slots=True)
class Franchise:
    id: str
    league_id: str
    code: str
    focus_team: str
    display_name: str
    short_name: str
    color_hex: str
    ink_hex: str


@dataclass(frozen=True, slots=True)
class Player:
    id: str
    league_id: str
    kind: PlayerKind
    alias: str
    number: int
    position: str | None
    token: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Enrollment:
    id: str
    season_id: str
    player_id: str
    decision: str
    decided_at: datetime
    effective_at: datetime


@dataclass(frozen=True, slots=True)
class RosterEntry:
    id: str
    season_id: str
    franchise_id: str
    player_id: str
    position: str
    from_week: int
    through_week: int | None
    membership_sha: str | None


@dataclass(frozen=True, slots=True)
class GateContext:
    league: League
    policy: object
    settings: object = field(repr=False)


@dataclass(frozen=True, slots=True)
class FeedReceipt:
    id: str
    week_id: str
    revision: int
    code: FeedCode
    status: CoverageStatus
    covered_through_utc: datetime | None
    rows_read: int
    source_digest_sha: str
    focus_refs_sha: str
    issue: str | None


@dataclass(frozen=True, slots=True)
class Attribute:
    code: AttributeCode
    measure: MeasureCode
    status: AttributeStatus
    rating: Decimal | None
    raw: Fraction | None
    sample: Fraction | None
    prior: Decimal | None
    weight: Fraction
    reason: str | None


@dataclass(frozen=True, slots=True)
class MeasureReceipt:
    subject_id: str
    code: MeasureCode
    numerator: Fraction | None
    denominator: Fraction | None
    unit: str
    numerator_label: str
    denominator_label: str
    raw: Fraction | None
    sample: Fraction | None
    refs: tuple[str, ...]
    source_digest_sha: str
    reason: str | None


@dataclass(frozen=True, slots=True)
class Reconciliation:
    franchise_id: str
    checks: tuple[Mapping[str, object], ...]
    inputs_sha: str

    @property
    def sha(self):
        return content_sha256({"checks": self.checks, "inputs_sha": self.inputs_sha})

    @property
    def failures(self):
        return tuple(r["id"] for r in self.checks if not r["passed"])


@dataclass(frozen=True, slots=True)
class FranchiseRating:
    franchise_id: str
    status: RatingStatus
    overall: Decimal | None
    offense: Decimal | None
    defense: Decimal | None
    attributes: tuple[Attribute, ...]
    reasons: tuple[str, ...]
    reconciliation_sha: str
    canonical_status: str


@dataclass(frozen=True, slots=True)
class PlayerRating:
    player_id: str
    franchise_id: str
    status: PlayerStatus
    overall: Decimal | None
    attributes: tuple[Attribute, ...]
    reasons: tuple[str, ...]
    eligible_shifts: int | None = None
    sample: Fraction | None = None


@dataclass(frozen=True, slots=True)
class PositionFit:
    player_id: str
    position: str
    fit: Decimal


@dataclass(frozen=True, slots=True)
class RatingRunResult:
    id: str
    week_id: str
    revision: int
    inputs_sha: str
    outcome: str
    franchises: tuple[FranchiseRating, ...]
    players: tuple[PlayerRating, ...]
    fits: tuple[PositionFit, ...]
    feeds: tuple[FeedReceipt, ...]
    measures: tuple[MeasureReceipt, ...]
    proofs: tuple[Reconciliation, ...]
    reason: str | None = None
    supersedes: str | None = None


@dataclass(frozen=True, slots=True)
class Participant:
    player_id: str
    franchise_id: str
    assignments: tuple[tuple[str, int], ...]
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WeekEvidence:
    week: WeekWindow
    franchises: tuple[Franchise, ...]
    feeds: tuple[FeedReceipt, ...]
    inputs_sha: str
    context: GateContext
    grading: object
    structural_reason: str | None = None
    shifts: tuple = ()
    jobs: tuple = ()
    goals: tuple = ()
    units: tuple = ()
    defects: tuple = ()
    persons: tuple[Participant, ...] | None = field(default=None, repr=False)
