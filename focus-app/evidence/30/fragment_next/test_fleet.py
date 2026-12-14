"""Check the pinned 50-aircraft reader receipts without requiring a wheel."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_same_fleet_source_reader_and_retained_facts():
    ref = json.loads((HERE.parent / "snapshot50/checked.json").read_bytes())
    control, trial = (
        json.loads((HERE / f"fleet-{mode}.json").read_bytes()) for mode in ("control", "trial")
    )
    assert control["mode"] == "control" and trial["mode"] == "trial"
    varying = {"cpu_ns", "wall_ns", "mode", "fragments", "peak_read_rss_kib"}
    assert control.keys() == trial.keys()
    assert all(control[key] == trial[key] for key in trial.keys() - varying)
    assert ref["verified"] and ref["synthetic"] and trial["synthetic"] and not trial["dirty"]
    assert ref["v3_sha256"] == trial["wire_sha256"]
    assert ref["logical_sha256"] == trial["logical_sha256"]
    assert ref["logical_bytes"] == trial["logical_bytes"] == 4_699_515_131
    assert (
        trial["retained_sha256"] == "4fa82b468afb2a9611152b5ca49c6457d3efda7f7acb4c9e40ea6601dded9589"
    )
    assert trial["calls"]["restore"] == trial["calls"]["window"] == ref["frames"] == 47
    assert trial["calls"]["python_restore"] == trial["calls"]["python_window"] == 0
    assert trial["dispositions"] == {"VERIFIED_COMPLETE": 105000, "ADMITTED": 251778, "BLOCKED": 18222}
    assert sum(trial["dispositions"].values()) == 375000
    assert control["fragments"] == dict.fromkeys(trial["fragments"], 0)
    assert trial["fragments"] == {
        "bytes": 4365246832,
        "declined": 5,
        "entries": 6450358,
        "groups": 32740,
    }
    for field in ("wall_ns", "cpu_ns"):
        assert 0 < trial[field] < control[field]
        assert round(100 * (1 - trial[field] / control[field]), 1) == 53.2
    assert 0 < max(arm["peak_read_rss_kib"] for arm in (trial, control)) < 4 * 1024**2
