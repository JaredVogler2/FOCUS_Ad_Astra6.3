"""Re-run independent price/calendar/inventory and pipeline receipt checks without SQL."""

from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import strict_loads

study = import_module("evidence.30.repeat_sql.audit")
HERE = Path(__file__).resolve().parent


def test_independent_pair():
    docs = study.load()
    result = study.audit(docs)
    assert result == strict_loads((HERE / "summary.json").read_bytes())
    assert result["distinct_proofs"] == 16 and result["model_mean_lines"] == 10
    for cycle in result["cycles"]:
        forecast = cycle["plans"]["FORECAST"]
        assert forecast["placed"] == 11588
        assert forecast["late_minutes"] == 142112 and forecast["late"] == 28
        assert forecast["priced_subset_usd"] == "6774996.32"
        assert cycle["plans"]["EXECUTABLE"]["unknown_finish"] == 40
        assert cycle["worker_peaks_mib"]["web"] > 0
        assert cycle["warnings"] == ["ACQUISITION_CLOCK_MISMATCH"]
        assert not cycle["step_overruns"]
        assert cycle["search_flags"] == {
            "executable": ["FIRST_PASS_OVER_BUDGET"],
            "forecast": ["FIRST_PASS_OVER_BUDGET"],
        }


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("MinorModel", "8"),
        ("CustomerCode", "X"),
        ("OperatorName", "X"),
        ("Cs744UnloadDate", "2026-10-30"),
        ("DueUtc", "2026-11-01 05:00:00"),
        ("DailyRateCentsDisplay", "6443104.56"),
        ("N", "367"),
        ("LastRelease", "2026-11-05 07:41:00"),
        ("MinutesLate", "5981"),
        ("ControllableCostCentsDisplay", "26765730.12"),
        ("FinishState", "KNOWN"),
    ],
)
def test_projection_damage(column, value):
    docs = study.load()
    row = docs[0]["external_readback"]["FORECAST"]["lines"][0]
    assert row[column] != value
    row[column] = value
    with pytest.raises(ValueError, match="line 1201"):
        study.audit(docs)


@pytest.mark.parametrize(
    "damage",
    (
        "crew",
        "person",
        "virtual",
        "frozen",
        "proof",
        "repeat",
        "replay",
        "scope",
        "unknown",
        "duplicate",
        "time",
    ),
)
def test_publication_damage(damage):
    docs = study.load()
    repeat = docs[1]
    board = repeat["external_readback"]["EXECUTABLE"]
    sample = repeat["sample"]
    if damage == "crew":
        board["crew_errors"] = 1
    elif damage == "person":
        board["crews"][0][2] -= 1
    elif damage == "virtual":
        board["crews"][0][0] = 1
    elif damage == "frozen":
        sample["frozen"]["units"] -= 1
    elif damage == "proof":
        sample["validation"]["FORECAST"]["readback"]["checks"]["V2"] -= 1
    elif damage == "repeat":
        docs[1] = docs[0]
    elif damage == "replay":
        sample["same_key_replay"]["evidence_sha"] = "0" * 64
    elif damage == "scope":
        sample["report"]["scope"] = docs[0]["sample"]["report"]["scope"]
    elif damage == "unknown":
        board["lines"][0]["ControllableCostCentsDisplay"] = "0.00"
    elif damage == "duplicate":
        board["lines"][1] = board["lines"][0]
    else:
        sample["engineering"]["elapsed_seconds"] = "1"
    with pytest.raises(ValueError):
        study.audit(docs)
