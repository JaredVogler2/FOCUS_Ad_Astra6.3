"""Stage 13 exactness. Shadow only sourced reservations and rebuild occupancy by brute force."""

from collections import Counter, defaultdict
from dataclasses import replace
from itertools import pairwise
from random import Random

import pytest

from focus.engine.duty_types import BookingRequest, LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.tools import ToolCalendar
from focus.engine.travel import TravelPolicy

TRAVEL = TravelPolicy(0, 15, 15, "MUSTER_AT_FIRST_ASSIGNMENT", False)
KINDS = ("WORK", "WAIT", "TOOL", "OTHER")
PEOPLE = tuple(f"P{i}" for i in range(10))


def _ledger(people=PEOPLE, *, cap=8, counted=(*KINDS, "TRAVEL"), tools=None, shifts=(("S", 0, 430),)):
    windows = {
        (p, shift): PersonWindow(p, shift, shift, ((a, b),), (), b - a, 0)
        for p in people
        for shift, a, b in shifts
    }
    return DutyLedger(
        windows, TRAVEL, {s: cap for s, _, _ in shifts}, counted, ToolCalendar(tools or {})
    )


def _request(key, crew, start, end, *, shift="S", line=1, tools=(), kind="WORK"):
    return BookingRequest(key, tuple(crew), line, shift, shift, ((start, end, False),), kind, tools)


def _code(error):
    return error.code if error else None


def _plan(ledger, request, expected):
    """A failed or successful probe must leave the ledger unchanged."""
    before = _state(ledger)
    try:
        booking = ledger.plan(*request.args())
    except LedgerError as exc:
        assert exc.code == expected, (request, expected, str(exc))
        booking = None
    else:
        assert expected is None, (request, expected)
    assert _state(ledger) == before
    return booking


def _state(ledger):
    return (
        tuple(ledger.all_items()),
        dict(ledger.bookings()),
        {pool: ledger.active(pool) for pool in ledger.pool_caps},
        {key: ledger.duty_minutes(*key) for key in ledger.windows},
        ledger.tools.reservations(),
        tuple(ledger.problems),
    )


def test_person_conflict_equals_plan_first_checks():
    """R13.17. Two labels with physically overlapping minutes. All travel is zero."""
    rng = Random(13017)
    people = PEOPLE[:5]
    ledger = _ledger(people, cap=5, shifts=(("S3", 0, 240), ("S1", 180, 420)))
    ledger.add_locked("history", people[0], 170, 210, "WORK", 1, "S3", "S3")
    fixed = {people[0]: set(range(170, 210))}
    booked = {}
    outcomes = Counter()
    for i in range(800):
        if booked and rng.randrange(3) == 0:
            key = rng.choice(sorted(booked))
            ledger.remove(key)
            del booked[key]
        person = rng.choice((*people, "absent"))
        shift, offset = rng.choice((("S3", 0), ("S1", 180)))
        pool = "foreign" if rng.randrange(8) == 0 else shift
        start = offset + rng.randrange(201)
        middle = start + rng.randint(1, 15)
        spans = ((start, middle, False),)
        if rng.choice((False, True)):
            spans += ((middle + 4, middle + 4 + rng.randint(1, 20), False),)
        req = BookingRequest(f"probe-{i}", (person,), 1, shift, pool, spans, rng.choice(KINDS))
        occupied = set(fixed.get(person, ()))
        for previous in booked.values():
            if person in previous.crew:
                for a, b, _ in previous.segments:
                    occupied.update(range(a, b))
        expected = None
        if person not in people:
            expected = "PERSON_NOT_AVAILABLE"
        elif pool != shift:
            expected = "POOL_MISMATCH"
        elif any(occupied.intersection(range(a, b)) for a, b, _ in spans):
            expected = "PERSON_OVERLAP"
        outcomes[expected] += 1
        assert _code(ledger.person_conflict(person, shift, pool, spans)) == expected
        booking = _plan(ledger, req, expected)
        if booking:
            ledger.commit(booking)
            booked[req.assignment_id] = req
    assert set(outcomes) == {None, "PERSON_NOT_AVAILABLE", "POOL_MISMATCH", "PERSON_OVERLAP"}
    assert set(ledger.bookings()) == set(booked)


def test_cap_problem_equals_plan_final_check():
    """R13.17. Unique time slots isolate the last (distinct heads) test from earlier failures."""
    rng = Random(13018)
    counted = ("WORK", "TOOL")
    outcomes = Counter()
    for batch in range(8):
        ledger = _ledger(counted=counted)
        ledger.add_locked("actual", PEOPLE[0], 0, 1, "TOOL", 1, "S", "S")
        booked = {}
        for minute in range(1, 101):
            if booked and rng.random() < 0.65:
                key = rng.choice(sorted(booked))
                ledger.remove(key)
                del booked[key]
            active = {PEOPLE[0]}
            for existing in booked.values():
                if existing.kind in counted:
                    active.update(existing.crew)
            assert ledger.active("S") == active
            crew = tuple(rng.sample(PEOPLE, rng.randint(1, 4)))
            kind = rng.choice(KINDS)
            expected = "ACTIVATION_CAP" if kind in counted and len(active.union(crew)) > 8 else None
            outcomes[kind, expected] += 1
            assert _code(ledger.cap_problem("S", crew, kind)) == expected
            assert _code(ledger.cap_problem("S", crew, kind, frozenset(active))) == expected
            req = _request(f"cap-{batch}-{minute}", crew, minute, minute + 1, kind=kind)
            booking = _plan(ledger, req, expected)
            if booking:
                ledger.commit(booking)
                booked[req.assignment_id] = req
                if kind in counted:
                    active.update(crew)
            assert ledger.active("S") == active
    assert all(outcomes[k, "ACTIVATION_CAP"] and outcomes[k, None] for k in counted)
    assert all(outcomes[k, None] for k in ("WAIT", "OTHER"))


# These are source intervals, not ledger windows read back into the verifier.
_REGULAR = frozenset(range(40)) | frozenset(range(50, 100))
_OT = frozenset(range(115, 145))
_OPEN = _REGULAR | _OT
_CAPACITY = {"cart": 2, "fixture": 1}


def _oracle(requests):
    """Independent time grid. No travel, window, budget or activation helpers from the engine."""
    assignments = defaultdict(list)
    tools = Counter()
    for req in requests.values():
        for name in req.tools:
            for t in range(req.segments[0][0], req.segments[-1][1]):
                tools[name, t] += 1
                if tools[name, t] > _CAPACITY[name]:
                    return None
        for p in req.crew:
            assignments[p].extend((a, b, req.kind, req.line) for a, b, _ in req.segments)
    if len(assignments) > 4:
        return None
    expected = {}
    for p, rows in assignments.items():
        rows.sort()
        duty = set()
        for a, b, _, _ in rows:
            ticks = set(range(a, b))
            if not ticks <= _OPEN or duty & ticks:
                return None
            duty |= ticks
        travel = []
        for (_, end, _, origin), (start, _, _, target) in pairwise(rows):
            if origin == target:
                continue
            for t in range(end, start - 14):
                step = set(range(t, t + 15))
                if step <= _OPEN and not duty & step:
                    travel.append((t, t + 15, "TRAVEL", target))
                    duty |= step
                    break
            else:
                return None
        regular, ot = len(duty & _REGULAR), len(duty & _OT)
        if regular > 70 or ot > 20:
            return None
        expected[p] = sorted(rows + travel), (regular, ot)
    return expected


def test_a40_full_book_and_remove_match_independent_minute_grid():
    rng = Random(13019)
    people = PEOPLE[:5]
    windows = {
        (p, "S"): PersonWindow(p, "S", "S", ((0, 40), (50, 100)), ((115, 145),), 70, 20) for p in people
    }
    ledger = DutyLedger(windows, TRAVEL, {"S": 4}, (*KINDS, "TRAVEL"), ToolCalendar(_CAPACITY))
    booked = {}
    outcomes = Counter()
    for i in range(600):
        if booked and rng.random() < 0.29:
            key = rng.choice(sorted(booked))
            ledger.remove(key)
            del booked[key]
        key = f"minute-{i}"
        a = rng.choice(sorted(_OPEN))
        b = a + rng.randint(1, 13)
        spans = ((a, b, a >= 115),)
        if rng.randrange(6) == 0:
            spans += ((b + 15, b + 20, b + 15 >= 115),)
        crew = tuple(rng.sample(people, rng.choice((1, 1, 2))))
        req = BookingRequest(
            key,
            crew,
            rng.randint(1, 3),
            "S",
            "S",
            spans,
            rng.choice(KINDS),
            rng.choice(((), ("fixture",), ("cart",), ("cart", "fixture"))),
        )
        trial = {**booked, key: req}
        expected = _oracle(trial)
        before = _state(ledger)
        try:
            ledger.book(*req.args())
        except LedgerError as exc:
            outcomes[exc.code] += 1
            assert expected is None, (i, req, exc)
            assert _state(ledger) == before
            expected = _oracle(booked)
        else:
            outcomes["OK"] += 1
            assert expected is not None, (i, req)
            booked = trial
        assert ledger.active("S") == expected.keys()
        for person in people:
            rows, minutes = expected.get(person, ([], (0, 0)))
            assert [(d.start, d.end, d.kind, d.line) for d in ledger.items(person)] == rows
            assert ledger.duty_minutes(person, "S") == minutes
        assert ledger.tools.reservations() == tuple(
            sorted(
                (key, tool, req.segments[0][0], req.segments[-1][1])
                for key, req in booked.items()
                for tool in req.tools
            )
        )
    assert {
        "OK",
        "TOOL_UNAVAILABLE",
        "PERSON_OVERLAP",
        "TRAVEL_INFEASIBLE",
        "ACTIVATION_CAP",
        "OUTSIDE_ADMITTED_WINDOW",
    } <= outcomes.keys()


@pytest.mark.parametrize(
    ("cause", "code"),
    [
        ("same_id", "ASSIGNMENT_EXISTS"),
        ("work", "PERSON_OVERLAP"),
        ("tool", "TOOL_UNAVAILABLE"),
        ("transfer", "TRAVEL_INFEASIBLE"),
        ("new_head", "ACTIVATION_CAP"),
    ],
)
def test_a40_stale_plan_cannot_erase_new_reservations(cause, code):
    ledger = _ledger(cap=2, tools={"cart": 1})
    proposal = _request("next", ("P0", "P1"), 60, 90, tools=("cart",))
    stale = _plan(ledger, proposal, None)
    intervening = {
        "same_id": replace(proposal, crew=("P2",)),
        "work": _request("current", ("P1",), 89, 100),
        "tool": _request("current", ("P2",), 50, 61, tools=("cart",)),
        "transfer": _request("current", ("P0",), 30, 46, line=2),
        "new_head": _request("current", ("P2",), 0, 1),
    }[cause]
    ledger.book(*intervening.args())
    before = _state(ledger)
    with pytest.raises(LedgerError, match=code):
        ledger.commit(stale)
    assert _state(ledger) == before


def test_a40_stale_commit_recomputes_travel_after_removal():
    ledger = _ledger()
    ledger.book(*_request("A", ("P0",), 0, 10, line=1).args())
    ledger.book(*_request("B", ("P0",), 30, 45, line=2).args())
    stale = _plan(ledger, _request("C", ("P0",), 65, 70, line=1), None)
    ledger.remove("B")
    ledger.commit(stale)
    assert {d.assignment_id for d in ledger.items("P0")} == {"A", "C"}
    assert ledger.duty_minutes("P0", "S") == (15, 0)


def test_a36_locked_travel_is_fixed_but_same_shift_derived_transfer_can_move():
    ledger = _ledger()
    p = "P0"
    ledger.add_locked("actual", p, 0, 15, "TRAVEL", 5, "S", "S")
    # This completed trip ends at line 5. A new assignment at line 6 needs another walk.
    _plan(ledger, _request("too early", (p,), 29, 34, line=6), "TRAVEL_INFEASIBLE")
    _plan(ledger, _request("arrival", (p,), 30, 35, line=6), None)
    assert 30 in ledger.free_points(p, "S")
    probe = _request("inside", (p,), 14, 20, line=5)
    assert _code(ledger.person_conflict(p, "S", "S", probe.segments)) == "PERSON_OVERLAP"
    _plan(ledger, probe, "PERSON_OVERLAP")
    ledger.book(*_request("A", (p,), 15, 30, line=5).args())
    ledger.book(*_request("B", (p,), 65, 75, line=6).args())
    assert [(i.start, i.end) for i in ledger.items(p) if i.kind == "TRAVEL"] == [(0, 15), (30, 45)]
    middle = _request("replaces transfer", (p,), 35, 48, line=5)
    assert ledger.person_conflict(p, "S", "S", middle.segments) is None
    ledger.book(*middle.args())
    assert [(i.start, i.end) for i in ledger.items(p) if i.kind == "TRAVEL"] == [(0, 15), (48, 63)]


def test_a36_cross_shift_checks_include_the_new_transfer():
    ledger = _ledger(shifts=(("S1", 0, 110), ("S2", 70, 180)))
    ledger.add_locked("actual", "P0", 70, 80, "WAIT", 1, "S2", "S2")
    ledger.book(*_request("A", ("P0",), 0, 65, shift="S1").args())
    new = _request("B", ("P0",), 80, 95, shift="S1", line=2)
    # A placement-only check passes, but the only legal walk overlaps S2.
    assert ledger.person_conflict("P0", "S1", "S1", new.segments) is None
    _plan(ledger, new, "PERSON_OVERLAP")


def test_a37_activation_tracks_counted_transfer_changed_by_removal():
    ledger = _ledger(counted=("TRAVEL",), cap=1)
    ledger.book(*_request("first", ("P0", "P1"), 0, 10, kind="WAIT").args())
    assert not ledger.active("S")
    ledger.book(*_request("turn", ("P1",), 35, 40, line=2).args())
    assert ledger.active("S") == {"P1"}
    _plan(ledger, _request("too many", ("P0",), 35, 40, line=2), "ACTIVATION_CAP")
    ledger.remove("first")
    assert not ledger.active("S")
    assert ledger.duty_minutes("P1", "S") == (5, 0)


def test_a38_ninth_person_swap_and_nested_transaction_are_atomic():
    ledger = _ledger(tools={"cart": 1})
    owners = _request("all", PEOPLE[:8], 0, 10)
    task_a = _request("A", ("P0",), 30, 50, tools=("cart",))
    task_b = _request("B", ("P1",), 60, 80, tools=("cart",))
    for req in (owners, task_a, task_b):
        ledger.book(*req.args())
    before = _state(ledger)
    with pytest.raises(RuntimeError, match="abort"), ledger.transaction():
        ledger.swap("A", "B", replace(task_a, crew=("P1",)), replace(task_b, crew=("P0",)))
        inner = _state(ledger)
        with pytest.raises(LedgerError, match="ACTIVATION_CAP"):
            ledger.swap("A", "B", task_a, replace(task_b, crew=("P8",)))
        assert _state(ledger) == inner
        with ledger.transaction():
            ledger.remove("B")
            ledger.remove("all")
            ledger.book(*replace(task_b, crew=("P8",)).args())
        raise RuntimeError("abort")
    assert _state(ledger) == before
    # Check the hidden occupancy indexes, not just the visible reservation list.
    ledger.remove("B")
    assert ledger.tools.check("cart", 60, 80) is None
    assert ledger.tools.check("cart", 49, 51) == "TOOL_UNAVAILABLE"
    ledger.book(*task_b.args())
    assert _state(ledger) == before


def test_a40_remove_is_atomic_when_a_replacement_walk_hits_another_shift():
    ledger = _ledger(shifts=(("S1", 0, 120), ("S2", 10, 65)), tools={"cart": 1})
    crew = ("P0", "P1")
    for req in (
        _request("carry", ("P1",), 15, 30, shift="S2"),
        _request("A", crew, 0, 10, shift="S1"),
        _request("B", crew, 40, 50, shift="S1", tools=("cart",)),
        _request("C", crew, 80, 90, shift="S1", line=2),
    ):
        ledger.book(*req.args())
    before = _state(ledger)
    # Removing B moves the earliest transfer from [50,65) to [10,25) for both people.
    # P0 has room. P1 is already physically occupied for ten of those minutes.
    with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
        ledger.remove("B")
    assert _state(ledger) == before


def test_a40_rollback_does_not_make_an_abandoned_plan_current():
    ledger = _ledger()
    with pytest.raises(RuntimeError, match="cancel"), ledger.transaction():
        ledger.book(*_request("temporary", ("P0",), 0, 20).args())
        stale = _plan(ledger, _request("after", ("P0",), 35, 45), None)
        raise RuntimeError("cancel")
    # The ledger has the same number of mutations, but different physical facts.
    ledger.book(*_request("new", ("P0",), 40, 60).args())
    before = _state(ledger)
    with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
        ledger.commit(stale)
    assert _state(ledger) == before


def test_a35_walk_split_between_regular_and_authorized_ot_counts_each_minute_once():
    window = PersonWindow("P0", "S", "S", ((0, 60),), ((60, 75),), 60, 15)
    ledger = DutyLedger({("P0", "S"): window}, TRAVEL, {"S": 1}, (*KINDS, "TRAVEL"))
    ledger.book(*_request("A", ("P0",), 0, 50).args())
    ledger.book("B", ("P0",), 2, "S", "S", ((65, 75, True),))
    assert [(d.start, d.end, d.kind) for d in ledger.items("P0")] == [
        (0, 50, "WORK"),
        (50, 65, "TRAVEL"),
        (65, 75, "WORK"),
    ]
    assert ledger.duty_minutes("P0", "S") == (60, 15)


def test_a36_locked_history_inside_protected_gap_consumes_regular_budget():
    # A protected interval cannot be planned into. Physical history in it still counts.
    window = PersonWindow("P0", "S", "S", ((0, 20), (40, 60)), (), 40, 0)
    ledger = DutyLedger({("P0", "S"): window}, TRAVEL, {"S": 1}, (*KINDS, "TRAVEL"))
    ledger.add_locked("actual", "P0", -15, 30, "TOOL", 1, "S", "S")
    assert ledger.duty_minutes("P0", "S") == (30, 0)
    before = tuple(ledger.items("P0"))
    with pytest.raises(LedgerError, match="REGULAR_CAP"):
        ledger.book(*_request("prior", ("P0",), 40, 51).args())
    assert tuple(ledger.items("P0")) == before
    ledger.book(*_request("prior", ("P0",), 40, 50).args())
    assert ledger.duty_minutes("P0", "S") == (40, 0)


def test_a36_locked_overrun_follows_shift_budget_and_occupancy_follows_utc():
    p = "P0"
    windows = {
        (p, "S3"): PersonWindow(p, "S3", "S3", ((0, 90),), (), 50, 0),
        (p, "S1"): PersonWindow(p, "S1", "S1", ((50, 150),), (), 100, 0),
    }
    ledger = DutyLedger(windows, TRAVEL, {"S3": 1, "S1": 1}, (*KINDS, "TRAVEL"))
    ledger.add_locked("unplanned", p, 0, 60, "WORK", 1, "S3", "S3")
    assert any(issue.startswith("REGULAR_CAP") for issue in ledger.problems)
    _plan(ledger, _request("over budget", (p,), 60, 65, shift="S3"), "REGULAR_CAP")
    _plan(ledger, _request("still busy", (p,), 59, 65, shift="S1"), "PERSON_OVERLAP")
    ledger.book(*_request("available", (p,), 60, 65, shift="S1").args())
    assert ledger.duty_minutes(p, "S3") == (60, 0)
    assert ledger.duty_minutes(p, "S1") == (5, 0)
