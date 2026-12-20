"""Do not infer a speed or memory result from a partial group or a changed treatment."""

from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import strict_loads

s = import_module("evidence.30.final_capture.study")


def test_pair_order_and_noise():
    assert [arm for i in range(6) for arm, _ in s.group(i)] == (
        ["reference"] * 3
        + ["reference", "capture", "capture", "reference"] * 2
        + ["reference", "capture"]
    )
    assert all(len({seed for _, seed in s.group(i)}) == 1 for i in range(1, 6))
    measurements = [10, 11, 9, 10, 6, 7, 10, 8, 8, 5, 4, 12, 6]
    assert s.compare(measurements) == {
        "reference_median": 10,
        "capture_median": 6,
        "noise_range": 2,
        "capture_wins": 3,
        "faster_beyond_noise": True,
    }
    assert not s.compare([10, 13, 9] + measurements[3:])["faster_beyond_noise"]
    # A lower candidate median can still lose three matched pairs.
    result = s.compare([10] * 3 + [100, 101, 10, 9, 10, 11, 1, 100, 100, 1])
    assert result["capture_wins"] == 2 and not result["faster_beyond_noise"]
    with pytest.raises(ValueError):
        s.compare(measurements[:-1])


def test_preflight_is_retained_separately_from_measured_pairs():
    doc = strict_loads(Path(__file__).with_name("first-484f2a6.json").read_bytes())
    assert doc["origin"]["commit"].startswith("484f2a6") and not doc["origin"]["dirty"]
    assert doc["arm"] == "reference" and doc["purpose"] == "EXECUTABLE" and doc["wire"] == "ordinary"
    assert "hash_seed" not in doc
    assert doc["measurements"]["bytes"]["winner"] == 58730
    assert doc["fixed_valid"] and doc["fixed"]["search"]["validated"] == 402
    assert doc["proof"]["valid"] and doc["proof"]["violations"] == doc["proof"]["required_skips"] == 0
    assert doc["measurements"]["calls"]["persist/FINAL"] == 1
    assert doc["measurements"]["worker_wall_ns"] == 9128122184


@pytest.mark.parametrize(
    "change", ["seed", "skip", "search", "coverage", "readback", "hit", "count", "work", "cross"]
)
def test_same_arm_needs_all_proofs(change):
    doc = strict_loads(Path(__file__).with_name("first-484f2a6.json").read_bytes())
    # A test double only. The preflight itself cannot supply a measured sample.
    study = {**doc["origin"], "purpose": "EXECUTABLE", "wire": "ordinary"}
    doc["hash_seed"] = "42"
    row = {"sample": doc, "process_ns": doc["measurements"]["through_review_ns"] + 1}
    args = (row, study, "reference", "42")
    assert len(s.checked(*args)) == 64
    match change:
        case "seed":
            doc["hash_seed"] = "11"
        case "skip":
            doc["proof"]["required_skips"] = 1
        case "search":
            doc["fixed"]["search"]["moves"] = 399
        case "coverage":
            doc["fixed"]["coverage"]["E_INVENTORY"]["items"] = 0
        case "readback":
            doc["measurements"]["bytes"]["read_candidate"] += 1
        case "hit":
            doc["measurements"]["calls"]["hit"] = 1
        case "count":
            doc["measurements"]["calls"]["persist/PATH"] -= 1
        case "work":
            doc["fixed_valid"] = False
        case "cross":
            doc["wire"] = "framed"
    with pytest.raises(ValueError):
        s.checked(*args)
