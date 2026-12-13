"""Named, simultaneous crews against a physical duty ledger and actual certificate decisions."""

from dataclasses import replace
from itertools import combinations
from random import Random
from types import SimpleNamespace

import pytest

from focus.config import load_settings
from focus.contracts.runs import RoleDemand
from focus.engine.crew_selection import choose_crew, preference_key, rare_holders_max
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.model import EngineContext
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set
from tests.unit.test_eligibility import authority, bundle, holding

_TEAM, _SHIFT, _POOL = "T1", "S1", "T1-S1"
_WINDOW = (0, 200)


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _change(policy, key, value):
    return replace(policy, values={**policy.values, key: replace(policy.raw(key), value=value)})


class _Context:
    """Minimal cut for selector tests. Use real engine interval decisions and scarcity."""

    qualifies = EngineContext.qualifies
    qualifies_within = EngineContext.qualifies_within
    usable_applicable = EngineContext.usable_applicable
    crew_reserve = EngineContext.crew_reserve

    def __init__(self, policy, members, holdings):
        self.policy = policy
        self.members = frozenset(members)
        self.phases = {}
        self.eligibility = authority(*holdings, demand={_TEAM: frozenset("ABC")})
        self._qualified = set()
        self._reserve = {}

    def pool_members(self, pool_id):
        assert pool_id == _POOL
        return self.members

    def pool_for(self, team, shift):
        if (team, shift) == (_TEAM, _SHIFT):
            return SimpleNamespace(id=_POOL)
        return None


def _cut(policy, members="abcd", *, cap=None, holdings=()):
    ctx = _Context(policy, members, holdings)
    windows = {(p, _SHIFT): PersonWindow(p, _SHIFT, _POOL, (_WINDOW,), (), 200, 0) for p in ctx.members}
    caps = {_POOL: len(ctx.members) * 85 // 100 if cap is None else cap}
    ledger = DutyLedger(windows, TravelPolicy.from_policy(policy), caps, ("WORK", "TRAVEL", "WAIT"))
    return ctx, ledger


def _choose(cut, **changes):
    request = {
        "phase_id": "phase",
        "assignment_id": "next",
        "line": 1,
        "team": _TEAM,
        "shift_id": _SHIFT,
        "pool_id": _POOL,
        "count": 1,
        "bundle": bundle(),
        "segments": ((50, 70, False),),
    }
    return choose_crew(*cut, **(request | changes))


def _fails(cut, code, **changes):
    ledger = cut[1]
    before = (ledger.all_items(), ledger.active(_POOL), ledger.bookings())
    choice, reason = _choose(cut, **changes)
    assert choice is None
    assert reason.partition(":")[0] == code
    assert (ledger.all_items(), ledger.active(_POOL), ledger.bookings()) == before
    return reason


def _book(ledger, person, end, line=1):
    ledger.book(f"before-{person}", (person,), line, _SHIFT, _POOL, ((0, end, False),))


def test_a34_exact_three_or_wait(policy):
    cut = _cut(policy)
    _, ledger = cut
    _book(ledger, "a", 60)
    _book(ledger, "b", 60)
    reason = _fails(cut, "CREW_UNAVAILABLE", count=3)
    assert reason.endswith("2 of 3 free")
    _fails(cut, "CREW_DUPLICATE_PERSON", count=3, exact_crew=("d", "c", "c"))
    _fails(cut, "CREW_SIZE_MISMATCH", count=3, exact_crew=("d", "c"))
    choice, code = _choose(cut, count=3, segments=((60, 70, False),))
    assert code == "SELECTED" and len(set(choice.crew)) == 3
    assert "next" not in ledger.bookings()
    ledger.commit(choice.booking)
    assert ledger.active(_POOL) == frozenset(choice.crew)


@pytest.mark.parametrize("count", [0, -1, None, True])
def test_count_zero_never_clamped(policy, count):
    _fails(_cut(policy), "CREW_DEMAND_UNAVAILABLE", count=count)


def test_no_cross_team_borrowing(policy):
    cut = _cut(policy, holdings=(holding("other", "A"),))
    _fails(cut, "CREW_UNQUALIFIED", bundle=bundle("A"))
    _fails(cut, "NOT_POOL_MEMBER", bundle=bundle("A"), exact_crew=("other",))
    _fails(cut, "NOT_POOL_MEMBER", pool_id="T2-S1")
    _fails(cut, "NOT_POOL_MEMBER", team="T2")
    _fails(cut, "NOT_POOL_MEMBER", shift_id="S2")


def test_whole_interval_qualification(policy):
    cut = _cut(policy, holdings=(holding("a", "A", end=50),))
    for window in (None, _WINDOW):
        args = {"bundle": bundle("A"), "window": window}
        _fails(cut, "CREW_UNQUALIFIED", **args, segments=((0, 120, False),))
        _fails(cut, "NOT_QUALIFIED", **args, exact_crew=("a",), segments=((0, 120, False),))
        choice, code = _choose(cut, **args, segments=((0, 40, False),))
        assert code == "SELECTED" and choice.crew == ("a",)
        assert (choice.considered, choice.qualified) == (4, 1)


def test_certificate_gap_between_segments_is_not_waived(policy):
    cut = _cut(policy, holdings=(holding("a", "A", windows=((20, 30),)),))
    _fails(cut, "CREW_UNQUALIFIED", bundle=bundle("A"), segments=((0, 20, False), (30, 40, False)))


def test_no_combining_partial_bundles_or_unknowns(policy):
    cut = _cut(policy, holdings=(holding("a", "A"), holding("b", "B")))
    _fails(cut, "CREW_UNQUALIFIED", bundle=bundle("A", "B"), count=2)
    _fails(cut, "CREW_UNQUALIFIED", bundle=None)
    _fails(cut, "NOT_QUALIFIED", bundle=None, exact_crew=("a",))


def test_a41_prefers_fewer_usable_certs_and_rare_preservation(policy):
    cut = _cut(
        policy,
        holdings=(
            holding("a", "A", end=200),
            holding("a", "B", end=200),
            holding("b", "A", end=200),
            holding("b", "X", end=200),
            holding("c", "A", end=200),
            holding("c", "C", status="EXPIRED"),
        ),
    )
    ctx, ledger = cut
    holders = ctx.eligibility.rare_holders(ctx.members, bundle("B"), _WINDOW, rare_holders_max(policy))
    assert holders == {"a"}
    ctx._reserve = {(p, _SHIFT): 1 for p in holders}
    choice, _ = _choose(cut, bundle=bundle("A"))
    assert choice.crew == ("b",)
    assert choice.preference == (
        ("b", (0, 1, 1, 0, "b")),
        ("c", (0, 1, 1, 0, "c")),
        ("a", (1, 2, 1, 0, "a")),
    )
    _book(ledger, "c", 20)
    choice, _ = _choose(cut, bundle=bundle("A"))
    assert choice.crew == ("c",)
    assert _choose(cut, bundle=bundle("B"))[0].crew == ("a",)


def test_preference_order_is_exact(policy):
    cut = _cut(policy, "abcdef", cap=6, holdings=(holding("b", "C"),))
    ctx, ledger = cut
    ctx._reserve["a", _SHIFT] = 1
    _book(ledger, "d", 30)
    _book(ledger, "e", 20)
    _book(ledger, "f", 20)
    choice, _ = _choose(cut)
    assert choice.preference == (
        ("e", (0, 0, 0, 20, "e")),
        ("f", (0, 0, 0, 20, "f")),
        ("d", (0, 0, 0, 30, "d")),
        ("c", (0, 0, 1, 0, "c")),
        ("b", (0, 1, 1, 0, "b")),
        ("a", (1, 0, 1, 0, "a")),
    )
    assert preference_key(ctx, ledger, "e", _TEAM, 2, _SHIFT, 50, 70) == (0, 0, 1, 20, "e")


def test_active_heads_tried_first_when_room_short(policy):
    cut = _cut(policy, cap=2)
    ctx, ledger = cut
    for person in "cd":
        _book(ledger, person, 10)
        ctx._reserve[person, _SHIFT] = 1
    choice, code = _choose(cut, count=2)
    assert code == "SELECTED"
    assert choice.crew == ("c", "d")
    assert tuple(p for p, _ in choice.preference) == ("c", "d", "a", "b")
    _fails(cut, "ACTIVATION_CAP", count=2, exact_crew=("a", "b"))


def test_crew_search_bound_reports_unknown(policy, monkeypatch):
    cut = _cut(policy, [f"m{i:02d}" for i in range(25)], cap=2)
    original = DutyLedger.cap_problem
    attempts = []

    def observe(self, pool_id, crew, kind, active=None):
        if len(crew) == 3:
            attempts.append(crew)
        return original(self, pool_id, crew, kind, active)

    monkeypatch.setattr(DutyLedger, "cap_problem", observe)
    _fails(cut, "CREW_SEARCH_BOUND", count=3)
    assert len(attempts) == len(set(attempts)) == 2000
    assert attempts == sorted(attempts)


def test_combination_bound_excludes_only_untried_combinations(policy):
    limited = _change(policy, "crew.search_bound_combinations", 1)
    _fails(_cut(limited, "ab", cap=1), "ACTIVATION_CAP", count=2)
    _fails(_cut(limited, "abc", cap=1), "CREW_SEARCH_BOUND", count=2)
    choice, _ = _choose(_cut(limited), count=2)
    assert choice.crew == ("a", "b")


def test_exact_crew_keeps_order_without_fallback_or_commit(policy):
    cut = _cut(policy)
    _book(cut[1], "a", 60)
    _fails(cut, "PERSON_OVERLAP", exact_crew=("a",))
    _fails(cut, "CREW_SIZE_MISMATCH", exact_crew=())
    choice, code = _choose(cut, count=2, exact_crew=("d", "c"))
    assert code == "EXACT_CREW" and choice.crew == ("d", "c")
    assert "next" not in cut[1].bookings()


def _multirole(policy):
    cut = _cut(
        policy,
        holdings=(
            holding("a", "A"),
            holding("a", "B"),
            holding("b", "A"),
            holding("c", "A"),
        ),
    )
    cut[0].phases["phase"] = SimpleNamespace(
        role_demands=(
            RoleDemand(_TEAM, "MECHANIC", 2, replace(bundle("A"), count=2)),
            RoleDemand(_TEAM, "MECHANIC", 1, bundle("B")),
        )
    )
    return cut


def test_distinct_person_per_role_with_exact_crew_and_bounded_search(policy):
    # Multiple seats are exercised independently of the current one-demand Phase contract.
    cut = _multirole(policy)
    choice, code = _choose(cut, count=3)
    assert choice.crew == ("b", "c", "a") and code == "SELECTED"
    assert choice.booking.crew == choice.crew
    choice, code = _choose(cut, count=3, exact_crew=("c", "b", "a"))
    assert choice.crew == ("c", "b", "a") and code == "EXACT_CREW"
    _fails(cut, "NOT_QUALIFIED", count=3, exact_crew=("b", "c", "d"))
    _fails(cut, "CREW_SIZE_MISMATCH", count=2)
    limited = _multirole(_change(policy, "crew.match_max_nodes", 2))
    _fails(limited, "CREW_SEARCH_BOUND", count=3)
    _fails(cut, "NOT_QUALIFIED", count=3, exact_crew=("a", "b", "c"))
    assert _choose(limited, count=3, exact_crew=("b", "c", "a"))[1] == "EXACT_CREW"


def test_known_phase_cannot_relax_bundle_team_or_count(policy):
    cut = _cut(policy)
    cut[0].phases["phase"] = SimpleNamespace(
        role_demands=(RoleDemand(_TEAM, "MECHANIC", 1, bundle("A")),)
    )
    _fails(cut, "NOT_QUALIFIED")
    _fails(cut, "CREW_SIZE_MISMATCH", count=2)
    cut[0].phases["phase"] = SimpleNamespace(role_demands=(RoleDemand("T2", "MECHANIC", 1, bundle()),))
    _fails(cut, "NOT_POOL_MEMBER")


@pytest.mark.parametrize("segments", [(), ((4, 4, False),), ((0, 10, False), (5, 15, False))])
def test_bad_segments_cannot_invert_qualification_window(policy, segments):
    _fails(_cut(policy), "SEGMENTS_INVALID", segments=segments)


def test_prechecks_preserve_brute_force_first_full_crew(policy):
    """Replay small, seeded ledgers with every full combination and no probes."""
    rng = Random(130034)
    members = tuple("abcdefg")
    outcomes = set()
    for _ in range(100):
        cap = rng.randrange(1, 7)
        holdings = tuple(holding(p, "A", end=rng.choice([55, 70, 200])) for p in members)
        cut = _cut(policy, members, cap=cap, holdings=holdings)
        ctx, ledger = cut
        active = set(rng.sample(members, rng.randrange(cap + 1)))
        for person in sorted(active):
            _book(ledger, person, rng.choice([20, 45, 60]), rng.choice([1, 2]))
        count = rng.randint(1, 3)
        wanted = bundle("A")
        order = sorted(
            (p for p in members if ctx.qualifies(p, wanted, 50, 70)),
            key=lambda p: preference_key(ctx, ledger, p, _TEAM, 1, _SHIFT, 50, 70),
        )
        if cap - len(active) < count:
            order.sort(key=lambda p: p not in active)
        expected = None
        for proposed in combinations(order, count):
            try:
                expected = ledger.plan("next", proposed, 1, _SHIFT, _POOL, ((50, 70, False),))
            except LedgerError:
                continue
            break
        choice, code = _choose(cut, count=count, bundle=wanted)
        outcomes.add(code.partition(":")[0])
        assert (choice.booking if choice else None) == expected
        assert ledger.active(_POOL) == active
    assert {"SELECTED", "ACTIVATION_CAP", "CREW_UNAVAILABLE"} <= outcomes


@pytest.mark.parametrize("exact", [None, ("a",)])
def test_missing_aircraft_is_not_a_temporary_crew_shortage(policy, exact):
    _fails(_cut(policy), "DUTY_TARGET_UNKNOWN", line=None, exact_crew=exact)
