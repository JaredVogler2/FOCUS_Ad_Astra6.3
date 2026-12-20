"""Reduced three-aircraft experiment through the real optimizer, final validator and score policy."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction

from focus.config import load_settings
from focus.data.fullscale_fixture import FleetSpec
from focus.performance.score import NEUTRAL, formula, oos_rate
from focus.policy import load_policy_set
from focus.sim.db import SCHEMA_VERSION
from focus.sim.runner import simulate
from focus.sim.state import Replica
from focus.sim.traits import FloorSpec, TeamTraits
from tests.simulation_fixtures import simulation_pair  # noqa: F401


def _open(db):
    connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return closing(connection)


def _components(row):
    return {k: Fraction(v) for k, v in json.loads(row["stored"]).items()}


def test_team_scores_are_the_canonical_formula(simulation_pair):  # noqa: F811
    policy = load_policy_set(load_settings({})).grading
    with _open(simulation_pair[0]) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        shifts = db.execute("SELECT * FROM sim_shift").fetchall()
        assert len(shifts) == 6
        for shift in shifts:
            assert datetime.fromisoformat(shift["start"]) - datetime.fromisoformat(
                shift["cutoff"]
            ) == timedelta(minutes=20)
        rows = db.execute("SELECT * FROM perf_team_shift").fetchall()
        assert len(rows) == 42 and any(row["stored_score"] for row in rows)
        for row in rows:
            assert row["policy_sha"] == policy.semantic_sha
            key = row["team"], row["shift_id"]
            units = list(db.execute("SELECT * FROM perf_unit WHERE team=? AND shift_id=?", key))
            extra = list(db.execute("SELECT * FROM perf_offplan WHERE team=? AND shift_id=?", key))
            b = sum(Fraction(u["spm"]) for u in units)
            e = sum(Fraction(u["spm"]) for u in units if u["relieved"])
            cp = sum(Fraction(u["spm"]) for u in units if u["status"] == "EARNED")
            o = oos_rate(policy) * sum(Fraction(u["spm"]) for u in units if u["oos_charged"])
            total = sum(Fraction(u["spm"]) for u in extra)
            uc = sum(Fraction(u["spm"]) for u in extra if not u["oos_by_choice"])
            assert _components(row) == {
                "B0": b,
                "B": b,
                "D": b - e,
                "E": e,
                "Cp": cp,
                "O": o,
                "U": total,
                "Uc": uc,
            }
            expected = formula(Fraction(b), Fraction(e), Fraction(cp), Fraction(uc), o, policy)
            if expected is NEUTRAL:
                assert row["stored_status"] == "neutral" and row["stored_score"] is None
            else:
                assert expected.score == Decimal(row["stored_score"])
        plans = list(db.execute("SELECT * FROM plan_run ORDER BY rowid"))
        assert len(plans) == 12
        heads = {}
        for plan in plans:
            assert plan["incumbent_id"] == heads.get(plan["purpose"])
            assert plan["valid"] and plan["validation_id"] and not plan["required_skips"]
            assert not plan["violations"]
            validation = db.execute(
                "SELECT * FROM plan_validation WHERE validation_id=?", (plan["validation_id"],)
            ).fetchone()
            assert validation["repeatable"] and all(
                c["status"] != "SKIPPED" for c in json.loads(validation["coverage"]).values()
            )
            assert (
                db.execute(
                    "SELECT COUNT(*) FROM plan_job WHERE plan_id=?", (plan["plan_id"],)
                ).fetchone()[0]
                >= 72
            )

            assert (
                db.execute(
                    "SELECT COUNT(*) FROM plan_aircraft WHERE plan_id=?", (plan["plan_id"],)
                ).fetchone()[0]
                == 3
            )
            heads[plan["purpose"]] = plan["plan_id"]
        assert set(heads) == {"FORECAST", "EXECUTABLE"}


def test_simulation_is_deterministic(simulation_pair):  # noqa: F811
    with _open(simulation_pair[0]) as first, _open(simulation_pair[1]) as second:
        tables = [
            name for (name,) in first.execute("SELECT name FROM sqlite_schema WHERE type='table'")
        ]
        assert len(tables) > 40
        for table in tables:
            query = f'SELECT * FROM "{table}"'
            assert list(first.execute(query)) == list(second.execute(query)), table
        query = "SELECT purpose,shift_id,decision_digest FROM plan_run ORDER BY rowid"
        assert list(first.execute(query)) == list(second.execute(query))


def test_work_finished_after_the_cut_counts_once_in_its_own_shift(tmp_path, monkeypatch):
    # An idle S1 crew can finish this S2 task in 73 minutes. Its 80-minute standard cannot fit
    # the remaining 75 regular minutes. Both pre-shift plans must still place it in S2.
    original = Replica.pull

    def late_release(self, shift, *args):
        result = original(self, shift, *args)
        if shift.number == 1:
            soi = "B-10-00004"
            budget = self.get("flow_budget", LINE_NUMBER=1201, JOB_NUMBER=soi)
            job = self.get("master_task_list", LINE_NUMBER=1201, SHOP_ORDER_IDENTIFIER=soi)
            self._put("flow_budget", [dict(budget, CRITICAL_FLOW_MINUTES=80, TOTAL_LABOR_MINUTES=80)])
            self._put("master_task_list", [dict(job, FIRST_AVAILABLE="2026-10-26T13:00:00")])
        return result

    monkeypatch.setattr(Replica, "pull", late_release)
    path = tmp_path / "after.db"
    fleet = FleetSpec(
        aircraft=3, team_count=6, seed=3, baseline_tasks=16, rework_tasks=8, horizon_days=38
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
    receipt = simulate(
        path,
        days=1,
        fleet=fleet,
        seed=3,
        floor=floor,
        traits={"PROD-04": TeamTraits("EARLY", efficiency=1.1)},
        max_moves=0,
        max_repairs=0,
        planning="full",
        purposes=("EXECUTABLE",),
    )
    assert receipt["invalid_plans"] == 0
    from tools.scoring_lab.facts import read_sim

    measured = list(read_sim(path, calibration=True))
    assert sum(row.stored["Uc"] for row in measured if row.team == "PROD-04") >= 80
    with _open(path) as db:
        a, b, c = list(db.execute("SELECT * FROM sim_shift ORDER BY start"))
        first, second = list(
            db.execute("""SELECT * FROM exec_work WHERE team='PROD-04' AND line=1201
                                    ORDER BY shift_id""")
        )
        assert first["shift_id"] == a["shift_id"] and first["status"] == "EARNED" and first["offplan"]
        assert b["cutoff"] < first["end"] < b["start"]
        assert second["shift_id"] == b["shift_id"] and second["status"] == "DONE_BEFORE_SHIFT"
        assert not second["worked_minutes"] and first["phase_id"] == second["phase_id"]
        assert [
            r[0]
            for r in db.execute(
                "SELECT shift_id FROM plan_assignment WHERE phase_id=?", (first["phase_id"],)
            )
        ] == [b["shift_id"]] * 2
        scores = [
            _components(row)
            for row in db.execute(
                "SELECT * FROM perf_team_shift WHERE team='PROD-04' ORDER BY shift_id"
            )
        ]
        assert scores[0]["Uc"] == 80 and scores[1]["E"] == 80
        assert scores[1]["D"] == scores[1]["Cp"] == scores[1]["Uc"] == 0
        assert (
            db.execute(
                "SELECT COUNT(*) FROM perf_offplan WHERE phase_id=?", (first["phase_id"],)
            ).fetchone()[0]
            == 1
        )
        assert (
            db.execute(
                "SELECT upserts FROM method_source WHERE dataset='master_task_list' AND shift_id=?",
                (c["shift_id"],),
            ).fetchone()[0]
            > 0
        )
