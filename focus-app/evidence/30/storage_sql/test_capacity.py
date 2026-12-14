"""Verify archived synthetic source capacity independently of timing on this host."""

from hashlib import sha256
from itertools import pairwise
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.simulation.release_window import expected

ROOT = Path(__file__).parent


def read(name):
    return strict_loads((ROOT / f"{name}.json").read_bytes())


@pytest.mark.parametrize("name, size", [("capacity_pilot", 1), ("capacity", 50)])
def test_capacity_does_not_imply_acceptance(name, size):
    d = read(name)
    diag = d["capacity"]
    assert diag["synthetic"] and diag["capacity_only"] and not diag["deadline_accepted"]
    assert diag["capacity_sha"] == sha256((ROOT / "capacity.py").read_bytes()).hexdigest()
    assert diag["policy_lease_s"] == 900 < diag["timeout_s"] == 1800 < diag["trial_lease_s"] == 1860
    assert diag["monitor_read_timeout_s"] == 30 and diag["preparation_ms"] > 0
    assert diag["free_at_pull"] > (12 if size == 50 else 3) << 30
    assert diag["aircraft"] == d["observed"]["fleet_counts"]["aircraft"] == size
    assert d["driver_sha"] == sha256((ROOT / "compare.py").read_bytes()).hexdigest()
    assert d["source_sha"] == read("compressed")["source_sha"]
    assert d["hardware"] == read("compressed")["hardware"]
    assert d["compression"] == "PAGE" and d["adr"] and d["recovery"] == "SIMPLE"
    assert d["seed"] == 2601027 and d["synthetic"] and d["cs722"] is (size == 50)
    assert not d["schedule_produced"] and d["end_to_end_ms"] is None
    assert d["replay_unchanged"] and d["verified"]["version"] == d["verified"]["attempts"] == 1
    release = expected(size, dated=True, cs722=size == 50)
    del release["lines"]
    assert release == d["release"]
    assert d["samples"] and min(s["free"] for s in d["samples"]) > 3 << 30
    assert sum(t["indexes"] for t in d["pages"].values()) == 77
    for a, b in pairwise(d["samples"]):
        assert b["elapsed_ms"] - a["elapsed_ms"] >= 4000
        assert b["rows"] >= a["rows"] and b["peak_mib"] >= a["peak_mib"]
    assert d["samples"][-1]["elapsed_ms"] <= d["acquire_ms"] < diag["timeout_s"] * 1000


def test_reporting_inventory_matches_previous_partial_trial():
    d = read("capacity")
    run = d["observed"]
    assert run["fleet_counts"]["all_jobs"] == run["fleet_counts"]["open_jobs"] == 204675
    assert run["fleet_counts"]["phases"] == 445949
    assert run["fleet_counts"]["edges"] == 930452
    assert d["pages"]["focus.SnapshotPartShortage"]["rows"] == 28867
    old = strict_loads((ROOT.parent / "board_next/cs722-full/native.failure.json").read_bytes())
    old_tables = old["progress"]["snapshot_storage"]["acknowledged"]
    new_tables = d["storage"]["acknowledged"]
    assert sum(row["rows"] for row in old_tables.values()) == 1997897
    for name, row in old_tables.items():
        assert new_tables[name]["rows"] >= row["rows"]
    assert d["verified"]["rows"] == sum(t["rows"] for t in new_tables.values()) > 1997897
    assert d["acquire_ms"] > 900_000
    before = [s for s in d["samples"] if s["elapsed_ms"] <= 900_000][-1]
    after = next(s for s in d["samples"] if s["elapsed_ms"] >= 900_000)
    assert before["storage"] == after["storage"] == "projections"
    assert before["rows"] == after["rows"] == 1857897


def test_elapsed_time_and_storage_from_archived_counters():
    d = read("capacity")
    timing = d["observed"]["acquisition_stages_ms"]
    storage = d["storage"]
    detail = storage["acknowledged"]
    assert d["acquire_ms"] == 1140253 == sum(timing.values()) + 12755
    assert d["capacity"]["preparation_ms"] == 42532
    assert d["acquire_ms"] - timing["store_snapshot"] - timing["verify"] - 12755 == 423125
    assert timing["store_snapshot"] - sum(storage["completed_ms"].values()) == 929
    assert storage["completed_ms"]["projections"] == 508535
    assert timing["verify"] == 114350
    assert sum(t["driver_ms"] for t in detail.values()) == 479407
    assert detail["focus.SnapshotEdge"]["driver_ms"] == 194779
    assert sum(t["rows"] for t in detail.values()) == 2577859
    assert sum(t["batches"] for t in detail.values()) == 400
    assert d["observed"]["binary_source"]["rows"] == 3610611
    (gaps,) = (i for i in d["inserts"] if i["table"] == "focus.ReadinessGap")
    assert (gaps["rows"], gaps["batches"], gaps["elapsed_ns"]) == (1032752, 207, 91474693092)
    assert 0 < gaps["elapsed_ns"] < timing["complete"] * 1_000_000
    samples = d["samples"]
    assert len(samples) == 275 and min(s["free"] for s in samples) == 8935534592
    assert max(s["peak_mib"] for s in samples) == d["peak_mib"] == 3479
    first_stored = next(s for s in samples if s["storage"] == "stored")
    assert first_stored["elapsed_ms"] == 1015489 and first_stored["rows"] == 2577859
    measured = [d["before"], *samples, d["after"]]
    for name, size in (("data", 3720), ("log", 328), ("tempdb", 1392)):
        assert max(s[name] for s in measured) == size << 20
    assert max(s["data"] + s["log"] + s["tempdb"] for s in measured) == 5440 << 20
    assert sum(p["used"] for p in d["pages"].values()) == 406246
