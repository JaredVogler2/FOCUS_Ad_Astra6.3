"""A39 and A40. Consecutive physical movement, open intervals and reversible placement."""

from dataclasses import replace
from random import Random

import pytest

from focus.config import load_settings
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.tools import ToolCalendar
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set

CREW = ("P1", "P2")
SHIFT = "S1"
POOL = "demo-A"
A, B, C = 1301, 1302, 1303


@pytest.fixture(scope="module")
def travel():
    return TravelPolicy.from_policy(load_policy_set(load_settings({})).planning)


def test_policy_minutes_and_origin_knowledge(travel):
    assert travel == TravelPolicy(0, 15, 15, "MUSTER_AT_FIRST_ASSIGNMENT", False)
    assert travel.minutes(A, True, A) == 0
    assert travel.minutes(A, True, B) == 15
    rule = replace(travel, same_aircraft_minutes=2, unknown_origin_minutes=19)
    assert rule.minutes(A, True, A) == 2
    assert rule.minutes(A, False, A) == 19
    assert rule.minutes(None, False, B) == 19
    assert rule.minutes(None, True, B) == 19
    assert replace(rule, unknown_origin_minutes=None).minutes(A, False, B) is None


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("shift_start_origin", "UNKNOWN"),
        ("allow_during_protected", True),
        ("same_aircraft_minutes", -1),
        ("changed_aircraft_minutes", -5),
        ("unknown_origin_minutes", -1),
        ("same_aircraft_minutes", True),
        ("changed_aircraft_minutes", 10.5),
        ("unknown_origin_minutes", False),
    ],
)
def test_invalid_travel_policy_fails_at_load(travel, name, bad):
    with pytest.raises(ValueError):
        replace(travel, **{name: bad})


def _ledger(travel, *, windows=((0, 240),), tools=None):
    from focus.engine.ledger import DutyLedger

    members = {
        (p, SHIFT): PersonWindow(p, SHIFT, POOL, windows, (), sum(e - s for s, e in windows), 0)
        for p in (*CREW, "P3")
    }
    return DutyLedger(
        members, travel, {POOL: 2}, ("WORK", "TRAVEL", "TOOL", "WAIT", "OTHER"), tools=tools
    )


def _book(ledger, ident, line, start, end, *, crew=CREW, tools=()):
    return ledger.book(ident, crew, line, SHIFT, POOL, ((start, end, False),), tools=tools)


def _moves(ledger, person):
    return [
        (i.start, i.end, i.origin_line, i.line)
        for i in ledger.shift_items(person, SHIFT)
        if i.kind == "TRAVEL"
    ]


def test_a39_two_transfers_for_A_B_A(travel):
    ledger = _ledger(travel)
    _book(ledger, "first", A, 0, 60)
    for person in CREW:
        assert _moves(ledger, person) == []
    with pytest.raises(LedgerError, match="TRAVEL_INFEASIBLE"):
        _book(ledger, "second", B, 74, 134)
    _book(ledger, "second", B, 75, 135)
    with pytest.raises(LedgerError, match="TRAVEL_INFEASIBLE"):
        _book(ledger, "return", A, 149, 209)
    _book(ledger, "return", A, 150, 210)
    for person in CREW:
        assert _moves(ledger, person) == [(60, 75, A, B), (135, 150, B, A)]
        assert ledger.duty_minutes(person, SHIFT) == (210, 0)
    assert sum(i.minutes for i in ledger.all_items() if i.kind == "TRAVEL") == 60


def test_a40_middle_insert_rederives_both_neighbours(travel):
    ledger = _ledger(travel)
    _book(ledger, "first", A, 0, 60)
    _book(ledger, "last", C, 120, 180)
    before = ledger.all_items()
    for person in CREW:
        assert _moves(ledger, person) == [(60, 75, A, C)]
    with pytest.raises(LedgerError, match="TRAVEL_INFEASIBLE"):
        _book(ledger, "middle", B, 75, 106)
    assert ledger.all_items() == before
    _book(ledger, "middle", B, 75, 105)
    for person in CREW:
        assert _moves(ledger, person) == [(60, 75, A, B), (105, 120, B, C)]
    ledger.remove("middle")
    assert ledger.all_items() == before
    for person in CREW:
        assert _moves(ledger, person) == [(60, 75, A, C)]


def test_a40_transfer_cannot_cross_protected_break(travel):
    ledger = _ledger(travel, windows=((0, 60), (80, 240)))
    _book(ledger, "first", A, 0, 60)
    before = ledger.all_items()
    with pytest.raises(LedgerError, match="TRAVEL_INFEASIBLE"):
        _book(ledger, "second", B, 80, 120)
    assert ledger.all_items() == before
    _book(ledger, "second", B, 95, 135)
    for person in CREW:
        assert _moves(ledger, person) == [(80, 95, A, B)]


def test_a40_transfer_slot_must_be_contiguous(travel):
    ledger = _ledger(travel, windows=((0, 60), (80, 240)))
    _book(ledger, "first", A, 0, 50)
    with pytest.raises(LedgerError, match="TRAVEL_INFEASIBLE"):
        _book(ledger, "last", B, 90, 135)
    _book(ledger, "last", B, 95, 135)
    for person in CREW:
        assert _moves(ledger, person) == [(80, 95, A, B)]


def test_a40_busy_tool_blocks_atomically(travel):
    tools = ToolCalendar({"shared": 1, "idle": 1})
    tools.reserve("external", "shared", 60, 80)
    ledger = _ledger(travel, windows=((0, 60), (80, 240)), tools=tools)
    before = tools.reservations()
    with pytest.raises(LedgerError, match="TOOL_UNAVAILABLE"):
        ledger.book(
            "both", CREW, A, SHIFT, POOL, ((0, 60, False), (80, 120, False)), tools=("idle", "shared")
        )
    assert not ledger.all_items() and not ledger.active(POOL) and not ledger.bookings()
    assert tools.reservations() == before
    tools.release("external")
    ledger.book(
        "both", CREW, A, SHIFT, POOL, ((0, 60, False), (80, 120, False)), tools=("idle", "shared")
    )
    assert tools.reservations() == (("both", "idle", 0, 120), ("both", "shared", 0, 120))
    ledger.remove("both")
    assert not tools.reservations() and not ledger.all_items()


def test_unknown_origin_requires_bounded_transfer_for_every_member(travel):
    for policy in (travel, replace(travel, unknown_origin_minutes=None)):
        ledger = _ledger(policy)
        ledger.add_locked("unlocated", "P2", 0, 30, "OTHER", None, SHIFT, POOL)
        before = ledger.all_items()
        if policy.unknown_origin_minutes is None:
            with pytest.raises(LedgerError, match="TRAVEL_ORIGIN_UNKNOWN"):
                _book(ledger, "arrival", A, 45, 100)
            assert ledger.all_items() == before
        else:
            with pytest.raises(LedgerError, match="TRAVEL_INFEASIBLE"):
                _book(ledger, "arrival", A, 44, 99)
            assert ledger.all_items() == before
            _book(ledger, "arrival", A, 45, 100)
            assert _moves(ledger, "P1") == []
            assert _moves(ledger, "P2") == [(30, 45, None, A)]


def test_unbounded_origin_is_impossible_when_no_time_is_authorized():
    policy = load_policy_set(load_settings({})).planning
    values = dict(policy.values)
    del values["travel.unknown_origin_minutes"]
    unbounded = TravelPolicy.from_policy(replace(policy, values=values))
    assert unbounded.minutes(None, False, A) is None
    assert unbounded.minutes(A, True, B) == 15


def _reference_moves(duties, open_minutes):
    """Search contiguous open minutes directly, without using ledger window arithmetic."""
    result = []
    occupied = set()
    previous = None
    for start, end, line in sorted(duties):
        interval = set(range(start, end))
        if occupied & interval or not interval <= open_minutes:
            return None
        occupied.update(interval)
        if previous is not None and previous[1] != line:
            for minute in range(previous[0], start - 14):
                if set(range(minute, minute + 15)) <= open_minutes:
                    result.append((minute, minute + 15, previous[1], line))
                    break
            else:
                return None
        previous = end, line
    return result


def test_a40_seeded_book_remove_agrees_with_minute_search(travel):
    rng = Random(13040)
    windows = ((0, 100), (115, 200), (225, 360), (375, 480))
    available = {m for a, b in windows for m in range(a, b)}
    ledger = _ledger(travel, windows=windows)
    accepted = {}
    for idx in range(500):
        if accepted and rng.random() < 0.2:
            key = rng.choice(tuple(accepted))
            ledger.remove(key)
            del accepted[key]
        else:
            start = rng.randrange(480)
            duty = start, start + rng.randint(3, 25), rng.choice((A, B, C))
            crew = rng.choice((CREW, ("P1",), ("P2",)))
            possible = True
            for person in crew:
                rows = [interval for interval, members in accepted.values() if person in members]
                if _reference_moves([*rows, duty], available) is None:
                    possible = False
                    break
            if possible:
                _book(ledger, str(idx), duty[2], start, duty[1], crew=crew)
                accepted[str(idx)] = duty, crew
            else:
                before = ledger.all_items()
                with pytest.raises(LedgerError):
                    _book(ledger, str(idx), duty[2], start, duty[1], crew=crew)
                assert ledger.all_items() == before
        for person in CREW:
            rows = [interval for interval, members in accepted.values() if person in members]
            assert _moves(ledger, person) == _reference_moves(rows, available)
    assert len(accepted) > 1


def test_a40_recheck_tool_before_committing_a_speculative_plan(travel):
    tools = ToolCalendar({"cart": 1})
    ledger = _ledger(travel, tools=tools)
    plan = ledger.plan("candidate", CREW, A, SHIFT, POOL, ((20, 60, False),), tools=("cart",))
    assert not tools.reservations() and not ledger.all_items()
    tools.reserve("other", "cart", 59, 61)
    before = tools.reservations()
    with pytest.raises(LedgerError, match="TOOL_UNAVAILABLE"):
        ledger.commit(plan)
    assert not ledger.all_items() and not ledger.active(POOL) and not ledger.bookings()
    assert tools.reservations() == before
