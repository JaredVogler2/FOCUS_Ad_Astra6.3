"""Bind the unrestricted replay to the validated schedule held in the impact study."""

import json
from fractions import Fraction
from pathlib import Path

from focus.validation.plan import REQUIRED_CHECKS

HERE = Path(__file__).parent
STUDY = json.loads((HERE / "impact.json").read_bytes())
DATA = json.loads((HERE / "rescue.json").read_bytes())


def test_fresh_validation_bound_to_original_source():
    assert DATA["synthetic"] and DATA["purpose"] == "FORECAST"
    assert DATA["source"] == STUDY["source"] and DATA["policy"] == STUDY["policy"]
    base, ac, new = DATA["unrestricted"], DATA["restricted"], DATA["replay"]
    for run, expected in ((base, STUDY["forecast"]), (ac, STUDY["runs"]["AC"]["proof"])):
        assert {k: v for k, v in run.items() if k != "solve_ns"} == {
            k: v for k, v in expected.items() if k != "solve_ns"
        }
    assert "SNAPSHOT_MISMATCH" in DATA["wrong_snapshot_rejected"]
    assert base["snapshot"] == new["snapshot"] != ac["snapshot"]
    assert new["kind"] == "FINAL" and new["validation_id"].startswith("VAL-")
    assert len({r["proof_sha"] for r in (base, ac, new)}) == 3
    assert set(new["coverage"]) == set(REQUIRED_CHECKS)
    for code, status in new["coverage"].items():
        if code == "E_COMMITMENT":
            assert status == "VACUOUS" and new["checks"][code] == 0
        else:
            assert status == "CHECKED" and new["checks"][code] > 0
    assert new["checks"]["E_ECONOMICS"] == 50 and new["checks"]["E_INVENTORY"] == 728
    assert new["required_skips"] == new["violations"] == new["unpriced"] == 0


def test_replay_preserves_every_decision_and_reprices_the_fleet():
    base, ac, new = DATA["unrestricted"], DATA["restricted"], DATA["replay"]
    assert base["decision_digest"] != new["decision_digest"] == ac["decision_digest"]
    assert new["assignments"] == ac["assignments"] == 2755 and new["duties"] == 4576
    repair = new["planning"]
    assert repair["ran"] == "REPAIR" and repair["hints"] == repair["kept"] == 1592
    assert repair["rehomed"] == repair["deferred"] == repair["deferred_phases"] == 0
    assert DATA["level"] == "controllable_known_cents" and DATA["economic_grade"] == "WITHHELD"
    original = adjusted = Fraction()
    held = STUDY["runs"]["AC"]
    for line, (finish, due, rate, cents) in STUDY["baseline"].items():
        original += Fraction(cents)
        finish += held["finish_delta_minutes"].get(line, 0)
        adjusted += max(0, finish - due) * Fraction(rate) / 1440
    assert adjusted == Fraction(new["known_cents"])
    assert adjusted - original == Fraction(held["net_cents"]) == Fraction(DATA["net_cents"]) < 0
