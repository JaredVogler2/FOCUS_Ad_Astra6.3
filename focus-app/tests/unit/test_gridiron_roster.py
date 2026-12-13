"""Consent ordering, membership intervals, exact assignment and retained lineup proof."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from itertools import permutations
from pathlib import Path
from random import Random

import pytest

from focus.codec import canonical_bytes, content_sha256
from focus.gridiron.contracts import (
    Enrollment,
    Franchise,
    Player,
    PlayerKind,
    PlayerRating,
    PlayerStatus,
    PositionFit,
    RosterEntry,
)
from focus.gridiron.identity import gridiron_id, identity_token
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.roster import (
    Membership,
    active_in,
    avatar_squad,
    can_roster,
    effective_decision,
    formation_slots,
    hungarian,
    lineup_sha,
    select_lineup,
    validate_entry,
)
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
TEAM = Franchise("f", "league", "RIV", "DEMO-RIV", "Riveters", "RIV", "#001020", "#FFFFFF")
OTHER = replace(TEAM, id="g", code="TOR", short_name="TOR", focus_team="DEMO-TOR")
CLOCK = datetime(2026, 8, 10, tzinfo=UTC)
TOKEN = identity_token(b"synthetic", "DEMO", "fictional")
PERSON = Player("p", "league", PlayerKind.SYNTHETIC_PERSON, "Sky Fox", 35, "DB", TOKEN)
PROOF = Membership("s", TOKEN, TEAM.focus_team, "INFERRED_NOMINAL")


@pytest.fixture(scope="module")
def policy():
    return GridironPolicy.from_policy(load_policy(ROOT, "gridiron-v1"))


def test_consent_follows_exact_sql_order_and_rejects_mixed_histories():
    initial = Enrollment("i", "y", "p", "OPT_IN", CLOCK, CLOCK)
    next_day = CLOCK + timedelta(days=1)
    opt_out = replace(initial, id="q", decision="OPT_OUT", effective_at=next_day)
    late = replace(initial, id="a", effective_at=next_day, decided_at=next_day)
    tie = replace(opt_out, id="z", decided_at=next_day)
    for rows in permutations((initial, opt_out, late, tie)):
        assert effective_decision(rows, CLOCK - timedelta(microseconds=1)) is None
        assert effective_decision(rows, CLOCK) == "OPT_IN"
        assert effective_decision(rows, next_day) == "OPT_OUT"
    assert effective_decision([initial, late, opt_out], next_day) == "OPT_IN"
    with pytest.raises(ValueError, match="GRIDIRON_ROSTER_SCOPE"):
        effective_decision((initial, replace(initial, player_id="other")), CLOCK)
    with pytest.raises(ValueError, match="INVALID_ENROLLMENT"):
        effective_decision((replace(initial, decided_at=next_day),), CLOCK)


def test_membership_proven_and_no_implicit_consent(policy):
    assert can_roster(PERSON, TEAM, PROOF, "OPT_IN") is None
    for decision in (None, "OPT_OUT", ""):
        assert can_roster(PERSON, TEAM, PROOF, decision) == "GRIDIRON_NOT_OPTED_IN"
    for proof in (
        None,
        replace(PROOF, team="OTHER"),
        replace(PROOF, token=b"z" * 32),
        replace(PROOF, basis="NOMINAL"),
        replace(PROOF, snapshot_id=""),
    ):
        assert can_roster(PERSON, TEAM, proof, "OPT_IN") == "TEAM_MEMBERSHIP_UNVERIFIED"
    enrolled = replace(PERSON, kind=PlayerKind.ENROLLED_PERSON)
    assert can_roster(enrolled, TEAM, PROOF, "OPT_IN") == "TEAM_MEMBERSHIP_UNVERIFIED"
    assert can_roster(enrolled, TEAM, replace(PROOF, basis="EFFECTIVE_ASSIGNMENT"), "OPT_IN") is None
    avatar = avatar_squad(TEAM, policy)[0]
    assert can_roster(avatar, TEAM, None, None) is None
    assert can_roster(avatar, OTHER, None, None) == "GRIDIRON_ROSTER_SCOPE"
    assert can_roster(avatar, TEAM, PROOF, None) == "GRIDIRON_ROSTER_AVATAR_RECEIPT"
    assert TOKEN.hex() not in repr(PROOF)


def test_transfer_starts_only_after_the_last_inclusive_week():
    def entry(team, start, proof, end=None):
        return RosterEntry(
            gridiron_id("GRS", "y", team.id, PERSON.id, start),
            "y",
            team.id,
            PERSON.id,
            PERSON.position,
            start,
            end,
            proof.receipt_sha,
        )

    former = entry(TEAM, 1, PROOF, 4)
    proof = replace(PROOF, team=OTHER.focus_team)
    later = entry(OTHER, 5, proof)
    assert active_in(former, "y", 4) and not active_in(former, "y", 5)
    assert active_in(later, "y", 5) and not active_in(later, "z", 5)
    assert validate_entry(later, PERSON, OTHER, proof, "OPT_IN", [former]) is None
    assert validate_entry(later, PERSON, OTHER, proof, "OPT_IN", [former, later]) is None
    assert (
        validate_entry(entry(OTHER, 4, proof), PERSON, OTHER, proof, "OPT_IN", [former])
        == "GRIDIRON_ROSTER_OVERLAP"
    )
    assert (
        validate_entry(
            replace(later, membership_sha=former.membership_sha), PERSON, OTHER, proof, "OPT_IN"
        )
        == "TEAM_MEMBERSHIP_UNVERIFIED"
    )
    assert (
        validate_entry(replace(later, position="WR"), PERSON, OTHER, proof, "OPT_IN", [later])
        == "GRIDIRON_IDEMPOTENCY_CONFLICT"
    )


def test_hungarian_matches_enumeration_including_huge_negative_and_rectangular_costs():
    rng = Random(409)
    for n in range(1, 6):
        for m in range(1, 6):
            for _ in range(5):
                costs = [
                    [rng.randint(-4, 4) * (1 << 1200) + (1 << (i * m + j)) for j in range(m)]
                    for i in range(n)
                ]
                chosen = hungarian(costs)
                matches = [(i, j) for i, j in enumerate(chosen) if j != -1]
                assert len(matches) == len({j for _, j in matches}) == min(n, m)
                best = min(
                    sum(costs[r][c] for r, c in enumerate(choices))
                    if m >= n
                    else sum(costs[r][c] for c, r in enumerate(choices))
                    for choices in permutations(range(max(n, m)), min(n, m))
                )
                assert sum(costs[i][j] for i, j in matches) == best
    assert hungarian([]) == []
    assert hungarian([[], []]) == [-1, -1]
    for malformed in ([[1], [1, 3]], [[True]], [[Decimal("1.0")]]):
        with pytest.raises(ValueError, match="INVALID_ASSIGNMENT_COST"):
            hungarian(malformed)


def _pool(policy, count):
    players = [
        PlayerRating(f"p{i:02}", TEAM.id, PlayerStatus.READY, Decimal("72.4"), (), ())
        for i in range(count)
    ]
    fits = [
        PositionFit(row.player_id, pos, Decimal("72.4"))
        for row in players
        for pos in policy.positions_fit_weights
    ]
    return players, fits


@pytest.mark.parametrize("count", [10, 11, 12, 13, 23, 24, 27])
def test_lineup_unique_optimum_and_fallback(policy, count):
    rows, fits = _pool(policy, count)
    original = select_lineup(TEAM, rows, fits, policy)
    Random(9).shuffle(rows)
    Random(34).shuffle(fits)
    assert canonical_bytes(select_lineup(TEAM, rows, fits, policy)) == canonical_bytes(original)
    slots = original.slots
    assert [(s.side, s.position, s.slot) for s in slots] == formation_slots(policy)
    assert len({(s.side, s.player_id) for s in slots}) == len(slots) == 24
    assert all(s.franchise_id == TEAM.id for s in slots)
    if count < 11:
        assert original.squad_kind == "AVATAR_SQUAD" and original.reason == "LINEUP_FALLBACK_AVATARS"
        assert all(s.fit is None and not s.two_way for s in slots)
        return
    assert original.squad_kind == "PERSON_SQUAD" and original.reason is None
    assert all(s.fit == Decimal("72.4") and s.player_id.startswith("p") for s in slots)
    occurrences = Counter(s.player_id for s in slots)
    assert all(s.two_way == (occurrences[s.player_id] > 1) for s in slots)
    if count >= 24:
        # The perturbation uses low row indices and reverses their columns on a complete tie.
        assert [s.player_id for s in slots] == [f"p{i:02}" for i in reversed(range(24))]
    else:
        assert any(s.two_way for s in slots)
        if count >= 13:
            assert len({s.player_id for s in slots if s.side != "DEFENSE"}) == 13


def test_fit_priority_is_exact_and_bad_evidence_fails_closed(policy):
    rows, fits = _pool(policy, 25)
    preferred = [
        replace(f, fit=Decimal("72.5")) if f.player_id == "p24" and f.position == "QB" else f
        for f in fits
    ]
    with localcontext() as ctx:
        ctx.prec = 2
        lineup = select_lineup(TEAM, rows, preferred, policy)
    assert [(s.player_id, s.fit) for s in lineup.slots if s.position == "QB"] == [
        ("p24", Decimal("72.5"))
    ]
    with pytest.raises(ValueError, match="MISSING_POSITION_FIT"):
        select_lineup(TEAM, rows, fits[1:], policy)
    for value in (Decimal("72.45"), Decimal("100.1"), Decimal("NaN"), -1):
        with pytest.raises(ValueError, match="INVALID_POSITION_FIT"):
            select_lineup(TEAM, rows, [replace(fits[0], fit=value), *fits[1:]], policy)
    with pytest.raises(ValueError, match="GRIDIRON_ROSTER_SCOPE"):
        select_lineup(TEAM, [replace(rows[0], franchise_id=OTHER.id), *rows[1:]], fits, policy)
    assert (
        select_lineup(
            TEAM, [replace(row, status=PlayerStatus.EXCLUDED) for row in rows], (), policy
        ).reason
        == "LINEUP_FALLBACK_AVATARS"
    )


def test_avatar_only_lineup_never_reads_people_and_replays_from_retained_rows(policy):
    def forbidden():
        raise AssertionError("person material requested")
        yield

    def lineup(team):
        return select_lineup(team, forbidden(), forbidden(), policy, persons_enabled=False)

    home, away = lineup(TEAM), lineup(OTHER)
    assert home.reason is None and home.squad_kind == "AVATAR_SQUAD"
    avatars = avatar_squad(TEAM, policy)
    assert len({p.id for p in avatars}) == len({p.number for p in avatars}) == 24
    assert all(p.token is None and p.kind == PlayerKind.AVATAR for p in avatars)
    assert {p.id for p in avatars} == {s.player_id for s in home.slots}
    assert lineup_sha(home, away) == content_sha256([*home.slots, *away.slots])
    assert lineup_sha(home, away) == lineup_sha(
        replace(home, slots=home.slots[::-1], reason="LINEUP_FALLBACK_AVATARS"), away
    )
    assert lineup_sha(home, away) != lineup_sha(away, home)
