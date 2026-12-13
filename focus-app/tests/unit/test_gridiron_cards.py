"""Synthetic, read-only cards. Identity, enrollment and history stay caller-specific."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.gridiron.cards import (
    GAME_ONLY,
    CardCaller,
    CardReader,
    player_card,
    player_card_gate,
    team_card,
)
from focus.gridiron.contracts import (
    Attribute,
    AttributeCode,
    AttributeStatus,
    Enrollment,
    Franchise,
    FranchiseRating,
    GateContext,
    League,
    LeagueMode,
    MeasureCode,
    MeasureReceipt,
    Phase,
    Player,
    PlayerKind,
    PlayerRating,
    PlayerStatus,
    PositionFit,
    RatingRunResult,
    RatingStatus,
    RosterEntry,
    Season,
    WeekWindow,
)
from focus.gridiron.identity import identity_token
from focus.gridiron.policy import GridironPolicy
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
START = datetime(2026, 8, 10, tzinfo=UTC)
SCOPE = "SITE=DEMO;PROGRAM=787"
LEAGUE = League("l", SCOPE, "DEMO", "Fixture league", LeagueMode.FIXTURE, "UTC")
TEAM = Franchise("f", "l", "RIV", "DEMO-RIV", "Riveters", "RIV", "#001020", "#FFFFFF")
OTHER = replace(TEAM, id="g", code="TOR", short_name="TOR", focus_team="DEMO-TOR")
TOKEN = identity_token(b"fixture-key", SCOPE, "fictional-person")
PERSON = Player("p", "l", PlayerKind.SYNTHETIC_PERSON, "Sky Fox", 22, "WR", TOKEN)
OWN = CardCaller(SCOPE, person_token=TOKEN)
LEAD = CardCaller(SCOPE, lead_teams=frozenset({TEAM.focus_team}))
OUTSIDE = CardCaller(SCOPE, lead_teams=frozenset({OTHER.focus_team}))
MANAGER = CardCaller(SCOPE, broad=True)
ENTRY = RosterEntry("entry", "y", "f", "p", "WR", 1, None, "private-membership")
OPT_IN = Enrollment("opt", "y", "p", "OPT_IN", START, START)
ATTR = Attribute(
    AttributeCode.PLAYBOOK,
    MeasureCode.PLAN_ADHERENCE,
    AttributeStatus.READY,
    Decimal("85.1"),
    Fraction(2, 3),
    Fraction(301, 2),
    Decimal("80.1"),
    Fraction(3, 10),
    None,
)
FR = FranchiseRating(
    TEAM.id,
    RatingStatus.READY,
    Decimal("85.1"),
    Decimal("90.2"),
    Decimal("66.9"),
    (ATTR,),
    (),
    "private-proof",
    "demonstration",
)
PR = PlayerRating(PERSON.id, TEAM.id, PlayerStatus.READY, Decimal("74.1"), (ATTR,), ())
FIT = PositionFit(PERSON.id, "WR", Decimal("71.5"))


def _run(week):
    receipts = tuple(
        MeasureReceipt(
            subject,
            ATTR.measure,
            Fraction(2),
            Fraction(3),
            "minutes",
            "done",
            "expected",
            ATTR.raw,
            ATTR.sample,
            ("private-job-ref",),
            "private-digest",
            None,
        )
        for subject in (PERSON.id, TEAM.id)
    )
    return RatingRunResult(
        f"r{week}", f"w{week}", 1, "private-digest", "FROZEN", (FR,), (PR,), (FIT,), (), receipts, ()
    )


@pytest.fixture(scope="module")
def reader():
    policy = GridironPolicy.from_policy(load_policy(ROOT, "gridiron-v1"))
    context = GateContext(LEAGUE, policy, load_settings({"FOCUS_SCOPE_KEY": SCOPE}))
    season = Season("y", LEAGUE.id, "2026", "2026-W33", 10, 4, 6, policy.policy_id, 48)
    weeks = tuple(
        WeekWindow(
            f"w{i}",
            "y",
            i,
            Phase.REGULAR,
            f"2026-W{32 + i}",
            START + timedelta(weeks=i - 1),
            START + timedelta(weeks=i),
            START + timedelta(weeks=i, hours=48),
        )
        for i in range(1, 5)
    )
    return CardReader(
        context,
        season,
        (ENTRY,),
        (PERSON,),
        (OPT_IN,),
        (TEAM, OTHER),
        weeks,
        tuple(_run(i) for i in (3, 1, 2)),
        OWN,
    )


def _labels(response):
    data = response["data"]
    assert GAME_ONLY == {"authority": "GAME_ONLY", "official_employment_grade": False}
    assert GAME_ONLY.items() <= data.items()
    assert data["policy_status"] == "DEMONSTRATION"
    encoded = canonical_bytes(response)
    assert TOKEN.hex().encode() not in encoded
    for value in (b"fixture-key", b"fictional-person", b"private-", b"person_token", b"membership_sha"):
        assert value not in encoded


def test_player_cards_gate(reader):
    context = reader.context
    assert player_card_gate(context) is None
    assert (
        player_card_gate(replace(context, settings=replace(context.settings, gridiron_enabled=False)))
        == "GRIDIRON_DISABLED"
    )
    for kwargs in (
        {"player_cards_fixture_synthetic_enabled": False},
        {"player_cards_visibility": "ALL"},
        {"player_cards_opt_in_required": False},
        {"player_cards_enabled": True, "player_cards_confirmed": False},
    ):
        assert (
            player_card_gate(replace(context, policy=replace(context.policy, **kwargs)))
            == "PLAYER_CARDS_DISABLED"
        )

    live = replace(
        context,
        league=replace(LEAGUE, mode=LeagueMode.LIVE_TEAM),
        settings=replace(context.settings, mode="live"),
    )
    assert player_card_gate(live) == "GRIDIRON_LIVE_NOT_CONFIRMED"
    assert (
        player_card_gate(replace(live, policy=replace(live.policy, enabled=False)))
        == "GRIDIRON_DISABLED"
    )
    confirmed = replace(live, policy=replace(live.policy, live_confirmed=True))
    assert player_card_gate(confirmed) == "PLAYER_CARDS_DISABLED"
    # OD-19 remains open even if someone constructs an altered live bundle.
    personal = replace(
        confirmed,
        league=replace(LEAGUE, mode=LeagueMode.LIVE_PERSONAL),
        policy=replace(confirmed.policy, player_cards_confirmed=True, player_cards_enabled=True),
    )
    assert player_card_gate(personal) == "PLAYER_CARDS_DISABLED"

    def forbidden():
        raise AssertionError("personal records read while disabled")
        yield

    blocked = replace(reader, context=confirmed, players=forbidden(), enrollments=forbidden())
    response = player_card(blocked, PERSON.id, 1, OWN)
    assert response["status"] == "blocked" and response["reasons"] == ["PLAYER_CARDS_DISABLED"]
    _labels(response)
    assert team_card(replace(blocked, players=(), roster=()), TEAM.id, 1)["status"] == "ready"


def test_player_card_visibility_fixture(reader):
    for caller in (OWN, LEAD):
        card = player_card(replace(reader, caller=caller), PERSON.id, 2, caller)
        _labels(card)
        assert card["status"] == "ready"
        data = card["data"]
        assert data["overall"] == "74.1" and data["alias"] == PERSON.alias
        assert data["fits"] == [{"position": "WR", "fit": "71.5"}]
        assert [row["week"] for row in data["history"]] == [1, 2]
        assert data["attributes"][0]["raw"] == "0.666667"
    for caller in (
        MANAGER,
        OUTSIDE,
        replace(OWN, scope="unrelated"),
        CardCaller(SCOPE, teams=LEAD.lead_teams),
    ):
        for requested in ("missing", PERSON.id):
            with pytest.raises(LookupError, match="^PLAYER_NOT_FOUND$"):
                player_card(replace(reader, caller=caller), requested, 2, caller)
    with pytest.raises(LookupError, match="PLAYER_NOT_FOUND"):
        player_card(replace(reader, caller=OUTSIDE), PERSON.id, 1, LEAD)
    with pytest.raises(LookupError, match="PLAYER_NOT_FOUND"):
        player_card(
            replace(reader, players=(replace(PERSON, kind=PlayerKind.ENROLLED_PERSON),)),
            PERSON.id,
            1,
            OWN,
        )


def test_opt_out_never_revealed_to_outsiders(reader):
    at = reader.weeks[1].cutoff_utc
    opt_out = replace(OPT_IN, id="out", decision="OPT_OUT", decided_at=at, effective_at=at)
    hidden = replace(
        reader,
        enrollments=(opt_out, OPT_IN),
        roster=(replace(ENTRY, through_week=1),),
        history=(reader.history[1], replace(_run(2), players=(), fits=())),
    )
    assert player_card(hidden, PERSON.id, 1, OWN)["status"] == "ready"
    for subject in (hidden, replace(hidden, roster=(ENTRY,))):
        response = player_card(subject, PERSON.id, 2, OWN)
        assert response["status"] == "blocked" and response["reasons"] == ["NOT_ENROLLED"]
        _labels(response)
        assert "alias" not in response["data"]
        assert team_card(subject, TEAM.id, 2)["data"]["roster"] == []
        with pytest.raises(LookupError, match="PLAYER_NOT_FOUND"):
            player_card(replace(subject, caller=OUTSIDE), PERSON.id, 2, OUTSIDE)


def test_lead_cannot_view_pre_transfer_history(reader):
    moved = replace(ENTRY, id="moved", from_week=2, franchise_id=OTHER.id)
    changed = replace(_run(2), players=(replace(PR, franchise_id=OTHER.id),))
    view = replace(
        reader,
        history=(_run(1), changed),
        roster=(replace(ENTRY, through_week=1), moved),
        caller=OUTSIDE,
    )
    assert [r["week"] for r in player_card(view, "p", 2, OUTSIDE)["data"]["history"]] == [2]
    with pytest.raises(LookupError, match="PLAYER_NOT_FOUND"):
        player_card(replace(view, caller=LEAD), "p", 2, LEAD)
    own = player_card(replace(view, caller=OWN), "p", 2, OWN)
    assert [row["week"] for row in own["data"]["history"]] == [1, 2]


def test_nonready_ratings_have_no_fits_or_overall(reader):
    for status in (PlayerStatus.EXCLUDED, PlayerStatus.PROVISIONAL, PlayerStatus.UNKNOWN):
        withheld = replace(_run(1), players=(replace(PR, status=status),))
        response = player_card(replace(reader, history=(withheld,)), "p", 1, OWN)
        _labels(response)
        if status == PlayerStatus.EXCLUDED:
            assert response["status"] == "blocked" and response["reasons"] == ["NOT_ENROLLED"]
        else:
            assert response["data"]["overall"] is None and not response["data"]["fits"]
            assert response["data"]["attributes"] is None
            assert response["data"]["history"][0]["overall"] is None


def test_team_scope_applies_to_details_and_receipts(reader):
    for caller in (LEAD, MANAGER, CardCaller(SCOPE, teams=LEAD.lead_teams)):
        response = team_card(replace(reader, caller=caller), TEAM.id, 2)
        _labels(response)
        data = response["data"]
        assert (
            data["summary"]["overall"] == "85.1"
            and data["summary"]["canonical_status"] == "demonstration"
        )
        assert data["attributes"][0]["sample_unit"] == "minutes"
        assert data["attributes"][0]["sample"] == "150.500000"
        assert data["receipts_ref"].endswith("?week=2&revision=1")
        assert [row["week"] for row in data["history"]] == [1, 2]
        assert data["roster"] == [{"alias": PERSON.alias, "kind": "SYNTHETIC_PERSON", "position": "WR"}]
    summary = team_card(replace(reader, caller=OUTSIDE), TEAM.id, 1)
    assert summary["reasons"] == ["DETAIL_OUT_OF_SCOPE"]
    assert summary["data"]["attributes"] is None and summary["data"]["receipts_ref"] is None
    with pytest.raises(LookupError, match="FRANCHISE_NOT_FOUND"):
        team_card(replace(reader, caller=replace(MANAGER, scope="other")), TEAM.id, 1)


def test_week_head_and_revisions_are_explicit(reader):
    newer = replace(
        _run(1),
        revision=2,
        supersedes="r1",
        id="newer",
        reason="LATE_CORRECTION",
        franchises=(replace(FR, overall=Decimal("90.0")),),
    )
    rejected = replace(newer, id="rejected", revision=3, outcome="REJECTED", supersedes="newer")
    ambiguous = replace(reader, history=reader.history + (newer, rejected))
    assert team_card(ambiguous, TEAM.id, 1)["status"] == "unknown"
    assert (
        team_card(replace(ambiguous, heads=(("w1", "r1"),)), TEAM.id, 1)["data"]["summary"]["overall"]
        == "85.1"
    )
    view = replace(ambiguous, heads=(("w1", "newer"),), created=(("newer", START),))
    current = team_card(view, TEAM.id, 1)["data"]
    assert current["summary"]["overall"] == "90.0" and current["week"]["rating_revision"] == 2
    assert [r["revision"] for r in current["revisions"]] == [1, 2]
    assert current["revisions"][-1]["created_at"] == START.isoformat()
    assert team_card(view, TEAM.id, 1, revision=1)["data"]["history"][0]["overall"] == "85.1"
    with pytest.raises(LookupError, match="RATING_REVISION_NOT_FOUND"):
        team_card(view, TEAM.id, 1, revision=3)
    for response in (team_card(view, TEAM.id, 4), player_card(view, "p", 4, OWN)):
        _labels(response)
        assert response["status"] == "unknown" and response["reasons"] == ["WEEK_NOT_FROZEN"]


def test_unknown_withholds_details_and_approval_cannot_be_inferred(reader):
    withheld = replace(
        _run(1),
        franchises=(
            replace(
                FR,
                status=RatingStatus.UNKNOWN,
                canonical_status="unknown",
                reasons=("RECONCILIATION_FAILED:R1",),
            ),
        ),
    )
    view = replace(reader, history=(withheld,), caller=LEAD, policy_status="APPROVED", approval_ref=" ")
    response = team_card(view, TEAM.id, 1)
    _labels(response)
    assert response["status"] == "unknown" and response["reasons"] == ["RECONCILIATION_FAILED:R1"]
    assert response["data"]["summary"]["overall"] is None
    assert response["data"]["history"][0]["overall"] is None
    assert response["data"]["attributes"] is None
    assert (
        team_card(replace(view, approval_ref="test-only"), TEAM.id, 1)["data"]["policy_status"]
        == "APPROVED"
    )


@pytest.mark.parametrize(
    "text", ("TeamScore", "XPGradeRollup", "Player2Score", "GAME_GRADE", "player GRADE")
)
def test_vocabulary_rejects_forbidden_user_copy(reader, text):
    poisoned = replace(PERSON, alias=text)
    with pytest.raises(ValueError, match="GRIDIRON_VOCABULARY"):
        player_card(replace(reader, players=(poisoned,)), PERSON.id, 1, OWN)
