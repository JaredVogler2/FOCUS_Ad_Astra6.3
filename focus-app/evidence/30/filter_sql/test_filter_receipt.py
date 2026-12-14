"""Audit both browser arms and the full-history comparisons without a database."""

import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path

HERE = Path(__file__).resolve().parent
study = import_module("evidence.30.filter_sql.trial")


def receipt():
    doc = json.loads((HERE / "receipt.json").read_text())
    assert (
        doc["synthetic"] and doc["driver_sha"] == sha256((HERE / "trial.py").read_bytes()).hexdigest()
    )
    assert (doc["rows"], doc["lines"], doc["shifts"], doc["pairs"]) == (375000, 50, 250, 5)
    assert doc["seed_ns"] > 0 and doc["process_peak_kib"] >= doc["python_before_kib"] > 0
    return doc


def test_filtered_jobs_match_the_complete_stream():
    rows = receipt()["filters"]
    assert tuple((r["group"], r["outcome"], r["job_page"]) for r in rows) == study.CASES
    assert [r["totals"]["groups"] for r in rows] == [37500, 75000, 34500, 18750]
    assert [r["totals"]["missed"]["num"] for r in rows] == [1125000, 2250000, 2250000, 0]
    assert rows[2]["totals"]["done"] == {"num": 4050000, "den": 1}
    assert rows[2]["totals"]["excused"] == {"num": 675000, "den": 1}
    assert rows[3]["totals"]["out_of_sequence"] == {"num": 562500, "den": 1}
    for i, row in enumerate(rows):
        modes = study.jobs.MODES
        assert row["limit"] == 50 and tuple(row["order"]) == (modes if i % 2 == 0 else modes[::-1])
        before, after = (row["measurements"][k] for k in modes)
        assert len(before["sha"]) == 64 and before["sha"] == after["sha"]
        for sample in (before, after):
            assert min(sample[k] for k in ("wall_ns", "cpu_ns", "bytes")) > 0


def test_two_page_window_is_scoped_and_keeps_only_one_visible_page():
    arms = receipt()["browser"]
    assert set(arms) == {"single", "paired"}
    expected = arms["single"][0]["checked"]
    assert len({k["stamp"] for k in expected.values()}) == 1
    assert len({k["jobs_sha"] for k in expected.values()}) == 3
    assert len({k["rollup_sha"] for k in expected.values()}) == 1
    for key, page in study.browser.CASES.items():
        case = expected[key]
        assert (case["teams"], case["days"], case["score"], case["page"]) == (10, 84, "81.9", page)
        ids = study.jobs.page_ids("job_aircraft", page)
        assert list(ids[0]) == case["first"] and list(ids[-1]) == case["last"]
    for mode, trials in arms.items():
        assert len(trials) == 2
        for trial in trials:
            assert trial["checked"] == expected
            assert trial["raw"].keys() == expected.keys()
            for key, rows in trial["raw"].items():
                assert len(rows) == 5
                for row in rows:
                    assert row["rows"] == 50 and 0 < row["useful_ms"] <= row["rows_ms"]
                    assert 0 < row["cache_bytes"] <= 16 * 1024**2 and row["js_heap_used"] > 0
                    assert row["api_requests"] == (2 if key == "next" else 3)
                    assert row["cache_misses"] == {"cold": 2, "repeat": 2, "next": 3, "last": 4}[
                        key
                    ] - (mode == "paired" and key in ("next", "last"))
                    assert (
                        row["cache_hits"] + row["cache_misses"]
                        == {
                            "cold": 2,
                            "repeat": 4,
                            "next": 6,
                            "last": 8,
                        }[key]
                    )
