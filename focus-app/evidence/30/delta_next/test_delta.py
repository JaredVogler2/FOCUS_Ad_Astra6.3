"""Append-only changes never suffice without independent full-cut coverage."""

import json
from dataclasses import replace
from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest

probe = import_module("evidence.30.delta_next.measure")
HERE = Path(__file__).parent


def test_receipt():
    doc = json.loads((HERE / "results.json").read_bytes())
    assert doc["synthetic"] and doc["dataset"] == "master_task_list"
    assert sha256((HERE / "measure.py").read_bytes()).hexdigest() == doc["source_sha256"]
    assert doc["full"] == doc["reconstructed"]
    assert doc["checked"] == {k: doc["full"][k] for k in ("clock", "rows", "bytes", "sha256")}
    assert doc["full"]["sha256"] == "6da9b8faabda1cc83b2b4c3360eccc55c79a2b7626877e9a0dc8d49e5992343e"
    assert doc["full"]["rows"] == doc["prior"]["rows"] + doc["added"]["rows"] == 213900
    assert doc["prior"]["rows"] == 204675 and doc["prior"]["aircraft"] == doc["full"]["aircraft"] == 50
    assert doc["added"]["aircraft"] == 26 and doc["added"]["repairs"] == 3600
    assert doc["full"]["repairs"] == doc["prior"]["repairs"] + 3600 == 19275
    assert doc["full"]["bytes"] == 95111820 and doc["added"]["bytes"] == 4123800
    assert round(100 * (1 - doc["added"]["bytes"] / doc["full"]["bytes"]), 2) == 95.66
    assert doc["peak_rss_mib"] < 1400 and all(min(v.values()) > 0 for v in doc["timings"].values())


def test_small_pull_keeps_raw_files(tmp_path):
    doc = probe.run(tmp_path, replace(probe.SPEC, aircraft=4, baseline_tasks=20, rework_tasks=20))
    assert doc["full"] == doc["reconstructed"]
    assert doc["full"]["clock"] != doc["prior"]["clock"]
    for p, k in (("prior", "prior"), ("new", "added")):
        data = (tmp_path / p).read_bytes()
        assert sha256(data).hexdigest() == doc[k]["sha256"]
        assert all(json.loads(line)[probe.CLOCK] == doc[k]["clock"] for line in data.splitlines())


@pytest.mark.parametrize("check", [probe.fast_check, probe.replay])
def test_modification_deletion_missing_arrival_and_cached_corruption(tmp_path, check):
    def row(n, status="AVAILABLE", clock="old"):
        return {
            "LINE_NUMBER": 1201,
            "IS_REWORK": False,
            "RECORD_KEY": n,
            "SHOP_ORDER_STATUS": status,
            "LOAD_TIMESTAMP": clock,
        }

    def capture(name, seq):
        path = tmp_path / name
        with path.open("xb") as out:
            return path, probe.digest(seq, "old", out)

    base = capture("a", [row(1), row(3)])
    delta = capture("b", [row(2)])
    original = probe.digest([row(k, clock="new") for k in [1, 2, 3]], "new")
    assert check(base, delta, "new", original)["sha256"] == original["sha256"]
    for change in [
        [row(1), row(2), row(3, "COMPLETE")],
        [row(1), row(2)],
        [row(1), row(2), row(3), row(4)],
    ]:
        expected = probe.digest([dict(r, LOAD_TIMESTAMP="new") for r in change], "new")
        with pytest.raises(ValueError, match="CENSUS_MISMATCH"):
            check(base, delta, "new", expected)
    with pytest.raises(ValueError, match="ORDER"):
        check(base, base, "new", original)
    raw = delta[0].read_bytes()
    delta[0].write_bytes(raw.replace(b"AVAILABLE", b"COMPLETED"))
    with pytest.raises(ValueError, match="CACHE_MISMATCH"):
        check(base, delta, "new", original)
    delta[0].write_bytes(raw.replace(b"old", b"new"))
    with pytest.raises(ValueError, match="CLOCK"):
        check(base, delta, "new", original)


def test_mixed_order_exchange():
    result = json.loads((HERE / "mixed.json").read_bytes())
    assert result["synthetic"]
    assert (
        result["implementation_sha"]
        == sha256((HERE.parents[2] / "tools/order_delta.py").read_bytes()).hexdigest()
    )
    assert result["experiment_sha"] == sha256((HERE / "mixed.py").read_bytes()).hexdigest()
    confirmation = result["confirmation"]
    assert (
        confirmation["content_sha"]
        == "9dd246e675d1ac63c8977a1199f56a046781c4395915326ff7f20fe0fb925004"
    )
    assert confirmation["rows"] == 204675 + 9225 - 3
    assert result["result"] == {
        "approved_stage_receipt": False,
        "inserted": 9225,
        "updated": 500,
        "deleted": 3,
        "rows": confirmation["rows"],
        "content_sha": confirmation["content_sha"],
    }
    sizes = result["sizes"]
    assert round(100 * (1 - sizes["changes"] / sizes["orders"]), 2) == 94.66
    assert result["peak_rss_mib"] == 69
    assert round(result["timings"]["verify_and_write"]["wall_ns"] / 1e9, 3) == 8.358
