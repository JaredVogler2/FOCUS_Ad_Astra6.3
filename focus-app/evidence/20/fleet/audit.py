"""Offline cross-check of three recorded runs. Does not sign or revalidate artifacts."""

import argparse
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo

DIRECTORY = Path(__file__).parent
STEPS = (
    "acquire_admit",
    "schedule_executable",
    "validate_executable",
    "stage_readback_executable",
    "sign_accept_executable",
    "project_executable",
    "schedule_forecast",
    "validate_forecast",
    "stage_readback_forecast",
    "sign_accept_forecast",
    "project_forecast",
    "retention",
)
GROUPS = {f"V{i}" for i in range(1, 10)} | {
    "E_CAPABILITY",
    "E_COMMITMENT",
    "E_CS",
    "E_ECONOMICS",
    "E_INVENTORY",
    "E_LINEAGE",
}
UNCERTIFIED_ON_SQL = {
    "actual_labor",
    "attendance_shift",
    "cert_course_map",
    "cert_eligibility_matrix",
    "dept_team_skill_ref",
    "etracs_history",
    "inspection_counts",
    "labor_shift",
    "mech_team_inferred",
}


def read(path):
    def unique(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("DUPLICATE_KEY")
        return result

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def check_trial(doc, backend):
    assert doc["synthetic"] is True and doc["backend"] == backend
    assert doc["unchanged_steps_and_report"] is True
    source = doc["source"]
    assert doc["aircraft"] == source["census"]["lines"] == 50
    assert doc["jobs"] == source["datasets"]["master_task_list"]["rows"] == 800
    assert source["census"]["dispositions"] == {"ADMITTED": 800}
    assert source["census"]["duplicate_rows"] == 0
    assert source["cutoff"] == doc["window"]["data_cut_utc"] == "2026-10-26T09:40:00Z"
    cut = datetime.fromisoformat(source["cutoff"])
    pull = datetime.fromisoformat(source["first_pull_utc"])
    assert datetime.fromisoformat(doc["engineering"]["first_pull_utc"]) == pull
    assert datetime.fromisoformat(doc["engineering"]["earlier_pull_or_cut_utc"]) == min(cut, pull)
    assert doc["engineering"]["authorized_display_utc"] is None
    assert doc["engineering"]["within_target"] is None
    assert doc["engineering"]["elapsed_seconds"] is None
    assert doc["engineering"]["display_by_shift_start"] is None
    assert doc["engineering"]["reason"] == "AUTHORIZED_DISPLAY_UNOBSERVED"
    assert tuple(e["step"] for e in doc["outbox"]) == STEPS
    assert len({e["output_sha"] for e in doc["outbox"]}) == 12
    for run in ("cold", "idempotent_replay"):
        steps = doc[run]["steps"]
        assert steps.keys() == set(STEPS)
        prev = 0
        for step in STEPS:
            row = steps[step]
            assert row["wall_ms"] >= 0
            assert prev + row["wall_ms"] <= row["cumulative_ms"] <= doc[run]["wall_ms"]
            prev = row["cumulative_ms"]

    stable = {k: doc[k] for k in ("aircraft", "jobs", "profile")}
    stable.update({k: source[k] for k in ("census", "cutoff")})
    stable["datasets"] = dict(source["datasets"])
    stable["readiness_gaps"] = dict(source["readiness_gaps"])
    # The SQL producer did not certify these optional zero-row feeds. Test this
    # disclosed distinction explicitly rather than equating data quality.
    empty_sql = {
        name for name, row in source["datasets"].items() if row["status"] == "EMPTY_UNCERTIFIED"
    }
    if backend == "sql_replica":
        assert empty_sql == UNCERTIFIED_ON_SQL
        assert stable["readiness_gaps"].pop("DATASET_EMPTY_UNCERTIFIED") == len(empty_sql)
    else:
        assert not empty_sql
        assert stable["readiness_gaps"].pop("ATTENDANCE_FEED_EMPTY") == 1
    for name in UNCERTIFIED_ON_SQL:
        assert stable["datasets"].pop(name) == {
            "status": "EMPTY_UNCERTIFIED" if backend == "sql_replica" else "CERTIFIED_EMPTY",
            "rows": 0,
        }
    assert set(doc["results"]) == {"EXECUTABLE", "FORECAST"}
    assert len({r["published"]["plan_id"] for r in doc["results"].values()}) == 2
    assert len({r["worker_run_id"] for r in doc["results"].values()}) == 2
    for purpose, result in doc["results"].items():
        executable = purpose == "EXECUTABLE"
        assert re.fullmatch("[a-f0-9]{64}", result["decision_digest"])
        assert result["dispositions"] == {("SCHEDULED" if executable else "CONDITIONAL"): 800}
        assert result["planning"]["ran"] == "FULL_SOLVE"
        search = result["search"]
        assert search["moves"] == search["max_moves"] == search["accepted_moves"] == 0
        assert search["stop_reason"] == "MOVE_LIMIT" and search["repeatable"]
        objective = result["objective"]
        assert objective["plan"] == purpose and objective["unplanned_open_jobs"] == 0
        assert objective["cost_known"] == objective["due_date_known"] == objective["rate_known"] == 50
        assert objective["finish_known" if executable else "finish_conditional"] == 50
        pub, project = result["published"], result["project"]
        assert pub["plan_id"] == project["plan_id"] and pub["head_version"] == 1 and pub["current"]
        assert (
            project["verified"]
            and pub["manifest_sha"] == project["rehashed_sha"] == project["manifest_sha"]
        )
        signed = datetime.fromisoformat(pub["accepted_at_utc"])
        finalized = datetime.fromisoformat(pub["finalized_at_utc"])
        assert cut <= signed <= finalized
        step = doc["cold"]["steps"]["sign_accept_" + purpose.lower()]
        assert (finalized - cut) // timedelta(milliseconds=1) <= step["cumulative_ms"]
        if executable:
            assert doc["window"]["plan_and_dashboard_ready_utc"] == pub["finalized_at_utc"]
            start = datetime.fromisoformat(doc["window"]["target_shift_start_utc"])
            assert doc["window"]["late"] is (finalized > start)
            assert pub["goals"] > 0 and pub["units"] > 0
        else:
            assert pub["goals"] == pub["units"] == 0 and pub["delivery_observations"] == 50
        rows = pub["row_counts"]
        assert rows["CommitmentResult"] == 0
        assert rows["PlanJobDisposition"] == 800 and rows["PlanAircraftOutcome"] == 50
        assert rows["PlanDuty"] >= rows["PlanCrewMember"] >= rows["PlanAssignment"] >= 800
        checks = result["checks"]
        assert set(checks) == {"candidate", "serialized", "detached", "readback"}
        assert len({proof["id"] for proof in checks.values()}) == 4
        items = checks["candidate"]["items"]
        assert items["E_INVENTORY"] == 800 and items["E_ECONOMICS"] == 50
        assert items["E_CAPABILITY"] == rows["PlanAssignment"]
        assert items["V6"] == rows["PlanDuty"]
        assert set(items) == GROUPS and items["E_COMMITMENT"] == 0
        assert all(items[k] > 0 for k in GROUPS - {"E_COMMITMENT"})
        for name, proof in checks.items():
            assert proof["required_skips"] == proof["violations"] == 0
            assert set(proof["vacuous"]) == {"E_COMMITMENT"}
            assert proof["items"] == (items if name == "candidate" else items | {"E_ARTIFACT": 1})
            assert proof["groups"] == len(proof["items"])
        stable[purpose] = {
            "digest": result["decision_digest"],
            "dispositions": result["dispositions"],
            "planning": result["planning"],
            "objective": objective,
            "rows": rows,
            "goals": pub["goals"],
            "units": pub["units"],
            "checked": items,
        }
    return stable


def audit(fixture, sql, repeat):
    """Compare independent SQL scopes, then verify parity against file-backed decisions."""
    left, right = check_trial(sql, "sql_replica"), check_trial(repeat, "sql_replica")
    for key in ("scope", "pipeline_id", "report_sha"):
        assert sql[key] != repeat[key], key
    for key in ("source_run_id", "snapshot_id"):
        assert sql["source"][key] != repeat["source"][key], key
    for purpose in ("EXECUTABLE", "FORECAST"):
        first, second = sql["results"][purpose], repeat["results"][purpose]
        assert first["candidate_id"] != second["candidate_id"]
        assert first["worker_run_id"] != second["worker_run_id"]
        assert first["published"]["plan_id"] != second["published"]["plan_id"]
    expected = check_trial(fixture, "fixture")
    for field in left:
        assert left[field] == right[field], ("REPEAT_DRIFT", field)
        assert left[field] == expected[field], ("FIXTURE_DRIFT", field)
    return {purpose: left[purpose]["digest"] for purpose in ("EXECUTABLE", "FORECAST")}


def verify_reference(executable_digest):
    """Recalculate the historical comparator's per-minute economics exactly."""
    reference = read(DIRECTORY.parents[1] / "18/fleet/inspector.json")["full"]
    assert reference["decision_digest"] == executable_digest
    economics = reference["economics"]
    lines = economics["lines"]
    assert len(lines) == len({row["line"] for row in lines}) == 50
    assert sum(row["pricing"] == "model_estimate" for row in lines) == 10
    assert sum(row["pricing"] == "exact_rate" for row in lines) == 40
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    total = Fraction(0)

    def cents(pair):
        return Fraction(pair["num"], pair["den"])

    for row in lines:
        end_grace = date.fromisoformat(row["cs744_unload"]) + timedelta(days=3)
        start = datetime.combine(end_grace, time.min, ZoneInfo("America/New_York"))
        assert start.isoformat() == row["due_local"]
        minute = (start - epoch) // timedelta(minutes=1)
        delay = max(0, row["finish_minute"] - minute)
        penalty = cents(row["daily_cents"]) * delay / 1440
        assert delay == row["delay_minutes"] and penalty == cents(row["penalty_cents"])
        total += penalty
    assert total == cents(economics["known_subtotal_cents"])
    return str(total)


def main():
    if not __debug__:
        raise ValueError("Assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, default=DIRECTORY)
    root = parser.parse_args().directory
    result = audit(*(read(root / name) for name in ("fixture.json", "sql.json", "repeat.json")))
    cents = verify_reference(result["EXECUTABLE"])
    print(
        json.dumps(
            {
                "matching_decision_digests": result,
                "reference_penalty_cents": cents,
                "display": "UNOBSERVED",
            }
        )
    )


if __name__ == "__main__":
    main()
