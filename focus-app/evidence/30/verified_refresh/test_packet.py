"""Independent checks for the restored source reports, including the rejected comparisons."""

from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import strict_loads
from tools.order_refresh import FEEDS

packet = import_module("evidence.30.verified_refresh.packet")
HERE = Path(__file__).parent


def read(name):
    return strict_loads((HERE / name).read_bytes())


def verify(name, revision, fixed):
    studies = list(packet.restore(read(name)))
    assert tuple(s["mode"] for s in studies) == packet.ORDER
    ref = studies[0]
    for s in studies:
        assert s["synthetic"] is True and s["dirty"] is False
        assert s.get("fixed_scope", False) is fixed
        assert s["commit"] == ref["commit"] and s["commit"].startswith(revision)
        assert s["inventory"] == ref["inventory"] and s["inventory"]["all_jobs"] == 4688
        assert s["seed"] == 2601027 and s["hardware"] == ref["hardware"]
        assert s["source_sha"] == ref["source_sha"]
        assert s["feeds"].keys() == FEEDS | {"team_inference"}
        o = s["orders"]
        delta = s["mode"] in {"both", "changes"}
        assert o["mode"] == ("changes" if delta else "full")
        assert o["rows"] == 4688 and o["bytes"] == (2711344 if delta else 2099120)
        assert o["content_sha"] == s["feeds"]["master_task_list"]["content_sha"]
        assert s["combined_ns"] == s["source_ns"] + o["wall_ns"]
        assert o["wall_ns"] == sum(o[k + "_ns"] for k in ("extract", "confirm", "refresh", "export"))
        if s["mode"] in {"stream", "both"}:
            assert s["trial"]["rows"] == sum(s["feeds"][feed]["rows"] for feed in FEEDS) == 39023
            assert s["trial"]["datasets"] == 24 and s["trial"]["spills"] == 1
        else:
            assert s["trial"] is None
    return studies


def test_scope_variation_prevents_matched_comparison():
    studies = verify("varied.json", "f9c9a32", False)
    ref = studies[0]["feeds"]
    for s in studies[1:]:
        changed = {
            k: {field for field, value in row.items() if value != ref[k][field]}
            for k, row in s["feeds"].items()
            if ref[k] != row
        }
        assert changed == {
            feed: {"content_sha", "gzip_sha"} for feed in ("econ_customer_operator", "econ_rate_table")
        }


def test_packet_detects_mutation():
    data = read("varied.json")
    data["rows"][1]["values"]["combined_ns"] -= 1
    with pytest.raises(ValueError, match="Changed receipt"):
        list(packet.restore(data))


def test_all_feeds_and_confirmed_bytes_match_after_restoring_the_business_scope():
    studies = verify("matched.json", "c698d26", True)
    ref = studies[0]
    for s in studies:
        assert s["feeds"] == ref["feeds"]
        assert s["peak_mib"] == 580
        assert s["orders"]["full_bytes"] == ref["orders"]["bytes"]
        assert s["orders"]["confirm_ns"] > 0
        assert s["stages_ms"]["store_snapshot"] > s["stages_ms"]["capture"] > 0
        if s["trial"]:
            assert s["trial"]["compressed_bytes"] == 257874
            assert s["trial"]["spool_bytes"] == 65536
        if s["orders"]["mode"] == "changes":
            assert s["orders"]["bytes"] > s["orders"]["full_bytes"]
            assert s["orders"]["history_bytes"] == 5906432
        else:
            assert s["orders"]["history_bytes"] == 3063808
    for alternative in ("changes", "stream", "both"):
        control = [s["combined_ns"] for s in studies if s["mode"] == "full"]
        variant = [s["combined_ns"] for s in studies if s["mode"] == alternative]
        assert sum(variant) >= sum(control)
        assert sum(a < b for a, b in zip(variant, control, strict=True)) <= 1
