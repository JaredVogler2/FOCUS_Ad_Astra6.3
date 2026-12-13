"""A22, A35–A38 and A40. Check physical duty, whole crews and reversible mutations."""

from dataclasses import replace

import pytest

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.engine.ledger import (
    BookingRequest,
    DutyLedger,
    LedgerError,
    PersonWindow,
    ToolCalendar,
    counted_duty_kinds,
    tool_reservation_policy,
)
from focus.engine.travel import TravelPolicy
from focus.policy import PolicyError, load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_pools import DAY, TEAM, _facts, _pools

PEOPLE = tuple(f"P{i}" for i in range(10))


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _ledger(policy, *, people=PEOPLE, cap=8, regular=430, ot=60, tools=None):
    windows = {
        (p, "S"): PersonWindow(p, "S", "team", ((0, 430),), ((430, 490),) if ot else (), regular, ot)
        for p in people
    }
    return DutyLedger(
        windows, TravelPolicy.from_policy(policy), {"team": cap}, counted_duty_kinds(policy), tools
    )


def _s1(policy, ot=60):
    shift = fixture_shift(DAY, 1, ot)
    window = PersonWindow(
        "P", shift.id, "team", shift.regular_windows, shift.ot_windows, shift.regular_cap, ot
    )
    ledger = DutyLedger(
        {("P", shift.id): window},
        TravelPolicy.from_policy(policy),
        {"team": 1},
        counted_duty_kinds(policy),
    )
    return shift, ledger


def _request(name, crew=("P0",), *, start=0, end=10, line=1, kind="WORK", tools=()):
    return BookingRequest(name, crew, line, "S", "team", ((start, end, False),), kind, tools)


def _state(ledger):
    return canonical_bytes(
        (
            ledger.all_items(),
            ledger.bookings(),
            {pool: sorted(ledger.active(pool)) for pool in ledger.pool_caps},
            ledger.tools.reservations(),
            ledger.problems,
        )
    )


def test_a35_transfers_count_against_budget_once(policy):
    for authorized in (60, 0):
        shift, ledger = _s1(policy, authorized)
        s = shift.start
        ledger.book("a", ("P",), 1, shift.id, "team", ((s + 15, s + 150, False),))
        ledger.book(
            "b", ("P",), 2, shift.id, "team", ((s + 165, s + 180, False), (s + 200, s + 285, False))
        )
        finish = BookingRequest(
            "c", ("P",), 1, shift.id, "team", ((s + 330, s + 495, False), (s + 510, s + 530, True))
        )
        if not authorized:
            before = _state(ledger)
            with pytest.raises(LedgerError, match="OUTSIDE_ADMITTED_WINDOW"):
                ledger.book(*finish.args())
            assert _state(ledger) == before
            continue
        ledger.book(*finish.args())
        assert sum(i.minutes for i in ledger.items("P") if i.kind == "WORK") == 420
        assert [(i.start - s, i.end - s) for i in ledger.items("P") if i.kind == "TRAVEL"] == [
            (150, 165),
            (285, 300),
        ]
        assert ledger.duty_minutes("P", shift.id) == (430, 20)


def test_a36_490_allowed_491_rejected(policy):
    shift, ledger = _s1(policy)
    start = shift.next_open(shift.start)
    end, spans = shift.advance(start, 490, ot_allowed=60)
    assert end == shift.end + 60
    req = BookingRequest("full", ("P",), 1, shift.id, "team", spans)
    ledger.book(*req.args())
    assert ledger.duty_minutes("P", shift.id) == (430, 60)
    ledger.remove("full")
    for a, b in ((shift.end, end + 1), (shift.end + 1, end + 1)):
        with pytest.raises(LedgerError, match="OUTSIDE_ADMITTED_WINDOW"):
            ledger.book(*replace(req, segments=spans[:-1] + ((a, b, True),)).args())
    # An unusually long physical OT interval cannot overrule the person's authorization.
    window = replace(ledger.windows["P", shift.id], ot=((shift.end, end + 1),))
    extended = DutyLedger(
        {("P", shift.id): window}, ledger.travel, ledger.pool_caps, ledger.counted_kinds
    )
    with pytest.raises(LedgerError, match="OT_CAP"):
        extended.book(*replace(req, segments=spans[:-1] + ((shift.end, end + 1, True),)).args())
    assert not ledger.all_items() and not extended.all_items()


def test_a36_carry_in_overlap_crosses_shift_labels(policy):
    shift, ledger = _s1(policy)
    s = shift.start
    ledger.add_locked("actual", "P", s - 10, s + 20, "TOOL", 2, "previous S3", None)
    for offset in (10, 15, 19):
        with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
            ledger.book("next", ("P",), 1, shift.id, "team", ((s + offset, s + 40, False),))
    ledger.book("next", ("P",), 1, shift.id, "team", ((s + 20, s + 40, False),))
    assert [i.kind for i in ledger.items("P")] == ["TOOL", "WORK"]
    assert ledger.duty_minutes("P", shift.id) == (20, 0)


@pytest.mark.parametrize(("count", "cap"), [(0, 0), (1, 0), (2, 1), (10, 8)])
def test_a37_activation_caps_0_0_1_8(policy, count, cap):
    facts = _facts(count + 1)
    mark = next(iter(facts.attendance.values()))
    attendance = {**facts.attendance, (DAY, 1, mark.person): replace(mark, present=False)}
    facts = replace(facts, attendance=attendance, roster=(*facts.roster, *facts.roster))
    shift = fixture_shift(DAY, 1)
    book = _pools(facts, policy, shift).book
    pool = book.pool_for(TEAM, shift)
    members = sorted(pool.purpose_members["EXECUTABLE"])
    assert len(members) == pool.cap_denominator_n["EXECUTABLE"] == count
    assert pool.activation_cap["EXECUTABLE"] == cap
    windows = {}
    for person in members:
        entry = book.member(pool.id, person)
        windows[person, shift.id] = PersonWindow(
            person, shift.id, pool.id, entry.regular_windows, (), entry.regular_cap, 0
        )
    ledger = DutyLedger(
        windows, TravelPolicy.from_policy(policy), {pool.id: cap}, counted_duty_kinds(policy)
    )
    _, spans = shift.advance(shift.next_open(shift.start), 430)
    if cap:
        ledger.book("full", members[:cap], 1, shift.id, pool.id, spans)
        assert all(ledger.duty_minutes(p, shift.id) == (430, 0) for p in members[:cap])
    if members:
        with pytest.raises(LedgerError, match="ACTIVATION_CAP"):
            ledger.book("excess", members[cap : cap + 1], 1, shift.id, pool.id, spans)
    with pytest.raises(LedgerError, match="PERSON_NOT_AVAILABLE"):
        ledger.book("absent", (mark.person,), 1, shift.id, pool.id, spans)
    assert ledger.active(pool.id) == set(members[:cap])


def test_a37_reuse_of_active_person_adds_no_head(policy):
    ledger = _ledger(policy, cap=1)
    first = ledger.book(*_request("one").args())
    ledger.book(*_request("two", start=10, end=20, kind="WAIT").args())
    assert ledger.remove("one") == first
    assert ledger.active("team") == {"P0"}
    with pytest.raises(LedgerError, match="ACTIVATION_CAP"):
        ledger.book(*_request("other", ("P1",)).args())
    ledger.remove("two")
    ledger.book(*_request("other", ("P1",)).args())
    assert ledger.active("team") == {"P1"}


def test_a38_ninth_distinct_person_rejected(policy):
    ledger = _ledger(policy)
    ledger.book(*_request("first", PEOPLE[:8]).args())
    a = _request("a", start=10, end=40)
    b = _request("b", ("P1",), start=10, end=40)
    ledger.book(*a.args())
    ledger.book(*b.args())
    before = _state(ledger)
    repair = replace(b, crew=("P8",))
    with pytest.raises(LedgerError, match="ACTIVATION_CAP"):
        ledger.book(*replace(repair, assignment_id="extra").args())
    assert _state(ledger) == before
    with pytest.raises(LedgerError, match="ACTIVATION_CAP"):
        ledger.swap("a", "b", a, repair)
    assert _state(ledger) == before
    with pytest.raises(LedgerError, match="ACTIVATION_CAP"), ledger.transaction():
        ledger.remove("b")
        ledger.book(*repair.args())
    assert _state(ledger) == before


def test_swap_failure_restores_everything(policy):
    ledger = _ledger(policy, tools=ToolCalendar({"lift": 1}))
    ledger.add_locked("actual", "P0", 0, 10, "WAIT", 2, "S", "team")
    a = _request("a", start=25, end=60, line=1, tools=("lift",))
    b = _request("b", ("P1",), start=60, end=90, line=3, tools=("lift",))
    ledger.book(*a.args())
    ledger.book(*b.args())
    before = _state(ledger)
    with pytest.raises(LedgerError, match="TOOL_UNAVAILABLE"):
        ledger.swap("a", "b", replace(a, crew=("P2",)), replace(b, segments=((59, 90, False),)))
    assert _state(ledger) == before
    assert ledger.booking("a").request() == a
    assert ledger.booking("missing") is None
    assert ledger.tools.check("lift", 89, 90) == "TOOL_UNAVAILABLE"
    assert ledger.tools.check("lift", 90, 91) is None
    ledger.swap("a", "b", replace(a, crew=("P1",)), replace(b, crew=("P0",)))
    assert ledger.booking("a").crew == ("P1",) and ledger.booking("b").crew == ("P0",)


def test_locked_overrun_is_recorded_not_rejected(policy):
    ledger = _ledger(policy, regular=100)
    ledger.add_locked("carry", "P0", -25, 101, "TRAVEL", 1, "S", "team")
    assert ledger.problems == ["REGULAR_CAP: locked duty carry"]
    assert ledger.active("team") == {"P0"}
    assert ledger.duty_minutes("P0", "S") == (101, 0)
    assert ledger.items("P0")[0].locked
    with pytest.raises(LedgerError, match="REGULAR_CAP"):
        ledger.book(*_request("next", start=101, end=110).args())
    ledger.book(*_request("unaffected", ("P1",)).args())


def test_locked_history_preserves_unknown_kinds_and_nested_rollback(policy):
    ledger = _ledger(policy, cap=1)
    ledger.add_locked("carry", "P0", 0, 10, "UNMAPPED", None, "S", "team")
    assert ledger.problems == ["CARRY_IN_KIND_UNKNOWN: carry"]
    assert ledger.items("P0")[0].kind == "OTHER"
    before = _state(ledger)
    with pytest.raises(RuntimeError), ledger.transaction():
        with ledger.transaction():
            ledger.add_locked("second", "P1", 0, 10, "OTHER", None, "S", "team")
        assert ledger.problems[-1].startswith("ACTIVATION_CAP:")
        raise RuntimeError
    assert _state(ledger) == before


@pytest.mark.parametrize("kind", ("WORK", "WAIT", "TOOL", "OTHER", "TRAVEL"))
def test_locked_duty_activates_the_admitted_pool_without_a_source_pool(policy, kind):
    ledger = _ledger(policy, cap=1)
    ledger.add_locked("actual", "P0", 0, 10, kind, None, "S", None)
    (item,) = ledger.items("P0")
    assert item.locked and item.kind == kind and item.pool_id == "team"
    assert ledger.active("team") == {"P0"}
    with pytest.raises(LedgerError, match="ACTIVATION_CAP"):
        ledger.book(*_request("ninth", ("P1",)).args())


@pytest.mark.parametrize("kind", ("WORK", "WAIT"))
def test_missing_target_cannot_bypass_travel(policy, kind):
    ledger = _ledger(policy)
    ledger.add_locked("known", "P0", 0, 10, "WORK", 1, "S", None)
    before = _state(ledger)
    with pytest.raises(LedgerError, match="DUTY_TARGET_UNKNOWN"):
        ledger.book(*_request("missing", start=10, end=20, line=None, kind=kind).args())
    assert _state(ledger) == before


def test_overlapping_history_cannot_hide_a_longer_cross_shift_block(policy):
    ledger = _ledger(policy)
    ledger.add_locked("long", "P0", -10, 100, "WORK", 1, "prior", None)
    ledger.add_locked("short", "P0", 10, 20, "WAIT", 1, "prior", None)
    assert len(ledger.items("P0")) == 2
    assert ledger.problems[0].startswith("PERSON_OVERLAP:")
    with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
        ledger.book(*_request("new", start=2, end=9).args())


@pytest.mark.parametrize("kind", ("TRAVEL", "CARRY_IN", "MISSING"))
def test_candidate_must_not_invent_history_or_transfers(policy, kind):
    ledger = _ledger(policy)
    with pytest.raises(LedgerError, match="DUTY_KIND_INVALID"):
        ledger.book(*_request("bad", kind=kind).args())
    assert not ledger.all_items()


@pytest.mark.parametrize("authorized", [0, 60])
def test_cutoff_equality_allowed_plus_one_rejected(policy, authorized):
    shift, ledger = _s1(policy, authorized)
    cutoff = shift.cutoff_instant
    assert shift.valid_start(cutoff - 1) and shift.valid_start(cutoff)
    assert not shift.valid_start(cutoff + 1)
    _, segments = shift.advance(cutoff, 30)
    ledger.book("cut", ("P",), 1, shift.id, "team", segments)
    assert ledger.duty_minutes("P", shift.id) == (30, 0)


def test_ot_does_not_move_cutoff(policy):
    ordinary, _ = _s1(policy, 0)
    extended, ledger = _s1(policy, 60)
    cutoff = ordinary.cutoff_instant
    assert extended.cutoff_instant == cutoff and not extended.valid_start(cutoff + 1)
    assert ordinary.advance(cutoff, 90) is None
    _, segments = extended.advance(cutoff, 90, ot_allowed=60)
    ledger.book("cut", ("P",), 1, extended.id, "team", segments)
    assert ledger.duty_minutes("P", extended.id) == (30, 60)


@pytest.mark.parametrize(
    ("key", "value", "reader"),
    [
        ("tools.reservation_policy", "ASSUME_AVAILABLE", tool_reservation_policy),
        ("activation.counted_duty_kinds", ("BROKEN",), counted_duty_kinds),
    ],
)
def test_unsupported_resource_policy_rejected(policy, key, value, reader):
    changed = replace(policy, values={**policy.values, key: replace(policy.raw(key), value=value)})
    with pytest.raises(PolicyError) as error:
        reader(changed)
    assert error.value.code == "POLICY_VALUE_FORBIDDEN"


@pytest.mark.parametrize(
    "bad", [(), ((0, 0, False),), ((1, 3, False), (2, 4, False)), ((0, 5, 0),), ((True, 2, False),)]
)
def test_bad_segments_never_claim_duty(policy, bad):
    ledger = _ledger(policy)
    with pytest.raises(LedgerError, match="SEGMENTS_INVALID"):
        ledger.book(*replace(_request("bad"), segments=bad).args())
    assert not ledger.bookings() and not ledger.all_items()
