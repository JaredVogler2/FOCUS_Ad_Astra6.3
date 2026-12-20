"""Keep the negative control and the correction bound to identical private histories."""

import importlib.util
from pathlib import Path

from focus.codec import strict_loads

HERE = Path(__file__).resolve().parent


def test_every_former_admission_is_rejected_without_changing_the_control():
    spec = importlib.util.spec_from_file_location("floor_admission_probe", HERE / "probe.py")
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    before = strict_loads((HERE / "before-995cec8.json").read_bytes())
    after = strict_loads((HERE / "after-1580252.json").read_bytes())
    assert before["commit"].startswith("995cec8") and after["commit"].startswith("1580252")
    assert before["synthetic"] is after["synthetic"] is True
    assert before["dirty"] is after["dirty"] is False
    assert before["control_sha"] == after["control_sha"]
    assert before["hardware"] == after["hardware"]
    assert before["team_shifts"] == after["team_shifts"] == 42
    assert len(after["results"]) == len(probe.DAMAGE) == 14
    assert len({r["sha"] for r in after["results"]}) == 14
    for case, old, new in zip(probe.DAMAGE, before["results"], after["results"], strict=True):
        assert case == old["case"] and old["changed"] > 0 and old["sha"] != after["control_sha"]
        assert old["outcome"] == "ADMITTED_UNCHANGED"
        assert new == {**old, "outcome": "UNVALIDATED_SIMULATION"}
