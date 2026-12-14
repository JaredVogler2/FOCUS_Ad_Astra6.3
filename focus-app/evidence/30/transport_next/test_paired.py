"""Recompute the published comparisons from the archived SQL trial intervals."""

from pathlib import Path
from statistics import median

from focus.codec import strict_loads


def test_paired_transport_receipt():
    receipt = strict_loads(Path(__file__).with_name("paired.json").read_bytes())
    assert receipt["synthetic"] is True and receipt["dirty"] is False
    assert receipt["fleet"]["aircraft"] == 1 and receipt["fleet"]["all_jobs"] == 4688
    modes = ("plain", "ahead", "gzip", "both")
    tables = {
        "focus.SnapshotPhase": (10248, 2),
        "focus.SnapshotEdge": (22004, 5),
        "focus.SnapshotReworkLink": (188, 1),
        "focus.SnapshotJobRequirement": (4688, 1),
        "focus.SnapshotRoleDemand": (5560, 1),
    }
    assert receipt["tables"].keys() == tables.keys()
    wall = {mode: [] for mode in modes}
    driver = {mode: [] for mode in modes}
    for i in range(4):
        totals = {mode: [] for mode in modes}
        for name, (rows, batches) in tables.items():
            trials = receipt["tables"][name]["trials"]
            assert len(trials) == 16
            for mode, row in zip(modes[i:] + modes[:i], trials[i * 4 : i * 4 + 4], strict=True):
                assert row["mode"] == mode
                assert (row["rows"], row["batches"]) == (rows, batches)
                assert 0 < row["driver_ns"] <= row["wall_ns"]
                assert 0 < row["json_bytes"] == trials[0]["json_bytes"] <= batches * (4 << 20)
                assert row["packed"] == (batches if mode in ("gzip", "both") else 0)
                assert 0 < row["payload_bytes"] <= row["json_bytes"]
                totals[mode].append(row)
        for mode, values in totals.items():
            assert sum(r["rows"] for r in values) == 42688
            assert sum(r["batches"] for r in values) == 10
            assert sum(r["json_bytes"] for r in values) == 26323035
            expected = 6427530 if mode in ("gzip", "both") else 26323035
            assert sum(r["payload_bytes"] for r in values) == expected
            wall[mode].append(sum(r["wall_ns"] for r in values))
            driver[mode].append(sum(r["driver_ns"] for r in values))

    assert [median(wall[m]) for m in modes] == [7424689314, 6634088143, 6593365747.5, 6588926519]
    assert [median(driver[m]) for m in modes] == [6004146560, 6103285058.5, 5347056837.5, 6024582180]
    baseline = median(wall["plain"])
    savings = [round(100 * (1 - median(wall[m]) / baseline), 2) for m in modes[1:]]
    assert savings == [10.65, 11.20, 11.26]
    for mode in modes[1:]:
        assert sum(a < b for a, b in zip(wall[mode], wall["plain"], strict=True)) == 3


def test_sql_streaming_recheck_and_late_failure():
    receipt = strict_loads(Path(__file__).with_name("stream.json").read_bytes())
    assert receipt["synthetic"] is True and receipt["dirty"] is False
    assert receipt["commit"] == "909ff257fade0896fc37cf7b9d85dd18197eec63"
    assert receipt["faults"] == [
        {"table": "focus.SnapshotEdge", "before_rollback": 20112, "after_rollback": 0}
    ]
    control = strict_loads(Path(__file__).with_name("paired.json").read_bytes())
    assert receipt["fleet"] == control["fleet"]
    assert receipt["tables"].keys() == control["tables"].keys()
    modes = ("plain", "ahead_gzip", "stream")
    times = {mode: [0] * 3 for mode in modes}
    for table, block in receipt["tables"].items():
        prior = control["tables"][table]["trials"][0]
        assert len(block["trials"]) == 9 and len(block["sha256"]) == 64
        for i in range(3):
            for mode, row in zip(
                modes[i:] + modes[:i], block["trials"][3 * i : 3 * i + 3], strict=True
            ):
                assert row["mode"] == mode
                assert row["rows"] == prior["rows"] and row["batches"] == prior["batches"]
                assert 0 < row["driver_ns"] <= row["wall_ns"] and row["cpu_ns"] > 0
                times[mode][i] += row["wall_ns"]
    assert [round(median(t) / 1e6) for t in times.values()] == [9579, 9569, 8594]
