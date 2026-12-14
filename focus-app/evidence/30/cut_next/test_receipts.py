"""Check archived observations independently of host performance."""

import json
from hashlib import sha256
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent


def test_paired_snapshot_and_inventory_receipts():
    snapshot = json.loads((HERE / "results.json").read_bytes())
    inventory = json.loads((HERE / "inventory.json").read_bytes())
    assert inventory["synthetic"] and snapshot["synthetic"]
    assert not snapshot["sql"] and not snapshot["scheduled"]
    assert inventory["git_base"] == snapshot["base"]
    assert snapshot["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert (
        inventory["source_sha256"]["evidence/30/cut_next/inventory.py"]
        == sha256((HERE / "inventory.py").read_bytes()).hexdigest()
    )
    assert inventory["source_sha256"]["focus/codec.py"] == snapshot["codec_sha"]["revised"]
    assert inventory["baseline_codec_sha256"] == snapshot["codec_sha"]["original"]
    assert snapshot["counts"]["CensusAircraft"] == 50
    assert snapshot["fleet"]["all_jobs"] == snapshot["counts"]["AdmittedJobs"] == 5794
    assert snapshot["canonical"]["chunks"] == 2528
    assert snapshot["canonical"]["bytes"] == 156564234
    assert snapshot["wire_bytes"] == 11764327
    assert snapshot["calls"]["json"] > 0 and snapshot["calls"]["encode"] > 0
    assert snapshot["calls"]["python_encode"] == 0
    assert [s["variant"] for s in snapshot["warmups"]] == ["original", "revised"]
    samples = snapshot["samples"]
    assert [s["variant"] for s in samples] == ["original", "revised", "revised", "original"] * 4
    for label in ("original", "revised"):
        for clock in ("cpu_ns", "elapsed_ns"):
            timings = [s[clock] for s in samples if s["variant"] == label]
            assert min(timings) > 0 and median(timings) == snapshot["medians"][label][clock]
    assert len(inventory["cases"]) == 6
    assert sum(v["bytes"] for v in inventory["cases"].values()) == 6594070
    for case in inventory["cases"].values():
        for variant in ("before", "after"):
            for clock in ("cpu_ns", "wall_ns"):
                times = case[variant][clock]
                assert len(times) == inventory["pairs"] == 8
                assert min(times) > 0 and median(times) == case[variant]["median_" + clock]
