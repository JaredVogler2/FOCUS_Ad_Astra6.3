"""A source arrival and a station start are independent events."""

from copy import deepcopy

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data.scale_fixture import CUTOFF
from focus.simulation import benchmark, release_window
from focus.simulation.benchmark_receipts import validate_receipt


def test_upper_inventory_is_separate_from_loaded_and_visible():
    report = release_window.expected(50)
    assert report["visible_baseline"] == 189_000
    assert report["visible_rework"] == 25_697
    assert report["station_loaded"] == 72_947
    assert report["awaiting_station_load"] == 141_750
    assert report["visible_jobs"] == report["station_loaded"] + report["awaiting_station_load"]
    assert (
        report["visible_jobs"] + report["unreleased_baseline"] + report["unwritten_rework"] == 375_000
    )
    assert report["lines"][-1]["stations"][0] == [700, "2026-11-25", 1125, 0]
    assert report["lines"][-1]["stations"][1][2:] == [0, 0]
    assert report["lines"][0]["stations"][-1] == [9903, "2026-10-26", 1125, 188]


def test_release_coverage_cannot_pass_for_different_cuts_or_stress_volume():
    doc = {
        "fleet": "staggered_1",
        "cutoff": CUTOFF,
        "fleet_counts": {"aircraft": 1, "all_jobs": 4688, "open_jobs": 4688},
        "release_window": release_window.expected(1),
        "purposes": {"EXECUTABLE": {"deliveries": [{"line": 1201}]}},
    }
    release_window.validate_window(strict_loads(canonical_bytes(doc)))
    for key, value in (
        ("cutoff", "2026-10-27T09:40:00Z"),
        ("fleet", "production_1"),
        ("fleet_counts", {"aircraft": 1, "all_jobs": 7500, "open_jobs": 5400}),
        ("release_window", dict(doc["release_window"], visible_jobs=7500)),
        ("purposes", {"EXECUTABLE": {"deliveries": [{"line": 1202}]}}),
    ):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            release_window.validate_window(doc | {key: value})


def test_staggered_cannot_be_used_as_a_label_for_template_or_stress(small_measurement):
    doc = deepcopy(small_measurement)
    doc["release_window"] = release_window.expected(5)
    for suite in ("staggered", "production", "template"):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(doc | {"suite": suite})


def test_smaller_inventory_cannot_pass_source_reconciliation(monkeypatch, tmp_path):
    from focus.data import fullscale_fixture as fleet

    def reduced(n, seed):
        return fleet.build_fleet(
            fleet.FleetSpec(
                aircraft=n,
                seed=seed,
                baseline_tasks=32,
                rework_tasks=16,
                release_lead_days=30,
            )
        )

    monkeypatch.setattr(fleet, "build_staggered_fixture", reduced)
    with pytest.raises(ValueError, match="PRODUCTION_REPLAY_MISMATCH"):
        benchmark.load_production_cut(tmp_path, 2, 2601027, timings={}, staggered=True)
