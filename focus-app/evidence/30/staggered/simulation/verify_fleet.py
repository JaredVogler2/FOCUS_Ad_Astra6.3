"""Audit the six-shift release study against its independent FINAL and frozen units."""

import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path

from focus.codec import content_sha256
from focus.ids import digest_id


def audit(db, receipt):
    assert receipt["synthetic"] and receipt["repeatable"] and not receipt["invalid_plans"]
    assert receipt["status"] == "COMPLETE" and receipt["aircraft"] == 50
    assert receipt["shifts"] == len(receipt["release_window"]) == 6
    (info,) = db.execute("SELECT * FROM sim_run")
    assert info["run_id"] == receipt["run_id"] and info["synthetic"] == 1
    assert json.loads(info["profile"]) == receipt["profile"]
    assert receipt["profile"]["fleet"]["release_lead_days"] == 30
    assert db.execute("SELECT COUNT(*) FROM plan_run").fetchone()[0] == 12
    assert db.execute("SELECT COUNT(*) FROM plan_validation").fetchone()[0] == 12
    report = {
        k: receipt[k]
        for k in ("run_id", "profile", "synthetic", "policy_sha", "planning_policy_sha", "seed")
    }
    report["scope"] = (
        "Reduced synthetic floor study. Simulated shifts, no timed SQL Server publication or display."
    )
    report["shifts"] = []
    heads, digests = {}, []
    baseline = repairs = 0
    previous = {}
    shifts = db.execute("SELECT * FROM sim_shift ORDER BY start")
    for cut, window in zip(shifts, receipt["release_window"], strict=True):
        sid = cut["shift_id"]
        assert sid == window["shift_id"]
        baseline += window["released_baseline"]
        repairs += window["released_rework"] + window["new_floor_rework"]
        assert window["source_baseline"] == baseline and window["source_rework"] == repairs
        assert baseline + repairs == window["source_jobs"]
        # All 50 aircraft have open work at every cut in this study.
        assert window["active_aircraft"] == 50 and window["census_jobs"] == window["source_jobs"]
        assert datetime.fromisoformat(cut["start"]) - datetime.fromisoformat(
            cut["cutoff"]
        ) == timedelta(minutes=20)
        plans = {}
        for plan in db.execute(
            """SELECT * FROM plan_run JOIN plan_validation USING(plan_id,validation_id)
                WHERE shift_id=? ORDER BY plan_run.rowid""",
            (sid,),
        ):
            purpose = plan["purpose"]
            assert purpose not in plans and plan["incumbent_id"] == heads.get(purpose)
            assert (
                plan["valid"]
                and plan["repeatable"]
                and not plan["violations"]
                and not plan["required_skips"]
            )
            assert all(v["status"] != "SKIPPED" for v in json.loads(plan["coverage"]).values())
            key = (plan["plan_id"],)
            digests.append(plan["decision_digest"])
            assert datetime.fromisoformat(plan["finalized_at"]) <= datetime.fromisoformat(cut["start"])
            heads[purpose] = plan["plan_id"]
            jobs = dict(
                db.execute(
                    "SELECT disposition,COUNT(*) FROM plan_job WHERE plan_id=? GROUP BY disposition",
                    key,
                )
            )
            assert sum(jobs.values()) == window["census_jobs"]
            assert jobs.get("VERIFIED_COMPLETE", 0) + window["source_open"] == window["census_jobs"]
            carried = dict(db.execute("SELECT job,disposition FROM plan_job WHERE plan_id=?", key))
            if purpose in previous:
                for job, prior in previous[purpose].items():
                    assert job in carried
                    if prior == "VERIFIED_COMPLETE":
                        assert carried[job] == prior
            previous[purpose] = carried
            (discovered,) = db.execute(
                "SELECT COUNT(*) FROM plan_job WHERE plan_id=? AND soi LIKE 'SIM-%'", key
            ).fetchone()
            assert (
                discovered
                == sum(s["new_floor_rework"] for s in report["shifts"]) + window["new_floor_rework"]
            )
            aircraft, priced, known = db.execute(
                """SELECT COUNT(*), COUNT(late_cost_cents), COUNT(finish)
                FROM plan_aircraft WHERE plan_id=?""",
                key,
            ).fetchone()
            assert aircraft == window["active_aircraft"]
            plans[purpose] = {
                k: plan[k]
                for k in ("assignments", "decision_digest", "mode", "violations", "required_skips")
            }
            plans[purpose].update(dispositions=jobs, known_finish=known, known_late_cost=priced)
        assert set(plans) == {"EXECUTABLE", "FORECAST"}
        team_rows = list(
            db.execute("SELECT * FROM perf_team_shift WHERE shift_id=? ORDER BY team", (sid,))
        )
        assert {row["team"] for row in team_rows} == {
            team for (team,) in db.execute("SELECT team FROM method_trait")
        }
        bindings = []
        empty = 0
        for score in team_rows:
            pid = heads["EXECUTABLE"]
            gid = digest_id("GOAL", (pid, score["team"], sid))
            assert score["plan_id"] == pid and score["goal_id"] == gid
            assert score["policy_sha"] == receipt["policy_sha"]
            goal = db.execute("SELECT * FROM plan_goal WHERE goal_id=?", (gid,)).fetchone()
            if goal:
                assert goal["team"] == score["team"] and goal["shift_id"] == sid
                assert goal["plan_id"] == pid
            else:
                # GoalRegistry derives a zero-unit obligation on demand.
                empty += 1
            assert Fraction(goal["b0"] if goal else 0) == Fraction(json.loads(score["stored"])["B0"])
            columns = "unit_id,phase_id,line,spm,tier"
            frozen = list(
                db.execute(
                    f"SELECT {columns} FROM plan_goal_unit WHERE goal_id=? ORDER BY unit_id", (gid,)
                )
            )
            actual = list(
                db.execute(
                    f"SELECT {columns} FROM perf_unit WHERE team=? AND shift_id=? AND goal_id=? ORDER BY unit_id",
                    (score["team"], sid, gid),
                )
            )
            assert frozen == actual and (goal or not actual)
            bindings.append(
                (score["team"], pid, goal["membership_sha"] if goal else content_sha256(()))
            )
        outcomes = dict(
            db.execute("SELECT status,COUNT(*) FROM perf_unit WHERE shift_id=? GROUP BY status", (sid,))
        )
        report["shifts"].append(
            dict(
                window,
                cutoff=cut["cutoff"],
                plans=plans,
                team_shifts=len(team_rows),
                bound_goals=len(bindings),
                derived_empty_goals=empty,
                membership_sha=content_sha256(bindings),
                shift_results=dict(Counter(r["stored_status"] for r in team_rows)),
                unit_results=outcomes,
            )
        )
    assert digests == receipt["decision_digests"]
    return report


if __name__ == "__main__":
    with closing(sqlite3.connect(Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        print(
            json.dumps(audit(db, json.loads(Path(sys.argv[2]).read_bytes())), sort_keys=True, indent=2)
        )
