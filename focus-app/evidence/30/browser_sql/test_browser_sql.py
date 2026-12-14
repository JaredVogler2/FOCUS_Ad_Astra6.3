"""Check the archived SQL-backed Chromium measurements without starting a database."""

import json
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_375000_sql_browser_visits():
    doc = json.loads((HERE / "receipt.json").read_text())
    assert doc["synthetic"] and doc["chromium"] and doc["sql_memory_mib"] == 4096
    assert doc["seed_ns"] > 0 and doc["python_peak_kib"] >= doc["python_before_kib"] > 0
    assert doc["pairs"] == 10 and (doc["lines"], doc["rows"], doc["shifts"]) == (50, 375000, 250)
    for name in ("trial.py", "measure.py"):
        assert doc["sha256"][name] == sha256((HERE / name).read_bytes()).hexdigest()
    visits = doc["checked"]
    assert set(visits) == set(doc["raw"]) == set(doc["summary"]) == {"cold", "repeat", "next", "last"}
    assert visits["cold"] == visits["repeat"]
    assert len({v["rollup_sha"] for v in visits.values()}) == 1
    assert len({v["jobs_sha"] for v in visits.values()}) == 3
    assert len({v["stamp"] for v in visits.values()}) == 1
    for key, rows in doc["raw"].items():
        v = visits[key]
        assert len(v["stamp"]) == 24 and len(v["rollup_sha"]) == len(v["jobs_sha"]) == 64
        assert (v["score"], v["days"], v["teams"]) == ("81.9", 84, 10)
        if key == "last":
            assert (
                v["page"] == 7500
                and v["first"] == ["R-1350-2950", 1350]
                and v["last"] == ["R-1350-2999", 1350]
            )
        else:
            assert v["page"] == (2 if key == "next" else 1)
            job = "B-0001" if key == "next" else "B-0000"
            assert v["first"] == [job, 1301] and v["last"] == [job, 1350]
        assert len(rows) == 10
        for r in rows:
            assert 0 < r["useful_ms"] <= r["rows_ms"]
            assert (
                min(
                    r[k]
                    for k in (
                        "js_heap_used",
                        "rollup_ms",
                        "jobs_ms",
                        "transfer_bytes",
                        "api_body_bytes",
                    )
                )
                > 0
            )
            assert r["dom_elements"] > r["rows"] == 50
            assert r["requests"] >= r["api_requests"] == (2 if key == "next" else 3)
            assert 0 < r["cache_bytes"] <= 16 * 1024**2
            assert r["cache_misses"] >= 2
            if key != "cold":
                assert r["cache_hits"] >= 2
        assert doc["summary"][key] == {
            k: [sorted(r[k] for r in rows)[i] for i in (4, 9)] for k in rows[0]
        }
