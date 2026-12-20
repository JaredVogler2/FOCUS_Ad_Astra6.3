"""A smaller synthetic crew must not change the orders, capabilities of retained people or prices."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "capacity_experiment", Path(__file__).with_name("study.py")
)
study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)


def test_fixed_inventory_and_conservative_capacity_upper_bound():
    reference = study.inventory(study.design("reference"))
    stress = study.inventory(study.design("overload"))
    assert study.compare(reference, stress) == sorted(study.CREW_SOURCES)
    assert len(reference["sources"]) == 45
    assert reference["crew"] == {"PROD-01": 30, "QA": 4}
    assert stress["crew"] == {"PROD-01": 10, "QA": 4}
    assert reference["production_spm"] == {"rework": 561600, "baseline": 32500}
    assert reference["production_upper_bound"] == 1159200
    assert stress["production_upper_bound"] == 386400
    for name in ("econ_term", "master_task_list", "pnet_dag", "flow_budget", "cs_windows"):
        altered = {**stress, "sources": {**stress["sources"], name: {}}}
        with pytest.raises(ValueError, match="UNVALIDATED"):
            study.compare(reference, altered)
