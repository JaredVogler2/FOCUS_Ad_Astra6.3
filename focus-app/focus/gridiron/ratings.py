"""Deterministic weekly game ratings from frozen canonical measure receipts."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction

from focus.codec import content_sha256
from focus.gridiron.contracts import (
    Attribute,
    AttributeCode,
    AttributeStatus,
    CoverageStatus,
    FranchiseRating,
    GateContext,
    LeagueMode,
    MeasureCode,
    MeasureReceipt,
    PlayerRating,
    PlayerStatus,
    PositionFit,
    RatingRunResult,
    RatingStatus,
)
from focus.gridiron.identity import gridiron_id
from focus.gridiron.policy import GridironPolicy, gridiron_policy_errors
from focus.performance import score as canonical


@dataclass(frozen=True, slots=True)
class AttributeDefinition:
    code: AttributeCode
    measure: MeasureCode
    unit: str | None
    prior_key: str | None
    reason: str | None = None


ATTRIBUTES = (
    AttributeDefinition(AttributeCode.PLAYBOOK, MeasureCode.PLAN_ADHERENCE, "minutes", "PLAYBOOK"),
    AttributeDefinition(AttributeCode.DRIVE, MeasureCode.OUTPUT_ATTAINMENT, "minutes", "DRIVE"),
    AttributeDefinition(
        AttributeCode.DISCIPLINE, MeasureCode.SEQUENCE_DISCIPLINE, "minutes", "DISCIPLINE"
    ),
    AttributeDefinition(
        AttributeCode.BALL_SECURITY, MeasureCode.FIRST_PASS_QUALITY, "jobs", "BALL_SECURITY"
    ),
    AttributeDefinition(AttributeCode.COMEBACK, MeasureCode.GATE_RECOVERY, "minutes", "COMEBACK"),
    AttributeDefinition(
        AttributeCode.SPEED, MeasureCode.LABOR_EFFICIENCY, None, None, "UNAVAILABLE_DEC_32"
    ),
    AttributeDefinition(
        AttributeCode.PLAYMAKING, MeasureCode.FLOW_IMPACT, None, None, "UNAVAILABLE_DEC_31"
    ),
    AttributeDefinition(
        AttributeCode.TEAMWORK, MeasureCode.CREW_SUPPORT, None, None, "UNAVAILABLE_NO_PRODUCER"
    ),
)
_PLAYER_UNAVAILABLE = {
    AttributeCode.DRIVE: "OFFPLAN_NOT_ATTRIBUTABLE",
    AttributeCode.BALL_SECURITY: "ROLE_ATTRIBUTION_UNVERIFIED",
}
_NEUTRAL = {"NO_PLANNED_WORK", "NO_PLAN", "NO_OBLIGATION_PLAN", "ALL_EXCUSED"}


def algorithm_version(policy: GridironPolicy) -> str:
    """Bind persisted runs to the implemented update, availability and rounding rules."""
    if (
        policy.ratings_algorithm_version != "gridiron-ratings-1"
        or policy.ratings_rounding != "HALF_UP_0.1"
        or policy.labor_efficiency_measures
        or policy.criticality_weighting
        or policy.season_rating_carryover != "RESET_TO_INITIAL"
        or policy.unknown_feed_rule != "MISSING_OR_UNCERTIFIED_FEED_MAKES_CARD_UNKNOWN"
        or policy.neutral_week_rule != "NO_PLANNED_WORK_IS_NEUTRAL"
    ):
        raise ValueError("GRIDIRON_POLICY_INVALID")
    return policy.ratings_algorithm_version


def _exact(value) -> Fraction:
    if type(value) not in (int, Fraction, Decimal):
        raise TypeError("EXACT_INPUT_REQUIRED")
    return Fraction(value)


def update_rating(raw, n, k, prior, cap) -> Decimal:
    """Shrink a measured attribute toward its prior, bound movement, then round once."""
    raw, n, k, prior, cap = map(_exact, (raw, n, k, prior, cap))
    if not (0 <= raw <= 1 and n >= 0 and k >= 0 and cap >= 0 and 0 <= prior <= 100):
        raise ValueError("INVALID_RATING_INPUT")
    change = n * (100 * raw - prior) / (n + k) if n else Fraction(0)
    return canonical.round_half_up(prior + max(-cap, min(cap, change)), 1)


def compose(ratings: Mapping, weights: Mapping) -> Decimal:
    """Only already-rounded attribute ratings enter the composition."""
    values = {a: _exact(w) for a, w in weights.items()}
    if sum(values.values()) != 1 or any(w < 0 for w in values.values()):
        raise ValueError("GRIDIRON_POLICY_INVALID")
    total = Fraction(0)
    for code, weight in values.items():
        if not weight:
            continue
        value = _exact(ratings[code])
        if not 0 <= value <= 100:
            raise ValueError("INVALID_RATING_INPUT")
        total += weight * value
    return canonical.round_half_up(total, 1)


def latest_priors(heads: Iterable[RatingRunResult]) -> dict[str, FranchiseRating]:
    """Caller supplies earlier heads of one season, in week order. Ignore unusable rows."""
    priors = {}
    for head in heads:
        if head.outcome == "FROZEN":
            for row in head.franchises:
                if row.status in (RatingStatus.READY, RatingStatus.NEUTRAL):
                    priors[row.franchise_id] = row
    return priors


def _prior_values(franchise_id, priors, policy):
    previous = priors.get(franchise_id)
    if previous is None:
        return {a.code: policy.ratings_initial for a in ATTRIBUTES if not a.reason}
    if isinstance(previous, FranchiseRating):
        if previous.franchise_id != franchise_id or previous.status not in (
            RatingStatus.READY,
            RatingStatus.NEUTRAL,
        ):
            raise ValueError("INVALID_FRANCHISE_PRIOR")
        previous = {a.code: a.rating for a in previous.attributes}
    # During a correction these values come from the original run's bound priors.
    if not isinstance(previous, Mapping) or any(
        not isinstance(previous.get(code), Decimal) or not 0 <= previous[code] <= 100
        for code in policy.ratings_prior_weight
    ):
        raise ValueError("INVALID_FRANCHISE_PRIOR")
    return previous


def _index(subject, receipts, *, player=False):
    needed = {
        a.measure: a.unit
        for a in ATTRIBUTES
        if not a.reason and (not player or a.code not in _PLAYER_UNAVAILABLE)
    }
    index = {}
    for row in receipts:
        if (
            row.subject_id != subject
            or row.code in index
            or row.code not in needed
            or needed[row.code] != row.unit
        ):
            raise ValueError("CANONICAL_VIEW_DRIFT")
        index[row.code] = row
    return index, needed


def _missing(index, needed):
    if index.keys() != needed.keys():
        return "INPUT_UNKNOWN"
    for row in index.values():
        if row.reason and row.reason != "NO_SAMPLE":
            return row.reason
        if type(row.sample) not in (int, Fraction) or row.sample < 0:
            return "INPUT_UNKNOWN"
        if not row.sample:
            if row.raw is not None:
                return "INPUT_UNKNOWN"
        elif type(row.raw) not in (int, Fraction) or not 0 <= row.raw <= 1 or row.reason:
            return "INPUT_UNKNOWN"
    return None


def _attributes(index, priors, policy, *, player=False, neutral=False, withhold=None):
    weights = policy.player_weights_overall if player else policy.attributes_weights_overall
    for a in ATTRIBUTES:
        disabled = _PLAYER_UNAVAILABLE.get(a.code) if player else None
        if a.code in policy.attributes_unavailable:
            disabled = "UNAVAILABLE_" + policy.attributes_unavailable[a.code].replace("-", "_")
        if disabled:
            yield Attribute(
                a.code,
                a.measure,
                AttributeStatus.UNAVAILABLE,
                None,
                None,
                None,
                None,
                Fraction(0),
                disabled,
            )
            continue
        prior = priors.get(a.code)
        weight = Fraction(weights[a.code])
        if withhold:
            yield Attribute(
                a.code, a.measure, AttributeStatus.UNKNOWN, None, None, None, prior, weight, withhold
            )
            continue
        if neutral or index[a.measure].sample == 0:
            reason = "NO_PLANNED_WORK" if neutral else "NO_SAMPLE"
            yield Attribute(
                a.code,
                a.measure,
                AttributeStatus.NEUTRAL,
                prior,
                None,
                Fraction(0),
                prior,
                weight,
                reason,
            )
            continue
        row = index[a.measure]
        k = policy.player_prior_weight if player else policy.ratings_prior_weight[a.prior_key]
        value = update_rating(row.raw, row.sample, k, prior, policy.ratings_weekly_cap)
        yield Attribute(
            a.code, a.measure, AttributeStatus.READY, value, row.raw, row.sample, prior, weight, None
        )


def _compositions(attributes, policy):
    ratings = {a.code: a.rating for a in attributes}
    return tuple(
        compose(ratings, weights)
        for weights in (policy.attributes_weights_overall, policy.units_offense, policy.units_defense)
    )


def validate_composition(rating: FranchiseRating, policy: GridironPolicy) -> bool:
    """R4 verifies all three stored values, including the null rule."""
    actual = rating.overall, rating.offense, rating.defense
    if rating.status == RatingStatus.UNKNOWN:
        return actual == (None, None, None) and all(a.rating is None for a in rating.attributes)
    if rating.status not in (RatingStatus.READY, RatingStatus.NEUTRAL):
        return False
    try:
        return actual == _compositions(rating.attributes, policy)
    except (KeyError, TypeError, ValueError):
        return False


def rate_franchise(
    franchise_id: str,
    receipts: Iterable[MeasureReceipt],
    canonical_status: str,
    reasons,
    priors,
    policy: GridironPolicy,
) -> FranchiseRating:
    """Consume pooled team evidence only. Ratings are provisional until reconciliation."""
    if gridiron_policy_errors(policy):
        raise ValueError("GRIDIRON_POLICY_INVALID")
    algorithm_version(policy)
    if canonical_status not in ("neutral", "unknown", "official", "demonstration"):
        raise ValueError("CANONICAL_VIEW_DRIFT")
    previous = _prior_values(franchise_id, priors, policy)
    index, needed = _index(franchise_id, receipts)
    reasons = tuple(dict.fromkeys(reasons))
    blocked = tuple(
        r
        for r in reasons
        if r not in _NEUTRAL
        and r != "NO_REASON_ON_RECORD"
        and not r.startswith("CLAIMS_PENDING_REVIEW:")
    )
    if canonical_status == "unknown" or blocked:
        status = RatingStatus.UNKNOWN
        reasons = blocked or reasons or ("INPUT_UNKNOWN",)
    elif canonical_status == "neutral":
        status = RatingStatus.NEUTRAL
        reasons = ("NO_PLANNED_WORK",)
    elif reason := _missing(index, needed):
        status = RatingStatus.UNKNOWN
        reasons = (reason,)
    else:
        status = RatingStatus.READY
    withheld = status == RatingStatus.UNKNOWN
    attrs = tuple(
        _attributes(
            index,
            previous,
            policy,
            neutral=status == RatingStatus.NEUTRAL,
            withhold=reasons[0] if withheld else None,
        )
    )
    values = (None, None, None) if withheld else _compositions(attrs, policy)
    return FranchiseRating(franchise_id, status, *values, attrs, reasons, "", canonical_status)


def _cards_open(context: GateContext, policy: GridironPolicy) -> bool:
    # OD-19 is open. Do not read personal evidence in either live mode.
    if context.league.mode != LeagueMode.FIXTURE or context.policy != policy:
        return False
    from focus.gridiron.cards import player_card_gate

    return player_card_gate(context) is None


def _player(player_id, receipts, shifts, reasons, team, policy):
    if "TEAM_MEMBERSHIP_UNVERIFIED" in reasons:
        return PlayerRating(
            player_id,
            team.franchise_id,
            PlayerStatus.EXCLUDED,
            None,
            (),
            ("TEAM_MEMBERSHIP_UNVERIFIED",),
        )
    index, needed = _index(player_id, receipts, player=True)
    # P24-11. The same run's franchise attributes are the only player priors.
    priors = {a.code: a.rating for a in team.attributes}
    sample = None
    problem = reasons[0] if reasons else _missing(index, needed)
    if not problem:
        sample = index[MeasureCode.PLAN_ADHERENCE].sample
        if (
            type(shifts) is not int
            or shifts < 0
            or index[MeasureCode.SEQUENCE_DISCIPLINE].sample != sample
            or index[MeasureCode.GATE_RECOVERY].sample > sample
            or team.status == RatingStatus.UNKNOWN
            or any(priors.get(code) is None for code in policy.player_attributes)
        ):
            problem = "INPUT_UNKNOWN"
    if problem:
        status = PlayerStatus.UNKNOWN
        reasons = tuple(reasons) or (problem,)
    elif shifts < policy.player_min_shifts or sample < policy.player_min_minutes:
        status = PlayerStatus.PROVISIONAL
        reasons = ("BELOW_MIN_SAMPLE",)
    else:
        status = PlayerStatus.READY
    attrs = tuple(
        _attributes(index, priors, policy, player=True, withhold=reasons[0] if reasons else None)
    )
    value = (
        compose({a.code: a.rating for a in attrs}, policy.player_weights_overall)
        if status == PlayerStatus.READY
        else None
    )
    return PlayerRating(
        player_id, team.franchise_id, status, value, attrs, tuple(reasons), shifts, sample
    )


def rate_players(
    player_inputs, franchise_rating: FranchiseRating, policy: GridironPolicy, *, context: GateContext
) -> list[PlayerRating]:
    """Accept only filtered, enrolled game identifiers and their own measure receipts."""
    if not _cards_open(context, policy):
        return []
    if gridiron_policy_errors(policy):
        raise ValueError("GRIDIRON_POLICY_INVALID")
    algorithm_version(policy)
    players = {}
    for player_id, receipts, shifts, reasons in player_inputs:
        if "OPTED_OUT" in reasons or "NOT_ENROLLED" in reasons:
            continue
        if (
            not isinstance(player_id, str)
            or not re.fullmatch(r"GPL-[a-f0-9]{64}", player_id)
            or player_id in players
        ):
            raise ValueError("CANONICAL_VIEW_DRIFT")
        players[player_id] = _player(player_id, receipts, shifts, reasons, franchise_rating, policy)
    return [players[k] for k in sorted(players)]


def position_fits(player_rating: PlayerRating, policy: GridironPolicy) -> list[PositionFit]:
    if player_rating.status != PlayerStatus.READY:
        return []
    values = {a.code: a.rating for a in player_rating.attributes}
    return [
        PositionFit(
            player_rating.player_id, position, compose(values, policy.positions_fit_weights[position])
        )
        for position in sorted(policy.positions_fit_weights)
    ]


def _team(evidence, franchise, priors, policy):
    from focus.gridiron.evidence import franchise_inputs, reconcile

    receipts, status, reasons = franchise_inputs(evidence, franchise, policy)
    receipts = tuple(receipts)
    team = rate_franchise(franchise.id, receipts, status, reasons, priors, policy)
    proof = reconcile(evidence, franchise, receipts, team)
    if (
        proof.franchise_id != franchise.id
        or len(proof.checks) != 6
        or {entry["id"] for entry in proof.checks} != {"R1", "R2", "R3", "R4", "R5", "R6"}
        or any(type(entry["passed"]) is not bool for entry in proof.checks)
    ):
        raise ValueError("CANONICAL_VIEW_DRIFT")
    if "R5" in proof.failures:
        # Preserve the failed check, never the cross-subject material causing it.
        receipts = tuple(replace(r, refs=()) for r in receipts)
        proof = replace(
            proof,
            checks=tuple(
                {"id": "R5", "passed": False, "expected": False, "observed": True}
                if entry["id"] == "R5"
                else entry
                for entry in proof.checks
            ),
        )
    if proof.failures:
        failures = tuple("RECONCILIATION_FAILED:" + name for name in proof.failures)
        team = rate_franchise(franchise.id, receipts, status, (*reasons, *failures), priors, policy)
    return replace(team, reconciliation_sha=proof.sha), receipts, proof


def rate_week(
    evidence, priors, policy: GridironPolicy, *, revision=1, supersedes=None, reason=None
) -> RatingRunResult:
    """Freeze an already-due week. Supplied priors stay bound when a week is revised."""
    if type(revision) is not int or revision < 1 or (revision == 1) != (supersedes is None):
        raise ValueError("INVALID_RATING_REVISION")
    identity = gridiron_id("GRR", evidence.week.id, revision, evidence.inputs_sha)
    feeds = tuple(sorted(evidence.feeds, key=lambda x: x.code))

    def finish(outcome, why, teams=(), players=(), fits=(), measures=(), proofs=()):
        return RatingRunResult(
            identity,
            evidence.week.id,
            revision,
            evidence.inputs_sha,
            outcome,
            tuple(teams),
            tuple(players),
            tuple(fits),
            feeds,
            tuple(measures),
            tuple(proofs),
            why,
            supersedes,
        )

    if gridiron_policy_errors(policy):
        return finish("REJECTED", "GRIDIRON_POLICY_INVALID")
    try:
        algorithm_version(policy)
    except ValueError:
        return finish("REJECTED", "GRIDIRON_POLICY_INVALID")
    if evidence.structural_reason:
        return finish("REJECTED", evidence.structural_reason)
    if any(r.status == CoverageStatus.FAILED for r in feeds):
        return finish("REJECTED", "FEED_UNREADABLE")
    if (
        evidence.context.policy != policy
        or evidence.inputs_sha != content_sha256(sorted(r.source_digest_sha for r in feeds))
        or len({r.code for r in feeds}) != len(feeds)
        or any(r.week_id != evidence.week.id or r.revision != revision for r in feeds)
    ):
        return finish("REJECTED", "CANONICAL_VIEW_DRIFT")
    teams, proofs, players, fits, measures = [], [], [], [], []
    can_rate_people = _cards_open(evidence.context, policy)
    ids = set()
    try:
        for franchise in sorted(evidence.franchises, key=lambda f: f.id):
            if franchise.id in ids:
                raise ValueError("CANONICAL_VIEW_DRIFT")
            ids.add(franchise.id)
            team, receipts, proof = _team(evidence, franchise, priors, policy)
            teams.append(team)
            proofs.append(proof)
            measures.extend(receipts)
            if not can_rate_people:
                continue
            from focus.gridiron.evidence import player_inputs

            inputs = tuple(
                row
                for row in player_inputs(evidence, franchise, policy)
                if "OPTED_OUT" not in row[3] and "NOT_ENROLLED" not in row[3]
            )
            roster = rate_players(inputs, team, policy, context=evidence.context)
            visible = {p.player_id for p in roster if p.status != PlayerStatus.EXCLUDED}
            for player in roster:
                if player.player_id in ids:
                    raise ValueError("CANONICAL_VIEW_DRIFT")
                ids.add(player.player_id)
                players.append(player)
                fits.extend(position_fits(player, policy))
            for player_id, items, _, _ in inputs:
                if player_id in visible:
                    measures.extend(items)
    except ValueError as exc:
        if str(exc) not in ("CANONICAL_VIEW_DRIFT", "FEED_UNREADABLE", "GRIDIRON_POLICY_INVALID"):
            raise
        return finish("REJECTED", str(exc))
    measures.sort(key=lambda row: (row.subject_id, row.code))
    return finish("FROZEN", reason, teams, players, fits, measures, proofs)
