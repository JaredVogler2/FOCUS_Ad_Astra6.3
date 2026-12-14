"""Public CS722 view exposes totals from one verified archive."""

import pytest

if __package__:
    from . import trial_data
else:
    import trial_data


def test_risk_summary_exports_only_aggregate_fields():
    result = trial_data.risk_summary()
    assert set(result) == {"patterns", "cases"}
    patterns = result["patterns"]
    assert set(patterns) == {"50", "60", "80", "90"}
    for data in patterns.values():
        assert set(data) == {"split", "written", "jobs", "arrivals"}
        assert set(data["arrivals"]) == {"7", "14", "21"}
        for counts in (data["split"], data["written"], *data["arrivals"].values()):
            assert len(counts) == 4
            assert all(type(value) is int for value in counts)
        assert data["jobs"] == 189000 + sum(data["written"])
    assert patterns["80"]["arrivals"]["14"] == [4350, 4350, 17400, 16200]
    cases = result["cases"]
    assert set(cases) == {"control", "damage", "kit", "duration", "combined"}
    for row in cases.values():
        assert set(row) == {
            "jobs",
            "repairs",
            "minutes",
            "delay",
            "cost",
            "late",
            "later",
            "earlier",
            "maxSlip",
            "changed",
            "crew",
            "added",
            "removed",
        }
        assert all(type(value) is int for key, value in row.items() if key != "cost")
    assert cases["damage"]["cost"] == cases["control"]["cost"] == "$4,364,175.69"
    assert cases["damage"]["crew"] == 275
    assert cases["duration"]["cost"] == cases["combined"]["cost"] == "$4,367,523.08"


def test_risk_summary_requires_review_of_any_archive_change(tmp_path, monkeypatch):
    archive = trial_data.STUDY.parent / "horizon/cs722.json"
    target = tmp_path / "horizon/cs722.json"
    target.parent.mkdir()
    target.write_bytes(archive.read_bytes() + b" ")
    monkeypatch.setattr(trial_data, "STUDY", tmp_path / "dated")
    with pytest.raises(ValueError, match="RECHECK_CS722_TRIAL"):
        trial_data.risk_summary()


def test_partial_shift_cost_is_withheld():
    cuts = trial_data.shift_summary()
    assert [r["known"] for r in cuts] == [50, 31, 50, 32, 46, 35]
    assert [r["cost"] for r in cuts] == ["$141,980.60", None, "$141,980.60", None, None, None]
    assert cuts[1] == {
        "jobs": 729,
        "open": 651,
        "known": 31,
        "parts": 1,
        "timing": 51,
        "waiting": 218,
        "cost": None,
    }
    assert all(cut.keys() == cuts[1].keys() for cut in cuts)


def test_shift_export_requires_the_audited_archive(tmp_path, monkeypatch):
    path = tmp_path / "horizon/shifts.json"
    path.parent.mkdir()
    path.write_text("{}")
    monkeypatch.setattr(trial_data, "STUDY", tmp_path / "dated")
    with pytest.raises(ValueError, match="RECHECK_CS722_SHIFTS"):
        trial_data.shift_summary()


@pytest.mark.parametrize("profile", ["control", "cs722"])
def test_board_export_is_aggregate_only(profile):
    import json
    from importlib import import_module

    doc = import_module("evidence.30.board_next.audit").audit(profile)
    result = trial_data.board_summary(doc)
    assert result.keys() == {
        "jobs",
        "mechanics",
        "checked",
        "ready",
        "held",
        "predecessors",
        "quality",
        "time",
        "goals",
        "units",
        "runs",
    }
    assert all(type(n) is int for key, n in result.items() if key != "runs")
    assert result["ready"] + result["held"] == result["checked"]
    assert len(result["runs"]) == 3
    for row in result["runs"]:
        assert set(row) == {"lead", "manager", "onTime"}
        assert row["onTime"] is True
        assert 0 < float(row["lead"]) < float(row["manager"]) < 900
    encoded = json.dumps(result)
    for sample in doc["samples"]:
        board = sample["executable_board"]
        for key in ("persona", "plan_id", "source_run_id", "team", "shift_id", "goal_sha"):
            assert board[key] not in encoded
    board["reasons"]["UNEXPECTED"] = 1
    with pytest.raises(ValueError, match="UNKNOWN_BOARD_REASON"):
        trial_data.board_summary(doc)
    del board["reasons"]["UNEXPECTED"]
    board["checked"] -= 1
    with pytest.raises(ValueError, match="INCONSISTENT_BOARD"):
        trial_data.board_summary(doc)


def test_choices_are_synthetic_and_displayed_shares_reconcile():
    from decimal import Decimal

    data = trial_data.choice_summary()
    assert data["synthetic"] and not data["approved"]
    assert data["lines"] == 50 and data["goal"] == data["capacity"] == 100
    rows = {r["key"]: r for r in data["rows"]}
    assert len(rows) == 40 and rows["AB"]["score"] == "72.4" and rows["ACF"]["score"] == "70.2"
    for key, row in rows.items():
        assert set(key) == {c["key"] for c in row["credit"]}
        assert sum(Decimal(c["points"]) for c in row["credit"]) == Decimal(row["score"])
        assert row["extra"] + row["planned"] <= 100
