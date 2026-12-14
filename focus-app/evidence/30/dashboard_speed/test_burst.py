"""Verify retained concurrent-read evidence without starting a server."""

import json
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_quarter_burst():
    doc = json.loads((HERE / "burst.json").read_text())
    assert doc["synthetic"] and doc["pairs"] == 20
    for filename in ("burst.py", "history_seed.py"):
        assert doc["sha256"][filename] == sha256((HERE / filename).read_bytes()).hexdigest()
    raw, summary = doc["raw"], doc["summary"]
    assert (
        set(raw)
        == set(summary)
        == {f"{m}_{n}_{s}" for m in ("control", "grouped") for n in (1, 4) for s in ("cold", "repeat")}
    )
    assert len({r["digest"] for rows in raw.values() for r in rows}) == 1
    for key, rows in raw.items():
        mode, width, condition = key.split("_")
        n = int(width)
        assert len(rows) == 20
        for row in rows:
            assert row["hits"] + row["misses"] == 2 * n
            assert 0 < row["retained"] <= 16 * 1024**2
            assert row["peak_kib"] > 0 and row["cpu_ms"] > 0 and row["arrival_spread_ms"] >= 0
            assert len(row["pair_ms"]) == len(row["first_ms"]) == n
            for first, end in zip(row["first_ms"], row["pair_ms"], strict=True):
                assert 0 < first <= end <= row["wall_ms"]
            if condition == "repeat":
                assert row["misses"] == row["waiters"] == 0
            elif mode == "grouped":
                assert row["misses"] == 2
            else:
                assert 2 <= row["misses"] <= 2 * n and row["waiters"] == 0
        for metric in ("hits", "misses", "waiters"):
            assert summary[key][metric] == sum(r[metric] for r in rows)
        assert summary[key]["peak_kib"] == max(r["peak_kib"] for r in rows)
        for metric in ("wall_ms", "pair_ms", "first_ms", "cpu_ms", "arrival_spread_ms"):
            values = sorted(
                v
                for row in rows
                for v in (row[metric] if metric in ("pair_ms", "first_ms") else [row[metric]])
            )
            assert summary[key][metric] == [
                values[len(values) // 2 - 1],
                values[len(values) * 19 // 20 - 1],
            ]
    assert summary["grouped_4_cold"]["waiters"] > 0
    assert summary["control_4_cold"]["misses"] > summary["grouped_4_cold"]["misses"]
