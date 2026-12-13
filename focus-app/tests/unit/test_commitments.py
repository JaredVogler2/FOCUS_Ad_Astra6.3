"""Task identity and timing across admitted cuts, independent of accepted-head I/O."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from focus.engine.defense import (
    defense_for,
    horizon_days,
    incumbent_assignment,
    production_positions,
    repair_hints,
)
from focus.engine.incumbent import IncumbentAssignment, IncumbentPlan
from focus.engine.max.optimizer.comparator import COMMITMENT_OUTCOMES
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.ids import PersonKey, digest_id
from focus.timebase import to_minute
from tests.unit.test_decoder import _admit, _decode, _small_source
from tests.unit.test_engine_context import _phase, snapshot

__all__ = ["snapshot"]
DAY = date(2026, 10, 26)


def _plan(ctx, rows, positions=()):
    return IncumbentPlan(
        digest_id("PLN", ("fixture", ctx.snapshot.id)),
        ctx.snapshot.scope,
        ctx.purpose,
        ctx.policy.policy_id,
        ctx.snapshot.cutoff,
        "fixture-demo",
        "FIXTURE",
        tuple(rows),
        tuple(positions),
        ctx.policy.semantic_sha,
    )


def _row(n, *, day=DAY, shift=1, wall="06:15", soi="DEMO-1301-A1", line=1301, ordinal=0):
    return IncumbentAssignment(
        digest_id("ASG", ("previous", n)),
        line,
        soi,
        "WORK",
        ordinal,
        day,
        shift,
        wall,
        ("DEMO-A1-08", "DEMO-A1-04"),
    )


def _progress_cut(root, performed):
    soi = "FX-1301-J01"
    fixture, rows = _small_source([soi])
    rows["flow_budget"][0].update(TOTAL_MECHANICS=1, CRITICAL_FLOW_MINUTES=500, TOTAL_LABOR_MINUTES=500)
    if performed:
        for name in ("master_task_list", "buyoff_plan"):
            rows[name][0]["SHOP_ORDER_STATUS"] = "IN WORK"
        rows["work_progress"].append(
            {
                "LINE_NUMBER": 1301,
                "SOI": soi,
                "PERFORMED_ELAPSED_MINUTES": performed,
                "REMAINING_ELAPSED_MINUTES": 500 - performed,
                "AS_OF_UTC": "2026-10-26T09:35:00Z",
                "EVIDENCE_REF": "measured-progress",
            }
        )
    return _admit(root, fixture)


def test_progress_resplit_matches_by_position(tmp_path):
    original = _progress_cut(tmp_path / "before", 0)
    current = _progress_cut(tmp_path / "after", 160)
    assert original.snapshot.id != current.snapshot.id
    old = tuple(p for p in original.open_phases if p.kind == "WORK")
    new = tuple(p for p in current.open_phases if p.kind == "WORK")
    before, after = production_positions(original), production_positions(current)
    assert [before[p.id] for p in old] == [500, 333, 166]
    assert [after[p.id] for p in new] == [340, 170]

    # The 167-minute first piece crosses a break. Each active ASG has its own
    # identity, but all the ASGs of a single piece share its production position.
    _, candidate, check = solve(original, max_moves=0, solver_enabled=False)
    assert check.valid and not check.required_skips
    rows = [incumbent_assignment(original, a) for a in reversed(candidate.assignments)]
    assert {r.ordinal for r in rows} == {0, 1, 2}
    positions = [before[old[r.ordinal].id] for r in rows]
    plan = _plan(original, rows, positions)
    mapped = defense_for(current, plan)
    assert mapped.defended.keys() == {p.id for p in new}
    for i, piece in enumerate(new):
        earliest = min((r for r in rows if r.ordinal == i + 1), key=lambda r: r.start_utc_minute)
        defended = mapped.defended[piece.id]
        assert defended.incumbent_assignment_id == earliest.assignment_id
        assert defended.start == earliest.start_utc_minute
        assert defended.crew == tuple(PersonKey(p, plan.namespace).id for p in earliest.crew)
    performed = {r.assignment_id for r in rows if r.ordinal == 0}
    others = {r.incumbent_assignment_id: r.outcome for r in mapped.other_results}
    assert {k for k, v in others.items() if v == "PERFORMED"} == performed
    assert "MERGED" in others.values()
    assert len(others) + len(mapped.defended) == len(rows)
    assert not repair_hints(current, plan, mapped.defended)


def test_position_boundary_and_earliest_merged_slot(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    root = _phase(ctx, 1303, "ROOT3")
    nodes = ctx.job_phases[root.job]
    positions = production_positions(ctx)
    assert [positions[p.id] for p in nodes] == [100, 60, 60, 20, 20, 0, 0, 0]
    base = _row(1, line=1303, soi=root.key.job.native_id)
    rows = [
        replace(base, assignment_id=digest_id("ASG", ("piece", i)), ordinal=i, start_local=wall)
        for i, wall in enumerate(("09:30", "07:15", "10:00", "08:15", "08:30", "12:00"))
    ]
    rows[3] = replace(rows[3], phase_kind="IP_QA")
    rows[4] = replace(rows[4], phase_kind="IP_QA")
    plan = _plan(ctx, rows, (61, 100, 60, 60, 59, 20))
    defense = defense_for(ctx, plan)
    assert {pid: d.incumbent_assignment_id for pid, d in defense.defended.items()} == {
        nodes[0].id: rows[1].assignment_id,
        nodes[1].id: rows[3].assignment_id,
        nodes[2].id: rows[2].assignment_id,
        nodes[4].id: rows[5].assignment_id,
    }
    assert {r.incumbent_assignment_id: r.outcome for r in defense.other_results} == {
        rows[0].assignment_id: "MERGED",
        rows[4].assignment_id: "UNSAFE",
    }
    assert all(r.new_assignment_id is None for r in defense.other_results)


def test_a42_day3_is_freely_repacked(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    phase = _phase(ctx, 1301, "A1")
    row = _row(1, day=DAY + timedelta(days=3))
    plan = _plan(ctx, [row])
    mapped = defense_for(ctx, plan)
    assert horizon_days(ctx.policy) == 3 and not mapped.defended
    (result,) = mapped.other_results
    assert result.outcome == "OUT_OF_HORIZON" and result.day_offset == 3
    assert result.attempt1 == result.attempt2 == "NOT_TRIED"
    hints = repair_hints(ctx, plan, mapped.defended)
    assert hints.keys() == {phase.id}
    assert hints[phase.id].incumbent_assignment_id == row.assignment_id
    normal = _decode(ctx)
    repacked = _decode(ctx, defended=mapped.defended, committed=mapped.other_results)
    assert repacked.placements == normal.placements
    assert repacked.placements[phase.id].start < hints[phase.id].start


def test_every_incumbent_assignment_has_one_result(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    rows = (
        _row(0, day=DAY - timedelta(days=1)),
        _row(1),
        _row(2, wall="08:00"),
        _row(3, soi="DEMO-1301-DONE1"),
        _row(4, soi="DEMO-1301-A2", ordinal=45),
        _row(5, soi="vanished", line=9999),
        _row(6, soi="DEMO-1301-A2", day=DAY + timedelta(days=3)),
        _row(7, soi="DEMO-1301-FGI"),
        _row(8, soi="DEMO-1306-TST6B", line=1306),
    )
    plan = _plan(ctx, rows, (None, None, None, 10, None, None, None, 31, 50))
    mapped = defense_for(ctx, plan)
    _, candidate, check = solve(ctx, defense=mapped, max_moves=0, solver_enabled=False)
    assert check.valid and not check.required_skips, check.violations
    results = candidate.commitment_results
    assert len(results) == len(rows) - 1
    by_id = {r.incumbent_assignment_id: r for r in results}
    assert set(by_id) == {r.assignment_id for r in rows[1:]}
    assert {r.outcome for r in results} <= COMMITMENT_OUTCOMES
    assert [by_id[r.assignment_id].outcome for r in rows[1:]] == [
        "KEPT",
        "MERGED",
        "COMPLETED",
        "UNSAFE",
        "UNSAFE",
        "OUT_OF_HORIZON",
        "PERFORMED",
        "UNSAFE",
    ]
    for i in (4, 5, 8):
        missing = by_id[rows[i].assignment_id]
        assert missing.reason.startswith("INCUMBENT_PHASE_MISSING")
        assert missing.phase.startswith("PHS-") and missing.job.startswith("JOB-")
    assert all(r.day_offset >= 0 for r in results)


def test_repair_hints_exclude_past_performed_absent_blocked_and_merged(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    later = DAY + timedelta(days=4)
    rows = (
        _row(0),
        _row(1, day=later),
        _row(2, day=later, soi="DEMO-1301-DONE1"),
        _row(3, day=later, soi="DEMO-1301-A2", wall="12:15"),
        _row(4, day=later, soi="DEMO-1301-A2"),
        _row(5, day=later, soi="missing"),
        _row(6, day=later, soi="DEMO-1301-FGI"),
        _row(7, day=later, soi="DEMO-1305-CHILD5", line=1305),
        _row(8, day=DAY - timedelta(days=1), soi="DEMO-1302-B1", line=1302),
    )
    plan = _plan(ctx, rows, (None, None, None, 90, 90, None, 40, None, None))
    mapped = defense_for(ctx, plan)
    hints = repair_hints(ctx, plan, mapped.defended)
    assert hints.keys() == {_phase(ctx, 1301, "A2").id}
    assert next(iter(hints.values())).incumbent_assignment_id == rows[4].assignment_id
    assert not repair_hints(ctx, None, {})


def test_dst_start_rebuilt_from_local_time(snapshot):
    # A synthetic later cut puts the DST transition inside the three-day horizon.
    ctx = EngineContext.from_snapshot(snapshot)
    ctx.snapshot = replace(snapshot, cutoff=datetime(2026, 11, 1, 3, 50, tzinfo=UTC))
    row = _row(0, day=date(2026, 11, 2), wall="06:00")
    mapped = defense_for(ctx, _plan(ctx, [row]))
    (task,) = mapped.defended.values()
    assert task.day_offset == 2
    assert task.start == to_minute(datetime(2026, 11, 2, 11, 0, tzinfo=UTC))

    night = replace(row, day=date(2026, 10, 31), shift=3, start_local="01:30")
    first = to_minute(datetime(2026, 11, 1, 5, 30, tzinfo=UTC))
    for minute in (None, first, first + 60):
        mapped = defense_for(ctx, _plan(ctx, [replace(night, start_utc_minute=minute)]))
        (task,) = mapped.defended.values()
        assert task.day_offset == 1 and task.shift_id == "DEMO:2026-10-31:S3"
        assert task.start == (minute if minute is not None else first)
    invalid = defense_for(ctx, _plan(ctx, [replace(night, start_utc_minute=first + 1)]))
    assert next(iter(invalid.defended.values())).safety_reason == "INCUMBENT_START_MISMATCH"


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (_row(1, wall="21:30"), "CALENDAR: TIME_OUTSIDE_SHIFT"),
        (
            replace(_row(1), start_utc_minute=to_minute(datetime(2026, 10, 26, 10, 16, tzinfo=UTC))),
            "INCUMBENT_START_MISMATCH",
        ),
    ],
)
def test_invalid_incumbent_clock_cannot_be_kept_or_replaced(snapshot, row, reason):
    ctx = EngineContext.from_snapshot(snapshot)
    defense = defense_for(ctx, _plan(ctx, [row]))
    (task,) = defense.defended.values()
    assert task.safety_reason == reason
    decoded = _decode(ctx, defended=defense.defended)
    (result,) = decoded.commitment_results
    assert result.outcome == "UNSAFE" and result.reason == reason
    assert result.attempt1 == result.attempt2 == "NOT_TRIED"
    assert task.phase_id not in decoded.placements
    future = replace(row, day=DAY + timedelta(days=4))
    assert not repair_hints(ctx, _plan(ctx, [future]), {})


def test_spring_forward_gap_and_calendar_extremes_cannot_supply_a_slot(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    ctx.snapshot = replace(snapshot, cutoff=datetime(2027, 3, 13, 17, 0, tzinfo=UTC))
    row = _row(1, day=date(2027, 3, 13), shift=3, wall="02:15")
    mapped = defense_for(ctx, _plan(ctx, [row]))
    (task,) = mapped.defended.values()
    assert task.day_offset == 1
    assert task.safety_reason == "CALENDAR: NONEXISTENT_LOCAL_TIME"
    extremes = (
        replace(row, day=date.max),
        replace(row, assignment_id=digest_id("ASG", "past"), day=date.min),
    )
    assert not repair_hints(ctx, _plan(ctx, extremes), {})


def test_midnight_rollover_uses_actual_day_even_if_shift_is_in_past(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    rows = [
        _row(0, day=DAY - timedelta(days=1), shift=3, wall="23:15"),
        _row(1, day=DAY - timedelta(days=1), shift=3, wall="00:15"),
        _row(2, day=DAY + timedelta(days=2), shift=3, wall="00:15"),
    ]
    mapped = defense_for(ctx, _plan(ctx, rows))
    (task,) = mapped.defended.values()
    assert task.day_offset == 0 and task.incumbent_assignment_id == rows[1].assignment_id
    (out,) = mapped.other_results
    assert out.day_offset == 3 and out.outcome == "OUT_OF_HORIZON"


def test_native_ids_roundtrip_and_virtual_support_stays_forecast_only(snapshot):
    ctx = EngineContext.from_snapshot(snapshot, "FORECAST")
    phase = _phase(ctx, 1306, "TST6A")
    d = _decode(ctx)
    placed = d.placements[phase.id]
    row = incumbent_assignment(ctx, placed)
    assert all(native.startswith("VIRTUAL-") for native in row.crew)
    plan = _plan(ctx, [row])
    defending = defense_for(ctx, plan)
    assert defending.defended[phase.id].crew == placed.crew
    kept = _decode(ctx, defended=defending.defended)
    assert kept.commitment_results[0].outcome == "KEPT"
    executable = EngineContext.from_snapshot(snapshot)
    assert phase.id in _decode(executable).deferred


@pytest.mark.parametrize("status", ["DISABLED", "NO_INCUMBENT", "INCOMPATIBLE_POLICY"])
def test_absent_or_rejected_head_has_no_defense(snapshot, status):
    ctx = EngineContext.from_snapshot(snapshot)
    result = defense_for(ctx, None, status=status, detail="unavailable")
    assert not result.defended and not result.other_results and result.plan is None
    assert result.status == status and result.detail == "unavailable" and result.incumbent_id is None
