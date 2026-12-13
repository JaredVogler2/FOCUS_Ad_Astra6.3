"""Immutable fixture and replay records. Player references are opaque league ids."""

from dataclasses import dataclass
from fractions import Fraction

from focus.gridiron.contracts import Phase
from focus.gridiron.roster import LineupSlot


@dataclass(frozen=True, slots=True)
class FixtureSpec:
    id: str
    season_id: str
    week_id: str
    week_number: int
    slot: int
    phase: Phase
    home_franchise_id: str
    away_franchise_id: str
    home_seed: int | None = None
    away_seed: int | None = None


@dataclass(frozen=True, slots=True)
class TeamStrength:
    offense: Fraction
    defense: Fraction
    mu_off: Fraction
    mu_def: Fraction


@dataclass(frozen=True, slots=True)
class Play:
    number: int
    quarter: int
    clock: int | None
    possession: str
    defense: str
    down: int | None
    distance: int | None
    yard_line: int
    end_yard_line: int
    play_type: str
    outcome: str
    yards: int
    first_down: bool
    points: int
    scoring_franchise: str | None
    home_after: int
    away_after: int
    actor: str
    target: str | None
    defender: str | None
    rng_digest: str
    description: str
    play_sha: str


@dataclass(frozen=True, slots=True)
class BoxLine:
    player_id: str
    franchise_id: str
    stat_code: str
    stat_value: int
    display_order: int


@dataclass(frozen=True, slots=True)
class GameLog:
    plays: tuple[Play, ...]
    box: tuple[BoxLine, ...]
    home_points: int
    away_points: int
    went_to_overtime: bool
    winner_franchise_id: str | None
    tiebreak_rule: str | None
    play_log_sha: str
    box_sha: str
    lineup_sha: str
    guard_reached: bool


@dataclass(frozen=True, slots=True)
class GameResult:
    id: str
    spec: FixtureSpec
    revision: int
    rating_run_id: str
    outcome: str
    engine_version: str
    supersedes: str | None = None
    seed: int | None = None
    home_points: int | None = None
    away_points: int | None = None
    went_to_overtime: bool | None = None
    winner_franchise_id: str | None = None
    tiebreak_rule: str | None = None
    play_count: int | None = None
    play_log_sha: str | None = None
    box_sha: str | None = None
    lineup_sha: str | None = None
    reason_code: str | None = None
    slots: tuple[LineupSlot, ...] = ()
    plays: tuple[Play, ...] = ()
    box: tuple[BoxLine, ...] = ()
    guard_reached: bool = False
