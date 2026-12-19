"""The benchmark counts released baseline plus written rework on all 50 lines."""

from copy import deepcopy

import pytest

from focus.data.fullscale_fixture import build_fleet
from focus.simulation import release_window
from focus.simulation.released_fleet import TARGETS, check_inventory, expected_window, fleet_spec


@pytest.mark.parametrize(
    ("target", "baseline", "rework", "future"),
    [
        (120_000, 110_807, 9_193, 83_097),
        (135_000, 124_706, 10_294, 93_523),
        (150_000, 138_398, 11_602, 103_792),
        (200_000, 184_727, 15_273, 138_537),
    ],
)
def test_all_released_rows_match_independent_window(target, baseline, rework, future):
    spec = fleet_spec(target)
    assert spec.aircraft == 50 and spec.cs722_profile is True
    assert spec.etrac_dates == "complete" and spec.rework_weights == (1, 1, 4, 4)
    window = expected_window(target)
    assert window["visible_jobs"] == baseline + rework == target
    assert window["awaiting_station_load"] == future
    assert window["station_loaded"] == target - future
    assert window["lifetime_stress_jobs"] == spec.jobs_per_line * 50
    assert window["unreleased_baseline"] + baseline == spec.baseline_tasks * 50
    assert window["unwritten_rework"] + rework == spec.rework_tasks * 50
    inventory = build_fleet(spec).inventory_summary()
    assert (inventory["baseline_jobs"], inventory["rework_jobs"]) == (baseline, rework)
    assert inventory["all_jobs"] == inventory["open_jobs"] == target
    check_inventory(target, inventory)


def test_profiles_are_isolated_from_historical_windows():
    assert TARGETS == (120_000, 135_000, 150_000, 200_000)
    window = expected_window(135_000)
    window["lines"][0]["stations"].clear()
    assert len(expected_window(135_000)["lines"][0]["stations"]) == 4
    assert release_window.expected(50, dated=True, cs722=True)["visible_jobs"] == 204_675


@pytest.mark.parametrize("target", [True, 135_000.0, "135000", 50, 204_675, None])
def test_only_exact_released_targets(target):
    for build in (fleet_spec, expected_window):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            build(target)


def test_incomplete_or_mistyped_inventories_do_not_qualify():
    source = build_fleet(fleet_spec(135_000)).inventory_summary()
    for change in (
        lambda data: data.update(visible_aircraft=50.0),
        lambda data: data.update(open_jobs=134_999),
        lambda data: data["lines"].pop(),
        lambda data: data["lines"][0].update(line=1202),
        lambda data: data["lines"][0].update(baseline_jobs=0),
        lambda data: data["lines"][-1]["stations"].pop(),
        lambda data: data["lines"][-1]["stations"][-1].update(open_jobs=False),
        lambda data: data["lines"][0]["stations"][2].update(station=9902),
        lambda data: data["lines"][0]["stations"][2].update(load_date="2026-10-27"),
        lambda data: data["lines"][0]["stations"][2].update(rework_jobs=0),
    ):
        inventory = deepcopy(source)
        change(inventory)
        with pytest.raises(ValueError, match="RELEASE_CENSUS_MISMATCH"):
            check_inventory(135_000, inventory)
