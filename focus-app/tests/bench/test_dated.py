"""Guard complete-delivery claims independently of the older missing-date trial."""

from copy import deepcopy
from pathlib import Path

import pytest

from focus.simulation import release_window
from focus.simulation.benchmark_receipts import compare, read_receipt, validate_receipt

ARCHIVE = Path(__file__).resolve().parents[2] / "evidence/30"


def test_dated_reference_rejects_partial_or_relabelled_results():
    reference = read_receipt(ARCHIVE / "dated/1/python.json")
    old = read_receipt(ARCHIVE / "staggered/1/python.json")
    assert compare(reference, old)["code"] == "CONFIG_MISMATCH"
    assert reference["release_window"] == release_window.expected(1, dated=True)
    assert reference["purposes"]["FORECAST"]["disposition_counts"] == {"CONDITIONAL": 4688}
    for key in ("suite", "fleet", "release_window"):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(reference | {key: old[key]})
    for field in ("finish_minute", "daily_rate_cents", "penalty_cents"):
        bad = deepcopy(reference)
        bad["purposes"]["FORECAST"]["deliveries"][0][field] = None
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(bad)
    for counts in ({"CONDITIONAL": 4687, "BLOCKED": 1}, {"SCHEDULED": 4688}):
        bad = deepcopy(reference)
        bad["purposes"]["FORECAST"]["disposition_counts"] = counts
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(bad)


def test_unknown_dates_are_ineligible_for_complete_delivery_benchmark():
    historical = read_receipt(ARCHIVE / "staggered/50/native.json")
    with pytest.raises(ValueError, match="DATED_FORECAST_INCOMPLETE"):
        release_window.verify_dated_plans(historical["purposes"], historical["fleet_counts"])


def test_same_sized_cut_does_not_satisfy_other_date_profile():
    from focus.data.fullscale_fixture import build_staggered_fixture

    for dated in (True, False):
        fleet = build_staggered_fixture(1, etrac_dates="complete" if dated else None)
        assert release_window.verify_source(fleet, dated=dated) == release_window.expected(
            1, dated=dated
        )
        with pytest.raises(ValueError, match="RELEASE_ETRAC_MISMATCH"):
            release_window.verify_source(fleet, dated=not dated)
