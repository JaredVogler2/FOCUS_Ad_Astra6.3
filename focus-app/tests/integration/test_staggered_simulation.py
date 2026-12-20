"""Multi-shift release simulation through the real optimizer and independent final validator."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from focus.data.fullscale_fixture import FleetSpec
from focus.sim.runner import main, simulate
from focus.sim.traits import FloorSpec


def _verify(db, receipt):
    from tools.scoring_lab.calibration import simulation_report

    calibrated = simulation_report(db)
    assert calibrated["grading_policy_sha"] == receipt["policy_sha"]
    assert calibrated["team_shifts"] > 0
    assert receipt["status"] == "COMPLETE" and receipt["repeatable"] and not receipt["invalid_plans"]
    with closing(sqlite3.connect(db)) as con:
        con.row_factory = sqlite3.Row
        run = con.execute("SELECT * FROM sim_run").fetchone()
        assert json.loads(run["profile"]) == receipt["profile"]
        shifts = list(con.execute("SELECT * FROM sim_shift ORDER BY start"))
        assert len(shifts) == 6
        assert con.execute("SELECT COUNT(*) FROM plan_validation").fetchone()[0] == 12
        heads = {}
        source_total = 0
        for shift, observation in zip(shifts, receipt["release_window"], strict=True):
            assert observation["new_floor_rework"] >= 0
            source_total += sum(
                observation[k] for k in ("released_baseline", "released_rework", "new_floor_rework")
            )
            assert source_total == observation["source_jobs"]
            assert shift["shift_id"] == observation["shift_id"]
            assert datetime.fromisoformat(shift["start"]) - datetime.fromisoformat(
                shift["cutoff"]
            ) == timedelta(minutes=20)
            assert shift["production_day"] == observation["local_cut_date"]
            query = """SELECT * FROM plan_run JOIN plan_validation USING(plan_id,validation_id)
                       WHERE shift_id=? ORDER BY purpose"""
            plans = list(con.execute(query, (shift["shift_id"],)))
            assert [row["purpose"] for row in plans] == ["EXECUTABLE", "FORECAST"]
            for row in plans:
                key = (row["plan_id"],)
                assert (
                    row["valid"]
                    and row["repeatable"]
                    and not row["violations"]
                    and not row["required_skips"]
                )
                assert heads.get(row["purpose"]) == row["incumbent_id"]
                heads[row["purpose"]] = row["plan_id"]
                assert (
                    con.execute("SELECT COUNT(*) FROM plan_job WHERE plan_id=?", key).fetchone()[0]
                    == observation["census_jobs"]
                )
                assert (
                    con.execute("SELECT COUNT(*) FROM plan_aircraft WHERE plan_id=?", key).fetchone()[0]
                    == observation["active_aircraft"]
                )


def test_cli_adds_an_aircraft_and_written_repair_at_next_day_cut(tmp_path, capsys):
    db = tmp_path / "dynamic.db"
    main(
        [
            "--db",
            str(db),
            "--aircraft",
            "2",
            "--days",
            "2",
            "--release-lead-days",
            "29",
            "--baseline-tasks",
            "16",
            "--rework-tasks",
            "8",
            "--horizon-days",
            "60",
            "--max-moves",
            "0",
            "--max-repairs",
            "0",
            "--seed",
            "3",
        ]
    )
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["profile"]["fleet"]["release_lead_days"] == 29
    _verify(db, receipt)
    obs = receipt["release_window"]
    assert [r["local_cut_date"] for r in obs] == ["2026-10-26"] * 3 + ["2026-10-27"] * 3
    assert [r["released_baseline"] for r in obs] == [16, 0, 0, 4, 0, 0]
    assert [r["released_rework"] for r in obs] == [7, 0, 0, 1, 0, 0]
    assert [r["source_jobs"] for r in obs] == [23] * 3 + [28] * 3
    assert [r["active_aircraft"] for r in obs] == [1] * 3 + [2] * 3
    assert all(r["source_jobs"] == r["source_baseline"] + r["source_rework"] for r in obs)
    with closing(sqlite3.connect(db)) as con:
        assert [
            r[0]
            for r in con.execute(
                "SELECT upserts FROM method_source WHERE dataset='flow_budget' ORDER BY shift_id"
            )
        ] == [23, 0, 0, 5, 0, 0]
        assert con.execute("SELECT COUNT(*) FROM perf_team_shift").fetchone()[0] == 24
        assert not con.execute("""SELECT 1 FROM plan_job j JOIN plan_run r USING(plan_id)
                    JOIN sim_shift s USING(shift_id) WHERE s.production_day='2026-10-26' AND j.line=1202""").fetchone()


def test_idle_wip_can_resume_without_reopening_completed_work(tmp_path):
    db = tmp_path / "idle.db"
    fleet = FleetSpec(
        aircraft=1,
        baseline_tasks=4,
        rework_tasks=8,
        late_part_percent=0,
        horizon_days=30,
        seed=3,
        release_lead_days=0,
    )
    floor = FloorSpec(
        duration_sigma=0,
        planned_absence=0,
        late_absence=0,
        qa_reject=0,
        new_undated=0,
        kit_shortage=0,
        part_slip=0,
        deviation=0,
        pull_ahead=0,
        oos_work=0,
    )
    receipt = simulate(db, days=2, seed=3, fleet=fleet, floor=floor, max_moves=0, max_repairs=0)
    _verify(db, receipt)
    observations = receipt["release_window"]
    assert [r["source_jobs"] for r in observations] == [2, 2, 2, 3, 3, 3]
    assert [r["source_open"] for r in observations] == [2, 0, 0, 1, 0, 0]
    assert [r["census_jobs"] for r in observations] == [2, 0, 0, 3, 0, 0]
    assert [r["released_rework"] for r in observations] == [1, 0, 0, 1, 0, 0]
    with closing(sqlite3.connect(db)) as con:
        resumed = observations[3]["shift_id"]
        assert (
            con.execute(
                "SELECT COUNT(*) FROM exec_work WHERE shift_id=? AND status='EARNED'", (resumed,)
            ).fetchone()[0]
            == 1
        )
