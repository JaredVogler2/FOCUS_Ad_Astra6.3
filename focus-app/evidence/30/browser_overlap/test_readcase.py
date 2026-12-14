"""Check the signed-in user, query shape, visible pages and session count."""

import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path

HERE = Path(__file__).resolve().parent
study = import_module("evidence.30.browser_overlap.trial")


def test_first_score_and_page_across_connection_modes():
    doc = json.loads((HERE / "receipt.json").read_text())
    for name in ("trial.py", "overlap.js"):
        assert doc["sha256"]["overlap/" + name] == sha256((HERE / name).read_bytes()).hexdigest()
    assert doc["synthetic"] and doc["seed_ns"] > 0 and doc["sql_memory_mib"] == 4096
    assert (doc["rows"], doc["lines"], doc["shifts"], doc["pairs"]) == (375000, 50, 250, 5)
    arms = doc["browser"]
    assert set(arms) == set(study.ORDER)
    expected = arms["fresh"][0]["checked"]
    assert len({r["stamp"] for r in expected.values()}) == 1
    assert len({r["jobs_sha"] for r in expected.values()}) == 3
    assert len({r["rollup_sha"] for r in expected.values()}) == 1
    for key, page in study.browser.CASES.items():
        result = expected[key]
        assert (result["teams"], result["days"], result["score"]) == (10, 84, "81.9")
        assert result["page"] == page
        ids = study.trial.study.page_ids("job_aircraft", page)
        assert result["first"] == list(ids[0]) and result["last"] == list(ids[-1])
    for mode, sessions in arms.items():
        assert len(sessions) == 2
        for session in sessions:
            assert session["checked"] == expected
            assert session["sql_connections"] == (210 if mode == "fresh" else 55)
            for case, visits in session["raw"].items():
                assert len(visits) == 5
                for r in visits:
                    assert (r["overlap_ms"] > 0) == (mode == "parallel")
                    assert 0 < r["useful_ms"] <= r["rows_ms"] and r["rows"] == 50
                    assert r["api_requests"] == (2 if case == "next" else 3)
                    assert 0 < r["cache_bytes"] <= 16 * 1024**2 and r["js_heap_used"] > 0
                    if case == "next":
                        assert (r["cache_hits"], r["cache_misses"]) == (4, 2)
