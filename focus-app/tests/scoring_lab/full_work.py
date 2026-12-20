"""Opt-in mechanical work-log run on a small synthetic cut. No study is created."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from focus.sim.runner import simulate
from tools.scoring_lab.audit import _check_work_log
from tools.scoring_lab.experiments import jobs, load_spec
from tools.scoring_lab.facts import control_policies

pytestmark = pytest.mark.benchmark


def test_work_bound_and_repair_path(tmp_path):
    (row,) = jobs(load_spec(Path("tools/scoring_lab/specs/tiny.yaml")))
    db = tmp_path / "small.db"
    summary = simulate(
        db,
        days=1,
        fleet=replace(row["fleet"], baseline_tasks=6, rework_tasks=2, horizon_days=38),
        seed=row["run_seed"],
        floor=row["floor"],
        traits=row["assignment"],
        grading_policy_id=control_policies().grading.policy_key,
        work_guard_seconds=7200,
    )
    assert summary["status"] == "COMPLETE" and summary["invalid_plans"] == 0
    with closing(sqlite3.connect(db)) as con:
        con.row_factory = sqlite3.Row
        plans = list(con.execute("SELECT * FROM plan_run ORDER BY rowid"))
    assert len(plans) == 6 and all(
        p["valid"] and p["violations"] == p["required_skips"] == 0 for p in plans
    )
    work = summary["fixed_work"]
    _check_work_log(work, plans, control_policies().planning)
    assert [r["moves"] for r in work] == [400, 400, 0, 0, 0, 0]
    assert [r["validated"] for r in work] == [402, 402, 2, 2, 2, 2]
