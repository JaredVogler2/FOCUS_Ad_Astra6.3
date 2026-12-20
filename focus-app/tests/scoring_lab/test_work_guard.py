"""Only completed, fully bounded search is eligible for offline replay."""

from pathlib import Path

import pytest

from tools.scoring_lab.audit import _check_work_log
from tools.scoring_lab.decision import gates
from tools.scoring_lab.experiments import _cache_key, jobs, load_spec
from tools.scoring_lab.facts import control_policies

TINY = Path("tools/scoring_lab/specs/tiny.yaml")


@pytest.mark.parametrize("guard", [True, 0, -1, 2**31, 29, 30.0, "500"])
def test_no_shortened_or_ambiguous_guard(guard):
    with pytest.raises(ValueError, match="INVALID_WORK_GUARD"):
        list(jobs(load_spec(TINY), work_guard_seconds=guard))


def test_guard_never_labels_an_override_as_the_control():
    spec = load_spec(TINY)
    (control,) = jobs(spec)
    (extended,) = jobs(spec, work_guard_seconds=36000)
    assert "work_guard_seconds" not in control
    assert _cache_key(control) != _cache_key(extended)
    assert control["policy"] == extended["policy"] and control["fleet"] == extended["fleet"]
    with pytest.raises(ValueError, match="INVALID_WORK_GUARD"):
        list(jobs(spec, reduced=True, work_guard_seconds=36000))
    result = gates(
        {
            "candidate": "SC0",
            "diagnostic": True,
            "axioms": True,
            "band": 0,
            "power": 1,
            "size": 0,
            "load": 0,
            "minimum_arm": 10000,
        },
        {},
    )
    assert result["SG1"] and all(result[f"SG{i}"] is None for i in range(2, 7))


@pytest.mark.parametrize(
    "fault",
    [
        {"moves": 399},
        {"limit": 399},
        {"repair_limit": 19},
        {"repairs": 21},
        {"stop": "DEADLINE"},
        {"decision_digest": "bad"},
        {"solver": "TIMEOUT"},
        {"stages": []},
        {"validated": 0},
    ],
)
def test_early_exit_mismatched_work_or_invalid_path_rejected(fault):
    policy = control_policies().planning
    item = {
        "purpose": "EXECUTABLE",
        "mode": "FULL_SOLVE",
        "decision_digest": "f" * 64,
        "stop": "MOVE_LIMIT",
        "moves": 400,
        "repairs": 20,
        "solver": "DISABLED",
        "limit": 400,
        "repair_limit": 20,
        "validated": 422,
        "rejected": 0,
        "stages": [["neighborhoods", 400, 3], ["delay_repair", 20, 1]],
    }
    plan = {**item, "stop_reason": "MOVE_LIMIT"}
    _check_work_log([item], [plan], policy)
    with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION"):
        _check_work_log([item | fault], [plan], policy)


def test_repair_has_no_neighborhood_search():
    policy = control_policies().planning
    item = {
        "purpose": "FORECAST",
        "mode": "REPAIR",
        "decision_digest": "a" * 64,
        "stop": "REPAIR",
        "moves": 0,
        "repairs": 0,
        "solver": "DISABLED",
        "limit": 0,
        "repair_limit": 20,
        "validated": 2,
        "rejected": 0,
        "stages": [],
    }
    plan = {**item, "stop_reason": "REPAIR"}
    _check_work_log([item], [plan], policy)
    with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION"):
        _check_work_log([item | {"moves": 1}], [plan], policy)
