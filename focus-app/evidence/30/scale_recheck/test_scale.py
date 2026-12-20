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
        (200000, 58688, 29407, 111905, 30, 256545, "1290793123435/1056"),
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


@pytest.mark.parametrize(
    "size,scheduled,forecast_blocked,unknown,minutes,cents",
    [(1, 974, 0, 1, 9935, "70413468025/1584"), (5, 9055, 3055, 4, 36545, "16280501669/96")],
)
def test_production_pair_preserves_pricing_gaps_and_deadlines(
    size, scheduled, forecast_blocked, unknown, minutes, cents
):
    pair = []
    for engine in ("python", "native"):
        key = f"production/{size}/{engine}.json"
        raw = read_receipt(ROOT / key)
        assert raw["suite"] == "production" and raw["commit"].startswith("9f28503")
        assert raw["hardware"]["vcpu"] == 4 and raw["hardware"]["ram_gb"] == 16
        assert raw["engine"]["used"] == raw["engine"]["requested"] == engine
        assert raw["config"]["solver"] == "off" and raw["peak_rss_mb"]["scheduler"] < 8192
        assert raw["fleet_counts"]["all_jobs"] == size * 7500
        opened = size * 5400
        assert raw["fleet_counts"]["open_jobs"] == opened
        p = SUMMARY[key]["purposes"]
        for plan in p.values():
            assert not plan["repeatable"] and plan["stop_reason"] == "DEADLINE"
            assert plan["disposition_counts"]["VERIFIED_COMPLETE"] == size * 2100
        e, f = p["EXECUTABLE"], p["FORECAST"]
        assert e["unknown_finishes"] == unknown and e["disposition_counts"]["SCHEDULED"] == scheduled
        assert e["disposition_counts"]["BLOCKED"] == opened - scheduled
        assert f["unknown_finishes"] == int(bool(forecast_blocked))
        assert f["disposition_counts"]["CONDITIONAL"] == opened - forecast_blocked
        assert f["disposition_counts"].get("BLOCKED", 0) == forecast_blocked
        assert f["late_minutes"] == minutes and f["known_penalty_cents"] == cents
        if forecast_blocked:
            forecast = raw["purposes"]["FORECAST"]["objective"]
            assert forecast["aircraft_without_finish"] == [1201]
            assert forecast["unplanned_open_jobs_by_reason"] == {
                "PART_RELEASE_UNKNOWN": 1,
                "PREDECESSOR_NOT_SCHEDULABLE": 3054,
            }
        pair.append(tuple(p[name]["decision_digest"] for name in PURPOSES))
    assert pair[0] == pair[1]


@pytest.mark.parametrize("engine", ["python", "native"])
@pytest.mark.parametrize(
    "size, scheduled, conditional, missing, undated, dependents, minutes, cents",
    [
        (10, 18136, 50876, 8, 2, 3122, 61480, "447007797161/1584"),
        (25, 45106, 127461, 20, 6, 7533, 161475, "2406541237381/3168"),
    ],
)
def test_production_preserves_undated_roots(
    engine, size, scheduled, conditional, missing, undated, dependents, minutes, cents
):
    key = f"production/{size}/{engine}.json"
    doc = read_receipt(ROOT / key)
    assert doc["commit"].startswith("9f28503") and doc["suite"] == "production"
    assert doc["fleet_counts"]["open_jobs"] == 5400 * size
    assert doc["fleet_counts"]["all_jobs"] == 7500 * size
    for plan in doc["purposes"].values():
        assert not plan["repeatable"] and plan["stop_reason"] == "DEADLINE" and plan["moves"] == 0
        assert plan["disposition_counts"]["VERIFIED_COMPLETE"] == 2100 * size
    e = SUMMARY[key]["purposes"]["EXECUTABLE"]
    assert e["disposition_counts"]["SCHEDULED"] == scheduled and e["unknown_finishes"] == missing
    f = SUMMARY[key]["purposes"]["FORECAST"]
    assert f["disposition_counts"]["CONDITIONAL"] == conditional and f["unknown_finishes"] == size // 5
    assert f["late_minutes"] == minutes and f["known_penalty_cents"] == cents
    forecast = doc["purposes"]["FORECAST"]["objective"]
    assert forecast["aircraft_without_finish"] == list(range(1201, 1201 + size, 5))
    assert forecast["unplanned_open_jobs_by_reason"] == {
        "PART_RELEASE_UNKNOWN": undated,
        "PREDECESSOR_NOT_SCHEDULABLE": dependents,
    }

    ref = read_receipt(ROOT / f"production/{size}/python.json")
    assert doc["snapshot_id"] == ref["snapshot_id"]
    assert doc["engine"]["used"] == doc["engine"]["requested"] == engine
    assert doc["peak_rss_mb"]["scheduler"] < 8192
    for label in PURPOSES:
        for field in (
            "decision_digest",
            "checks",
            "coverage",
            "deliveries",
            "objective",
            "disposition_counts",
        ):
            assert doc["purposes"][label][field] == ref["purposes"][label][field]
