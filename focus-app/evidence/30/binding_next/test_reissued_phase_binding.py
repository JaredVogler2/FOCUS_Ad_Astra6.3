"""Exercise the original obligation keys, temporal boundaries and the archived replay."""

import json
import sqlite3
from copy import deepcopy
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import content_sha256
from focus.ids import digest_id
from focus.sim.db import _SCHEMA
from focus.timebase import from_minute

audit = import_module("evidence.30.binding_next.audit")
ARCHIVE = json.loads(Path(__file__).with_name("receipt.json").read_bytes())
CAPTURES = json.loads((audit.ARCHIVE / "slack.json").read_bytes())


@pytest.mark.parametrize(
    "arm,distinct,repeated,changed,measured,must,overwritten",
    [
        ("baseline", 320, 101, 69, 103, 20, 29),
        ("pull_stress", 281, 130, 93, 146, 28, 46),
    ],
)
def test_frozen_history_archive(arm, distinct, repeated, changed, measured, must, overwritten):
    assert ARCHIVE["synthetic"] and ARCHIVE["aircraft"] == 50 and ARCHIVE["cuts"] == 6
    record = ARCHIVE[arm]
    capture = CAPTURES[arm]
    assert record["capture_sha256"] == capture["capture_sha256"]
    assert record["units"] == capture["units"]
    assert record["final_segments"] == capture["final_phases"]
    assert record["distinct_phases"] == distinct
    assert record["distinct_phases_affected"]["reissued"] == repeated
    counts = record["transitions"]
    repeats = record["final_segments"] - distinct
    assert (
        repeats
        == counts["reissued"]
        == sum(counts[k] for k in ("prior_missed", "prior_earned", "prior_already_done"))
    )
    assert counts["slack_comparable"] == measured
    assert counts["minutes_changed"] == changed
    assert repeats == measured + counts["availability_changed"] + counts["neither_measured"]
    assert counts["must_changed"] == must == sum(record["must_transitions"].values())
    assert counts["miss_then_minutes_changed"] <= min(changed, counts["miss_then_comparable"])
    grade = record["grade_replay"]
    assert grade["neutral"] + grade["demonstration"] == 186
    assert grade["latest_tier_misbindings"] == record["latest_overwrite"]["changed_tier"] == overwritten
    assert grade["sc0_changes_latest"] == grade["sc0_changes_inverted_must"] == 0
    a, b = record["example"]
    for row in (a, b):
        assert row["goal_id"] == digest_id("GOAL", (row["plan_id"], row["team"], row["shift_id"]))
        assert row["unit_id"] == digest_id("UNIT", (row["goal_id"], row["phase_id"], row["segment"]))
        assert row["required_finish"] - row["finish_minute"] == row["slack_minutes"]
    assert audit.changes(audit.histories([b, a]))["example"] == [a, b]
    assert a["relieved"] and a["status"] == "MISSED" and b["status"] == "EARNED"
    assert (a["tier"] == "MUST") != (b["tier"] == "MUST")
    if arm == "baseline":
        assert (a["line"], a["soi"], a["slack_minutes"], b["slack_minutes"]) == (
            1206,
            "B-10-00003",
            431,
            0,
        )


def test_same_job_name_other_aircraft_and_unknown_are_separate():
    a, b = ARCHIVE["baseline"]["example"]
    across = dict(b, line=a["line"] + 1)
    assert len(audit.histories([a, across])) == 2
    more = dict(b, phase_id="another")
    assert len(audit.histories([a, more])) == 2
    changed = audit.changes(audit.histories([dict(a, slack_minutes=None), b]))["transitions"]
    assert changed["availability_changed"] == 1 and not changed.get("minutes_changed")
    for key in ("goal_id", "plan_id", "shift_id", "cut", "unit_id"):
        with pytest.raises(ValueError):
            audit.histories([a, b | {key: a[key]}])


def test_repeated_three_times_compares_successive_and_latest_separately():
    a, b = ARCHIVE["baseline"]["example"]
    c = dict(a, cut=5, plan_id="p5", shift_id="s5", goal_id="g5", unit_id="u5")
    with pytest.raises(ValueError):
        audit.histories([a, b, c | {"unit_id": a["unit_id"]}])
    changes = audit.changes(audit.histories([c, b, a]))
    assert changes["transitions"]["must_changed"] == 2
    assert changes["distinct_phases_affected"]["must_changed"] == 1
    assert changes["latest_overwrite"]["changed_must"] == 1


@pytest.fixture
def seed():
    """A transient one-unit goal, independent of any local simulator files."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    a = ARCHIVE["baseline"]["example"][0]
    db.executemany(
        "INSERT INTO sim_shift (shift_id,start) VALUES (?,?)",
        [(a["shift_id"] if i == 0 else str(i), str(i)) for i in range(6)],
    )
    db.execute(
        "INSERT INTO plan_run(plan_id,shift_id,purpose) VALUES (:plan_id,:shift_id,'EXECUTABLE')", a
    )
    db.execute("INSERT INTO plan_job(plan_id,job,line,soi) VALUES (:plan_id,:job,:line,:soi)", a)
    db.execute(
        """INSERT INTO plan_assignment
      (plan_id,assignment_id,shift_id,team,phase_id,job,soi,line,start,end,tier,spm,phase_kind)
      VALUES (:plan_id,:assignment_id,:shift_id,:team,:phase_id,:job,:soi,:line,:start,:end,:tier,'30',:phase_kind)""",
        dict(
            a,
            start=from_minute(a["finish_minute"] - 30).isoformat(),
            end=from_minute(a["finish_minute"]).isoformat(),
        ),
    )
    db.execute(
        "INSERT INTO plan_goal VALUES (:goal_id,:plan_id,:team,:shift_id,'30',:sha,:policy)",
        dict(a, sha=content_sha256((a["unit_id"],)), policy=audit.grading().policy_id),
    )
    db.execute(
        """INSERT INTO plan_goal_unit (goal_id,unit_id,phase_id,line,spm,tier,tier_reason)
        VALUES (:goal_id,:unit_id,:phase_id,:line,'30',:tier,:tier_reason)""",
        a,
    )
    db.execute(
        """INSERT INTO perf_team_shift (team,shift_id,goal_id,plan_id)
        VALUES (:team,:shift_id,:goal_id,:plan_id)""",
        a,
    )
    db.execute(
        """INSERT INTO perf_unit (team,shift_id,goal_id,unit_id,line,spm,tier,phase_id,origin,relieved,status)
        VALUES (:team,:shift_id,:goal_id,:unit_id,:line,'30',:tier,:phase_id,'planned',1,'MISSED')""",
        a,
    )
    obs = {
        "unit": a["unit_id"],
        "shift": a["shift_id"],
        "phase": a["phase_id"],
        "team": a["team"],
        "assignment": a["assignment_id"],
        "finish": a["finish_minute"],
        "successors": [],
        "unknown": False,
    }
    try:
        yield db, obs
    finally:
        db.close()


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE plan_goal SET membership_sha='different'",
        "UPDATE plan_goal SET b0='31'",
        "UPDATE plan_run SET purpose='FORECAST'",
        "UPDATE plan_assignment SET line=1299",
        "UPDATE plan_goal_unit SET segment=2",
        "UPDATE perf_unit SET tier='MUST'",
        "UPDATE plan_assignment SET tier='MUST'",
        "UPDATE plan_assignment SET shift_id='later'",
    ],
)
def test_refuse_mixed_frozen_obligations(seed, damage):
    db, obs = seed
    rows, totals = audit.bind(db, [obs])
    assert len(rows) == totals["units"] == 1
    db.execute(damage)
    with pytest.raises(ValueError):
        audit.bind(db, [obs])


def test_refuse_rebound_handoff_or_missing_capture(seed):
    db, obs = seed
    changed = deepcopy(obs)
    changed["finish"] += 1
    for captures in (
        [],
        [obs, obs],
        [changed],
        [obs | {"assignment": "other"}],
        [obs | {"successors": [["unknown", 0, 0, "s"]]}],
    ):
        with pytest.raises(ValueError):
            audit.bind(db, captures)
