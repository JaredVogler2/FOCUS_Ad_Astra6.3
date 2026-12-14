"""Verify the reported SQL comparison from the recorded counts and elapsed intervals."""

from pathlib import Path
from statistics import median

from focus.codec import strict_loads


def test_aggregate_trials():
    root = Path(__file__).parent
    d = strict_loads((root / "paired.json").read_bytes())
    control = strict_loads((root.parent / "transport_next/paired.json").read_bytes())
    assert d["commit"] == "6346428df383cfd16639ad841c0d70275a8a5958" and d["dirty"] is False
    assert d["synthetic"] is True and d["fleet"] == control["fleet"]
    assert d["faults"] == [
        {"before_rollback": 5040, "after_rollback": 0, "error": "BATCH_TRANSPORT_MISMATCH"}
    ]
    assert d["boundary"] == [{"sent": n, "large": n, "default": 8000} for n in (8000, 8001, 4000000)]
    modes = ("plain", "binary", "binary_gzip", "gzip")
    totals = {m: [] for m in modes}
    assert d["tables"].keys() == control["tables"].keys()
    for i in range(4):
        order = modes[i:] + modes[:i]
        for j, mode in enumerate(order):
            values = []
            for table, block in d["tables"].items():
                assert len(block["trials"]) == 16 and len(block["sha256"]) == 64
                row = block["trials"][i * 4 + j]
                expected = control["tables"][table]["trials"][0]
                assert row["mode"] == mode
                assert all(row[k] == expected[k] for k in ("rows", "batches", "json_bytes"))
                assert row["wall_ns"] > 0 and row["cpu_ns"] > 0
                values.append(row)
            assert sum(v["rows"] for v in values) == 42688
            assert sum(v["batches"] for v in values) == 10
            assert sum(v["payload_bytes"] for v in values) == (
                6426177 if mode.endswith("gzip") else 26323035
            )
            totals[mode].append(sum(v["wall_ns"] for v in values))
    assert [round(median(times) / 1e6) for times in totals.values()] == [5211, 4701, 5129, 5387]
    assert all(b < a for b, a in zip(totals["binary"], totals["plain"], strict=True))
    assert [u["mode"] for u in d["uploads"]] == ["plain", "binary", "binary", "plain"] * 2
    assert {u["payload_bytes"] for u in d["uploads"]} == {4573889}
    assert [
        round(median(u["wall_ns"] for u in d["uploads"] if u["mode"] == m) / 1e6)
        for m in ["plain", "binary"]
    ] == [594, 87]
