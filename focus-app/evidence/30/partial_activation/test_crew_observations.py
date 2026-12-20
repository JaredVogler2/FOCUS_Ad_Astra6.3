"""Bound the benefit of eliminating every eligible generator step in the observed samples."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

import pytest

from focus.validation.plan import REQUIRED_CHECKS

HERE = Path(__file__).parent
PRIMARY = "released-135000"


@pytest.mark.parametrize(
    "case,purpose,scans,pairs,triples,excluded,starts,ppm",
    [
        ("template", "executable", 7859, 135, 0, 0, 109, 8039),
        ("template", "forecast", 10811, 195, 0, 0, 166, 6986),
        ("production-1", "executable", 7565, 23, 3, 0, 26, 2400),
        ("production-1", "forecast", 15106, 318, 105, 7, 397, 16340),
        (PRIMARY, "executable", 185657, 1775, 177, 101, 1805, 6470),
        (PRIMARY, "forecast", 471089, 6770, 1559, 431, 8083, 10930),
    ],
)
def test_counters_and_validated_work(case, purpose, scans, pairs, triples, excluded, starts, ppm):
    root = HERE / case
    header = json.loads((root / "input.json").read_bytes())
    assert header["commit"] == "ea5e98b48e94724618a730ed848966de34fd7465"
    assert header["synthetic"] and not header["dirty"]
    assert header["case"] == case and header["engine"] == "python"
    assert header["script_sha"] == sha256((HERE / "profile.py").read_bytes()).hexdigest()
    assert header["config"] == {
        "max_moves": 400,
        "max_repairs": 20,
        "solver": "off",
        "budget_seconds": {"EXECUTABLE": 30, "FORECAST": 30},
    }
    run = json.loads((root / (purpose + ".json")).read_bytes())
    plan = run["plan"]
    assert plan["valid"] and plan["inventory_complete"] and plan["coverage_nonzero"]
    assert plan["violations"] == plan["required_skips"] == 0
    assert set(plan["coverage"]) == set(REQUIRED_CHECKS)
    for k, v in plan["coverage"].items():
        assert v["required"] and v["items"] == plan["checks"][k]
        if k == "E_COMMITMENT":
            assert v["status"] == "VACUOUS" and v["reason"] and not v["items"]
        else:
            assert v["status"] == "CHECKED" and v["items"] > 0
    assert sum(plan["disposition_counts"].values()) == header["inventory"]["all_jobs"]
    assert plan["stop_reason"] == "DEADLINE" and not plan["repeatable"]
    assert len(run["passes"]) == plan["validated"] > 0
    totals = Counter()
    for record in run["passes"]:
        assert record["mixed"] == record["eligible"] + record.get("partial", 0)
        assert record["eligible"] == record["seats_2"] + record.get("seats_3", 0)
        assert record["eligible_emitted"] <= record["emitted"]
        assert (
            0
            < record["eligible_sweep_ns"]
            <= record["sweep_ns"]
            <= record["find_ns"]
            <= record["decode_ns"]
        )
        totals.update({k: v for k, v in record.items() if k != "early"})
    assert totals["scans"] == scans and totals["seats_2"] == pairs and totals["seats_3"] == triples
    assert totals["partial"] == excluded and totals["eligible_emitted"] == starts
    assert round(totals["eligible_sweep_ns"] * 1_000_000 / totals["find_ns"]) == ppm
    if case == PRIMARY:
        reference = json.loads(
            (HERE.parent / "released_fleet" / "configured-258fffd.json").read_bytes()
        )
        assert "SNP-" + header["snapshot_sha"] == reference["snapshot_id"]
        assert {k: v[0] for k, v in header["policies"].items()} == reference["policy_ids"]
        baseline = reference["purposes"][purpose.upper()]
        assert plan["moves"] == baseline["moves"] == 0
        for k in (
            "decision_digest",
            "deliveries",
            "objective",
            "coverage",
            "checks",
            "disposition_counts",
            "deferred_by_reason",
            "duties",
            "named_crew",
            "virtual_crew",
            "completion_states",
        ):
            assert plan[k] == baseline[k]
