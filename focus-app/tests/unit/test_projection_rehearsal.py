"""A SQL storage fixture must stay deterministic, connected, and isolated."""

import json
from importlib import import_module
from pathlib import Path

import pytest

from focus.data.catalog import SqlCatalog
from focus.data.sql import SqlError, bulk_insert
from focus.ids import JobKey, PhaseKey, digest_id

projection = import_module("evidence.04.projections")
runner = import_module("evidence.04.rehearse")
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def sample():
    case = projection.Case(1)
    return case, case.line(1201)


def test_replay_and_dynamic_fleet(sample):
    case, tables = sample
    assert tables == projection.Case(1).line(1201)
    assert list(projection.Case(50).lines) == list(range(1201, 1251))
    other = projection.Case(2)
    assert case.snapshot != other.snapshot
    for rows in tables.values():
        assert all(row["LineNumber"] == 1201 and row["SnapshotId"] == case.snapshot for row in rows)
        assert rows[0]["SnapshotId"] != other.snapshot
    second = other.line(1202)
    assert {r["JobId"] for r in second["Job"]}.isdisjoint(r["JobId"] for r in tables["Job"])
    assert {r["Team"] for r in second["Job"]} == {r["Team"] for r in tables["Job"]}


@pytest.mark.parametrize("count", [0, -1, True, 1.1, "1", 51])
def test_bounded_experiment(count):
    with pytest.raises(ValueError):
        projection.Case(count)


def test_inventory_and_held_work(sample):
    case, tables = sample
    (aircraft,) = tables["Aircraft"]
    jobs = tables["Job"]
    assert len(jobs) == aircraft["CensusJobs"] == 7500
    assert sum(r["IsRework"] for r in jobs) == 3000
    assert sum(r["IsRework"] and r["StatusClass"] == "OPEN" for r in jobs) == 900
    assert sum(r["Disposition"] == "VERIFIED_COMPLETE" for r in jobs) == 2100
    assert sum(r["Disposition"] == "ADMITTED" for r in jobs) == aircraft["AdmittedOpenJobs"] == 5400
    assert sum(r["FinalQaRequired"] for r in jobs) == 540
    assert len({r["JobId"] for r in jobs}) == len(jobs)
    assert case.header()["CensusJobs"] == len(jobs)
    assert case.header()["Namespace"] == "FIXTURE"
    assert aircraft["DueState"] == "UNKNOWN" and aircraft["DueUnknownReason"]
    held = {r["JobId"] for r in jobs if r["StatusClass"] == "OPEN" and not r["ExecutableEligible"]}
    assert len(held) == len(tables["PartShortage"]) == aircraft["ExecutableOnlyJobs"] == 1080
    milestones = {r["MilestoneId"]: r for r in tables["ReleaseMilestone"]}
    for row in tables["PartShortage"]:
        milestone = milestones[row["ReleaseMilestoneId"]]
        assert milestone["ReleaseStatus"] == "CONDITIONAL"
        assert row["UsedOnJobId"] in held
        assert json.loads(milestone["ScopeJobIdsJson"]) == [row["UsedOnJobId"]]
    assert len(tables["ReworkLink"]) == 3000
    for link in tables["ReworkLink"]:
        assert link["ChildJobId"] != link["RootJobId"]


def test_edges_and_phase_identities(sample):
    _, tables = sample
    jobs = {r["JobId"]: r for r in tables["Job"]}
    phases = {r["PhaseId"]: r for r in tables["Phase"]}
    milestones = {r["MilestoneId"] for r in tables["ReleaseMilestone"]}
    assert len(phases) == len(tables["Phase"]) == 13440
    for row in jobs.values():
        key = JobKey("DEMO", "787", 1201, row["Soi"], None, None, None, None)
        assert key.id == row["JobId"]
        assert PhaseKey(key, "RELEASE", 0).id == row["FinishPhaseId"]
        assert row["StartPhaseId"] in phases
    edges = tables["Edge"]
    assert len(edges) == 29920
    template = [r for r in edges if r["Basis"] == "SOURCE_PNET"]
    assert len(template) == 22000
    assert sum(r["EdgeType"] == "FS" for r in template) == 21560
    assert len({r["EdgeId"] for r in edges}) == len(edges)
    for row in edges:
        a, b = row["FromNodeId"], row["ToNodeId"]
        assert row["EdgeId"] == digest_id(
            "EDG", (a, b, row["EdgeType"], row["LagMinutes"], row["Basis"])
        )
        if row["FromJobId"] is None:
            assert a in milestones
        else:
            assert phases[a]["JobId"] == row["FromJobId"]
        assert phases[b]["JobId"] == row["ToJobId"]


def test_projection_accepts_only_application_columns(sample):
    case, tables = sample
    catalog = SqlCatalog(ROOT)
    for suffix, rows in {"": [case.header()], **tables}.items():
        cols = catalog.bulk_columns("focus.Snapshot" + suffix, tuple(rows[0]))
        assert {c.name for c in cols} == set(rows[0])
        assert {
            c.name
            for c in catalog.bulk_columns("focus.Snapshot" + suffix)
            if not c.nullable and not c.has_default
        } <= set(rows[0])
        with pytest.raises(SqlError, match="TRANSACTION_REQUIRED"):
            bulk_insert(
                EmptyTransaction(), catalog, "focus.Snapshot" + suffix, rows[:1], columns=rows[0]
            )


class EmptyTransaction:
    def execute(self, statement):
        assert statement.startswith("SELECT @@TRANCOUNT")

    def fetchone(self):
        return (0, 0)


def test_changed_or_missing_row_fails():
    digest = runner.Digest()
    digest.add((1, "O'Brien 野 ", None))
    receipt = digest.receipt()
    for changed in [
        [],
        [(1, "O'Brien 野", None)],
        [(1, "O'Brien 野 ", "")],
        [(1, "O'Brien 野 ", None)] * 2,
    ]:
        with pytest.raises(RuntimeError, match="mismatch"):
            got = runner.Digest()
            for row in changed:
                got.add(row)
            runner.verify_rows("Job", got.receipt(), receipt)
    runner.verify_rows("Job", digest.receipt(), receipt)


@pytest.mark.parametrize("db,port", [("shared", "16393"), ("FOCUS_VERIFY", "1433"), ("", "")])
def test_no_external_target(db, port):
    with pytest.raises(ValueError):
        runner.settings({"FOCUS_VERIFY_DB": db, "FOCUS_VERIFY_PORT": port})


def test_workplace_environment_cannot_redirect_disposable_run():
    cfg = runner.settings(
        {
            "FOCUS_VERIFY_DB": "FOCUS_VERIFY",
            "FOCUS_VERIFY_PORT": "16393",
            "FOCUS_VERIFY_PASSWORD": "test",
            "FOCUS_SQL_HOST": "other",
            "FOCUS_MODE": "live",
        }
    )
    assert cfg.sql_host == "127.0.0.1" and cfg.sql_port == 16393 and cfg.mode == "fixture"


def test_replay_receipts_detect_missing_work():
    compare = import_module("evidence.04.compare_rehearsals").compare
    rows = {
        name: {"rows": 1, "digest": "a" * 64, "columns": ["LineNumber"]} for name in projection.KEYS
    }
    offline = {
        "schema": "schema",
        "snapshot_id": "fixture1",
        "scope": "synthetic generation only",
        "spec": {"aircraft": 1},
        "tables": rows,
    }
    sql = {
        **offline,
        "scope": "synthetic SQL projections",
        "rows_after_rollback": 0,
        "tables": {k: {**v, "verified_rows": 1} for k, v in rows.items()},
    }
    assert compare(offline, sql)["matching_tables"] == 7
    with pytest.raises(ValueError, match="cleanup"):
        compare(offline, {**sql, "rows_after_rollback": 1})
    with pytest.raises(ValueError, match="spec"):
        compare(offline, {**sql, "spec": {"aircraft": 50}})
    for key, new in (("digest", "b" * 64), ("verified_rows", 0), ("rows", 2), ("columns", ["Other"])):
        with pytest.raises(ValueError, match="Edge"):
            wrong = {**sql["tables"]["Edge"], key: new}
            compare(offline, {**sql, "tables": {**sql["tables"], "Edge": wrong}})
    del sql["tables"]["Phase"]
    with pytest.raises(ValueError, match="Missing"):
        compare(offline, sql)


def test_generation_only_never_opens_sql(monkeypatch, capsys):
    def refused(*_):
        pytest.fail("Offline rehearsal tried to connect to a server")

    monkeypatch.setattr(runner.SqlConnectionFactory, "connect", refused)
    monkeypatch.setenv("FOCUS_MODE", "live")
    monkeypatch.setenv("FOCUS_SQL_HOST", "other")
    monkeypatch.setattr(runner.sys, "argv", ["rehearse", "--aircraft", "1"])
    runner.main()
    report = json.loads(capsys.readouterr().out)
    assert report["schedule_produced"] is False and report["end_to_end_seconds"] is None
    assert sum(t["rows"] for t in report["tables"].values()) == 56021
    assert report["scope"] == "synthetic generation only"
    assert all("verified_rows" not in t for t in report["tables"].values())
    reference = json.loads((ROOT / "evidence/04/sql-1.json").read_bytes())
    counts = import_module("evidence.04.compare_rehearsals").compare(report, reference)
    assert counts == {"matching_tables": 7, "matching_projection_rows": 56021}


def test_checkpoint_cannot_claim_cleanup(capsys):
    runner._checkpoint({"storage_trial_us": 100, "tables": {}})
    io = capsys.readouterr()
    assert io.out == ""
    status = json.loads(io.err)
    assert status["storage_trial_us"] == 100
    assert status["cleanup"] == "pending" and status["rows_after_rollback"] is None
