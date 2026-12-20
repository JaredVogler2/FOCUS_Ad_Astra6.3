"""No standalone calibration is eligible without the full validated simulation."""

import sqlite3
from contextlib import closing
from shutil import copyfile

import pytest

from tests.simulation_fixtures import simulation_pair
from tools.scoring_lab.calibration import simulation_report
from tools.scoring_lab.facts import read_sim

__all__ = ["simulation_pair"]


@pytest.mark.parametrize(
    "change",
    [
        "DELETE FROM plan_validation",
        "UPDATE plan_run SET required_skips=1",
        "UPDATE plan_run SET violations=1",
        "UPDATE sim_shift SET plan_status='INVALID'",
        "DELETE FROM perf_team_shift WHERE rowid=1",
        "UPDATE plan_run SET valid=0",
        "DELETE FROM sim_shift WHERE rowid=1",
        "DELETE FROM plan_run WHERE purpose='FORECAST'",
        "DELETE FROM plan_aircraft WHERE rowid=1",
        "UPDATE plan_run SET incumbent_id=NULL",
        "UPDATE plan_run SET assignments=assignments-1",
        "UPDATE plan_run SET decision_digest=lower(hex(zeroblob(32)))",
        "UPDATE plan_run SET stop_reason='DEADLINE'",
        "UPDATE plan_validation SET validator_version='unrecognized'",
        "UPDATE plan_validation SET snapshot_sha=lower(hex(zeroblob(32)))",
        "UPDATE plan_validation SET repeatable=0",
        "UPDATE plan_validation SET coverage='{}'",
        "UPDATE plan_run SET finalized_at='2026-10-27T11:00:00Z'",
        "UPDATE sim_run SET purposes='EXECUTABLE'",
        "UPDATE sim_run SET days=7",
        "UPDATE sim_run SET profile='{}'",
        "UPDATE sim_run SET run_id='other'",
        "UPDATE sim_run SET scope='other'",
        "UPDATE sim_run SET timezone='UTC'",
        "UPDATE sim_shift SET cutoff='2026-10-26T09:40:01Z' WHERE rowid=1",
        "UPDATE sim_shift SET shift_number=3 WHERE rowid=1",
        "UPDATE perf_team_shift SET goal_id='other'",
        """UPDATE perf_team_shift SET plan_id=(SELECT p.plan_id FROM plan_run p
        WHERE p.shift_id=perf_team_shift.shift_id AND purpose='FORECAST')""",
        "UPDATE plan_goal SET b0='0/1'",
        "UPDATE plan_goal SET membership_sha='changed'",
        "UPDATE plan_goal_unit SET segment=7 WHERE segment IS NULL",
        "UPDATE plan_assignment SET spm='0/1'",
        "UPDATE plan_assignment SET team='other-team'",
        "UPDATE plan_assignment SET tier='other-tier'",
        "UPDATE plan_assignment SET line=9999",
        "DELETE FROM plan_goal_unit WHERE unit_id=(SELECT unit_id FROM perf_unit LIMIT 1)",
        "DELETE FROM method_trait WHERE team='QA'",
        "DELETE FROM perf_unit WHERE rowid=1",
        "DELETE FROM plan_assignment WHERE rowid=1",
        "DELETE FROM plan_job WHERE job=(SELECT job FROM plan_job LIMIT 1)",
        "UPDATE perf_team_shift SET defect_escapes=defect_escapes+1",
        "DELETE FROM exec_work",
        "UPDATE exec_work SET status='MISSED' WHERE status='EARNED'",
        "UPDATE exec_work SET assignment_id='unrelated' WHERE rowid=1",
        (
            "INSERT INTO exec_work SELECT "
            "shift_id,team,phase_id,'other',line,start,end,crew,status,cause,oos,offplan,worked_minutes"
            " FROM exec_work WHERE rowid=1"
        ),
        "DELETE FROM perf_claim",
        "UPDATE perf_claim SET approved=0 WHERE approved=1",
        "UPDATE perf_claim SET evidence_ref='unbound' WHERE approved=1",
        "DELETE FROM plan_commitment",
        (
            "UPDATE plan_commitment SET prior_assignment_id='other' WHERE "
            "(plan_id,prior_assignment_id)=(SELECT plan_id,prior_assignment_id FROM "
            "plan_commitment ORDER BY 1,2 LIMIT 1)"
        ),
        "UPDATE plan_commitment SET day_offset=day_offset+1",
        "UPDATE plan_aircraft SET late_cost_cents='1/1' WHERE rowid=1",
        "UPDATE plan_aircraft SET finish='2029-01-01T00:00:00Z' WHERE rowid=1",
        "UPDATE plan_run SET late_cost_cents='1/1' WHERE rowid=1",
        "UPDATE plan_job SET reason='' WHERE disposition IN ('BLOCKED','DEFERRED')",
        "UPDATE exec_work SET offplan=1 WHERE rowid=1",
        "UPDATE exec_work SET team='other' WHERE rowid=1",
        "UPDATE exec_work SET cause='NO_REASON_ON_RECORD' WHERE status='EARNED'",
        "UPDATE exec_work SET crew='[]' WHERE status='EARNED'",
        "UPDATE exec_work SET worked_minutes=0 WHERE status='EARNED'",
        "UPDATE exec_work SET start=end WHERE status='EARNED'",
        "UPDATE exec_work SET oos=1 WHERE status='EARNED'",
        "UPDATE exec_work SET phase_id='wrong-phase' WHERE rowid=1",
        "UPDATE perf_team_shift SET worked_minutes='1/1'",
        "UPDATE perf_team_shift SET oos_starts=oos_starts+1",
        "UPDATE perf_unit SET reasons='[]' WHERE status='MISSED'",
        "UPDATE perf_unit SET relieved=0 WHERE status='DONE_BEFORE_SHIFT'",
        "UPDATE perf_unit SET origin='added' WHERE rowid=1",
        "UPDATE perf_unit SET claim_causes='[]' WHERE status='MISSED' AND relieved=1",
        "INSERT INTO perf_claim SELECT * FROM perf_claim LIMIT 1",
        "UPDATE perf_claim SET cause='OTHER'",
        "DELETE FROM exec_disruption",
        "INSERT INTO perf_offplan SELECT team,shift_id,line,spm,0,phase_id FROM perf_unit LIMIT 1",
        "UPDATE plan_commitment SET outcome='MOVED' WHERE outcome='KEPT'",
        "UPDATE plan_commitment SET assignment_id='other' WHERE outcome='KEPT'",
        "UPDATE plan_commitment SET outcome='KEPT' WHERE outcome='OUT_OF_HORIZON'",
        "UPDATE plan_commitment SET reason=NULL WHERE outcome='KEPT'",
        (
            "UPDATE plan_job SET disposition='CONDITIONAL',reason='ASSUMED' WHERE "
            "disposition='SCHEDULED'"
        ),
        "UPDATE plan_job SET release=NULL WHERE disposition='SCHEDULED'",
        "UPDATE plan_run SET unplaced=unplaced+1",
        "UPDATE plan_run SET controllable_late_cost_cents='1/1'",
        "UPDATE plan_aircraft SET late_cost_cents='1/1' WHERE late_cost_cents IS NOT NULL",
        "UPDATE plan_aircraft SET customer='XX'",
        "UPDATE plan_aircraft SET due='2029-01-01T00:00:00Z'",
        "UPDATE plan_aircraft SET reason=NULL WHERE reason='COMPLETION_UNKNOWN'",
        "DELETE FROM src_cs_windows",
        "DELETE FROM src_econ_term",
        "DELETE FROM src_econ_aircraft_mapping",
        "DELETE FROM plan_capacity",
        "UPDATE perf_team_shift SET team_size=team_size+1",
        "UPDATE perf_team_shift SET available_spm='1/1'",
        "UPDATE perf_team_shift SET output_spm='1/1'",
        "UPDATE perf_team_shift SET delta_late_cost_cents='1/1'",
        "UPDATE perf_team_shift SET stored_status='unknown',stored_score=NULL WHERE rowid=42",
        "UPDATE perf_team_shift SET stored_score='101.0' WHERE rowid=42",
    ],
)
def test_damaged_study_fails_before_first_grade(tmp_path, simulation_pair, change):
    path = copyfile(simulation_pair[0], tmp_path / "changed.db")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(change).rowcount
        db.commit()
    before = path.read_bytes()
    with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION|UNBOUND_SHIFT"):
        next(read_sim(path, calibration=True))
    with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION|UNBOUND_SHIFT"):
        simulation_report(path)
    assert path.read_bytes() == before


def test_standalone_reader_scores_only_its_validated_sqlite_view(simulation_pair, tmp_path):
    path = copyfile(simulation_pair[0], tmp_path / "study.db")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        iterator = read_sim(path, calibration=True)
        first = next(iterator)
        assert db.execute("DELETE FROM perf_unit").rowcount
        assert db.execute("DELETE FROM plan_validation").rowcount
        db.commit()
        assert [first, *iterator] == list(read_sim(simulation_pair[1], calibration=True))
        with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION"):
            simulation_report(path)


def test_legacy_denial_never_creates_relief(tmp_path):
    from focus.data.fullscale_fixture import FleetSpec
    from focus.sim.runner import simulate
    from focus.sim.traits import TeamTraits
    from tools.scoring_lab.facts import grading

    fleet = FleetSpec(
        aircraft=1, team_count=3, baseline_tasks=16, rework_tasks=8, seed=3, horizon_days=38
    )
    traits = {
        team: TeamTraits("DENIED", deviation=1.0, backfill="NONE", claim_behavior="OVERCLAIM")
        for team in (*fleet.teams, "QA")
    }
    study = tmp_path / "legacy.db"
    simulate(
        study,
        days=1,
        seed=3,
        fleet=fleet,
        traits=traits,
        max_moves=0,
        max_repairs=0,
        grading_policy_id=grading().policy_key,
    )
    rows = list(read_sim(study))
    denied = [u for row in rows for u in row.units if u.claim_causes and not u.relieved]
    assert denied and all(
        u.status == "MISSED" and u.claim_causes == ("CAPACITY_SHORTAGE",) for u in denied
    )
    with closing(sqlite3.connect(study)) as db, db:
        assert db.execute("UPDATE perf_claim SET approved=1 WHERE approved=0").rowcount == len(denied)
    with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION"):
        next(read_sim(study))
