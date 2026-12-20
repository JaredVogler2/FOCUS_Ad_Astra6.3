"""Reconcile timing eligibility independently of the offline candidate builder."""

from copy import deepcopy
from importlib import import_module
from itertools import product
from pathlib import Path

import pytest

from focus.codec import content_sha256, strict_loads

C = import_module("evidence.30.algorithm_discovery.controls")
R = import_module("evidence.30.algorithm_discovery.compare")
ROOT = Path(__file__).parent
REC = strict_loads((ROOT / "controls-a86bf39.json").read_bytes())
CASES = {name + "-" + p.lower() for name, p in product(C.PRIMARY, C.PURPOSES)}


def test_controls_bind_the_three_seed_pairs_and_four_distinct_inputs():
    profile = REC["profile"]
    assert profile["commit"].startswith("a86bf39") and profile["dirty"] is False
    assert profile["synthetic"] and profile["affinity"] == [3]
    assert profile["hardware"]["vcpu"] == 1 and profile["hardware"]["ram_gb"] == 16
    assert set(REC["controls"]) == CASES
    for key, data in REC["controls"].items():
        rows, plan, cut = data["samples"], data["definition"], data["cut"]
        assert key == cut["case"] + "-" + cut["purpose"].lower()
        assert str(C.noise(rows)) == data["noise"]
        assert [r["hashseed"] for r in rows] == ["1", "1", "2136", "2136", "17", "17"]
        assert [r["slot"] for r in rows] == [q[0] for q in C.order("noise")]
        assert all(
            r["arm"] == "control"
            and r["complete"]
            and r["synthetic"]
            and r["ref"] == content_sha256(cut)
            and r["summary_sha"] == content_sha256(plan)
            and r["case"] == cut["case"]
            and r["purpose"] == cut["purpose"]
            for r in rows
        )
        C.verify(plan, cut, "FOCUS-rich-MAX")


def test_strictly_faster_majority_beyond_each_case_noise():
    noise = [(90, 100)] * 3
    assert R.clock(noise, [(100, 89)] * 5)["pass"]
    assert not R.clock(noise, [(100, 90)] * 5)["pass"]
    assert not R.clock(noise, [(100, 100)] * 5)["pass"]
    assert not R.clock(noise, [(100, 80)] * 2 + [(60, 61), (70, 71), (300, 320)])["pass"]
    with pytest.raises(ValueError, match="INCOMPLETE_PAIRS"):
        R.clock(noise, [(100, 80)] * 4)
    with pytest.raises(ValueError, match="INVALID_CLOCK"):
        R.clock(noise, [(100, True)] * 5)


@pytest.mark.parametrize("change", ["unknown", "skipped", "price", "control", "repair"])
def test_tampered_receipts_are_ineligible(change):
    data = REC["controls"]["changed-executable"]
    plan = deepcopy(data["definition"])
    if change == "unknown":
        plan["costs"]["unknown_lines"].pop()
    elif change == "skipped":
        plan["coverage"]["E_COMMITMENT"]["status"] = "SKIPPED"
    elif change == "control":
        plan["configured_moves"] = 0
    elif change == "repair":
        plan["max_moves"] = 400
    else:
        target = next(row for row in plan["aircraft"] if row["cost"]["penalty_cents"] is None)
        target["cost"]["penalty_cents"] = 0
    with pytest.raises(ValueError):
        C.verify(plan, data["cut"], "FOCUS-rich-MAX")


def test_prior_counterexample_unchanged_on_fresh_source():
    old = strict_loads((ROOT.parent / "points_next/rescue.json").read_bytes())
    fresh = strict_loads((ROOT / "rescue-063fd09.json").read_bytes())
    assert fresh["runtime"]["commit"].startswith("063fd09") and fresh["runtime"]["dirty"] is False
    for data in (old, fresh):
        del data["runtime"]
        for stage in ("unrestricted", "restricted", "replay"):
            assert data[stage].pop("solve_ns") > 0
    assert fresh == old and fresh["economic_grade"] == "WITHHELD"
    assert fresh["net_cents"] == "-28104458837/288"
