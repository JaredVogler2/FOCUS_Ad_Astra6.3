"""Keep full coverage distinct from a stable matched performance control."""

from importlib import import_module
from itertools import product

import pytest

from focus.codec import strict_loads
from focus.simulation.benchmark_receipts import PURPOSES, read_receipt
from focus.simulation.released_fleet import expected_window

audit = import_module("evidence.30.scale_recheck.audit")
ROOT = audit.HERE
SUMMARY = strict_loads((ROOT / "summary.json").read_bytes())
SIZES = (51, 100, 150, 300)
ARMS = ("python", "python-solver", "native", "native-solver")


def test_actual_receipt_digests_and_every_delivery():
    assert SUMMARY == audit.summarize()


@pytest.mark.parametrize("size,arm", tuple(product(SIZES, ARMS)))
def test_template_reaches_both_final_checks_with_explicit_holds_and_coverage(size, arm):
    key = f"template/{size}/{arm}.json"
    doc = read_receipt(ROOT / key)
    assert doc["suite"] == "template" and doc["commit"].startswith("9f28503")
    assert doc["config"]["solver"] == ("on" if arm.endswith("-solver") else "off")
    assert doc["engine"]["used"] == arm.split("-")[0]
    assert doc["aircraft"] == size and doc["all_jobs"] == size * 14
    assert doc["hardware"]["vcpu"] == 4 and doc["hardware"]["ram_gb"] == 16
    assert doc["hardware"]["packages"]["ortools"] == "9.15.6755"
    for purpose in PURPOSES:
        p = doc["purposes"][purpose]
        assert all(p["checks"][f"V{i}"] > 0 for i in range(1, 10))
        reasons = p["objective"]["unplanned_open_jobs_by_reason"]
        assert reasons["STATUS_ON_HOLD"] == reasons["STANDARD_MISSING"] == 14
        assert p["stop_reason"] == "DEADLINE" and not p["repeatable"]
        assert p["solver"]["status"] == ("TIMEOUT" if arm.endswith("-solver") else "DISABLED")


def test_observed_decision_differences_are_preserved():
    distinct = {}
    for n in SIZES:
        arms = [SUMMARY[f"template/{n}/{a}.json"]["purposes"] for a in ARMS]
        distinct[n] = tuple(len({arm[p]["decision_digest"] for arm in arms}) for p in PURPOSES)
    assert distinct == {51: (1, 2), 100: (1, 1), 150: (3, 1), 300: (1, 2)}


@pytest.mark.parametrize(
    "jobs,scheduled,parts,predecessor,late,minutes,cents",
    [
        (120000, 39131, 17525, 63344, 32, 235210, "1792815680155/1584"),
        (150000, 46402, 21958, 81640, 29, 208940, "3160308659477/3168"),
    ],
)
def test_released_work(jobs, scheduled, parts, predecessor, late, minutes, cents):
    key = f"released/{jobs}.json"
    doc = read_receipt(ROOT / key)
    assert doc["suite"] == "released" and doc["commit"].startswith("258fffd")
    assert doc["release_window"] == expected_window(jobs)
    assert doc["fleet_counts"]["all_jobs"] == jobs and doc["aircraft"] == 50
    for p in doc["purposes"].values():
        assert p["moves"] == p["accepted_moves"] == 0 and p["stop_reason"] == "DEADLINE"
        assert not p["repeatable"] and "FIRST_PASS_OVER_BUDGET" in p["warnings"]
    executable = doc["purposes"]["EXECUTABLE"]
    assert executable["disposition_counts"] == {"SCHEDULED": scheduled, "BLOCKED": jobs - scheduled}
    assert executable["objective"]["unplanned_open_jobs_by_reason"] == {
        "PART_NOT_RECEIVED": parts,
        "PREDECESSOR_NOT_EXECUTABLE": predecessor,
    }
    assert executable["completion_states"] == {"UNKNOWN": 40, "KNOWN": 10}
    forecast = SUMMARY[key]["purposes"]["FORECAST"]
    assert forecast["disposition_counts"] == {"CONDITIONAL": jobs}
    assert forecast["unknown_finishes"] == 0 and forecast["late"] == late
    assert forecast["late_minutes"] == minutes and forecast["known_penalty_cents"] == cents


@pytest.mark.parametrize("field", ["due_minute", "delay_minutes", "penalty_cents"])
def test_recheck_rejects_a_changed_price_or_local_midnight(field):
    doc = read_receipt(ROOT / "released/120000.json")
    f = doc["purposes"]["FORECAST"]
    f["deliveries"][0][field] = 1
    with pytest.raises(ValueError, match="Scale evidence mismatch"):
        audit.economics(f, 50)
