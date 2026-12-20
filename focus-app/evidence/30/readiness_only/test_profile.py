"""Keep the allocation experiment separate from the policy and from work-limit studies."""

from hashlib import sha256
from pathlib import Path

from focus.codec import strict_loads

HERE = Path(__file__).parent


def test_probe_covers_both_paths_both_purposes_and_fresh_final_checks():
    sample = strict_loads((HERE / "control.json").read_bytes())
    assert sample["commit"].startswith("45e0c5c") and not sample["dirty"]
    assert sample["script_sha"] == sha256((HERE / "profile.py").read_bytes()).hexdigest()
    assert sample["config"]["max_moves"] == sample["config"]["max_repairs"] == 0
    assert sample["inventory"]["all_jobs"] == 700
    assert set(sample["purposes"]) == {"EXECUTABLE", "FORECAST"}
    for purpose in sample["purposes"].values():
        plan = purpose["plan"]
        assert plan["valid"] and plan["inventory_complete"] and plan["coverage_nonzero"]
        assert plan["repeatable"] and plan["violations"] == plan["required_skips"] == 0
        assert plan["validated"] == 2 and not plan["moves"] and not plan["validator_rejections"]
        assert [s["path"] for s in purpose["passes"]] == ["neutral_seed", "economic_redispatch"]
        for s in purpose["passes"]:
            assert s["accepted"] and len(s["pop_sha"]) == 64
            assert s["calls"]["keys"] == sample["inventory"]["phases"]
            t = s["cpu_ns"]
            assert 0 < t["initial_frontier_including_keys"] < t["decode"] // 50
            assert t["decode"] > t["slot_search"] >= t["book"] > 0
