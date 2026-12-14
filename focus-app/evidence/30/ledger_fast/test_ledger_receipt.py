"""Check work reduction and parity independently of host timing variance."""

import json
from hashlib import sha256
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent


def test_synthetic_transfer_search_and_checks():
    receipt = json.loads((HERE / "results.json").read_bytes())
    assert (
        receipt["synthetic"] is True and receipt["peak_rss_kib"] * 1024 < receipt["address_space_limit"]
    )
    assert receipt["source"]["driver_sha256"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    dense = receipt["cases"]["dense"]
    assert dense["fleet"]["all_jobs"] == 6000
    report = dense["forecast"]
    before, after = (report["profile"][arm] for arm in ("before", "after"))
    assert 0 < after["transfers"] < before["transfers"]
    assert before == {**after, "transfers": before["transfers"]}
    assert before["native"]["used"] == "native" and before["native"]["fallbacks"] == 0
    assert [s["arm"] for s in report["samples"]] == ["before", "after", "after", "before"] * 3
    for arm in ("before", "after"):
        for name in ("cpu_ns", "wall_ns"):
            times = [s[name] for s in report["samples"] if s["arm"] == arm]
            assert min(times) > 0 and int(median(times)) == report["median_ns"][arm][name]

    small = receipt["cases"]["staggered"]
    assert small["fleet"]["aircraft"] == 50 and set(small["checked"]) == {"EXECUTABLE", "FORECAST"}
    for result in small["checked"].values():
        plan = result["plan"]
        assert plan["dispositions"] == small["fleet"]["all_jobs"]
        assert plan["checks"]["V2"] == small["fleet"]["edges"]
        assert plan["checks"]["E_ECONOMICS"] == 50
        assert len(plan["retained"]) == 2 and len(result["economic_weights"]) == 64
        assert plan["required_skips"] == plan["violations"] == 0
        assert result["native"]["used"] == "native" and result["native"]["fallbacks"] == 0
    assert small["checked"]["FORECAST"]["plan"]["unpriced"] == 0
