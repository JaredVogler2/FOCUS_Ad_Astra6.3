"""Quick check of the archived browser sample. No server or Chromium required."""

import json
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_recorded_dashboard_navigation():
    receipt = json.loads((HERE / "receipt.json").read_text())
    assert receipt["synthetic"] is True
    assert receipt["chromium"] and receipt["hardware"]["python"]
    for path in ("benchmark.py", "observe.js", "history_seed.py"):
        assert receipt["sha256"][path] == sha256((HERE / path).read_bytes()).hexdigest()
    expected = {"board_fresh", "board_repeat", "quarter_fresh", "quarter_repeat", "next_jobs"}
    assert set(receipt["raw"]) == set(receipt["summary"]) == expected
    for name, samples in receipt["raw"].items():
        assert len(samples) == receipt["pairs"] == 20
        for row in samples:
            assert 0 < row["useful_ms"] <= row["rows_ms"]
            assert row["requests"] >= row["api_requests"] >= (3 if name.startswith("quarter") else 2)
            assert row["transfer_bytes"] > 0 and row["api_body_bytes"] > 0
            if name == "next_jobs":
                assert 0 < row["cache_retained_bytes"] <= 16 * 1024**2
            assert row["dom_elements"] > row["rows"] == (4 if name.startswith("board") else 50)
        assert receipt["summary"][name] == {
            k: {"p50": sorted(s[k] for s in samples)[9], "p95": sorted(s[k] for s in samples)[18]}
            for k in samples[0]
        }
