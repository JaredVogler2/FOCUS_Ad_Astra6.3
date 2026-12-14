"""Check that shadow scoring never turns absent evidence into a measured effect."""

import json
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from focus.performance.score import formula
from tools.scoring_lab.facts import grading

HERE = Path(__file__).parent


def test_pooled_evidence_and_pilot_limit():
    data = json.loads((HERE / "paired.json").read_bytes())
    raw = (HERE.parent / "horizon/shifts.json").read_bytes()
    assert data["reference_sha256"] == sha256(raw).hexdigest()
    assert data["synthetic"] and data["policy"] == grading().semantic_sha
    assert data["status"] == {"demonstration": 89, "neutral": 97}
    assert data["units"] == {"DONE_BEFORE_SHIFT": 52, "EARNED": 276, "MISSED": 169}
    c = {k: Fraction(n) for k, n in data["standard_person_minutes"].items()}
    assert sum(data["units"].values()) == 497
    assert c["B0"] == c["B"] == 23448 and c["D"] == c["B"] - c["E"] == 17678
    assert c["E"] - c["E_relief"] == 2993
    assert Fraction(data["frozen_must"]) / c["B0"] == Fraction(data["frozen_share"]) > Fraction(35, 100)
    assert not data["within_pilot_limit"]
    assert data["offplan_records"] == c["Uc"] == c["U"] == 0
    assert data["observed_person_minutes"] == {"planned": 14560, "extra": 0}
    assert data["cross_team_wait_person_minutes"] == {"EXTERNAL": 96, "TEAM": 2914}
    assert c["Cp"] == 14225 and c["O"] == Fraction(9, 5)
    result = formula(c["B"], c["E"], c["Cp"], c["Uc"], c["O"], grading())
    assert str(result.score) == data["pooled_demo"] == "80.5"
    checks = data["scenarios"]
    assert checks["SC0"] == checks["SC2"] and checks["SC2"]["changed"] == 0
    assert checks["SC5"]["compared"] == 48 and checks["SC5"]["missing_exposure"] == 41
    assert checks["SC5"]["changed"] == 8 and checks["SC5"]["max_abs_displayed_change"] == "2.7"
    assert all(c["compared"] + c["missing_exposure"] == 89 for c in checks.values())
