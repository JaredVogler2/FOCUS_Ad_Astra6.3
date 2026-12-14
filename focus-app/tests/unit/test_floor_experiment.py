"""Adversarial floor evidence and simulation-only acceptance boundaries."""

from contextlib import closing
from datetime import timedelta
from types import SimpleNamespace

import pytest

from focus.calendar import ShiftPolicy, shifts_between
from focus.config import load_settings
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.policy import load_policy_set
from focus.sim import engine
from focus.sim.db import open_db
from focus.sim.feedback import inject_rework, supply
from focus.sim.recognition import Outcome, _review
from focus.sim.state import Replica
from focus.sim.traits import FloorSpec, trait_by_name
from focus.timebase import from_minute


@pytest.fixture
def database(tmp_path):
    with closing(open_db(tmp_path / "demo.db")) as db:
        yield db


def test_refuses_to_replace_existing_study(tmp_path):
    path = tmp_path / "study.db"
    path.write_bytes(b"Evidence")
    with pytest.raises(FileExistsError):
        open_db(path)
    assert path.read_bytes() == b"Evidence"


def test_validation_rejection_never_dispatches_or_moves_head(database, monkeypatch):
    def reject(*args, **kwargs):
        raise engine.SchedulingError(
            "FINAL_VALIDATION_FAILED", rejections=({"violations": 2, "required_skips": 1},)
        )

    monkeypatch.setattr(engine.EngineContext, "from_snapshot", lambda *_: object())
    monkeypatch.setattr(engine, "run_plan", reject)
    monkeypatch.setattr(
        engine, "record_accepted_incumbent", lambda *_: pytest.fail("invalid plan accepted")
    )
    snap = SimpleNamespace(id="snapshot", sections={"incumbent": {"EXECUTABLE": "valid-head"}})
    assert (
        engine.schedule(database, None, snap, None, SimpleNamespace(id="S"), "EXECUTABLE", "auto", {})
        is None
    )
    row = database.execute("SELECT * FROM plan_run").fetchone()
    assert row["valid"] == 0 and row["assignments"] == 0 and row["incumbent_id"] == "valid-head"
    assert row["required_skips"] == 1 and row["violations"] == 2
    assert database.execute("SELECT count(*) FROM plan_goal").fetchone()[0] == 0


def test_twin_reviewer_checks_evidence_cause_and_scope(database):
    """Preserve the historical review and claim behavior experiment."""
    historical = load_policy_set(load_settings({"FOCUS_GRADING_POLICY_ID": "grading-demo-v1"})).grading
    goal = SimpleNamespace(shift_id="this", team="T")
    unit = SimpleNamespace(id="U", phase=SimpleNamespace(id="PHASE"))
    part = Outcome("MISSED", "LATE_PART", "PART:a")
    database.execute("INSERT INTO exec_disruption VALUES ('other','T','PHASE','LATE_PART','PART:a')")
    assert _review(database, goal, unit, part, trait_by_name("TB0"), historical) == ((), False)
    assert _review(database, goal, unit, part, trait_by_name("TB5"), historical)[1] is False
    database.execute("INSERT INTO exec_disruption VALUES ('this','T','PHASE','LATE_PART','PART:a')")
    assert _review(database, goal, unit, part, trait_by_name("TB0"), historical) == (
        ("LATE_PART",),
        True,
    )
    assert _review(database, goal, unit, part, trait_by_name("TB6"), historical) == ((), False)
    stop = Outcome("MISSED", "QUALITY_OR_SAFETY_STOP", "NCR:s")
    database.execute(
        "INSERT INTO exec_disruption VALUES ('this','T','PHASE','QUALITY_OR_SAFETY_STOP','NCR:s')"
    )
    assert _review(database, goal, unit, stop, trait_by_name("TB0"), historical) == ((), False)


@pytest.mark.parametrize("behavior", ["TB0", "TB5", "TB6"])
def test_current_twin_relief_uses_verified_absence_regardless_of_claim_behavior(database, behavior):
    policy = load_policy_set(load_settings({})).grading
    goal = SimpleNamespace(shift_id="this", team="T")
    unit = SimpleNamespace(id="U", phase=SimpleNamespace(id="PHASE"))
    trait = trait_by_name(behavior)
    for cause, evidence in (("LATE_PART", "PART:a"), ("REWORK_INJECTION", "NCR:s")):
        database.execute(
            "INSERT INTO exec_disruption VALUES ('this','T','PHASE',?,?)", (cause, evidence)
        )
        outcome = Outcome("MISSED", cause, evidence)
        assert _review(database, goal, unit, outcome, trait, policy) == ((), False)
    absence = Outcome("MISSED", "CAPACITY_SHORTAGE", "ABSENT:a")
    database.execute(
        "INSERT INTO exec_disruption VALUES ('other','T','PHASE','CAPACITY_SHORTAGE','ABSENT:a')"
    )
    assert _review(database, goal, unit, absence, trait, policy) == ((), False)
    assert database.execute("SELECT count(*) FROM perf_claim").fetchone()[0] == 0
    database.execute(
        "INSERT INTO exec_disruption VALUES ('this','T','PHASE','CAPACITY_SHORTAGE','ABSENT:a')"
    )
    assert _review(database, goal, unit, absence, trait, policy) == (("CAPACITY_SHORTAGE",), True)
    assert database.execute("SELECT count(*) FROM perf_claim WHERE approved=1").fetchone()[0] == 1


def test_source_replica_applies_shortages_datings_removals_and_new_rework_at_cut(database):
    fleet = build_fleet(
        FleetSpec(aircraft=1, team_count=3, baseline_tasks=16, rework_tasks=8, horizon_days=38, seed=3)
    )
    replica = Replica(database, fleet, "America/New_York")
    cfg = load_settings({})
    calendar = ShiftPolicy.from_policy(load_policy_set(cfg).planning)
    day = fleet.cutoff.date()
    s1, s2, s3 = shifts_between(day, day, calendar, cfg.site)
    first = FloorSpec(new_undated=1, part_slip=0)
    replica.pull(s1, fleet.cutoff, 3, first)
    row = next(replica.rows("etracs_active"))
    replica._put("etracs_active", [dict(row, ETRAC_ECD=day.isoformat())])
    supply(replica, s1, 3, first)
    first_cut = from_minute(s2.start) - timedelta(minutes=20)
    target = SimpleNamespace(line=1201, native_id="B-10-00001")
    inject_rework(
        replica, s1, first_cut + timedelta(minutes=1), target, "PROD-02", 173, "NCR:a", "phase"
    )
    later = FloorSpec(new_undated=0, dating=1)
    _, removed = replica.pull(s2, first_cut, 3, later)
    assert removed and not replica.get("etracs_active", RECORD_ID=row["RECORD_ID"])
    assert len(list(replica.rows("master_task_list"))) == 24
    assert any(r["ETRAC_ECD"] is None for r in replica.rows("etracs_active"))
    supply(replica, s2, 3, later)
    replica.pull(s3, from_minute(s3.start) - timedelta(minutes=20), 3, later)
    assert not any(r["ETRAC_ECD"] is None for r in replica.rows("etracs_active"))
    jobs = list(replica.rows("master_task_list"))
    assert len(jobs) == 25 and jobs[-1]["PARENT_SOI"] == target.native_id
    defect = database.execute("SELECT * FROM exec_defect").fetchone()
    assert defect["rework_spm"] == 173 and defect["origin_team"] == "PROD-02"
    assert defect["team"] == "PROD-01" and defect["evidence_ref"] == "NCR:a"
