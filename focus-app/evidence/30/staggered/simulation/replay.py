"""Run from the app root with PYTHONPATH=. .venv/bin/python evidence/30/staggered/simulation/replay.py"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.data.fullscale_fixture import FleetSpec
from focus.sim.runner import simulate
from focus.sim.traits import FloorSpec


def run(path):
    # Small enough to exhaust all released work and then resume with another repair.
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
    receipt = simulate(path, days=2, seed=3, floor=floor, fleet=fleet, max_moves=0, max_repairs=0)
    assert not receipt["invalid_plans"] and receipt["repeatable"]
    with closing(sqlite3.connect(path)) as db:
        for shift in receipt["release_window"]:
            key = (shift["shift_id"],)
            shift["cutoff_utc"] = db.execute(
                "SELECT cutoff FROM sim_shift WHERE shift_id=?", key
            ).fetchone()[0]
            plans = list(
                db.execute(
                    """SELECT purpose,violations,required_skips,assignments FROM plan_run
                JOIN plan_validation USING (plan_id,validation_id)
                WHERE shift_id=? AND valid=1 AND repeatable=1 ORDER BY purpose""",
                    key,
                )
            )
            assert [p[0] for p in plans] == ["EXECUTABLE", "FORECAST"]
            shift["violations"] = sum(p[1] for p in plans)
            shift["required_skips"] = sum(p[2] for p in plans)
            assert not shift["violations"] and not shift["required_skips"]
            shift["assignments"] = {p[0]: p[3] for p in plans}
            shift["earned_segments"] = db.execute(
                "SELECT COUNT(*) FROM exec_work WHERE shift_id=? AND status='EARNED'", key
            ).fetchone()[0]
    shifts = receipt["release_window"]
    assert [s["source_open"] for s in shifts] == [2, 0, 0, 1, 0, 0]
    assert shifts[3]["earned_segments"] == 1
    return {k: receipt[k] for k in ("synthetic", "status_label", "run_id", "profile", "release_window")}


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        result = run(Path(tmp) / "simulation.db")
    print(json.dumps(result, indent=2, sort_keys=True))
