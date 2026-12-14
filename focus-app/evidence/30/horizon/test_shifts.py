"""Offline checks of the six-cut CS722 study. No SQL Server or optimizer required."""

import json
from collections import Counter
from datetime import datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.simulation.release_window import _day

study = import_module("evidence.30.horizon.shifts")
RAW = Path(__file__).with_name("shifts.json").read_bytes()
DATA = json.loads(RAW)
CUTS = DATA["shifts"]


def test_six_cuts_and_frozen_work():
    assert sha256(RAW).hexdigest() == "3857b6cfc80cd27a2c8b2ffa26e5cd127bf6fe397feab9170a6bfc529ad20849"
    assert DATA["synthetic"] and len(CUTS) == 6
    assert sum(c["bound_goals"] for c in CUTS) == 186
    assert sum((Counter(c["unit_results"]) for c in CUTS), Counter()) == {
        "EARNED": 276,
        "MISSED": 169,
        "DONE_BEFORE_SHIFT": 52,
    }
    for i, c in enumerate(CUTS):
        assert c["active_aircraft"] == 50 and c["bound_goals"] == c["team_shifts"] == 31
        assert set(c["plans"]) == {"EXECUTABLE", "FORECAST"}
        for p in c["plans"].values():
            assert not p["violations"] and not p["required_skips"]
            assert p["mode"] == ("FULL_SOLVE" if i % 3 == 0 else "REPAIR")
            jobs = p["dispositions"]
            assert sum(jobs.values()) == c["census_jobs"] == c["source_jobs"]
            assert c["source_open"] == c["census_jobs"] - jobs.get("VERIFIED_COMPLETE", 0)
        forecast = c["plans"]["FORECAST"]["dispositions"]
        assert sum(c["forecast_unplaced"].values()) == c["source_open"] - forecast["CONDITIONAL"]
    commitments = sum((Counter(c["plans"]["EXECUTABLE"]["commitments"]) for c in CUTS), Counter())
    assert commitments["KEPT"] == 209 and commitments["MOVED"] == 1 and commitments["CREW_CHANGED"] == 3


def test_independent_order_arrivals():
    spec = FleetSpec(
        aircraft=50,
        seed=2601027,
        baseline_tasks=16,
        rework_tasks=10,
        release_lead_days=30,
        horizon_days=70,
        cs722_profile=True,
        rework_weights=(1, 1, 4, 4),
        etrac_dates="complete",
    )
    before = Counter()
    for c in CUTS:
        source = build_fleet(spec, cutoff=datetime.fromisoformat(c["cutoff"]))
        now = Counter()
        for row in source.iter_rows("master_task_list"):
            if row["IS_REWORK"]:
                now[row["CURRENT_CONTROL_STATION"]] += 1
        assert [now[k] - before[k] for k in study.STATIONS] == c["new_by_position"]["released_rework"]
        before = now
    assert [c["released_baseline"] for c in CUTS] == [672, 0, 0, 20, 0, 0]
    assert [c["new_by_position"]["new_floor_rework"] for c in CUTS] == [
        [0, 0, 0, 0],
        [0, 0, 1, 0],
        [0, 0, 0, 0],
        [1, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ]


def test_pricing_on_the_same_lines():
    previous = None
    rates = study._prices(DATA["seed"], study.LINES)
    for i, c in enumerate(CUTS):
        known = {}
        for k, finish in enumerate(c["finish_minutes_utc"]):
            if finish is not None:
                deadline = study._midnight(_day(3 + 34 * k // 49) + timedelta(days=3))
                known[1201 + k] = (finish, rates[1201 + k][-1] * max(0, finish - deadline) / 1440)
        proof = c["plans"]["FORECAST"]
        assert proof["known_finish"] == proof["known_late_cost"] == len(known)
        assert len(known) == (50, 31, 50, 32, 46, 35)[i]
        if len(known) == 50:
            assert Fraction(c["forecast_cents"]) == sum(v for _, v in known.values())
        else:
            assert c["forecast_cents"] is None
        if previous is not None:
            assert study.compare(previous, known) == c["vs_previous"]
        previous = known
    vectors = zip(*(c["finish_minutes_utc"] for c in CUTS), strict=True)
    assert sum(None not in v for v in vectors) == 28
    day_two = CUTS[3]["vs_previous"]
    assert day_two["max_slip_minutes"] == 30265 and day_two["comparable"] == 32
    assert day_two["later"] == CUTS[3]["later_with_new_baseline"] == 4
    assert Fraction(day_two["current_cents"]) - Fraction(day_two["prior_cents"]) == Fraction(
        673304425, 99
    )


def test_unknowns_never_price_as_zero():
    disjoint = study.compare({1: (60, 42)}, {2: (60, 0)})
    assert disjoint["prior_cents"] is disjoint["current_cents"] is None
    prior = {1: (50, 42), 2: (80, 0), 3: (120, 100)}
    result = study.compare(prior, {2: (60, 0), 3: (120, 100), 4: (180, 20)})
    assert result["earlier"] == result["lost_finish"] == result["gained_finish"] == 1
    assert result["max_advance_minutes"] == 20
    assert result["prior_cents"] == result["current_cents"] == "100"
