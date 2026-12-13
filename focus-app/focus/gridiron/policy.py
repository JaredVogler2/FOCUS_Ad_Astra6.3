"""Gridiron's immutable view of the host's policy bundle (X-POL-V01).

The host supplies value records. No host loader, environment, file or database
is consulted here. Structural errors reject the bundle at the boundary. Call
gridiron_policy_errors before freezing a run to obtain semantic diagnostics.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import Protocol

from focus.gridiron.identity import avatar_jersey


class PolicyValue(Protocol):
    value: object
    unit: str
    authority: str


def _require(ok):
    if not ok:
        raise ValueError("GRIDIRON_POLICY_INVALID")


def _flag(value):
    _require(type(value) is bool)
    return value


def _integer(value):
    _require(type(value) is int)
    return value


def _text(value):
    _require(type(value) is str and value.strip())
    return value


def _decimal(value):
    _require(re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", _text(value)))
    return Decimal(value)


def _sequence(convert):
    def sequence(value):
        _require(isinstance(value, (tuple, list)))
        return tuple(convert(item) for item in value)

    return sequence


def _map(convert):
    def mapping(value):
        _require(isinstance(value, Mapping))
        return MappingProxyType({_text(key): convert(item) for key, item in value.items()})

    return mapping


def _probability(value):
    return _map(_integer)(value) if isinstance(value, Mapping) else _integer(value)


def _interval(value):
    pair = _sequence(_integer)(value)
    _require(len(pair) == 2)
    return pair


def _ranges(value):
    return _map(_interval)(value) if isinstance(value, Mapping) else _interval(value)


def _tickets(value):
    _require(isinstance(value, Mapping))
    return MappingProxyType(
        {
            _text(key): _text(row) if key == "kick_returner" else _map(_integer)(row)
            for key, row in value.items()
        }
    )


def _read(row, unit, convert):
    _require(row.unit == unit and _text(row.authority))
    return convert(row.value)


def _has_avatar(position, slot):
    """An allowed formation must have a distinct fallback jersey for each slot."""
    try:
        avatar_jersey(position, slot)
    except ValueError:
        return False
    return True


@dataclass(frozen=True, slots=True)
class GridironPolicy:
    """Decimal quantities stay exact. Nested maps and sequences are read-only."""

    enabled: bool
    player_cards_enabled: bool
    player_cards_fixture_synthetic_enabled: bool
    player_cards_opt_in_required: bool
    player_cards_visibility: str
    individual_leaderboard_enabled: bool
    week_basis: str
    week_close: str
    neutral_week_rule: str
    unknown_feed_rule: str
    reconciliation: str
    seed_derivation: str
    forbidden_terms: tuple[str, ...]
    labor_efficiency_measures: bool
    criticality_weighting: bool
    contrast_min_text: Decimal
    contrast_min_graphics: Decimal
    ratings_algorithm_version: str
    ratings_initial: Decimal
    ratings_weekly_cap: Decimal
    ratings_prior_weight: Mapping[str, Decimal]
    ratings_rounding: str
    attributes_weights_overall: Mapping[str, Decimal]
    units_offense: Mapping[str, Decimal]
    units_defense: Mapping[str, Decimal]
    attributes_unavailable: Mapping[str, str]
    player_attributes: tuple[str, ...]
    player_weights_overall: Mapping[str, Decimal]
    player_prior_weight: Decimal
    player_min_shifts: int
    player_min_minutes: int
    positions_fit_weights: Mapping[str, Mapping[str, Decimal]]
    lineup_formation: Mapping[str, Mapping[str, int]]
    lineup_allow_two_way: str
    lineup_min_ready_players: int
    identity_token: str
    privacy_alias_source: str
    season_regular_weeks: int
    season_playoff_franchises: int
    season_rating_carryover: str
    week_evidence_lag_hours: int
    revision_lookback_days: int
    worker_lease_seconds: int
    worker_max_attempts: int
    sim_engine_version: str
    sim_prng: str
    sim_max_plays: int
    sim_overtime_rounds: int
    sim_regular_season_ties: bool
    sim_adv_clamp_tenths: int
    sim_probabilities: Mapping[str, int | Mapping[str, int]]
    sim_run_yards: Mapping[str, int]
    sim_ranges: Mapping[str, tuple[int, int] | Mapping[str, tuple[int, int]]]
    sim_decisions: Mapping[str, int]
    sim_spots: Mapping[str, int]
    sim_two_point_margins: tuple[int, ...]
    sim_attribution_tickets: Mapping[str, str | Mapping[str, int]]
    awards_mvp_points_weights: Mapping[str, Decimal]
    retention_player_evidence_days: int
    retention_replay_days: int
    live_confirmed: bool
    player_cards_confirmed: bool
    individual_leaderboard_confirmed: bool
    policy_id: str | None = None

    @classmethod
    def from_policy(cls, policy) -> GridironPolicy:
        if policy.purpose != "GRIDIRON":
            raise ValueError("GRIDIRON_POLICY_REQUIRED")
        return replace(cls.from_values(policy.values), policy_id="GPO-" + policy.content_sha)

    @classmethod
    def from_values(cls, values: Mapping[str, PolicyValue]) -> GridironPolicy:
        try:
            _require(isinstance(values, Mapping) and len(values) == 60)
            return cls(
                enabled=_read(values["gridiron.enabled"], "flag", _flag),
                player_cards_enabled=_read(values["gridiron.player_cards.enabled"], "flag", _flag),
                player_cards_fixture_synthetic_enabled=_read(
                    values["gridiron.player_cards.fixture_synthetic_enabled"], "flag", _flag
                ),
                player_cards_opt_in_required=_read(
                    values["gridiron.player_cards.opt_in_required"], "flag", _flag
                ),
                player_cards_visibility=_read(
                    values["gridiron.player_cards.visibility"], "enum", _text
                ),
                individual_leaderboard_enabled=_read(
                    values["gridiron.individual_leaderboard.enabled"], "flag", _flag
                ),
                week_basis=_read(values["gridiron.week_basis"], "enum", _text),
                week_close=_read(values["gridiron.week_close"], "enum", _text),
                neutral_week_rule=_read(values["gridiron.neutral_week_rule"], "enum", _text),
                unknown_feed_rule=_read(values["gridiron.unknown_feed_rule"], "enum", _text),
                reconciliation=_read(values["gridiron.reconciliation"], "enum", _text),
                seed_derivation=_read(values["gridiron.seed_derivation"], "enum", _text),
                forbidden_terms=_read(values["gridiron.forbidden_terms"], "list", _sequence(_text)),
                labor_efficiency_measures=_read(
                    values["gridiron.labor_efficiency_measures"], "flag", _flag
                ),
                criticality_weighting=_read(values["gridiron.criticality_weighting"], "flag", _flag),
                contrast_min_text=_read(values["gridiron.contrast_min_text"], "ratio", _decimal),
                contrast_min_graphics=_read(
                    values["gridiron.contrast_min_graphics"], "ratio", _decimal
                ),
                ratings_algorithm_version=_read(
                    values["gridiron.ratings.algorithm_version"], "enum", _text
                ),
                ratings_initial=_read(values["gridiron.ratings.initial"], "rating", _decimal),
                ratings_weekly_cap=_read(
                    values["gridiron.ratings.weekly_cap"], "rating points", _decimal
                ),
                ratings_prior_weight=_read(
                    values["gridiron.ratings.prior_weight"], "map", _map(_decimal)
                ),
                ratings_rounding=_read(values["gridiron.ratings.rounding"], "enum", _text),
                attributes_weights_overall=_read(
                    values["gridiron.attributes.weights.overall"], "map", _map(_decimal)
                ),
                units_offense=_read(values["gridiron.units.offense"], "map", _map(_decimal)),
                units_defense=_read(values["gridiron.units.defense"], "map", _map(_decimal)),
                attributes_unavailable=_read(
                    values["gridiron.attributes.unavailable"], "map", _map(_text)
                ),
                player_attributes=_read(values["gridiron.player.attributes"], "list", _sequence(_text)),
                player_weights_overall=_read(
                    values["gridiron.player.weights.overall"], "map", _map(_decimal)
                ),
                player_prior_weight=_read(values["gridiron.player.prior_weight"], "spm", _decimal),
                player_min_shifts=_read(values["gridiron.player.min_shifts"], "shifts", _integer),
                player_min_minutes=_read(values["gridiron.player.min_minutes"], "spm", _integer),
                positions_fit_weights=_read(
                    values["gridiron.positions.fit_weights"], "map", _map(_map(_decimal))
                ),
                lineup_formation=_read(
                    values["gridiron.lineup.formation"], "map", _map(_map(_integer))
                ),
                lineup_allow_two_way=_read(values["gridiron.lineup.allow_two_way"], "enum", _text),
                lineup_min_ready_players=_read(
                    values["gridiron.lineup.min_ready_players"], "players", _integer
                ),
                identity_token=_read(values["gridiron.identity.token"], "enum", _text),
                privacy_alias_source=_read(values["gridiron.privacy.alias_source"], "enum", _text),
                season_regular_weeks=_read(values["gridiron.season.regular_weeks"], "weeks", _integer),
                season_playoff_franchises=_read(
                    values["gridiron.season.playoff_franchises"], "franchises", _integer
                ),
                season_rating_carryover=_read(
                    values["gridiron.season.rating_carryover"], "enum", _text
                ),
                week_evidence_lag_hours=_read(
                    values["gridiron.week.evidence_lag_hours"], "hours", _integer
                ),
                revision_lookback_days=_read(
                    values["gridiron.revision.lookback_days"], "days", _integer
                ),
                worker_lease_seconds=_read(
                    values["gridiron.worker.lease_seconds"], "seconds", _integer
                ),
                worker_max_attempts=_read(values["gridiron.worker.max_attempts"], "attempts", _integer),
                sim_engine_version=_read(values["gridiron.sim.engine_version"], "enum", _text),
                sim_prng=_read(values["gridiron.sim.prng"], "enum", _text),
                sim_max_plays=_read(values["gridiron.sim.max_plays"], "plays", _integer),
                sim_overtime_rounds=_read(values["gridiron.sim.overtime_rounds"], "rounds", _integer),
                sim_regular_season_ties=_read(
                    values["gridiron.sim.regular_season_ties"], "flag", _flag
                ),
                sim_adv_clamp_tenths=_read(
                    values["gridiron.sim.adv_clamp_tenths"], "tenths of a rating point", _integer
                ),
                sim_probabilities=_read(
                    values["gridiron.sim.probabilities"], "map", _map(_probability)
                ),
                sim_run_yards=_read(values["gridiron.sim.run_yards"], "map", _map(_integer)),
                sim_ranges=_read(values["gridiron.sim.ranges"], "map", _map(_ranges)),
                sim_decisions=_read(values["gridiron.sim.decisions"], "map", _map(_integer)),
                sim_spots=_read(values["gridiron.sim.spots"], "map", _map(_integer)),
                sim_two_point_margins=_read(
                    values["gridiron.sim.two_point_margins"], "list", _sequence(_integer)
                ),
                sim_attribution_tickets=_read(
                    values["gridiron.sim.attribution_tickets"], "map", _tickets
                ),
                awards_mvp_points_weights=_read(
                    values["gridiron.awards.mvp_points_weights"], "map", _map(_decimal)
                ),
                retention_player_evidence_days=_read(
                    values["gridiron.retention.player_evidence_days"], "days", _integer
                ),
                retention_replay_days=_read(values["gridiron.retention.replay_days"], "days", _integer),
                live_confirmed=values["gridiron.enabled"].authority == "owner_decision",
                player_cards_confirmed=values["gridiron.player_cards.enabled"].authority
                == "owner_decision",
                individual_leaderboard_confirmed=values[
                    "gridiron.individual_leaderboard.enabled"
                ].authority
                == "owner_decision",
            )
        except (KeyError, AttributeError, TypeError):
            raise ValueError("GRIDIRON_POLICY_INVALID") from None


def _weight_ok(vector, active):
    # A Fraction conversion avoids Decimal-context rounding during the sum.
    return (
        isinstance(vector, Mapping)
        and active <= vector.keys()
        and all(
            type(weight) is Decimal
            and weight.is_finite()
            and weight >= 0
            and (code in active or weight == 0)
            for code, weight in vector.items()
        )
        and sum(Fraction(vector[code]) for code in active) == 1
    )


def _probabilities_ok(values):
    fixed = {
        "explosive",
        "pat",
        "fumble",
        "touchback",
        "pass_long",
        "pass_short",
        "pass_trailing",
        "pass_protect_lead",
    }
    scaled = {"sack", "interception", "completion", "field_goal", "two_point"}
    if values.keys() != fixed | scaled:
        return False

    def parts_per_million(x):
        return type(x) is int and 0 <= x <= 1_000_000

    if not all(parts_per_million(values[k]) for k in fixed):
        return False
    for key in scaled:
        terms = values[key]
        # Slopes are signed and the pivot is a yard line. Only the probability
        # terms are bounded probabilities (e.g., the sack slope is negative).
        required = {"min", "max", "base", "per_tenth"}
        if key == "field_goal":
            required.update(("per_yard", "pivot_yard"))
        if (
            not isinstance(terms, Mapping)
            or terms.keys() != required
            or any(type(n) is not int for n in terms.values())
            or not all(parts_per_million(terms[k]) for k in ("min", "max", "base"))
            or terms["min"] > terms["max"]
        ):
            return False
    return True


def _ranges_ok(ranges, run):
    keys = {
        "completion_yards",
        "explosive_bonus_yards",
        "sack_loss_yards",
        "interception_return_yards",
        "punt_yards",
        "kickoff_return_spot",
    }
    ticks = ranges.get("tick_seconds")
    if (
        ranges.keys() != keys | {"tick_seconds"}
        or not isinstance(ticks, Mapping)
        or ticks.keys()
        != {"run_complete_sack", "incomplete", "interception", "punt_field_goal", "kickoff_return"}
        or run.keys() != {"mean_milli", "per_tenth_milli", "sigma_milli", "min", "max"}
        or any(type(n) is not int for n in run.values())
        or run["sigma_milli"] < 0
    ):
        return False
    return all(
        isinstance(pair, tuple)
        and len(pair) == 2
        and all(type(n) is int for n in pair)
        and pair[0] <= pair[1]
        for pair in ((run["min"], run["max"]), *ticks.values(), *(ranges[k] for k in keys))
    )


def _errors(p):
    issues = []

    def check(valid, name):
        if not valid:
            issues.append(name)

    def integer(n, minimum, maximum=None):
        return type(n) is int and minimum <= n and (maximum is None or n <= maximum)

    def nonnegative(number):
        return type(number) is Decimal and number.is_finite() and number >= 0

    # §6 and §7.5 define which measures a team or a player can consume.
    active = {"PLAYBOOK", "DRIVE", "DISCIPLINE", "BALL_SECURITY", "COMEBACK"}
    unavailable = {"SPEED": "DEC-32", "PLAYMAKING": "DEC-31", "TEAMWORK": "NO_PRODUCER"}
    player = {"PLAYBOOK", "DISCIPLINE", "COMEBACK"}
    check(p.attributes_unavailable == unavailable, "attributes_unavailable")
    check(
        p.attributes_weights_overall.keys() == active | unavailable.keys()
        and _weight_ok(p.attributes_weights_overall, active),
        "attributes_weights_overall",
    )
    for name, vector in (("units_offense", p.units_offense), ("units_defense", p.units_defense)):
        check(
            vector.keys() <= active | unavailable.keys() and _weight_ok(vector, active & vector.keys()),
            name,
        )
    check(
        set(p.player_attributes) == player and len(p.player_attributes) == len(player),
        "player_attributes",
    )
    check(
        p.player_weights_overall.keys() == player and _weight_ok(p.player_weights_overall, player),
        "player_weights_overall",
    )
    check(
        p.ratings_prior_weight.keys() == active
        and all(nonnegative(k) for k in p.ratings_prior_weight.values()),
        "ratings_prior_weight",
    )
    check(nonnegative(p.player_prior_weight), "player_prior_weight")
    check(nonnegative(p.ratings_initial) and p.ratings_initial <= 100, "ratings_initial")
    check(nonnegative(p.ratings_weekly_cap), "ratings_weekly_cap")
    check(p.ratings_rounding == "HALF_UP_0.1", "ratings_rounding")
    check(integer(p.player_min_shifts, 1), "player_min_shifts")
    check(integer(p.player_min_minutes, 1), "player_min_minutes")
    check(not p.labor_efficiency_measures, "labor_efficiency_measures")
    check(not p.criticality_weighting, "criticality_weighting")
    check(p.player_cards_opt_in_required is True, "player_cards_opt_in_required")
    check(p.player_cards_visibility == "SELF_AND_OWN_TEAM_LEADS", "player_cards_visibility")
    check(not p.player_cards_enabled or p.player_cards_confirmed, "player_cards_enabled")
    check(
        not p.individual_leaderboard_enabled or p.individual_leaderboard_confirmed,
        "individual_leaderboard_enabled",
    )
    check(p.identity_token == "HMAC_SHA256_SCOPE_PERSON", "identity_token")
    check(p.privacy_alias_source == "GENERATED_CALL_SIGN", "privacy_alias_source")
    check(p.reconciliation == "FAIL_CLOSED", "reconciliation")
    check(p.neutral_week_rule == "NO_PLANNED_WORK_IS_NEUTRAL", "neutral_week_rule")
    check(p.unknown_feed_rule == "MISSING_OR_UNCERTIFIED_FEED_MAKES_CARD_UNKNOWN", "unknown_feed_rule")
    check(p.week_basis == "ISO_WEEK_OF_SHIFT_START_DATE", "week_basis")
    check(p.week_close == "AFTER_LAST_CREDIT_DEADLINE_AND_EVALUATE", "week_close")
    check(p.season_rating_carryover == "RESET_TO_INITIAL", "season_rating_carryover")
    sides = {
        "OFFENSE": {"QB", "RB", "WR", "TE", "OL"},
        "DEFENSE": {"DL", "LB", "DB"},
        "SPECIAL": {"K", "P"},
    }
    positions = set().union(*sides.values())
    check(
        p.lineup_formation.keys() == sides.keys()
        and all(
            slots.keys() == sides[side]
            and all(_has_avatar(pos, n) for pos, n in slots.items())
            and sum(slots.values()) == (2 if side == "SPECIAL" else 11)
            for side, slots in p.lineup_formation.items()
        ),
        "lineup_formation",
    )
    check(
        p.positions_fit_weights.keys() == positions
        and all(
            vector.keys() == player and _weight_ok(vector, player)
            for vector in p.positions_fit_weights.values()
        ),
        "positions_fit_weights",
    )
    check(integer(p.lineup_min_ready_players, 11, 24), "lineup_min_ready_players")
    check(p.lineup_allow_two_way == "WHEN_SHORT", "lineup_allow_two_way")
    check(integer(p.week_evidence_lag_hours, 9), "week_evidence_lag_hours")
    check(integer(p.season_regular_weeks, 1, 52), "season_regular_weeks")
    check(
        type(p.season_playoff_franchises) is int and p.season_playoff_franchises in (0, 2, 4),
        "season_playoff_franchises",
    )
    check(integer(p.revision_lookback_days, 0), "revision_lookback_days")
    check(integer(p.worker_max_attempts, 1, 3), "worker_max_attempts")
    check(integer(p.worker_lease_seconds, 1), "worker_lease_seconds")
    check(integer(p.sim_max_plays, 200), "sim_max_plays")
    check(_probabilities_ok(p.sim_probabilities), "sim_probabilities")
    check(_ranges_ok(p.sim_ranges, p.sim_run_yards), "sim_ranges")
    check(integer(p.retention_player_evidence_days, 30), "retention_player_evidence_days")
    check(integer(p.retention_replay_days, 90), "retention_replay_days")
    return issues


def gridiron_policy_errors(policy: GridironPolicy) -> list[str]:
    """A nonempty result requires GRIDIRON_POLICY_INVALID before rating (§15)."""
    if not isinstance(policy, GridironPolicy):
        return ["GRIDIRON_POLICY_INVALID"]
    try:
        return _errors(policy)
    except (AttributeError, KeyError, TypeError, ValueError):
        # Forged typed input can bypass from_values (for example via replace).
        return ["GRIDIRON_POLICY_INVALID"]
