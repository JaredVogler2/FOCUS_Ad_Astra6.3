"""One model template, two aircraft, and a hold scoped to one job on one aircraft."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from tests.unit.test_decoder import _admit, _small_source


@pytest.fixture(scope="module")
def shared_cut(tmp_path_factory):
    native = {f"FX-{line}-J0{i}": name for line in (1301, 1302) for i, name in enumerate("AB", 1)}
    fixture, rows = _small_source(native)
    for dataset, field in (
        ("master_task_list", "SHOP_ORDER_IDENTIFIER"),
        ("buyoff_plan", "SHOP_ORDER_IDENTIFIER"),
        ("flow_budget", "JOB_NUMBER"),
        ("soi_cert_requirements", "SOI_ID"),
    ):
        for row in rows[dataset]:
            row[field] = native[row[field]]
            if dataset in ("master_task_list", "buyoff_plan"):
                held = row["LINE_NUMBER"] == 1301 and row[field] == "A"
                row["SHOP_ORDER_STATUS"] = "ON HOLD" if held else "AVAILABLE"
            if dataset == "master_task_list" and row[field] == "A":
                row["FIRST_AVAILABLE"] = "2026-10-26T23:15:00"
            if dataset == "flow_budget":
                row.update(TOTAL_MECHANICS=1, TOTAL_LABOR_MINUTES=60, CRITICAL_FLOW_MINUTES=60)

    # Exactly one model-level dependency. Neither native task name encodes a line.
    rows["pnet_dag"].append(
        {
            "PREDECESSOR_SOI": "A",
            "SUCCESSOR_SOI": "B",
            "RELATIONSHIP_TYPE": "FINISH <= START",
            "IS_HARD": "Y",
            "PRED_MINOR_MODEL": "10",
            "SUC_MINOR_MODEL": "10",
            "ORIGINAL_PRED_JOBNUMBER": None,
            "ORIGINAL_SUC_JOBNUMBER": None,
            "OFFSET_MINUTES": 0,
            "LOAD_TIMESTAMP": "2026-10-26T05:35:00",
        }
    )
    return _admit(tmp_path_factory.mktemp("shared-baseline"), fixture).snapshot


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_one_model_dependency_is_enforced_separately_on_each_aircraft(shared_cut, purpose):
    ctx = EngineContext.from_snapshot(shared_cut, purpose)
    ids = {(job.key.line, job.key.native_id): key for key, job in ctx.jobs.items()}
    assert set(ids) == {(line, soi) for line in (1301, 1302) for soi in "AB"}
    assert len(set(ids.values())) == 4 and {job.model for job in ctx.jobs.values()} == {"10"}
    for line in (1301, 1302):
        release = ctx.job_phases[ids[line, "A"]][-1]
        successor = ctx.job_phases[ids[line, "B"]][0]
        (edge,) = ctx.preds[successor.id]
        assert release.kind == "RELEASE"
        assert (edge.pred, edge.succ, edge.hard, edge.type, edge.lag_minutes) == (
            release.id,
            successor.id,
            True,
            "FS",
            0,
        )

    run, plan, check = solve(ctx, max_moves=0, solver_enabled=False)
    assert check.valid and not check.violations and not check.required_skips, check
    assert run.validated == 2 and not run.validator_rejections
    results = {row["job"]: row for row in plan.dispositions}
    assert set(results) == set(ids.values())
    for soi, reason in (("A", "STATUS_ON_HOLD"), ("B", "PREDECESSOR_NOT_SCHEDULABLE")):
        blocked = results[ids[1301, soi]]
        assert blocked["disposition"] == "BLOCKED" and blocked["reason"].startswith(reason)
        assert blocked["release_minute"] is None
        running = results[ids[1302, soi]]
        assert running["disposition"] == ("SCHEDULED" if purpose == "EXECUTABLE" else "CONDITIONAL")
        assert running["release_minute"] is not None
    assert run.best.completions[1301].finish_minute is None
    assert run.best.completions[1302].finish_minute == results[ids[1302, "B"]]["release_minute"]

    # B's team is free all day. Only A's local release forces B onto the next date.
    a, b = sorted(plan.assignments, key=lambda assignment: assignment.start)
    assert [(x.phase.job.line, x.phase.job.native_id) for x in (a, b)] == [(1302, "A"), (1302, "B")]
    assert a.crew and b.crew and a.pool.team != b.pool.team
    assert b.release_ids == (ctx.job_phases[ids[1302, "A"]][-1].id,)
    local = ZoneInfo(ctx.shift_policy.timezone)
    assert a.start == datetime(2026, 10, 26, 23, 15, tzinfo=local)
    assert a.end == b.start == datetime(2026, 10, 27, 0, 15, tzinfo=local)
    assert b.end == datetime(2026, 10, 27, 1, 15, tzinfo=local)
    assert a.shift_id == b.shift_id == "DEMO:2026-10-26:S3"
