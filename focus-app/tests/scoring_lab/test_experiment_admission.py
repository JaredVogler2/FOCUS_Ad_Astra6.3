"""Readiness checks for the lab only. A reduced trial is never gate evidence."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from shutil import copyfile

import pytest

from tools.scoring_lab.__main__ import main
from tools.scoring_lab.audit import audit_run
from tools.scoring_lab.decision import DEFAULTS
from tools.scoring_lab.experiments import (
    _execute,
    _proof,
    _validate_spec,
    _verify,
    facts_sha,
    jobs,
    load_spec,
    runs,
    simulate,
)
from tools.scoring_lab.facts import grading

SPECS = Path("tools/scoring_lab/specs")


@pytest.mark.parametrize(
    "invalid",
    [
        {"id": "../../escape"},
        {"days": True},
        {"days": 121},
        {"fleets": []},
        {"floor": []},
        {"seeds": [True]},
        {"seeds": [42, 42]},
        {"seeds": [2**63]},
        {"archetypes": ["TB99"]},
        {"archetypes": ["TB0"] * 12},
        {"assignment": "twin"},
        {"workers": False},
        {"floor_overrides": {"defect_found": True}},
        {"floor_overrides": {"defect_found": "nan"}},
        {"floor_overrides": {"undocumented": 1}},
    ],
)
def test_bad_design_rejected_before_running(invalid):
    valid = load_spec(SPECS / "smoke.yaml")
    with pytest.raises(ValueError):
        _validate_spec({**valid, **invalid})


def test_full_smoke_is_not_reduced_by_default(tmp_path):
    for path in SPECS.glob("*.yaml"):
        assert load_spec(path)["id"] == path.stem
    (row,) = jobs(load_spec(SPECS / "smoke.yaml"))
    fleet = row["fleet"]
    assert (fleet.aircraft, fleet.team_count, fleet.seed) == (10, 12, 101)
    assert fleet.baseline_tasks + fleet.rework_tasks == 7500
    assert [v.name for v in row["assignment"].values()] == [f"TB{i}" for i in range(12)]
    assert not row["reduced_diagnostic"]
    with pytest.raises(ValueError, match="REDUCED_DIAGNOSTIC_ONLY"):
        simulate(load_spec(SPECS / "ex6_safety.yaml"), tmp_path, reduced=True)
    with pytest.raises(ValueError, match="INVALID_WORKER_COUNT"):
        simulate(load_spec(SPECS / "smoke.yaml"), tmp_path, workers=True)
    assert main(["axioms", "--candidates", "SC0,unknown", "--out", str(tmp_path)]) == 1


@pytest.fixture(scope="module")
def reduced_runs(tmp_path_factory):
    root = tmp_path_factory.mktemp("diagnostic")
    (design,) = jobs(load_spec(SPECS / "tiny.yaml"), reduced=True)
    replay = _execute((design, root, True))
    assert replay["rerun_verified"] and replay["replay"] == _proof(replay)
    ((saved, db),) = runs(root)
    assert saved == _execute((design, root, False))
    assert grading().policy_key == "grading-demo-v1"
    assert (
        saved["policy"]["grading-demo-v1"]
        == saved["measurements"]["policy_sha"]
        == grading().semantic_sha
    )
    assert saved["reduced_diagnostic"] and saved["audit"]["behavior"]["passed"] is None
    assert saved["audit"]["required_groups"] == 15
    assert saved["audit"]["plans"] == 6 and saved["audit"]["team_shifts"] == 42
    assert saved["audit"]["obligations"] > 0
    return saved, db


def test_cache_tampering_does_not_pass(reduced_runs):
    row, db = reduced_runs
    for fields in (
        {"replay": {}},
        {"facts_sha": "bogus"},
        {"database_sha": "bogus"},
        {"audit": {}},
        {"measurements": {**row["measurements"], "repeatable": False}},
    ):
        with pytest.raises(ValueError, match="LAB_CACHE_MISMATCH|UNVALIDATED_SIMULATION"):
            _verify({**row, **fields}, db)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE sim_shift SET plan_status='INVALID'",
        "UPDATE plan_run SET required_skips=1",
        "UPDATE plan_run SET violations=1",
        "UPDATE plan_validation SET repeatable=0",
        "UPDATE plan_validation SET coverage='{}'",
        "UPDATE plan_validation SET policy_sha='wrong'",
        "UPDATE plan_validation SET snapshot_sha='wrong'",
        "UPDATE perf_team_shift SET defect_escapes=999",
        "UPDATE method_trait SET archetype='TB4'",
        "DELETE FROM plan_job WHERE job=(SELECT job FROM plan_job LIMIT 1)",
        "DELETE FROM plan_assignment WHERE rowid=1",
        "DELETE FROM perf_unit WHERE rowid=1",
        "DELETE FROM perf_team_shift WHERE rowid=1",
    ],
)
def test_partial_run_cannot_be_used_for_scoring(reduced_runs, tmp_path, statement):
    row, db = reduced_runs
    copy = tmp_path / "corrupt.db"
    copy.write_bytes(db.read_bytes())
    with closing(sqlite3.connect(copy)) as con:
        assert con.execute(statement).rowcount
        con.commit()
    with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION"):
        audit_run(copy, row, row["measurements"])


def test_immutable_metrics_pipeline_missing_controls_are_not_passes(tmp_path, reduced_runs):
    receipt, source = reduced_runs
    arm = tmp_path / "lab" / "tiny" / receipt["cache_key"]
    arm.mkdir(parents=True)
    db = arm / "facts.db"
    copyfile(source, db)
    copyfile(source.with_name("receipt.json"), arm / "receipt.json")
    out = tmp_path / "results"
    params = [
        "metrics",
        "--facts",
        str(tmp_path / "lab"),
        "--candidates",
        "SC0",
        "--env",
        "TAX10-hold-none",
        "--out",
        str(out),
    ]
    assert main(params) == 0
    table = json.loads((out / "metrics.json").read_bytes())
    (row,) = table["metrics"]
    assert row["M1"] is None and row["M8"] is None and row["minimum_arm"] == 0
    report = tmp_path / "decision.md"
    assert main(["decide", "--prereg", str(DEFAULTS), "--metrics", str(out), "--out", str(report)]) == 0
    assert "Retain SC0" in report.read_text()
    with closing(sqlite3.connect(db)) as con:
        # An unrelated source counter still needs the whole-database check.
        con.execute("update sim_shift set source_upserts=source_upserts+1")
        con.commit()
        assert facts_sha(db) == receipt["facts_sha"]
        assert main(params) == 2
    copyfile(source, db)
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("update plan_run set controllable_late_cost_cents='1000'")
    # Economic corruption now fails before any standalone grade is yielded.
    with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION"):
        facts_sha(db)
    assert main(params) == 2
    copyfile(source, db)
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("update perf_team_shift set stored_score='99.0' where stored_score is not null")
    assert main(params) == 2


def test_failed_attempt_preserves_only_rejection_evidence(reduced_runs, tmp_path, monkeypatch):
    from focus.sim import runner

    old, db = reduced_runs
    (design,) = jobs(load_spec(SPECS / "tiny.yaml"), reduced=True)

    def reject(path, **kwargs):
        copyfile(db, path)
        with closing(sqlite3.connect(path)) as con:
            con.execute("UPDATE plan_run SET stop_reason='DEADLINE' WHERE rowid=1")
            con.execute("UPDATE plan_validation SET repeatable=0")
            con.commit()
        return {**old["measurements"], "repeatable": False}

    monkeypatch.setattr(runner, "simulate", reject)
    for _ in range(2):
        with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION"):
            _execute((design, tmp_path, False))
    files = list(tmp_path.rglob("rejection-*.json"))
    assert len(files) == 2
    for f in files:
        data = json.loads(f.read_bytes())
        assert data["admitted"] is False and not data["replay"]
        assert data["plans"][0]["stop_reason"] == "DEADLINE"
        assert data["plans"][0]["repeatable"] == 0
        assert len(data["plans"]) == 6 and data["reason"] == "UNVALIDATED_SIMULATION"
        assert data["spec_sha"] == design["spec_sha"]
    assert not list(tmp_path.rglob("*.db"))
    with pytest.raises(FileNotFoundError, match="LAB_FACTS_UNAVAILABLE"):
        list(runs(tmp_path))


def test_failed_before_creation_is_unknown_and_sanitized(tmp_path, monkeypatch):
    from focus.sim import runner

    (design,) = jobs(load_spec(SPECS / "tiny.yaml"))

    def fail(*args, **kwargs):
        raise ValueError("sensitive debug text")

    monkeypatch.setattr(runner, "simulate", fail)
    with pytest.raises(ValueError, match="sensitive debug text"):
        _execute((design, tmp_path, False))
    (f,) = tmp_path.rglob("rejection-*.json")
    assert "sensitive debug text" not in f.read_text()
    result = json.loads(f.read_bytes())
    assert result["plans"] is None and result["reason"] == "LAB_ATTEMPT_FAILED"
