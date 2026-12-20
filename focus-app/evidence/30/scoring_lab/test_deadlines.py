"""A validated plan at a deadline is ineligible for the registered scoring study."""

from collections import Counter
from pathlib import Path

import pytest

from focus.codec import strict_loads
from tools.scoring_lab.experiments import FLEETS, digest, load_spec
from tools.scoring_lab.facts import control_policies


@pytest.mark.parametrize("name,days", [("tiny", 2), ("smoke", 3)])
def test_complete_rejection_census_with_every_plan_stop(name, days):
    root = Path(__file__).parent
    spec = load_spec(root.parents[2] / "tools" / "scoring_lab" / "specs" / (name + ".yaml"))
    doc = strict_loads((root / (name + "-7b5823b.rejection.json")).read_bytes())
    assert doc["synthetic"] is True and doc["dirty"] is False
    assert doc["commit"].startswith("7b5823b") and doc["reason"] == "UNVALIDATED_SIMULATION"
    assert not doc["admitted"] and not doc["reduced_diagnostic"] and not doc["replay"]
    policy = control_policies()
    assert doc["policy"] == {p.policy_key: p.semantic_sha for p in (policy.planning, policy.grading)}
    assert doc["experiment"] == spec["id"] == name and doc["days"] == spec["days"] == days
    assert doc["run_seed"] == spec["seeds"][0] and doc["spec_sha"] == digest(spec)
    assert doc["fleet_seed"] == FLEETS[spec["fleets"][0]][2]
    plans = doc["plans"]
    assert [p["ordinal"] for p in plans] == list(range(1, days * 6 + 1))
    assert [p["purpose"] for p in plans] == ["EXECUTABLE", "FORECAST"] * (days * 3)
    assert all(p["valid"] == 1 and p["required_skips"] == p["violations"] == 0 for p in plans)
    assert all(len(p["decision_digest"]) == 64 for p in plans)
    for purpose in ("EXECUTABLE", "FORECAST"):
        assert Counter(
            (p["mode"], p["stop_reason"], p["repeatable"]) for p in plans if p["purpose"] == purpose
        ) == {
            ("FULL_SOLVE", "DEADLINE", 0): days,
            ("REPAIR", "REPAIR", 1): 2 * days,
        }
