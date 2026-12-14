"""Audit the archived file reference without SQL, scheduler runs or timing targets."""

import re
from hashlib import sha256
from pathlib import Path

import pytest

from focus.codec import content_sha256, strict_loads
from focus.validation.plan import REQUIRED_CHECKS

HERE = Path(__file__).parent
PURPOSES = ("EXECUTABLE", "FORECAST")
HASH = re.compile("[0-9a-f]{64}")
FACTS_SHA = {
    "EXECUTABLE": "761532e0807a7704edf94e62bf04ee426d4475e909dace4d4b64336d3498c8ff",
    "FORECAST": "b1b96bd6d52fcb4e2e71dd5080c314aa4ca630f1557b703f28b514993dd65f2a",
}


def reference():
    return strict_loads((HERE / "reference.json").read_bytes())


def test_double_file_provenance():
    doc = reference()
    for name, source in (
        ("driver_sha", HERE / "reference.py"),
        ("sample_sha", HERE.parent / "collection_next/compare.py"),
        ("verifier_sha", HERE.parent / "horizon/parallel.py"),
    ):
        assert sha256(source.read_bytes()).hexdigest() == doc[name]
    assert doc["synthetic"] is True
    assert doc["published"] is doc["setup_timed"] is doc["solver"] is False
    assert doc["max_moves"] == doc["max_repairs"] == 0
    assert doc["pythonhashseed"] == "42" and doc["collector"] == [700, 10, 10]
    assert re.fullmatch("[0-9a-f]{40}", doc["commit"])
    assert HASH.fullmatch(doc["source_sha"])
    assert HASH.fullmatch(doc["hardware"]["packages_sha"])
    assert doc["hardware"]["python"].startswith("3.12.")
    assert re.fullmatch("SNP-[0-9a-f]{64}", doc["snapshot"])
    assert re.fullmatch("POL-[0-9a-f]{64}", doc["policy"])
    assert doc["cut"] == "2026-10-26T09:40:00Z"
    assert set(doc["results"]) == set(PURPOSES)


def test_double_file_released_inventory():
    doc = reference()
    assert doc["spec"] == {
        "aircraft": 50,
        "seed": 2601027,
        "mode": "owner",
        "baseline_tasks": 512,
        "rework_tasks": 320,
        "horizon_days": 90,
        "staffing": "demand",
        "first_line": 1201,
        "open_rework_percent": 30,
        "late_part_percent": 20,
        "utilization": {"num": 9, "den": 10},
        "team_count": None,
        "release_lead_days": 30,
        "etrac_dates": "complete",
        "cs722_profile": True,
        "rework_weights": [1, 1, 4, 4],
    }
    assert doc["fleet"] == {
        "aircraft": 50,
        "open_jobs": 23176,
        "all_jobs": 23176,
        "phases": 50542,
        "edges": 90009,
        "people": 936,
        "virtual_people": 90,
    }


@pytest.mark.parametrize("purpose", PURPOSES)
def test_double_file_plan(purpose):
    doc = reference()
    row = doc["results"][purpose]
    facts, engine = row["facts"], row["engine"]
    assert content_sha256(facts) == FACTS_SHA[purpose]
    assert engine["available"] is True
    assert engine["requested"] == engine["used"] == "native"
    assert engine["fallbacks"] == 0 and engine["calls"]["rust"] > 0 and engine["protocol"] == 3
    assert facts["violations"] == facts["required_skips"] == 0
    assert len(facts["retained"]) == 2
    assert all(len(pair) == 2 and all(HASH.fullmatch(h) for h in pair) for pair in facts["retained"])
    assert all(HASH.fullmatch(facts[k]) for k in ("candidate_sha", "proof_sha", "decision_digest"))
    checks = facts["checks"]
    assert set(checks) == set(REQUIRED_CHECKS)
    assert checks["E_COMMITMENT"] == 0  # First cut with no earlier accepted assignments.
    assert all(n > 0 for k, n in checks.items() if k != "E_COMMITMENT")
    assert checks["E_INVENTORY"] == facts["dispositions"] == doc["fleet"]["all_jobs"] == 23176
    assert checks["E_ECONOMICS"] == doc["fleet"]["aircraft"] == 50
    assert checks["V2"] == doc["fleet"]["edges"]
    assert checks["V1"] == checks["E_CAPABILITY"] == facts["assignments"]
    assert checks["V6"] == facts["duties"]
    if purpose == "FORECAST":
        assert facts["unpriced"] == 0 and facts["known_cents"] == {"num": 36410193187, "den": 48}
    else:
        assert facts["unpriced"] == 40
    assert row["threshold"] == 700
    assert 0 < row["peak_rss_kib"] * 1024 <= doc["limit"]
    assert row["elapsed_ns"] > 0 and 0 < row["cleanup_cpu_ns"] <= row["cpu_ns"]
    for field in ("collection_cpu_ns", "collections", "collected"):
        assert len(row[field]) == 3 and all(n >= 0 for n in row[field])
    assert row["collections"][-1] >= 1
    assert 0 < sum(row["collection_cpu_ns"]) <= row["cpu_ns"]
