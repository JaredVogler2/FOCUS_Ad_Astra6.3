"""Stage 17 mode precedence, elapsed shift lead and exact repair comparisons."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from focus.codec import NaiveDatetimeError, canonical_bytes, strict_loads
from focus.config import load_settings
from focus.economics.types import Completion, CostSummary, ObjectiveKey
from focus.engine.incumbent import IncumbentPlan
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer.greedy import DecodeResult
from focus.engine.max.optimizer.orchestrator import Evaluation
from focus.engine.max.optimizer.planning import (
    PlanningDecision,
    ShiftRef,
    choose_mode,
    drift,
    drift_enabled,
    target_shift,
)
from focus.engine.travel import TravelPolicy
from focus.ids import digest_id
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _change(policy, key, value):
    setting = replace(policy.raw(key), value=value)
    return replace(policy, values={**policy.values, key: setting})


def _previous(policy, cutoff):
    return IncumbentPlan(
        digest_id("PLN", ("planning-mode", cutoff)),
        policy.scope,
        "EXECUTABLE",
        policy.policy_id,
        cutoff,
        "fixture-demo",
        "FIXTURE",
        (),
    )


def test_choose_mode_auto_rules(policy):
    cut = datetime(2026, 10, 26, 17, 50, tzinfo=UTC)
    fresh = _previous(policy, cut - timedelta(hours=8))
    older = _previous(policy, cut - timedelta(hours=13))
    active = PlanningDecision("auto", "REPAIR", "AUTO_REPAIR")
    daily = PlanningDecision("auto", "FULL_SOLVE", "FULL_SOLVE_SHIFT")
    assert choose_mode(None, policy, fresh, 1, cut) == daily
    assert choose_mode("auto", policy, older, 1, cut) == daily
    assert choose_mode(None, policy, fresh, 2, cut) == active
    assert choose_mode("auto", policy, fresh, 3, cut) == active
    assert choose_mode("auto", policy, older, 2, cut) == PlanningDecision(
        "auto", "FULL_SOLVE", "INCUMBENT_TOO_OLD"
    )
    for mode in ("auto", "repair"):
        assert choose_mode(mode, policy, None, 1, cut) == PlanningDecision(
            mode, "FULL_SOLVE", "REPAIR_NO_INCUMBENT"
        )
    assert choose_mode("full", policy, None, 2, cut) == PlanningDecision(
        "full", "FULL_SOLVE", "REQUESTED_FULL"
    )
    assert choose_mode("repair", policy, older, 1, cut) == PlanningDecision(
        "repair", "REPAIR", "REQUESTED_REPAIR"
    )
    with pytest.raises(ValueError, match="INVALID_PLANNING_MODE"):
        choose_mode("other", policy, fresh, 1, cut)


def test_policy_drives_default_daily_selection_and_drift_switch(policy):
    cut = datetime(2026, 10, 26, 17, 50, tzinfo=UTC)
    fresh = _previous(policy, cut - timedelta(hours=8))
    changed = _change(policy, "planning.full_solve_shifts", (2, 3))
    assert choose_mode(None, changed, fresh, 1, cut).reason == "AUTO_REPAIR"
    assert choose_mode(None, changed, fresh, 3, cut).reason == "FULL_SOLVE_SHIFT"
    changed = _change(policy, "planning.default_mode", "full")
    assert choose_mode(None, changed, fresh, 2, cut).reason == "REQUESTED_FULL"
    assert choose_mode("repair", changed, fresh, 2, cut).reason == "REQUESTED_REPAIR"
    assert drift_enabled(policy)
    assert not drift_enabled(_change(policy, "planning.drift_check", False))


def test_incumbent_age_uses_physical_hours_and_includes_limit(policy):
    zone = ZoneInfo("America/New_York")
    # Spring skips an hour, so a thirteen-hour wall gap is exactly twelve elapsed hours.
    start = datetime(2026, 3, 7, 18, tzinfo=zone)
    cut = datetime(2026, 3, 8, 7, tzinfo=zone)
    plan = _previous(policy, start)
    assert choose_mode("auto", policy, plan, 2, cut).reason == "AUTO_REPAIR"
    assert choose_mode("auto", policy, plan, 2, cut + timedelta(microseconds=1)).reason == (
        "INCUMBENT_TOO_OLD"
    )
    # Fall repeats an hour and pushes a twelve-hour wall gap over the limit.
    start = datetime(2026, 10, 31, 19, tzinfo=zone)
    cut = datetime(2026, 11, 1, 7, tzinfo=zone)
    assert choose_mode("auto", policy, _previous(policy, start), 2, cut).reason == ("INCUMBENT_TOO_OLD")


@pytest.mark.parametrize(
    ("local_cut", "shift", "day", "utc_start"),
    [
        ("2026-10-26 05:40", 1, "2026-10-26", "2026-10-26 10:00"),
        ("2026-10-26 13:50", 2, "2026-10-26", "2026-10-26 18:30"),
        ("2026-10-26 22:20", 3, "2026-10-26", "2026-10-27 03:00"),
        ("2026-10-27 03:00", 3, "2026-10-26", "2026-10-27 03:00"),
        ("2026-10-27 04:59:59", 3, "2026-10-26", "2026-10-27 03:00"),
        ("2026-10-27 05:00", 1, "2026-10-27", "2026-10-27 10:00"),
    ],
)
def test_target_shift_from_cutoff_lead(policy, local_cut, shift, day, utc_start):
    cut = datetime.fromisoformat(local_cut).replace(tzinfo=ZoneInfo("America/New_York"))
    expected = ShiftRef(
        date.fromisoformat(day), shift, datetime.fromisoformat(utc_start).replace(tzinfo=UTC)
    )
    assert target_shift(cut, policy) == target_shift(cut.astimezone(UTC), policy) == expected


def test_target_shift_dst_lead_and_start_date(policy):
    zone = ZoneInfo("America/New_York")
    long_lead = _change(policy, "planning.cutoff_lead_minutes", 300)
    # Five elapsed hours after 00:30 cross the spring gap, reaching 06:30 in S1.
    assert target_shift(datetime(2026, 3, 8, 0, 30, tzinfo=zone), long_lead) == ShiftRef(
        date(2026, 3, 8), 1, datetime(2026, 3, 8, 10, tzinfo=UTC)
    )
    # Six elapsed hours after 00:30 cross two fall 01:30s, reaching 05:30 in S3.
    long_lead = _change(policy, "planning.cutoff_lead_minutes", 360)
    assert target_shift(datetime(2026, 11, 1, 0, 30, tzinfo=zone), long_lead) == ShiftRef(
        date(2026, 10, 31), 3, datetime(2026, 11, 1, 3, tzinfo=UTC)
    )
    with pytest.raises(NaiveDatetimeError):
        target_shift(datetime(2026, 3, 8), policy)


def _evaluation(policy, minutes, cents, *, deferred=0, unpriced=()):
    ledger = DutyLedger({}, TravelPolicy.from_policy(policy), {}, ("WORK",))
    decode = DecodeResult(ledger, deferred={str(i): "UNPLACED" for i in range(deferred)})
    completions = {
        line: Completion(line, "UNKNOWN" if t is None else "KNOWN", t, None, None)
        for line, t in minutes.items()
    }
    unknown = frozenset(unpriced) | frozenset(k for k, t in minutes.items() if t is None)
    summary = CostSummary(cents, Fraction(0), frozenset(minutes) - unknown, frozenset(), unknown, {})
    return Evaluation(decode, "EXECUTABLE", {}, completions, {}, summary, ObjectiveKey((), unknown, {}))


def test_drift_record_on_auto_full_solve(policy):
    # Preserve a subcent delta above the range where a binary float resolves adjacent cents.
    amount = Fraction(10**19, 3)
    repair = _evaluation(policy, {4: None, 3: 500, 2: None, 1: 2441}, amount, deferred=3)
    full = _evaluation(policy, {1: 1000, 2: None, 3: 700, 4: None}, amount - Fraction(1, 7), deferred=2)
    result = drift(repair, full, 0.125)
    assert result == {
        "repair_controllable_known_cents": amount,
        "full_controllable_known_cents": amount - Fraction(1, 7),
        "controllable_delta_cents": Fraction(1, 7),
        "costs_comparable": True,
        "repair_unknown_aircraft": (2, 4),
        "full_unknown_aircraft": (2, 4),
        "repair_deferred_phases": 3,
        "full_deferred_phases": 2,
        "aircraft_completion_moved": 2,
        "max_completion_days_moved": Fraction(1441, 1440),
        "repair_seconds": Fraction(1, 8),
    }
    assert strict_loads(canonical_bytes(result))["controllable_delta_cents"] == {"num": 1, "den": 7}
    assert drift(full, repair, Fraction(1, 10))["controllable_delta_cents"] == Fraction(-1, 7)


def test_equal_numbers_of_unknown_completions_can_hide_different_aircraft(policy):
    # Both plans have the same unpriced lines. Their missing completion sets differ.
    repair = _evaluation(policy, {2: None, 1: 700, 3: 520}, Fraction(4), unpriced=(1,))
    full = _evaluation(policy, {1: None, 2: 700, 3: 520}, Fraction(9), unpriced=(2,))
    assert repair.summary.unknown_lines == full.summary.unknown_lines
    record = drift(repair, full, 0)
    assert record["repair_unknown_aircraft"] == (2,)
    assert record["full_unknown_aircraft"] == (1,)
    assert not record["costs_comparable"]
    assert record["aircraft_completion_moved"] == record["max_completion_days_moved"] == 0
    assert record["controllable_delta_cents"] == -5


def test_drift_allows_conditional_minutes_and_excludes_no_open_work(policy):
    repair = _evaluation(policy, {1: 200, 2: 0}, Fraction())
    full = _evaluation(policy, {1: 201, 2: 0}, Fraction())
    for candidate in (repair, full):
        candidate.completions[1] = replace(candidate.completions[1], state="CONDITIONAL")
        candidate.completions[2] = Completion(2, "NO_OPEN_WORK", None, None, None)
    result = drift(repair, full, Fraction(1, 50))
    assert result["repair_unknown_aircraft"] == result["full_unknown_aircraft"] == ()
    assert result["aircraft_completion_moved"] == 1
    assert result["max_completion_days_moved"] == Fraction(1, 1440)
    with pytest.raises(ValueError, match="DRIFT_AIRCRAFT_MISMATCH"):
        drift(repair, _evaluation(policy, {1: 200}, Fraction()), 0)
