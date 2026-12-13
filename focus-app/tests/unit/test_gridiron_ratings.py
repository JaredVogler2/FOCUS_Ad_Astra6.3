"""Stage 24. Frozen game ratings, independent team measures and fixture-only players."""

import sys
from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.gridiron.contracts import (
    CoverageStatus,
    FeedCode,
    FeedReceipt,
    Franchise,
    GateContext,
    League,
    LeagueMode,
    MeasureReceipt,
    Reconciliation,
)
from focus.gridiron.identity import gridiron_id
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import (
    ATTRIBUTES,
    compose,
    latest_priors,
    position_fits,
    rate_franchise,
    rate_players,
    rate_week,
    update_rating,
    validate_composition,
)
from focus.policy import load_policy_set

TEAM = gridiron_id("GFR", "fixture", "RIV")
PLAYER = gridiron_id("GPL", "fixture", "synthetic", "17")


@pytest.fixture(scope="module")
def policy():
    return GridironPolicy.from_policy(load_policy_set(load_settings({})).gridiron)


@pytest.fixture(scope="module")
def context(policy):
    return GateContext(
        League("league", "fixture", "TEST", "Test", LeagueMode.FIXTURE, "UTC"),
        policy,
        load_settings({"FOCUS_GRIDIRON_ENABLED": "true"}),
    )


def receipts(subject=TEAM):
    rows = (
        (26100, 30000, Fraction(87, 100)),
        (27900, 30000, Fraction(93, 100)),
        (900, 30000, Fraction(97, 100)),
        (3, 120, Fraction(975, 1000)),
        (1200, 1500, Fraction(8, 10)),
    )
    return tuple(
        MeasureReceipt(
            subject,
            a.measure,
            Fraction(num),
            Fraction(den),
            a.unit,
            "amount",
            "sample",
            raw,
            Fraction(den),
            (),
            content_sha256((a.code, num, den)),
            None,
        )
        for a, (num, den, raw) in zip(ATTRIBUTES[:5], rows, strict=True)
    )


def priors():
    return {
        TEAM: {
            a.code: Decimal(n)
            for a, n in zip(ATTRIBUTES[:5], ("84.0", "90.0", "95.0", "96.0", "78.0"), strict=True)
        }
    }


def riveters(policy):
    return rate_franchise(TEAM, receipts(), "demonstration", (), priors(), policy)


def test_worked_example_riveters(policy):
    with localcontext() as ctx:
        ctx.prec = 2
        team = riveters(policy)
        assert [str(a.rating) for a in team.attributes[:5]] == ["86.8", "92.8", "96.9", "97.1", "79.4"]
        assert tuple(map(str, (team.overall, team.offense, team.defense))) == ("91.1", "87.8", "97.0")
        assert team.status == "READY" and validate_composition(team, policy)
        # R12a-10. All five reach the weekly cap in the season opener.
        initial = rate_franchise(TEAM, receipts(), "official", (), {}, policy)
        assert all(a.rating == Decimal("75.0") for a in initial.attributes[:5])
        assert initial.overall == initial.offense == initial.defense == Decimal("75.0")


def test_receipts_reproduce_attributes_without_float_arithmetic(policy):
    team = riveters(policy)
    for a, row in zip(team.attributes[:5], receipts(), strict=True):
        assert a.measure == row.code and a.raw == row.raw and a.sample == row.sample
        assert a.rating == update_rating(
            row.raw, row.sample, policy.ratings_prior_weight[a.code], a.prior, policy.ratings_weekly_cap
        )
    assert not validate_composition(replace(team, defense=Decimal("96.9")), policy)
    assert update_rating(Fraction(1401, 2000), 1, 0, 70, 5) == Decimal("70.1")
    assert update_rating(Fraction(0), 100000, 1, 80, 5) == Decimal("75.0")
    assert compose({"a": 80, "b": 81}, {"a": Fraction(19, 20), "b": Fraction(1, 20)}) == Decimal("80.1")
    with pytest.raises(TypeError, match="EXACT_INPUT_REQUIRED"):
        update_rating(0.5, 1, 2, 70, 5)
    with pytest.raises(ValueError, match="GRIDIRON_POLICY_INVALID"):
        compose({"a": 70}, {"a": Fraction(9, 10)})


def test_unavailable_attributes_weight_zero(policy):
    team = riveters(policy)
    assert len(team.attributes) == len(ATTRIBUTES) == 8
    inactive = team.attributes[5:]
    assert all(
        a.status == "UNAVAILABLE" and a.weight == 0 and a.raw is a.rating is a.prior is None
        for a in inactive
    )
    assert [a.reason for a in inactive] == [
        "UNAVAILABLE_DEC_32",
        "UNAVAILABLE_DEC_31",
        "UNAVAILABLE_NO_PRODUCER",
    ]
    invalid = replace(
        policy,
        attributes_weights_overall={**policy.attributes_weights_overall, "SPEED": Decimal("0.1")},
    )
    with pytest.raises(ValueError, match="GRIDIRON_POLICY_INVALID"):
        riveters(invalid)


def test_neutral_week_carries_forward(policy):
    head = riveters(policy)
    row = rate_franchise(TEAM, (), "neutral", ("NO_PLAN",), {TEAM: head}, policy)
    assert row.status == "NEUTRAL" and row.reasons == ("NO_PLANNED_WORK",)
    assert validate_composition(row, policy)
    assert (row.overall, row.offense, row.defense) == (head.overall, head.offense, head.defense)
    assert [a.rating for a in row.attributes] == [a.rating for a in head.attributes]
    assert all(a.raw is None and a.prior == a.rating for a in row.attributes)
    measurements = receipts()
    missing = replace(
        measurements[4],
        sample=Fraction(0),
        denominator=Fraction(0),
        numerator=Fraction(0),
        raw=None,
        reason="NO_SAMPLE",
    )
    specific = rate_franchise(TEAM, (*measurements[:4], missing), "official", (), {TEAM: head}, policy)
    assert specific.status == "READY"
    a = specific.attributes[4]
    assert a.status == "NEUTRAL" and a.reason == "NO_SAMPLE" and a.rating == head.attributes[4].rating


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        ("unknown", "SHIFTS_NOT_SCORED: 1 of 14"),
        ("neutral", "DEFECT_FEED_BEHIND"),
        ("official", "UNIT_OUTCOME_MISSING"),
        ("demonstration", "UNIT_OUTCOME_OPEN"),
        ("official", "GRADING_POLICY_MISMATCH"),
        ("official", "RECONCILIATION_FAILED:R6"),
    ],
)
def test_unknown_card_never_carries_previous_rating(policy, state, reason):
    team = rate_franchise(TEAM, receipts(), state, (reason,), priors(), policy)
    assert team.status == "UNKNOWN" and team.reasons == (reason,)
    assert team.overall is team.offense is team.defense is None
    assert validate_composition(team, policy)
    assert all(a.raw is a.rating is None for a in team.attributes)
    assert all(a.prior == priors()[TEAM][a.code] for a in team.attributes[:5])


def test_unknown_week_is_never_a_prior(policy):
    last = riveters(policy)
    withheld = rate_franchise(TEAM, (), "unknown", ("MIXED_POLICY",), {}, policy)
    obsolete = rate_franchise(TEAM, receipts(), "official", (), {}, policy)
    history = [SimpleNamespace(outcome="FROZEN", franchises=(r,)) for r in (obsolete, last, withheld)]
    result = rate_franchise(TEAM, receipts(), "official", (), latest_priors(history), policy)
    assert [a.prior for a in result.attributes] == [a.rating for a in last.attributes]
    bound = {TEAM: {a.code: a.prior for a in result.attributes[:5]}}
    assert result == rate_franchise(TEAM, receipts(), "official", (), bound, policy)
    with pytest.raises(ValueError, match="INVALID_FRANCHISE_PRIOR"):
        rate_franchise(TEAM, receipts(), "official", (), {TEAM: withheld}, policy)


def _player(n=120, shifts=3, *, player_id=PLAYER, reasons=()):
    rows = receipts(player_id)
    data = tuple(
        replace(
            rows[i], sample=Fraction(n), denominator=Fraction(n), numerator=Fraction(amount), raw=raw
        )
        for i, amount, raw in ((0, n, Fraction(1)), (2, 0, Fraction(1)), (4, 0, Fraction(0)))
    )
    return player_id, data, shifts, reasons


def test_same_week_shrinkage_and_position_fits(context, policy):
    before = riveters(policy)
    (player,) = rate_players([_player()], before, policy, context=context)
    assert player.status == "READY" and player.sample == 120 and player.eligible_shifts == 3
    active = [a for a in player.attributes if a.status == "READY"]
    assert [str(a.prior) for a in active] == ["86.8", "96.9", "79.4"]
    assert [str(a.rating) for a in active] == ["89.0", "97.4", "74.4"]
    assert player.attributes[1].reason == "OFFPLAN_NOT_ATTRIBUTABLE"
    assert player.attributes[3].reason == "ROLE_ATTRIBUTION_UNVERIFIED"
    fits = {f.position: f.fit for f in position_fits(player, policy)}
    assert len(fits) == 10
    assert fits["QB"] == player.overall == Decimal("88.6")
    assert fits["K"] == Decimal("92.4") and fits["P"] == Decimal("93.2")
    assert before == riveters(policy) and player.overall != before.overall


@pytest.mark.parametrize("n,shifts", [(120, 2), (Fraction(11999, 100), 3)])
def test_player_minima_are_conjunctive(n, shifts, context, policy):
    (row,) = rate_players([_player(n, shifts)], riveters(policy), policy, context=context)
    assert row.status == "PROVISIONAL" and row.reasons == ("BELOW_MIN_SAMPLE",)
    assert row.overall is None and not position_fits(row, policy)
    assert all(a.rating is None for a in row.attributes)


def test_player_unknown_withheld_and_opt_out_omitted(context, policy):
    team = rate_franchise(TEAM, (), "unknown", ("MIXED_POLICY",), {}, policy)
    (player,) = rate_players([_player()], team, policy, context=context)
    assert player.status == "UNKNOWN" and not position_fits(player, policy)
    assert all(a.rating is None for a in player.attributes)
    for reason, status in (("TEAM_MEMBERSHIP_UNVERIFIED", "EXCLUDED"), ("INPUT_PURGED", "UNKNOWN")):
        (row,) = rate_players([(PLAYER, (), 0, (reason,))], riveters(policy), policy, context=context)
        assert row.status == status and not row.overall and not position_fits(row, policy)
    for reason in ("OPTED_OUT", "NOT_ENROLLED"):
        assert rate_players([_player(reasons=(reason,))], team, policy, context=context) == []
    with pytest.raises(ValueError, match="CANONICAL_VIEW_DRIFT"):
        rate_players([_player(player_id="unexpected identity")], team, policy, context=context)


def test_gate_precedes_access_to_player_inputs(context, policy):
    def blocked():
        raise AssertionError("accessed personal evidence")
        yield

    off = replace(context, settings=replace(context.settings, gridiron_enabled=False))
    for restricted in (
        off,
        *(
            replace(context, league=replace(context.league, mode=mode))
            for mode in (LeagueMode.LIVE_TEAM, LeagueMode.LIVE_PERSONAL)
        ),
    ):
        assert rate_players(blocked(), riveters(policy), policy, context=restricted) == []


def _week(context, revision=1):
    team = Franchise(
        TEAM, context.league.id, "RIV", "DEMO-RIV", "Riveters", "RIV", "#000000", "#FFFFFF"
    )
    week = gridiron_id("GWK", "season", 3)
    feeds = tuple(
        FeedReceipt(
            gridiron_id("GFD", week, revision, code, content_sha256(code)),
            week,
            revision,
            code,
            CoverageStatus.ROWS,
            None,
            1,
            content_sha256(code),
            content_sha256(()),
            None,
        )
        for code in FeedCode
    )
    return SimpleNamespace(
        week=SimpleNamespace(id=week),
        feeds=feeds,
        context=context,
        structural_reason=None,
        inputs_sha=content_sha256(sorted(f.source_digest_sha for f in feeds)),
        franchises=(team,),
    )


@pytest.mark.parametrize(
    "failure", ["GRIDIRON_POLICY_INVALID", "CANONICAL_VIEW_DRIFT", "FEED_UNREADABLE"]
)
def test_structural_break_rejects_run_without_franchise_rows(context, policy, failure):
    week = _week(context)
    if failure == "GRIDIRON_POLICY_INVALID":
        policy = replace(policy, player_min_shifts=0)
    elif failure == "FEED_UNREADABLE":
        week.feeds = (replace(week.feeds[0], status=CoverageStatus.FAILED), *week.feeds[1:])
    else:
        week.structural_reason = failure
    run = rate_week(week, {}, policy)
    assert run.outcome == "REJECTED" and run.reason == failure
    assert not any((run.franchises, run.players, run.fits, run.measures, run.proofs))


@pytest.fixture
def measured(monkeypatch, context):
    """Isolate transitions after the evidence layer. Its own tests cover view joins."""
    week = _week(context)
    week.players = (_player(),)
    week.failures = {}

    def inputs(week, team, policy):
        cols = receipts(team.id)
        if week.failures.get(team.id) == "R5":
            cols = (replace(cols[0], refs=(PLAYER,)), *cols[1:])
        return cols, "demonstration", ()

    def proof(week, team, rows, rating):
        checks = tuple(
            {"id": f"R{i}", "passed": week.failures.get(team.id) != f"R{i}"} for i in range(1, 7)
        )
        return Reconciliation(team.id, checks, content_sha256(rows))

    # Supply a deliberately faulty evidence adapter for the reconciliation cases.
    adapter = SimpleNamespace(
        franchise_inputs=inputs,
        reconcile=proof,
        player_inputs=lambda w, t, p: w.players if t.id == TEAM else (),
    )
    monkeypatch.setitem(sys.modules, "focus.gridiron.evidence", adapter)
    return week


def test_rating_run_idempotent(measured, policy):
    from focus.codec import decode_canonical

    initial = rate_week(measured, priors(), policy)
    assert initial.outcome == "FROZEN" and len(initial.proofs) == 1 and len(initial.feeds) == 6
    assert len(initial.measures) == 8 and len(initial.fits) == 10 and len(initial.players) == 1
    assert initial.franchises[0].reconciliation_sha == initial.proofs[0].sha
    data = canonical_bytes(initial)
    assert decode_canonical(data, type(initial)) == initial
    measured.feeds = measured.feeds[::-1]
    assert canonical_bytes(rate_week(measured, priors(), policy)) == data
    assert initial.id == gridiron_id("GRR", initial.week_id, 1, initial.inputs_sha)
    measured.feeds = _week(measured.context, 2).feeds
    corrected = rate_week(
        measured, priors(), policy, revision=2, supersedes=initial.id, reason="LATE_CORRECTION"
    )
    assert corrected.id != initial.id and corrected.franchises == initial.franchises
    assert corrected.supersedes == initial.id and corrected.reason == "LATE_CORRECTION"
    with pytest.raises(ValueError, match="INVALID_RATING_REVISION"):
        rate_week(measured, priors(), policy, revision=2)


def test_franchise_rating_ignores_players(measured, policy):
    first = rate_week(measured, priors(), policy)
    measured.players = (_player(n=6000),)
    second = rate_week(measured, priors(), policy)
    assert first.players[0].overall != second.players[0].overall
    assert first.franchises[0].overall != first.players[0].overall
    assert canonical_bytes(first.franchises) == canonical_bytes(second.franchises)


def test_cannot_change_bound_feeds_or_algorithm(measured, policy):
    unsupported = replace(policy, ratings_algorithm_version="unsupported")
    rejected = rate_week(measured, {}, unsupported)
    assert (rejected.outcome, rejected.reason) == ("REJECTED", "GRIDIRON_POLICY_INVALID")
    measured.inputs_sha = "0" * 64
    rejected = rate_week(measured, {}, policy)
    assert (rejected.outcome, rejected.reason) == ("REJECTED", "CANONICAL_VIEW_DRIFT")


@pytest.mark.parametrize("check", ["R1", "R2", "R3", "R4", "R5", "R6"])
def test_franchise_only_failure_withholds_player_priors(measured, policy, check):
    other = replace(
        measured.franchises[0], id=gridiron_id("GFR", "fixture", "TOR"), focus_team="DEMO-TOR"
    )
    measured.franchises += (other,)
    measured.failures[TEAM] = check
    run = rate_week(measured, priors(), policy)
    teams = {team.franchise_id: team for team in run.franchises}
    assert run.outcome == "FROZEN" and teams[other.id].status == "READY"
    assert teams[TEAM].status == "UNKNOWN" and teams[TEAM].reasons == (
        "RECONCILIATION_FAILED:" + check,
    )
    assert run.players[0].status == "UNKNOWN" and not run.fits
    assert PLAYER.encode() not in canonical_bytes([m for m in run.measures if m.subject_id == TEAM])
    assert PLAYER.encode() not in canonical_bytes(run.proofs)


def test_opted_out_and_unrostered_inputs_leave_no_evidence(measured, policy):
    for reason in ("OPTED_OUT", "NOT_ENROLLED"):
        measured.players = (_player(reasons=(reason,)),)
        run = rate_week(measured, priors(), policy)
        assert run.outcome == "FROZEN" and not run.players and not run.fits
        assert len(run.measures) == 5 and PLAYER.encode() not in canonical_bytes(run)
