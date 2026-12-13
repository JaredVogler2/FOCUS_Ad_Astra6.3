"""Audit the archived results, or compare a fresh paired.json via python -m."""

import sys
from datetime import datetime
from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.validation.plan import REQUIRED_CHECKS

HERE = Path(__file__).resolve().parent
PAIRED = HERE / "paired.json"
CENSUS = HERE / "release.json"
CONTROL = HERE.parent / "dated/reduced.json"
VARIABLE = {"wall_ns", "cpu_ns", "validation_id"}


def _read(path):
    return strict_loads(path.read_bytes())


def _result(row):
    return {key: value for key, value in row.items() if key not in VARIABLE}


def _stable(doc):
    """Preserve every decision and check. New measurements get fresh clocks and proof IDs."""
    fixed = {
        k: v for k, v in doc.items() if k not in {"hardware", "admit_replay_ns", "process_peak_mib"}
    }
    fixed["purpose"] = {
        purpose: [_result(row) for row in rows] for purpose, rows in doc["purpose"].items()
    }
    return canonical_bytes(fixed)


def check_replay(path):
    if _stable(_read(path)) != _stable(_read(PAIRED)):
        raise ValueError("Repeated trial differs from archived inputs, decisions or checks")


def test_archived_census_reproduces_from_released_sources():
    release = import_module("evidence.30.horizon.release")
    assert CENSUS.read_bytes() == canonical_bytes(release.census()) + b"\n"
    assert _read(CENSUS)["receipt_sha256"] == sha256(release.RECEIPT.read_bytes()).hexdigest()


def test_trial_identity_and_timings():
    doc, control = _read(PAIRED), _read(CONTROL)
    assert doc["commit"] == "9de3a08920ef4d286031bd5b0225b882ea76ac77"
    assert doc["dirty"] is doc["published"] is doc["solver"] is False
    assert doc["synthetic"] is True and doc["max_moves"] == doc["max_repairs"] == 0
    assert doc["fleet"] == control["fleet"]
    assert doc["spec"] == control["spec"]
    assert doc["snapshot"] == control["snapshot_id"]
    assert doc["policy"] == control["policy_id"]
    assert doc["cut"] == control["cut"]
    assert datetime.fromisoformat(doc["cut"]) == datetime.fromisoformat(_read(CENSUS)["local_cut"])
    assert set(doc["purpose"]) == {"EXECUTABLE", "FORECAST"}
    assert doc["process_peak_mib"] == 779
    assert doc["admit_replay_ns"] == 54_035_605_904
    # Sum the two purpose means. A single shared admission is timed separately.
    for days, millis in [(None, 20329), (14, 14598), (21, 16938)]:
        total = sum(
            row["wall_ns"] for runs in doc["purpose"].values() for row in runs if row["days"] == days
        )
        assert round(total / 2_000_000) == millis


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_repeat_decisions_and_full_plan_against_dated_control(purpose):
    rows = _read(PAIRED)["purpose"][purpose]
    control = _read(CONTROL)[purpose.lower()]
    assert [row["days"] for row in rows] == [None, 14, 21, 21, 14, None]
    assert len({row["validation_id"] for row in rows}) == 6
    assert [_result(row) for row in rows[:3]] == [_result(row) for row in rows[:2:-1]]
    full = rows[0]
    assert full["decision_digest"] == control["decision_digest"]
    assert full["checks"] == control["final_validation"]["check_counts"]
    assert full["dispositions"] == control["dispositions"]
    assert full["unpriced_finishes"] == control["objective"]["aircraft_without_finish"]
    assert full["segments"] == control["assignments"] and full["named"] == control["named_crew"]
    assert full["exclusive_end_minute"] is None
    if purpose == "FORECAST":
        assert full["priced_subtotal_cents"] == _read(CONTROL)["total_conditional_penalty_cents"]
    for row in rows:
        assert row["wall_ns"] > 0 and row["cpu_ns"] > 0 and row["calls"]["rust"] > 0
        assert row["violations"] == row["required_skips"] == 0
        counts = row["checks"]
        assert set(counts) == set(REQUIRED_CHECKS)
        assert counts["E_COMMITMENT"] == 0  # First cut with no incumbent.
        assert all(counts[k] > 0 for k in REQUIRED_CHECKS if k != "E_COMMITMENT")
        assert counts["V2"] == 10895
        assert counts["E_ECONOMICS"] == 50
        assert counts["E_INVENTORY"] == sum(row["dispositions"].values()) == 3040
        assert counts["V3"] == row["phases_started"]
        assert counts["V1"] == counts["E_CAPABILITY"] == row["segments"]
        assert row["first_shift"] == full["first_shift"]
        assert full["first_shift"]["changed"] == full["first_shift"]["missing"] == 0
        assert full["first_shift"]["added"] == 0


@pytest.mark.parametrize(
    "purpose, days, placed, deferred, unknown, changed, crew, time",
    [
        ("EXECUTABLE", 14, 1476, 823, 47, 20, 16, 10),
        ("EXECUTABLE", 21, 1806, 493, 46, 8, 8, 7),
        ("FORECAST", 14, 1828, 1212, 41, 144, 90, 113),
        ("FORECAST", 21, 2268, 772, 36, 8, 8, 7),
    ],
)
def test_window_effects(purpose, days, placed, deferred, unknown, changed, crew, time):
    full, short, long = _read(PAIRED)["purpose"][purpose][:3]
    row = short if days == 14 else long
    end = datetime.fromisoformat(_read(CENSUS)["horizons"][str(days)]["end_local_exclusive"])
    assert row["exclusive_end_minute"] == int(end.timestamp()) // 60
    assert row["decision_digest"] != full["decision_digest"]
    assert row["assignment_sha"] != full["assignment_sha"]
    if purpose == "EXECUTABLE":
        assert row["dispositions"] == {"BLOCKED": 741, "DEFERRED": deferred, "SCHEDULED": placed}
    else:
        assert row["dispositions"] == {"CONDITIONAL": placed, "DEFERRED": deferred}
    assert len(set(row["unpriced_finishes"])) == len(row["unpriced_finishes"]) == unknown
    assert row["started_jobs"] - row["unfinished_started_jobs"] == placed
    window = row["window"]
    assert window["control"] == window["trial"] == row["phases_started"]
    assert window["missing"] == window["added"] == 0
    assert window["changed"] == changed
    assert window["crew_changed"] == crew
    assert window["time_changed"] == time
    if purpose == "FORECAST" and days == 14:
        assert row["first_three_dates"] == {
            "control": 1395,
            "trial": 1393,
            "missing": 2,
            "added": 0,
            "changed": 75,
            "crew_changed": 27,
            "time_changed": 75,
        }
        assert row["crossing_phases"] == 2 and row["unfinished_started_jobs"] == 1
    else:
        assert row["first_three_dates"] == full["first_three_dates"]
        assert row["crossing_phases"] == row["unfinished_started_jobs"] == 0


def test_replay_comparison_ignores_timing_and_rejects_changed_assignments(tmp_path):
    doc = _read(PAIRED)
    row = doc["purpose"]["FORECAST"][1]
    row["wall_ns"] += 1
    replay = tmp_path / "replayed.json"
    replay.write_bytes(canonical_bytes(doc))
    check_replay(replay)
    row["assignment_sha"] = "0" * 64
    replay.write_bytes(canonical_bytes(doc))
    with pytest.raises(ValueError, match="differs"):
        check_replay(replay)


if __name__ == "__main__":
    check_replay(Path(sys.argv[1]))
    print("Paired replay matches archived inputs, decisions, checks and horizon differences.")
