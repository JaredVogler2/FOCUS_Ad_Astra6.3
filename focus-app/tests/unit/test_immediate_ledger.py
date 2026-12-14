"""Immediate slot placement must equal selecting a proposal and committing it separately."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.engine.crew_selection import choose_crew
from focus.engine.duty_types import LedgerError
from focus.engine.max.optimizer.slots import Slot
from focus.policy import load_policy_set
from tests.unit.test_crew_selection import _choose, _multirole
from tests.unit.test_fast_single_crew import _request
from tests.unit.test_outgoing_transfer import trial_search


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _setup(policy, *, count=1, start=50, line=2, duration=20):
    search, phase, _ = trial_search(
        policy, count=count, duration=duration, line=line, exhaustive=False, starts=()
    )
    shift = search.shifts(line)[0]
    segments = shift.advance(shift.start + start, duration)[1]
    return search, phase, Slot(shift, "team", segments)


def _probe(search, phase, slot, **options):
    role = phase.role_demands[0]
    return choose_crew(
        search.ctx,
        search.ledger,
        phase_id=phase.id,
        assignment_id="probe",
        line=phase.line,
        team=role.team,
        shift_id=slot.shift.id,
        pool_id=slot.pool,
        count=role.count,
        bundle=role.bundle,
        segments=slot.segments,
        window=(slot.shift.start, slot.shift.end),
        _reuse=search._cache,
        _booking_only=True,
        **options,
    )


def _state(ledger):
    return (
        ledger.all_items(),
        ledger.bookings(),
        ledger.active("team"),
        ledger.tools.reservations(),
        tuple(ledger.problems),
    )


@pytest.mark.parametrize("seats", [1, 2, 3])
@pytest.mark.parametrize("start", [50, 175])
def test_one_ledger_plan_and_identical_rows_including_walks_and_breaks(policy, seats, start):
    search, phase, slot = _setup(policy, count=seats, start=start)
    ledger = search.ledger
    t = slot.shift.regular_windows[0][0]
    for person in "abcd":
        ledger.book(person, (person,), 1, slot.shift.id, "team", ((t, t + 15, False),))
    original = _state(ledger)
    proposal, reason = _probe(search, phase, slot)
    assert reason == "SELECTED" and _state(ledger) == original
    with pytest.raises(RuntimeError, match="undo"), ledger.transaction():
        ledger.commit(proposal.booking)
        expected = _state(ledger)
        raise RuntimeError("undo")
    assert _state(ledger) == original
    with (
        patch.object(ledger, "plan", wraps=ledger.plan) as plan,
        patch.object(ledger, "commit", wraps=ledger.commit) as commit,
    ):
        booking, reason = search.book(phase, slot, "probe")
        assert reason == "" and booking == proposal.booking
        assert ledger.booking("probe") is booking
        assert plan.call_count == 1 and not commit.called
    assert _state(ledger) == expected
    assert sum(d.kind == "TRAVEL" for d in ledger.all_items()) == seats
    assert len(booking.segments) == (2 if start == 175 else 1)
    with pytest.raises(LedgerError, match="ASSIGNMENT_EXISTS"):
        ledger.commit(proposal.booking)


def test_rollback_and_cross_shift_overlap_preserve_stale_proposal_checks(policy):
    search, phase, slot = _setup(policy)
    ledger = search.ledger
    initial = _state(ledger)
    old, _ = _probe(search, phase, slot)
    with pytest.raises(RuntimeError, match="undo"), ledger.transaction():
        booking, _ = search.book(phase, slot, "new")
        assert booking.crew == old.crew
        with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
            ledger.commit(old.booking)
        raise RuntimeError("undo")
    assert _state(ledger) == initial
    t = slot.segments[0][0]
    ledger.add_locked("carry", old.crew[0], t, t + 1, "OTHER", 2, "previous", None)
    with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
        ledger.commit(old.booking)
    selected, _ = search.book(phase, slot, "after")
    assert old.crew[0] not in selected.crew


def test_failed_first_walk_keeps_full_fallback_and_leaves_no_partial_work(policy):
    search, phase, slot = _setup(policy, count=2)
    ledger = search.ledger
    t = slot.shift.regular_windows[0][0]
    ledger.book("earlier", ("b",), 1, slot.shift.id, "team", ((t, t + 30, False),))
    # The first ranked combination contains a member who cannot reach the new line.
    search.ctx._reserve = {(p, slot.shift.id): 1 for p in "cd"}
    expected, _ = _probe(search, phase, slot)
    assert expected.crew == ("a", "c")
    with (
        patch.object(ledger, "book", wraps=ledger.book) as book,
        patch.object(ledger, "commit", wraps=ledger.commit) as commit,
    ):
        actual, reason = search.book(phase, slot, "probe")
        assert actual == expected.booking and reason == ""
        assert book.call_args.args[1] == ("a", "b")
        commit.assert_called_once_with(expected.booking)
    assert "b" not in actual.crew and len(ledger.items("b")) == 1
    assert set(ledger.bookings()) == {"earlier", "probe"}


def test_no_crew_and_cap_failures_leave_the_ledger_unchanged(policy):
    search, phase, slot = _setup(policy, count=2)
    ledger = search.ledger
    ledger.pool_caps = {"team": 1}
    before = _state(ledger)
    assert search.book(phase, slot, "next")[1].startswith("ACTIVATION_CAP")
    assert _state(ledger) == before
    ledger.pool_caps = {"team": 4}
    t = slot.shift.regular_windows[0][0]
    ledger.book("too_late", tuple("abcd"), 1, slot.shift.id, "team", ((t, t + 30, False),))
    before = _state(ledger)
    assert search.book(phase, slot, "next") == (None, "CREW_UNAVAILABLE: 0 of 2 free")
    assert _state(ledger) == before


@pytest.mark.parametrize("kind", ["exact", "inspection", "tool", "mixed"])
def test_only_ordinary_first_ranked_work_can_commit_immediately(policy, kind):
    search, phase, slot = _setup(policy)
    ledger = search.ledger
    with patch.object(ledger, "book", wraps=ledger.book) as immediate:
        if kind == "exact":
            proposal, reason = _probe(search, phase, slot, exact_crew=("b",), _book_first=True)
            assert proposal.crew == ("b",) and reason == "EXACT_CREW"
        elif kind == "inspection":
            phase.kind = "IP_QA"
            phase.retained_crew_from = "missing"
            search.result.placements["missing"] = SimpleNamespace(
                phase_id="missing", assignment_id="absent"
            )
            assert search.book(phase, slot, "ip") == (None, "WAIT_DUTY_INFEASIBLE")
        elif kind == "tool":
            choice, reason = _probe(search, phase, slot, tools=("missing",), _book_first=True)
            assert choice is None and reason.startswith("TOOL_UNKNOWN")
        else:
            cut = _multirole(policy)
            choice, reason = _choose(
                cut, **_request(cut), count=3, _booking_only=True, _book_first=True
            )
            assert choice.crew == ("b", "c", "a") and reason == "SELECTED"
            assert not cut[1].bookings()
        assert not immediate.called and not ledger.bookings()
