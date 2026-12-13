"""Atomic retained crew, split windows and failure isolation for in-process QA."""

from dataclasses import replace
from datetime import date

import pytest

from focus.calendar import ShiftPolicy, build_shift
from focus.config import load_settings
from focus.contracts.runs import Phase, RoleDemand
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.inspection_duty import commit_inspection
from focus.engine.ledger import DutyLedger
from focus.engine.tools import ToolCalendar
from focus.engine.travel import TravelPolicy
from focus.ids import JobKey, PhaseKey
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def setup():
    policy = load_policy_set(load_settings({})).planning
    shift = build_shift(date(2026, 10, 26), 1, ShiftPolicy.from_policy(policy), "DEMO")
    key = PhaseKey(JobKey("DEMO", "787", 1303, "ROOT", None, None, None, None), "IP_QA", 0)
    prior = PhaseKey(key.job, "WORK", 0).transport_id
    phase = Phase(
        key,
        key.transport_id,
        key.job.transport_id,
        key.job.line,
        "IP_QA",
        0,
        1,
        20,
        20,
        100,
        (RoleDemand("QA", "INSPECTOR", 1, None),),
        "OPEN",
        None,
        None,
        False,
        None,
        40,
        "DEMO",
        prior,
        "inspect",
    )
    return policy, shift, phase


def _proposals(setup, *, cap=430, begin=15, inspect=75):
    policy, shift, phase = setup
    windows = {
        (p, shift.id): PersonWindow(
            p,
            shift.id,
            "QA" if p == "q" else "PROD",
            shift.regular_windows,
            (),
            cap if p == "b" else shift.regular_cap,
            0,
        )
        for p in "abq"
    }
    ledger = DutyLedger(
        windows,
        TravelPolicy.from_policy(policy),
        {"QA": 1, "PROD": 2},
        ("WORK", "WAIT", "TRAVEL"),
        ToolCalendar({"meter": 1}),
    )

    def minutes(offset, elapsed):
        return ((shift.start + offset, shift.start + offset + elapsed, False),)

    work = ledger.book("work", ("a", "b"), phase.line, shift.id, "PROD", minutes(begin, 40))
    inspection = ledger.plan(
        "ip", ("q",), phase.line, shift.id, "QA", minutes(inspect, 20), tools=("meter",)
    )
    return ledger, inspection, {phase.retained_crew_from: work.assignment_id}


def test_a33_every_mechanic_waits_from_work_end_to_inspection_end(setup):
    _, shift, phase = setup
    ledger, inspector, index = _proposals(setup)
    wait = commit_inspection(ledger, phase, inspector, shift, index)
    assert wait.kind == "WAIT" and wait.crew == ("a", "b") and wait.pool_id == "PROD"
    assert wait.segments == ((shift.start + 55, shift.start + 95, False),)
    assert ledger.duty_minutes("q", shift.id) == (20, 0)
    assert all(ledger.duty_minutes(p, shift.id) == (80, 0) for p in "ab")
    assert len(ledger.tools.reservations()) == 1
    with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
        ledger.book("other", ("q",), 1304, shift.id, "QA", inspector.segments)


def test_a33_wait_skips_only_the_protected_break(setup):
    _, shift, phase = setup
    ledger, inspector, index = _proposals(setup, begin=130, inspect=210)
    wait = commit_inspection(ledger, phase, inspector, shift, index)
    assert [(a - shift.start, b - shift.start, ot) for a, b, ot in wait.segments] == [
        (170, 180, False),
        (200, 230, False),
    ]
    assert all(ledger.duty_minutes(p, shift.id) == (80, 0) for p in "ab")


def test_a33_failed_last_retained_member_releases_inspector_and_tool(setup):
    _, shift, phase = setup
    ledger, inspector, index = _proposals(setup, cap=79)
    before = ledger.all_items()
    with pytest.raises(LedgerError, match="WAIT_DUTY_INFEASIBLE: REGULAR_CAP"):
        commit_inspection(ledger, phase, inspector, shift, index)
    assert ledger.all_items() == before and not ledger.active("QA")
    assert set(ledger.bookings()) == {"work"} and not ledger.tools.reservations()
    assert (
        commit_inspection(ledger, replace(phase, retained_crew_from=None), inspector, shift, index)
        is None
    )
    assert set(ledger.bookings()) == {"work", "ip"}


def test_a33_missing_or_overlapping_predecessor_fails_closed(setup):
    _, shift, phase = setup
    ledger, inspector, index = _proposals(setup, inspect=50)
    for previous in ({}, index):
        with pytest.raises(LedgerError, match="WAIT_DUTY_INFEASIBLE"):
            commit_inspection(ledger, phase, inspector, shift, previous)
    assert set(ledger.bookings()) == {"work"} and not ledger.tools.reservations()
