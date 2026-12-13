"""Station load gates work by aircraft and station, including overnight shifts."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from focus.data.registry import REGISTRY
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.timebase import to_minute
from focus.validation.plan import validate
from tests.integration.validator_cases import _move
from tests.unit.test_decoder import _admit, _small_source

SITE = ZoneInfo("America/New_York")
CARRY = "FX-1301-J03"
LATER = "FX-1302-J03"
# SOI -> (station, local load day, local unload day). Same station on two
# aircraft and different stations on one aircraft must resolve independently.
WINDOWS = {
    "FX-1301-J01": (741, 27, 27),
    "FX-1302-J01": (741, 28, 28),
    "FX-1301-J02": (742, 28, 28),
    CARRY: (740, 24, 25),
    LATER: (740, 26, 27),
}


def _local(day, hour=0, minute=0):
    return datetime(2026, 10, day, hour, minute, tzinfo=SITE)


@pytest.fixture(scope="module", params=(1, 2), ids=("before-S1", "before-S2"))
def cut(tmp_path_factory, request):
    shift = request.param
    fixture, rows = _small_source(WINDOWS)
    fixture.cutoff = (_local(26, 5, 40) if shift == 1 else _local(26, 14, 10)).astimezone(UTC)
    stamp = fixture.cutoff.isoformat().replace("+00:00", "Z")
    by_line = {row["LINE_NUMBER"]: row for row in rows["cs_windows"]}
    for row in by_line.values():
        row.update(CS_OP_LOAD="2026-10-29", CS_OP_UNLOAD="2026-10-30")
    for row in rows["master_task_list"]:
        soi = row["SHOP_ORDER_IDENTIFIER"]
        station, load, unload = WINDOWS[soi]
        row.update(CURRENT_CONTROL_STATION=f"{station:04}", SHOP_ORDER_STATUS="AVAILABLE")
        rows["cs_windows"].append(
            dict(
                by_line[row["LINE_NUMBER"]],
                CONTROL_STATION=station,
                CS_OP_LOAD=f"2026-10-{load}",
                CS_OP_UNLOAD=f"2026-10-{unload}",
            )
        )
        if soi == CARRY:
            row.update(SHOP_ORDER_STATUS="IN WORK", ACT_START="2026-10-25T12:00:00")
        elif soi == LATER:
            row["FIRST_AVAILABLE"] = "2026-10-26T15:40:07"
        else:
            row["FIRST_AVAILABLE"] = "2026-10-26T15:00:00"  # Earlier than CS load.
    for row in rows["buyoff_plan"]:
        row["SHOP_ORDER_STATUS"] = "IN WORK" if row["SHOP_ORDER_IDENTIFIER"] == CARRY else "AVAILABLE"
    for row in rows["flow_budget"]:
        row.update(TOTAL_MECHANICS=1, TOTAL_LABOR_MINUTES=30, CRITICAL_FLOW_MINUTES=30)
    rows["work_progress"].append(
        {
            "LINE_NUMBER": 1301,
            "SOI": CARRY,
            "PERFORMED_ELAPSED_MINUTES": 10,
            "REMAINING_ELAPSED_MINUTES": 20,
            "AS_OF_UTC": stamp,
            "EVIDENCE_REF": CARRY,
        }
    )
    # Re-pull open work at each pre-shift cutoff. Only refresh source clocks.
    refresh = (fixture.cutoff - timedelta(minutes=5)).astimezone(SITE).replace(tzinfo=None)
    for name, doc in fixture.datasets.items():
        receipt = doc["receipt"]
        receipt["captured_at_utc"] = stamp
        if "covered_through_utc" in receipt:
            receipt["covered_through_utc"] = stamp
        spec = REGISTRY[name]
        if spec.layer == "SOURCE" and spec.row_clock_column and not spec.cutoff_column:
            for row in rows[name]:
                row[spec.row_clock_column] = refresh.isoformat()
    return _admit(tmp_path_factory.mktemp("cs-load"), fixture).snapshot, shift


@pytest.fixture(scope="module", params=("EXECUTABLE", "FORECAST"))
def schedule(cut, request):
    snapshot, shift = cut
    ctx = EngineContext.from_snapshot(snapshot, request.param)
    run, plan, check = solve(ctx, max_moves=0, solver_enabled=False)
    assert check.valid and not check.required_skips and not check.violations, check
    assert not run.validator_rejections and check.check_counts["V4"] >= len(WINDOWS)
    assignments = {a.phase.job.native_id: a for a in plan.assignments}
    assert assignments.keys() == WINDOWS.keys() and len(plan.assignments) == len(WINDOWS)
    assert len(plan.dispositions) == len(WINDOWS)
    assert all(a.crew and a.phase.kind == "WORK" for a in assignments.values())
    return ctx, shift, plan, assignments


def test_gate_uses_load_date_for_the_right_aircraft_and_station(schedule):
    ctx, shift, plan, assignments = schedule
    stations = ctx.snapshot.sections["cs_facts"].cs_facts
    for soi, (station, load, unload) in WINDOWS.items():
        a = assignments[soi]
        line = int(soi.split("-")[1])
        job_id = a.phase.job.transport_id
        assert a.phase.job.line == line and ctx.jobs[job_id].station == f"{station:04}"
        fact = stations[line, f"{station:04}"]
        assert fact.status == "ADMITTED" and fact.earliest_at == _local(load)
        assert fact.gate_date == _local(unload).date() and fact.hard_latest_at is None
        if soi == CARRY:
            assert fact.gate_date < _local(26).date()
            assert ctx.jobs[job_id].status == "IN WORK"
            assert ctx.job_floor(job_id)[0] == to_minute(ctx.snapshot.cutoff)
            # The pre-shift cut is earlier than the first unprotected minute.
            assert a.start == (_local(26, 6, 15) if shift == 1 else _local(26, 14, 45))
            assert a.shift_id == f"DEMO:2026-10-26:S{shift}"
        elif soi == LATER:
            assert ctx.snapshot.job_facts[job_id].earliest == _local(26, 15, 41)
            assert ctx.job_floor(job_id)[0] == to_minute(_local(26, 15, 41))
            assert a.start == _local(26, 15, 41) and a.shift_id == "DEMO:2026-10-26:S2"
        else:
            assert ctx.snapshot.job_facts[job_id].earliest < fact.earliest_at
            assert ctx.job_floor(job_id)[0] == to_minute(_local(load))
            # Midnight belongs to the previous production date's third shift.
            assert a.start == _local(load) and a.shift_id == f"DEMO:2026-10-{load - 1}:S3"
        assert a.end - a.start == timedelta(minutes=20 if soi == CARRY else 30)
        (disposition,) = (row for row in plan.dispositions if row["job"] == job_id)
        assert disposition["release_minute"] == to_minute(a.end)


@pytest.mark.parametrize("soi", WINDOWS)
def test_independent_validator_rejects_one_minute_before_the_binding_gate(schedule, soi):
    ctx, _, plan, assignments = schedule
    row = assignments[soi]
    gate = ctx.snapshot.cutoff if soi == CARRY else row.start
    code = {CARRY: "BEFORE_CUTOFF", LATER: "BEFORE_JOB_EARLIEST"}.get(soi, "BEFORE_CS_EARLIEST")
    # Re-seal the changed candidate. Other diagnostics may be valid (e.g. a
    # cutoff outside staffed hours), but only a V4 on this exact phase proves the gate.
    early = _move(plan, row, gate - timedelta(minutes=1))
    assert early.id != plan.id
    check = validate(ctx.snapshot, ctx.policy, early, purpose=plan.purpose, kind="FINAL")
    assert not check.valid and not check.required_skips
    gates = {
        (v.entity_id, v.code)
        for v in check.violations
        if v.check == "V4" and v.code.startswith("BEFORE_")
    }
    assert gates == {(row.phase.transport_id, code)}


def test_equality_with_cutoff_does_not_grant_access_to_protected_crew_time(schedule):
    ctx, _, plan, assignments = schedule
    row = assignments[CARRY]
    at_cut = _move(plan, row, ctx.snapshot.cutoff)
    check = validate(ctx.snapshot, ctx.policy, at_cut, purpose=plan.purpose, kind="FINAL")
    assert not check.valid and not check.required_skips
    codes = {
        v.code for v in check.violations if v.check == "V4" and v.entity_id == row.phase.transport_id
    }
    assert "START_NOT_IN_REGULAR_WINDOW" in codes
    assert "BEFORE_CUTOFF" not in codes
