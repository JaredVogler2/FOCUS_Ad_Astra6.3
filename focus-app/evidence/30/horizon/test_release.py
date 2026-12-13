"""Offline cohort checks. Run python -m pytest evidence/30/horizon/test_release.py."""

from datetime import date
from fractions import Fraction
from importlib import import_module

import pytest

release = import_module("evidence.30.horizon.release")


@pytest.fixture(scope="module")
def report():
    return release.census()


def test_whole_fleet_and_load_days(report):
    assert report["local_cut"] == "2026-10-26T05:40:00-04:00"
    assert report["baseline_release_lead_days"] == 30
    assert report["carryover"] == {
        "jobs": 65069,
        "baseline": 40500,
        "rework": 24569,
        "station_pairs": 36,
        "line_count": 18,
    }
    assert report["cut_date_loads"] == {
        "jobs": 7878,
        "baseline": 6750,
        "rework": 1128,
        "station_pairs": 6,
        "line_count": 6,
    }
    released = report["horizons"]["full"]["included"]
    assert released["baseline"] + report["unreleased_baseline"] == 50 * 4500
    assert released["rework"] + report["unwritten_rework"] == 50 * 3000
    assert report["estimated_rates"] == 10
    assert report["forecast_late_aircraft"] == 33
    assert report["forecast_late_minutes"] == 264590
    assert report["forecast_penalty_cents"] == Fraction(3970534455469, 3168)


@pytest.mark.parametrize(
    "key, jobs, pairs, lines, partial, due, due_at, before, spill, minutes, cost",
    [
        ("7", 98822, 65, 25, 17, 3, 1, 0, 3, 261590, Fraction(3923047097269, 3168)),
        ("14", 131447, 94, 32, 17, 11, 2, 4, 7, 226970, Fraction(1142762181155, 1056)),
        ("21", 164072, 123, 39, 17, 18, 2, 12, 7, 179000, Fraction(1377138391193, 1584)),
        ("28", 196697, 152, 47, 13, 25, 1, 18, 9, 115660, Fraction(904263823027, 1584)),
        ("full", 214697, 168, 50, 0, 50, 0, 50, 0, 0, Fraction()),
    ],
)
def test_cohorts(report, key, jobs, pairs, lines, partial, due, due_at, before, spill, minutes, cost):
    row = report["horizons"][key]
    assert row["included"] == {
        "jobs": jobs,
        "baseline": jobs - 25697,
        "rework": 25697,
        "station_pairs": pairs,
        "line_count": lines,
    }
    assert row["excluded"] == {
        "jobs": 214697 - jobs,
        "baseline": 214697 - jobs,
        "rework": 0,
        "station_pairs": 168 - pairs,
        "line_count": 50 - lines + partial,
    }
    assert row["all_released_stations_included_lines"] == lines - partial
    assert row["partially_included_lines"] == partial
    assert row["wholly_excluded_lines"] == 50 - lines
    f = row["forecast"]
    assert f["due_by"] == due
    assert f["due_at_boundary"] == due_at
    assert f["priced_finish_before"] == before
    assert f["priced_finish_at"] == 0
    assert f["priced_finish_after"] == 50 - before
    assert f["due_by_finish_after"] == len(f["due_by_finish_after_lines"]) == spill
    assert f["late_minutes_after"] == minutes
    assert f["penalty_cents_after"] == cost
    assert cost <= f["whole_penalty_cents_for_later_finishes"] <= report["forecast_penalty_cents"]


def test_local_midnight_across_fall_back_and_straddling_penalties():
    day = date(2026, 11, 2)
    stop = release._minute(release._midnight(day))
    assert stop - release._minute(release._midnight(release.CUT.date())) == 7 * 1440 + 60
    groups = {(1, "700"): [date(2026, 11, 1), 1, 0], (1, "710"): [day, 2, 1]}
    # One cent per minute. Charge only the overlap of [due, finish) with [stop, infinity).
    terms = {
        1: (stop, stop + 1, Fraction(1440), Fraction(1)),
        2: (stop - 2, stop, Fraction(1440), Fraction(2)),
        3: (stop - 1, stop + 2, Fraction(1440), Fraction(3)),
        4: (stop + 1, stop + 3, Fraction(1440), Fraction(2)),
    }
    row = release._cohort(groups, {1: day}, terms, 7)
    assert row["last_local_date"] == "2026-11-01"
    assert row["end_local_exclusive"] == "2026-11-02T00:00:00-05:00"
    assert row["included"]["jobs"] == 1 and row["excluded"]["jobs"] == 3
    assert row["cs744_unload_before"] == 0
    f = row["forecast"]
    assert f["priced_finish_at"] == 1
    assert f["due_by"] == 3 and f["due_at_boundary"] == 1
    assert f["due_by_finish_after_lines"] == [1, 3]
    assert f["whole_penalty_cents_for_later_finishes"] == 6
    assert f["penalty_cents_after"] == f["late_minutes_after"] == 5


@pytest.mark.parametrize(
    "change, message",
    [
        ({"finish_minute": None}, "missing conditional finish"),
        ({"daily_rate_cents": None}, "invalid forecast amount"),
        ({"due_minute": 0}, "CS744 due mismatch"),
        ({"delay_minutes": -1}, "penalty mismatch"),
    ],
)
def test_reject_incomplete_or_altered_forecasts(change, message):
    doc = release.strict_loads(release.RECEIPT.read_bytes())
    row = doc["purposes"]["FORECAST"]["deliveries"][0]
    unload = {row["line"]: date.fromisoformat(row["cs744_unload"])}
    with pytest.raises(ValueError, match=message):
        release._terms([row | change], unload)
