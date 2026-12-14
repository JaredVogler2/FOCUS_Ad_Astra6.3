"""Check all 30 CS722 horizon results offline against the five full forecasts."""

from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import content_sha256, strict_loads
from focus.validation.plan import REQUIRED_CHECKS

study = import_module("evidence.30.horizon.windows")
DATA = strict_loads(study.ARCHIVE.read_bytes())
CONTROL = strict_loads(Path(__file__).with_name("cs722.json").read_bytes())["scenarios"]


def test_experiment_inputs():
    assert content_sha256(DATA) == "4d9681b0e450e7152d2de013ff1a30eb4db074c81ce5dbd4166be2fff57c4bb0"
    assert set(DATA) == set(study.SCENARIOS) == {r["case"] for r in CONTROL}
    for ref in CONTROL:
        case = DATA[ref["case"]]
        assert case["synthetic"] and not case["published"] and not case["dirty"]
        assert case["commit"] == "e7e6381ceb5eca2d8f818ab51e5fb1283e990102"
        assert case["source_changes"] == ref["input_changes"] and case["snapshot"] == ref["snapshot"]
        assert set(case["results"]) == {"EXECUTABLE", "FORECAST"}
        full = case["results"]["FORECAST"][0]
        assert full["decision_digest"] == ref["facts"]["decision_digest"]
        assert full["priced_subtotal_cents"] == ref["facts"]["known_cents"]
        assert full["checks"] == ref["facts"]["checks"]
        assert full["first_shift"]["control"] == ref["starts"]["first_shift"]["trial"]


@pytest.mark.parametrize("ref", CONTROL, ids=lambda r: r["case"])
@pytest.mark.parametrize("purpose", ("FORECAST", "EXECUTABLE"))
def test_coverage_and_assignments(ref, purpose):
    rows = DATA[ref["case"]]["results"][purpose]
    assert [r["days"] for r in rows] == [None, 14, 21]
    assert [r["exclusive_end_minute"] for r in rows] == [None, 29903340, 29913420]
    assert len({r["decision_digest"] for r in rows}) == 3
    forecast = purpose == "FORECAST"
    for i, row in enumerate(rows):
        assert row["required_skips"] == row["violations"] == 0
        assert row["calls"]["rust"] > 0
        checks = row["checks"]
        assert set(checks) == set(REQUIRED_CHECKS)
        assert checks["E_INVENTORY"] == sum(row["dispositions"].values()) == ref["fleet"]["open_jobs"]
        assert checks["E_ECONOMICS"] == 50 and checks["E_COMMITMENT"] == 0
        assert checks["V2"] == ref["fleet"]["edges"]
        assert checks["V3"] == row["phases_started"]
        assert checks["V1"] == checks["E_CAPABILITY"] == row["segments"]
        unresolved = row["unpriced_finishes"]
        assert len(set(unresolved)) == len(unresolved) == ((0, 43, 36) if forecast else (34, 47, 46))[i]
        assert row["dispositions"].get("BLOCKED", 0) == (0 if forecast else 690)
        deferred = ((0, 1215, 766) if forecast else (0, 863, 523))[i]
        assert row["dispositions"].get("DEFERRED", 0) == deferred
        assert row["first_shift"] == rows[0]["first_shift"]
        for key in ("window", "first_three_dates", "first_shift"):
            diff = row[key]
            shared = diff["control"] - diff["missing"]
            assert shared + diff["added"] == diff["trial"]
            assert max(diff["crew_changed"], diff["time_changed"]) <= diff["changed"] <= shared
            if key == "first_shift" or not i:
                assert diff["changed"] == diff["missing"] == diff["added"] == 0
        if not forecast or i != 1:
            assert row["first_three_dates"] == rows[0]["first_three_dates"]


@pytest.mark.parametrize(
    "case,changed,missing,added,week2,week3",
    [
        ("control", 22, 0, 0, 86, 64),
        ("damage", 8, 10, 1, 127, 64),
        ("kit", 22, 0, 0, 82, 64),
        ("duration", 41, 1, 0, 110, 63),
        ("combined", 9, 1, 2, 103, 63),
    ],
)
def test_changes_within_short_forecasts(case, changed, missing, added, week2, week3):
    _, short, long = DATA[case]["results"]["FORECAST"]
    diff = short["first_three_dates"]
    assert (diff["changed"], diff["missing"], diff["added"]) == (changed, missing, added)
    assert short["window"]["changed"] == week2 and long["window"]["changed"] == week3
    assert short["window"]["added"] == 1 and not short["window"]["missing"]
    assert long["window"]["added"] == long["window"]["missing"] == 0


def test_replay_keeps_decisions_and_comparison_counts():
    case = DATA["control"]
    replay = strict_loads(study.ARCHIVE.read_bytes())["control"]
    row = replay["results"]["FORECAST"][1]
    row["wall_ns"] += 1
    assert study.comparison(case) == study.comparison(replay)
    row["first_shift"]["missing"] += 1
    assert study.comparison(case) != study.comparison(replay)
