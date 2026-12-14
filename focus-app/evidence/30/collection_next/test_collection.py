"""Pin the experiment's scope and validation receipts without a timing threshold."""

import re
from hashlib import sha256
from pathlib import Path

import pytest

from focus.codec import strict_loads

ROOT = Path(__file__).parent
HASH = re.compile("[0-9a-f]{64}")


@pytest.mark.parametrize("filename,scale", [("results.json", 1), ("denser.json", 2)])
def test_disposable_collection_trial(filename, scale):
    doc = strict_loads((ROOT / filename).read_bytes())
    assert doc["spec"]["baseline_tasks"] == 128 * scale
    assert doc["spec"]["rework_tasks"] == 80 * scale
    assert doc["driver_sha"] == sha256((ROOT / "compare.py").read_bytes()).hexdigest()
    assert doc["synthetic"] is True and doc["setup_timed"] is doc["published"] is False
    assert doc["solver"] is False and doc["max_moves"] == doc["max_repairs"] == 0
    assert doc["spec"]["rework_weights"] == [1, 1, 4, 4]
    assert doc["spec"]["etrac_dates"] == "complete"
    assert doc["fleet"] == {
        "aircraft": 50,
        "all_jobs": 5794 * scale,
        "open_jobs": 5794 * scale,
        "edges": 21308 if scale == 1 else 43229,
        "phases": 12685 if scale == 1 else 25347,
        "people": 912 if scale == 1 else 918,
        "virtual_people": 90,
    }
    assert [t["purpose"] for t in doc["trials"]] == ["EXECUTABLE", "FORECAST"]
    for trial in doc["trials"]:
        facts, engine, samples = trial["facts"], trial["engine"], trial["samples"]
        assert engine["used"] == "native" and engine["fallbacks"] == 0
        assert engine["protocol"] == 3 and engine["calls"]["rust"] > 0
        assert facts["violations"] == facts["required_skips"] == 0
        checks = facts["checks"]
        assert facts["dispositions"] == checks["E_INVENTORY"] == doc["fleet"]["open_jobs"]
        assert checks["V2"] == doc["fleet"]["edges"] and checks["E_ECONOMICS"] == 50
        assert checks["V1"] == facts["assignments"] and checks["V6"] == facts["duties"]
        assert len(facts["retained"]) == 2
        for pair in facts["retained"]:
            assert len(pair) == 2 and all(HASH.fullmatch(h) for h in pair)
        for key in ("proof_sha", "candidate_sha", "decision_digest"):
            assert HASH.fullmatch(facts[key])
        if trial["purpose"] == "FORECAST":
            assert facts["unpriced"] == 0
            assert facts["known_cents"] == (
                {"den": 176, "num": 92372701767} if scale == 1 else {"den": 3168, "num": 2146318832759}
            )
        else:
            assert facts["unpriced"] == (38 if scale == 1 else 40)
        assert [s["threshold"] for s in samples] == [700, 70000, 70000, 700]
        for s in samples:
            assert 0 < s["peak_rss_kib"] * 1024 <= doc["limit"] == 2 << 30
            assert s["elapsed_ns"] > 0 and 0 < s["cleanup_cpu_ns"] <= s["cpu_ns"]
            for field in ("collection_cpu_ns", "collections", "collected"):
                assert len(s[field]) == 3 and all(n >= 0 for n in s[field])
            assert s["collections"][2] >= 1
            assert 0 < sum(s["collection_cpu_ns"]) <= s["cpu_ns"]
