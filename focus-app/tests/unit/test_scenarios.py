"""P29-04, A64 and A65 on admitted, named demo work."""

from dataclasses import replace
from datetime import UTC, datetime
from fractions import Fraction
from math import ceil

import pytest

from focus.analytics.scenario_changes import (
    FIELDS,
    ScenarioChangeError,
    apply_changes,
    normalize_changes,
)
from focus.data.holdings import synthetic_holdings
from focus.data.parts import release_floor
from focus.economics.registry import EconomicsRegistry
from focus.engine.model import EngineContext
from focus.web.input_contract import SCENARIO_FIELDS
from tests.unit.test_decoder import _check, _decode
from tests.unit.test_engine_context import S1, snapshot
from tests.unit.test_validation_core import _change, _receipt, candidate, inp

__all__ = ["candidate", "inp", "snapshot"]

DAY = "2026-10-26"
ADD = {"type": "virtual_staffing", "team": "MHE", "date": DAY, "shift": 1, "add": 1}
TRAVEL = {"type": "travel_minutes", "changed_aircraft_minutes": 0}
DURATION = {"type": "duration_statistic", "statistic": "P90"}
COST = {"type": "daily_cost", "line": 1301, "daily_rate_cents": 12345}
CLOSE = {"type": "calendar_day", "line": 1301, "date": DAY, "status": "NONWORKING"}
ETA = {
    "type": "eta_forecast",
    "release_id": "REL-" + "f" * 64,
    "forecast_at": "2026-10-26T05:01:02-07:00",
}
RANK = {"type": "task_priority", "job_id": "JOB-" + "f" * 64, "rank": 1}


def _apply(snapshot, *changes):
    return apply_changes(replace(snapshot, namespace="SCENARIO"), changes, snapshot.policy)


def test_scenario_changes_allowlisted(snapshot):
    assert FIELDS == {k: frozenset(v) for k, v in SCENARIO_FIELDS.items()}
    jobs = snapshot.census.job_index
    a1 = jobs[1301, "DEMO-1301-A1"]
    milestone = snapshot.sections["parts"].releases[0]
    raw = [
        ADD,
        TRAVEL,
        DURATION,
        COST,
        CLOSE,
        dict(ETA, release_id=milestone.id),
        dict(RANK, job_id=a1),
    ]
    assert {x["type"] for x in raw} == set(FIELDS)
    changes = normalize_changes(raw)
    assert tuple(raw) == changes
    with pytest.raises(TypeError):
        changes[0]["add"] = 9
    changed, policy = _apply(snapshot, *changes)
    assert changed.policy is policy and policy.policy_id == snapshot.policy_id
    assert policy.content_document == snapshot.policy.content_document
    scenario = EngineContext.build(changed, policy, "SCENARIO")
    assert scenario.travel.changed_aircraft_minutes == 0
    assert scenario.calendar.eligible(1301, scenario.shifts[S1]).status != "allowed"
    assert scenario.calendar.eligible(1302, scenario.shifts[S1]).status == "allowed"
    assert (
        changed.sections["calendars"].calendars[1301].days
        != snapshot.sections["calendars"].calendars[1301].days
    )
    assert changed.sections["scenario_priority"] == {a1: 1}
    assert len(scenario.pool_members(scenario.pool_for("MHE", S1).id)) == 11
    assert changed.sections["parts"].releases == changed.sections["graph"].release_milestones
    moved = changed.sections["parts"].releases[0]
    assert moved.forecast_at == datetime(2026, 10, 26, 12, 2, tzinfo=UTC)
    assert moved.status == "CONDITIONAL" and moved.ready_at is None
    assert release_floor(moved, "EXECUTABLE")[0] is None and release_floor(moved, "SCENARIO")[1]
    assert changed.sections["parts"].shortages[0].received_at is None
    assert not any(
        milestone.forecast_at.isoformat() in reason
        for job in milestone.scope_keys
        for reason in changed.dispositions.reasons(job, "executable_only")
    )
    assert policy.str("duration.default_statistic") == "P90"
    assert snapshot.policy.str("duration.default_statistic") == "P75"
    terms = changed.sections["economics"]
    term = terms[1301]
    assert term.authority == "SCENARIO_ASSUMED"
    assert not any(
        (term.contract_key, term.term_id, term.assignment_id, term.selector, term.rate_table_id)
    )
    assert term.due_minute == snapshot.sections["economics"][1301].due_minute
    assert EconomicsRegistry(terms, policy).penalty(1301, term.due_minute + 1) == Fraction(12345, 1440)
    assert snapshot.sections["economics"][1301].authority != term.authority
    assert snapshot.policy.int("travel.changed_aircraft_minutes") == 15
    assert snapshot.sections["parts"].releases[0] == milestone
    assert snapshot.sections["workforce"] is changed.sections["workforce"]
    assert "scenario_priority" not in snapshot.sections
    receipt = _check(scenario, _decode(scenario))
    assert receipt.valid and not receipt.required_skips, receipt.violations


def test_normalization_and_application_reject_tampering(snapshot):
    for item in (ADD, TRAVEL, DURATION, COST, CLOSE, ETA, RANK):
        for spoof in (
            {"approved": True},
            {"mock_data": False},
            {"purpose": "EXECUTABLE"},
            {"executable": True},
        ):
            with pytest.raises(ScenarioChangeError, match="^UNSUPPORTED_CHANGE$"):
                _apply(snapshot, item | spoof)
        for field in item:
            with pytest.raises(ScenarioChangeError, match="^UNSUPPORTED_CHANGE$"):
                normalize_changes([{k: v for k, v in item.items() if k != field}])
    for bad in ([], None, {}, [None], [{}], [{"type": []}], [ADD] * 21, [TRAVEL] * 2, [DURATION] * 2):
        with pytest.raises(ScenarioChangeError, match="^UNSUPPORTED_CHANGE$"):
            normalize_changes(bad)
    for bad in (
        dict(ADD, add=True),
        dict(ADD, add=11),
        dict(ADD, shift=0),
        dict(ADD, shift=4),
        dict(ADD, date="2026-02-29"),
        dict(ADD, date="20261026"),
        dict(ADD, team="bad!"),
        dict(TRAVEL, changed_aircraft_minutes=241),
        dict(TRAVEL, changed_aircraft_minutes=False),
        dict(DURATION, statistic="P95"),
        dict(COST, line=0),
        dict(COST, daily_rate_cents=10**12 + 1),
        dict(CLOSE, status="OPEN"),
        dict(ETA, forecast_at="2026-10-26T15:00:00"),
        dict(ETA, release_id=RANK["job_id"]),
        dict(RANK, rank=21),
        dict(RANK, rank=1.0),
        dict(RANK, job_id="JOB-" + "F" * 64),
        dict(ADD, type="approve"),
    ):
        with pytest.raises(ScenarioChangeError, match="^UNSUPPORTED_CHANGE$"):
            normalize_changes([bad])
    assert len(normalize_changes([ADD] * 20)) == 20
    for bad in (
        dict(ADD, team="absent"),
        dict(ADD, date="2126-10-26"),
        dict(COST, line=888),
        dict(CLOSE, date="2126-10-26"),
        ETA,
        RANK,
    ):
        with pytest.raises(ScenarioChangeError, match="^UNSUPPORTED_CHANGE$"):
            _apply(snapshot, bad)
    with pytest.raises(ScenarioChangeError, match="POLICY_MISMATCH"):
        apply_changes(
            replace(snapshot, namespace="SCENARIO", policy_id="POL-" + "a" * 64), [ADD], snapshot.policy
        )


def test_forecast_cannot_move_receipt_or_undo_reopening(snapshot):
    parts = snapshot.sections["parts"]
    release = parts.releases[0]
    eta = dict(ETA, release_id=release.id)

    def variant(milestone):
        sections = {
            **snapshot.sections,
            "parts": replace(parts, releases=(milestone,)),
            "graph": replace(snapshot.sections["graph"], release_milestones=(milestone,)),
        }
        return replace(snapshot, sections=sections)

    confirmed = replace(
        release, status="CONFIRMED", precision="TIMESTAMP", ready_at=release.forecast_at
    )
    with pytest.raises(ScenarioChangeError, match="^RELEASE_CONFIRMED$"):
        _apply(variant(confirmed), eta)
    reopened = replace(
        release, status="UNKNOWN", precision="NONE", forecast_at=None, reopened_at=release.forecast_at
    )
    changed, _ = _apply(variant(reopened), eta)
    moved = changed.sections["parts"].releases[0]
    assert moved.status == "REVOKED" and moved.ready_at is None
    assert moved.forecast_at == reopened.reopened_at


@pytest.mark.parametrize("name", ["P50", "P55", "MEAN", "P75", "P90"])
def test_persisted_statistic_controls_phase_elapsed_and_effort_only(snapshot, name):
    changed, _ = _apply(snapshot, dict(DURATION, statistic=name))
    old = snapshot.sections["durations"]
    new = changed.sections["durations"]
    stats = {x.id: x for x in old.statistics}
    for stat in new.statistics:
        prior = stats[stat.id]
        assert stat.source_sha == prior.source_sha
        assert (stat.method_sha == prior.method_sha) == (name == prior.selected_statistic)
    found = False
    for job, estimate in old.estimates.items():
        new_estimate = new.estimates[job]
        if getattr(estimate, "basis", None) != "ELAPSED_ACTIVE_EPISODES":
            assert estimate == new_estimate
            continue
        found = True
        precise = getattr(stats[estimate.statistic_id], name.lower())
        assert new_estimate.precise_elapsed == precise and new_estimate.statistic == name
        work = [p for p in changed.sections["phases"] if p.job == job and p.kind == "WORK"]
        assert sum(p.elapsed_minutes for p in work) == ceil(precise)
        assert sum(p.standard_person_minutes for p in work) == ceil(precise) * estimate.crew_size
    assert found
    assert changed.sections["graph"].topology is snapshot.sections["graph"].topology
    assert changed.sections["inspections"].triggers == snapshot.sections["inspections"].triggers


def test_priority_applies_to_ready_frontier_only(snapshot):
    a1 = snapshot.census.job_index[1301, "DEMO-1301-A1"]
    a2 = snapshot.census.job_index[1301, "DEMO-1301-A2"]
    requests = [dict(RANK, job_id=a2, rank=1), dict(RANK, job_id=a1, rank=2)]
    with pytest.raises(ScenarioChangeError, match="UNSUPPORTED_CHANGE"):
        apply_changes(snapshot, requests, snapshot.policy)
    changed, policy = _apply(snapshot, *requests)
    for purpose in ("FORECAST", "EXECUTABLE"):
        with pytest.raises(ValueError, match="UNSUPPORTED_CHANGE"):
            EngineContext.build(changed, policy, purpose)
    original = _decode(EngineContext.from_snapshot(snapshot, "SCENARIO"))
    assert next(iter(original.placements.values())).job != a1
    scenario = EngineContext.build(changed, policy, "SCENARIO")
    decoded = _decode(scenario)
    order = [p.job for p in decoded.placements.values() if p.kind == "WORK"]
    assert order[0] == a1 and order.index(a2) > 0
    assert _check(scenario, decoded).valid


def test_virtual_people_never_executable(snapshot, inp, candidate):
    forecast = EngineContext.from_snapshot(snapshot, "FORECAST")
    base = snapshot.sections["pools"].support
    assert len(base.people) == 90 and len({p.id for p in base.people}) == 90
    assert base.union_codes == {"MHE": {"MHE-OP"}, "PSC": set(), "TST": {"TST-1"}}
    for team in ("MHE", "PSC", "TST"):
        for shift in (1, 2, 3):
            pool = forecast.pool_for(team, f"DEMO:{DAY}:S{shift}")
            assert len(pool.purpose_members["FORECAST"]) == 10
            assert not pool.purpose_members["EXECUTABLE"]
    changed, _ = _apply(snapshot, dict(ADD, add=2), ADD, dict(ADD, team="PROD-A"))
    pools = changed.sections["pools"]
    support = pools.support
    additions = support.people[len(base.people) :]
    assert len(additions) == 4 and len({p.id for p in support.people}) == 94
    assert support.union_codes["PROD-A"] == {"A", "B", "C"}
    holdings = synthetic_holdings(
        support, snapshot.source_run_id, changed.sections["qualifications"].date_timezone
    )
    scenario = EngineContext.from_snapshot(changed, "SCENARIO")
    for person in support.people:
        assert person.origin == "SYNTHETIC_VIRTUAL" and person.synthetic
        assert person.purpose_scope == "FORECAST_ONLY" and person.key.namespace.startswith("virtual:")
        codes = support.union_codes[person.key.namespace.split(":", 1)[1]]
        assert {h.cert for h in holdings if h.person == person.id} == codes
    for team, delta in (("MHE", 3), ("PROD-A", 1)):
        old_pool = forecast.pool_for(team, S1)
        pool = scenario.pool_for(team, S1)
        new = scenario.pool_members(pool.id) - forecast.pool_members(pool.id)
        assert len(new) == delta
        assert pool.purpose_members["EXECUTABLE"] == old_pool.purpose_members["EXECUTABLE"]
        assert pool.activation_cap["EXECUTABLE"] == old_pool.activation_cap["EXECUTABLE"]
        for pid in new:
            member = pools.book.member(pool.id, pid)
            assert not member.executable and not member.admitted_presence and member.forecast
            assert member.basis == "SYNTHETIC" and member.ot_window is None
            assert scenario.member_notes(pool.id, pid) == ("VIRTUAL_SUPPORT_POOL",)
            assert sum(m.person == pid for m in pools.book.member_rows) == 1
        for pid in pool.purpose_members["EXECUTABLE"]:
            assert "VIRTUAL_SUPPORT_POOL" not in scenario.member_notes(pool.id, pid)
    assert scenario.pool_for("MHE", f"DEMO:{DAY}:S2") == forecast.pool_for("MHE", f"DEMO:{DAY}:S2")
    assert scenario.pool_for("MHE", S1).activation_cap["SCENARIO"] == 11
    # Inject a new, scenario-only virtual identity into a real EXECUTABLE input.
    # Even without that person's membership record the key proves its origin.
    (assignment,) = candidate.assignments
    for person in (base.people[0], additions[-1]):
        seat = replace(assignment.crew[0], person=person.key)
        forged = _change(
            candidate,
            assignments=(replace(assignment, crew=(seat, *assignment.crew[1:])),),
            receipt={**candidate.receipt, "mock_data": False},
        )
        receipt = _receipt(inp, forged)
        assert not receipt.valid and not receipt.required_skips
        assert ("V5", "SYNTHETIC_IN_EXECUTABLE") in {(x.check, x.code) for x in receipt.violations}


def test_inspector_override_and_invalidated_hold_stay_constrained(snapshot):
    from focus.data.inspections import Hold

    job = next(
        j
        for j, e in snapshot.sections["durations"].estimates.items()
        if getattr(e, "statistic_id", None)
    )
    inspections = snapshot.sections["inspections"]
    trigger = replace(
        inspections.triggers[job],
        ip_required=True,
        ip_hold_status="SOURCED",
        ip_holds=(Hold(1, 50, 45, "synthetic-test"),),
    )
    altered = replace(inspections, triggers={**inspections.triggers, job: trigger})
    base = replace(snapshot, sections=dict(snapshot.sections, inspections=altered))
    changed, _ = _apply(base, dict(ADD, team="QA"), dict(DURATION, statistic="P50"))
    assert changed.sections["pools"].support.union_codes["QA"] == {"QA"}
    assert changed.sections["inspections"].triggers[job].ip_required
    assert changed.sections["inspections"].triggers[job].ip_holds == trigger.ip_holds
    assert changed.dispositions[job] == "BLOCKED"
    assert any(x.startswith("IP_HOLD_POSITION_INVALID:") for x in changed.dispositions.reasons(job))
    ctx = EngineContext.from_snapshot(changed, "SCENARIO")
    assert not ctx.placeability(job).placeable
    receipt = _check(ctx, _decode(ctx))
    assert receipt.valid and not receipt.required_skips, receipt.violations


def test_missing_persisted_statistic_is_never_fabricated(snapshot):
    durations = snapshot.sections["durations"]
    broken = replace(
        snapshot, sections=dict(snapshot.sections, durations=replace(durations, statistics=()))
    )
    with pytest.raises(ScenarioChangeError, match="UNSUPPORTED_CHANGE"):
        _apply(broken, DURATION)


def test_missing_due_cannot_be_cured_with_a_rate(snapshot):
    terms = dict(snapshot.sections["economics"])
    terms[1301] = replace(terms[1301], status="UNKNOWN", due_minute=None, reasons=("DUE_UNKNOWN",))
    base = replace(snapshot, sections=dict(snapshot.sections, economics=terms))
    changed, policy = _apply(base, COST, dict(COST, line=1302, daily_rate_cents=0))
    registry = EconomicsRegistry(changed.sections["economics"], policy)
    assert registry.unpriced(1301) == ("UNKNOWN", "DUE_UNKNOWN")
    assert registry.supported(1302)
    assert registry.penalty(1302, terms[1302].due_minute + 123456) == 0


def test_calendar_exhaustion_and_reopening_are_line_local(snapshot):
    original = snapshot.sections["calendars"]
    changes = [
        dict(CLOSE, date=d.day.isoformat())
        for d in original.calendars[1301].days
        if d.status == "WORKING" and d.day.isoformat() >= DAY
    ]
    closed, _ = _apply(snapshot, *changes)
    calendar = closed.sections["calendars"]
    assert calendar.last_eligible[1301] is None
    assert calendar.coverage[1301] == "CALENDAR_NO_DAYS_LEFT"
    assert calendar.last_eligible[1302] == original.last_eligible[1302]
    assert closed.counts["BlockedJobs"] > snapshot.counts["BlockedJobs"]
    reopened, _ = _apply(closed, dict(CLOSE, status="WORKING"))
    calendar = reopened.sections["calendars"]
    assert calendar.last_eligible[1301] < original.last_eligible[1301]
    assert calendar.coverage[1301] != "CALENDAR_NO_DAYS_LEFT"
    assert reopened.counts == snapshot.counts
    assert "CALENDAR_NO_DAYS_LEFT" not in reopened.gaps_summary
