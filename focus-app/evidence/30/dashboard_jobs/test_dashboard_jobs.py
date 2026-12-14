"""Reconstruct the 50-line experiment and compare whole API data hashes."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads

HERE = Path(__file__).resolve().parent
study = import_module("evidence.30.dashboard_jobs.compare")


def test_workload():
    assert study.LINES == 50 and study.UNITS == 7500 and study.ROWS == 375000
    assert study.SHIFTS == 250 and study.BATCH == 1500
    assert study.identity(0) == ("B-0000", 1301)
    assert study.identity(4499) == ("B-4499", 1301)
    assert study.identity(4500) == ("R-1301-0000", 1301)
    assert study.identity(7500) == ("B-0000", 1302)
    assert study.identity(374999) == ("R-1350-2999", 1350)
    assert study.page_ids("job_aircraft", 1) == [("B-0000", line) for line in range(1301, 1351)]
    assert study.page_ids("job_aircraft", 3750) == [("B-3749", line) for line in range(1301, 1351)]
    assert study.page_ids("job", 1) == [(f"B-{i:04}", None) for i in range(50)]
    for group, last, line in (("job", 3090, None), ("job_aircraft", 7500, 1350)):
        expected = [(f"R-1350-{i:04}", line) for i in range(2950, 3000)]
        assert study.page_ids(group, last) == expected
        assert study.page_ids(group, last + 1) == []
    assert study.metrics(375000)["planned_minutes"] == {"num": 10125000, "den": 1}


def test_sql_receipt():
    doc = strict_loads((HERE / "receipt.json").read_bytes())
    assert (
        doc["synthetic"] and doc["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    )
    assert len(doc["sql_sha"]) == len(doc["policy_sha"]) == 64
    assert doc["seed_ns"] > 0 and doc["process_peak_kib"] >= doc["process_before_kib"] > 0
    assert (doc["rows"], doc["lines"], doc["shifts"]) == (375000, 50, 250)
    assert doc["score"] == "81.9" and len(doc["stamp"]) == 24
    pages = doc["pages"]
    assert [(p["group"], p["groups"], p["page"]) for p in pages] == [
        (group, groups, page)
        for group, groups in (("job_aircraft", 375000), ("job", 154500))
        for page in (1, groups // 100, groups // 50)
    ]
    assert all(p["size"] == 50 for p in pages)
    assert [p["order"][0] for p in pages] == ["stream", "sql_page"] * 3
    for trial in [doc["summary"], *(p["measurements"] for p in pages)]:
        assert trial.keys() == {"stream", "sql_page"}
        a, b = trial["stream"], trial["sql_page"]
        assert len(a["sha"]) == 64 and a["sha"] == b["sha"]
        for result in (a, b):
            assert min(result[k] for k in ("cpu_ns", "wall_ns", "bytes")) > 0
