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
