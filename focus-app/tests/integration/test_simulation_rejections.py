"""Retain missing execution and unknown forecast economics across failed cuts."""

import json
import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from focus.data.fullscale_fixture import FleetSpec
from focus.sim import engine, runner
from tools.scoring_lab.calibration import simulation_report


@pytest.mark.parametrize("failed_shift", [2, 3])
def test_rejected_cut_neither_charges_misses_nor_carries_forward_forecast(
    tmp_path, monkeypatch, failed_shift
):
    calls = Counter()
    run = engine.run_plan

    def reject(ctx, *args, **kwargs):
        calls[ctx.purpose] += 1
        if (calls[ctx.purpose] == failed_shift and ctx.purpose == "EXECUTABLE") or (
            ctx.purpose == "FORECAST" and calls[ctx.purpose] >= 2
        ):
            raise engine.SchedulingError(
                "FINAL_VALIDATION_FAILED", rejections=[{"violations": 1, "required_skips": 1}]
            )
        return run(ctx, *args, **kwargs)

    monkeypatch.setattr(engine, "run_plan", reject)
    file = tmp_path / "rejected.db"
    fleet = FleetSpec(
        aircraft=3, team_count=6, baseline_tasks=16, rework_tasks=8, seed=3, horizon_days=38
    )
    receipt = runner.simulate(file, days=1, seed=3, fleet=fleet, max_moves=0, max_repairs=0)
    assert receipt["invalid_plans"] == 3 and receipt["status"] == "INVALID"
    assert not receipt["repeatable"] and receipt["controllable_late_cost_cents"] is None
    assert calls == {"FORECAST": 3, "EXECUTABLE": 3}
    with closing(sqlite3.connect(file)) as db:
        assert db.execute("SELECT status FROM sim_run").fetchone() == ("INVALID",)
        shifts = list(db.execute("SELECT shift_id,plan_status FROM sim_shift ORDER BY rowid"))
        assert [row[1] for row in shifts] == [
            "INVALID" if n == failed_shift else "ACCEPTED" for n in (1, 2, 3)
        ]
        key = (shifts[failed_shift - 1][0],)
        assert db.execute(
            "SELECT count(*) FROM plan_run WHERE valid=0 AND violations=1 AND required_skips=1"
        ).fetchone() == (3,)
        assert not db.execute("SELECT 1 FROM exec_work WHERE shift_id=?", key).fetchone()
        assert not db.execute("SELECT 1 FROM perf_recognition WHERE shift_id=?", key).fetchone()
        observed = db.execute("SELECT DISTINCT status FROM perf_unit WHERE shift_id=?", key).fetchall()
        # The second shift has an empty obligation. The third has promised work.
        assert observed == ([("UNKNOWN",)] if failed_shift == 3 else [])
        assert db.execute(
            "SELECT DISTINCT stored_status,stored_score FROM perf_team_shift WHERE shift_id=?", key
        ).fetchall() == [("unknown", None)]
        previous = db.execute(
            "SELECT plan_id FROM plan_run WHERE purpose='EXECUTABLE' AND shift_id=?",
            (shifts[failed_shift - 2][0],),
        ).fetchone()
        assert db.execute(
            "SELECT DISTINCT plan_id FROM perf_team_shift WHERE shift_id=?", key
        ).fetchall() == [previous]
        assert (
            db.execute(
                "SELECT incumbent_id FROM plan_run WHERE purpose='EXECUTABLE' ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            == previous
        )
        assert any(
            json.loads(x)
            for (x,) in db.execute("SELECT criticality FROM perf_team_shift WHERE shift_number=1")
        )
        assert all(
            not json.loads(x)
            for (x,) in db.execute("SELECT criticality FROM perf_team_shift WHERE shift_number>1")
        )
    with pytest.raises(ValueError, match="SIMULATION_INCOMPLETE"):
        simulation_report(file)


def test_cli_preserves_failure_receipt_and_exits_unsuccessfully(tmp_path, monkeypatch, capsys):
    payload = {"status": "INVALID", "repeatable": False, "invalid_plans": 1}
    monkeypatch.setattr(runner, "simulate", lambda *args, **kwargs: payload)
    with pytest.raises(SystemExit) as stop:
        runner.main(["--db", str(tmp_path / "file.db")])
    assert stop.value.code == 2 and json.loads(capsys.readouterr().out) == payload
