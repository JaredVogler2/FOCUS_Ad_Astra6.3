"""Facts in the checked receipt must agree with independently exported shift history."""

import json
from copy import deepcopy
from datetime import datetime, timedelta
from importlib import import_module

import pytest

proof = import_module("evidence.22.ownership.replay")
RULES = proof.RULES
SIX = RULES["samples"]["6"]
SAVED = json.loads((proof.HERE / "receipt.json").read_text())
START = datetime.fromisoformat(RULES["start"])
MOVE = datetime.fromisoformat(RULES["move"])


@pytest.mark.parametrize("index,filename", [(0, "dashboard-six.json"), (1, "dashboard-fleet.json")])
def test_team_and_building_totals(index, filename):
    record = SAVED["samples"][index]
    archive = json.loads((proof.HERE.parent / filename).read_text())
    assert SAVED["synthetic"] and archive["synthetic"] and SAVED["policy"] == archive["policy"]
    assert SAVED["assignments_sha"] == proof.content_sha256(RULES)
    assert record["aircraft_in_source"] == archive["aircraft"]
    (cohort,) = archive["cohorts"]
    for row in [*cohort["teams"], cohort["result"]]:
        actual = record["teams"][row["team"]] if "team" in row else record["building"]
        assert actual["demo_score"] == row["score"]
        assert actual["status"] == row["status"]
        assert actual["records"] == row["units"]
        for k in proof.FIELDS[:-1]:
            assert actual[k] == row[k.lower()]
    for bucket in ("owners", "positions", "teams"):
        groups = list(record[bucket].values())
        for k in ("records", *proof.FIELDS):
            values = [g[k] for g in groups]
            assert (None if None in values else sum(values)) == record["building"][k]
    gap = record["unmapped_probe"]
    assert gap["retained"]["records"] == 2
    assert gap["retained"]["B"] == (80, 104)[index]
    assert gap["position_scores_withheld"] and gap["building_unchanged"]


def test_split_job_and_unclassified_trigger():
    record = SAVED["samples"][0]
    (split,) = record["split_jobs"]
    assert split["line"] == 1303
    assert split["positions"] == {
        "P2": {"records": 4, "issued": 120, "sequence_entries": 0},
        "P3": {"records": 6, "issued": 190, "sequence_entries": 2},
    }
    positions = record["positions"]
    assert [r["demo_score"] for r in positions.values()] == ["100.0", "0.0", None, None]
    assert positions["P2"]["O"] == 0 and positions["P3"]["O"] is None
    assert record["teams"]["PROD-A"]["demo_score"] == "49.0"


def test_shift_start_and_half_open_move():
    key = 1303, "DEMO-1303-ROOT3", "WORK", 1
    owners, phases = proof.maps(SIX, START)
    assert (owners, phases) == proof.maps(SIX, MOVE - timedelta(microseconds=1))
    changed, moved = proof.maps(SIX, MOVE)
    assert owners["PROD-B"] == ("Building A", "Assembly")
    assert changed["PROD-B"] == ("Building B", "Completion")
    assert (phases[key], moved[key]) == ("P3", "P1")
    assert SAVED["samples"][0]["teams"]["PROD-B"]["owner"] == "Assembly"


def test_scope_before_read(tmp_path):
    with pytest.raises(PermissionError, match="OUT_OF_SCOPE"):
        proof.replay(tmp_path / "missing", 6, {"PROD-A", "PROD-B"})


def test_reject_ambiguous_position():
    sample = deepcopy(SIX)
    sample["phases"].append(sample["phases"][0])
    with pytest.raises(ValueError, match="AMBIGUOUS_POSITION"):
        proof.authorize(sample, proof.GRANT)


def test_reject_cross_building(monkeypatch):
    owners = deepcopy(RULES["owners"])
    owners[0][2] = "Building B"
    monkeypatch.setitem(RULES, "owners", owners)
    with pytest.raises(PermissionError, match="OUT_OF_SCOPE"):
        proof.authorize(SIX, proof.GRANT)
