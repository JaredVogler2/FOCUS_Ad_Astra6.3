"""Independent accounting for the synthetic staggered release experiment.

Only the fixture models source arrival dates. Neither these expectations nor
the hidden population can enter the schedule, the validator or a live query.
"""

from collections import Counter
from datetime import date, timedelta

from focus.codec import canonical_bytes
from focus.data.scale_fixture import CUTOFF, SEED

_LEAD_DAYS = 30
_STATIONS = (700, 9901, 9902, 9903)
_DAY = date(2026, 10, 26)


def _day(index):
    weeks, remainder = divmod(index, 5)
    return _DAY + timedelta(days=7 * weeks + remainder)


def expected(aircraft, *, dated=False, demo=False, cs722=False):
    """Independent oracle for the default size and cut. O(aircraft), no job objects."""
    if type(aircraft) is not int or not 1 <= aircraft <= 999:
        raise ValueError("BENCHMARK_INVALID")
    if (demo or cs722) and (not dated or aircraft != 50):
        raise ValueError("BENCHMARK_INVALID")
    # The SQL demonstration deliberately uses 16 baseline and 10 possible repairs
    # at each station. The full-density source keeps 1,125 and 750 respectively.
    orders = 16 if demo else 1125
    cohorts = (3, 3, 2, 2) if demo else (188, 188, 187, 187)
    stations_in_flow = (700, 9901, 722, 9903) if cs722 else _STATIONS
    if cs722:
        # Independent of the generator. Under the sensitivity assumption, 80%
        # of repairs arise at positions 2 and 3, evenly over four work dates.
        daily = (1, 1, 4, 4) if demo else (75, 75, 300, 300)
        by_position = tuple((n,) * 4 for n in daily)
    else:
        by_position = (cohorts,) * 4
    lifetime_baseline = orders * len(stations_in_flow) * aircraft
    lifetime_rework = sum(map(sum, by_position)) * aircraft
    lines = []
    future = baseline = rework = 0
    for i in range(aircraft):
        first = -12 + 34 * i // (aircraft - 1) if aircraft > 1 else 0
        stations = []
        for position, station in enumerate(stations_in_flow):
            index = first + 4 * position
            day = _day(index)
            visible = orders if (day - _DAY).days <= _LEAD_DAYS else 0
            defects = sum(n for j, n in enumerate(by_position[position]) if index + j <= 0)
            future += visible if day > _DAY else 0
            baseline += visible
            rework += defects
            stations.append([station, day.isoformat(), visible, defects])
        lines.append({"line": 1201 + i, "stations": stations})
    return {
        "scope": "RELEASED_JOBS_ONLY",
        **({"etrac_dates": "complete"} if dated else {}),
        **({"cs722_position": 2, "assumed_rework_weights": [1, 1, 4, 4]} if cs722 else {}),
        "local_cut_date": _DAY.isoformat(),
        "assumed_baseline_lead_calendar_days": _LEAD_DAYS,
        **({"volume": "REDUCED_DEMO", "horizon_days": 90} if demo else {}),
        "lifetime_stress_jobs": lifetime_baseline + lifetime_rework,
        "visible_baseline": baseline,
        "visible_rework": rework,
        "visible_jobs": baseline + rework,
        "station_loaded": baseline + rework - future,
        "awaiting_station_load": future,
        "unreleased_baseline": lifetime_baseline - baseline,
        "unwritten_rework": lifetime_rework - rework,
        "lines": lines,
    }


def reconcile(snapshot, window):
    """Check every line/position in the sealed source against the release experiment."""
    if window.get("etrac_dates") == "complete":
        parts = snapshot.sections["parts"]
        if (
            parts.line_unresolved
            or not parts.shortages
            or any(item.ecd is None or item.used_on_job is None for item in parts.shortages)
        ):
            raise ValueError("RELEASE_ETRAC_MISMATCH")
    jobs = Counter()
    for job in snapshot.census.by_id.values():
        if type(job.is_rework) is not bool or job.status != "AVAILABLE":
            raise ValueError("RELEASE_CENSUS_MISMATCH")
        jobs[job.key.line, job.station, job.is_rework] += 1
    facts = snapshot.sections["cs_facts"].cs_facts
    for row in window["lines"]:
        line = row["line"]
        for code, day, baseline, defects in row["stations"]:
            pair = line, str(code)
            if baseline or defects:
                fact = facts.get(pair)
                if not fact or fact.status != "ADMITTED" or fact.cs_op_load != date.fromisoformat(day):
                    raise ValueError("RELEASE_STATION_MISMATCH")
            if jobs.pop((*pair, False), 0) != baseline or jobs.pop((*pair, True), 0) != defects:
                raise ValueError("RELEASE_CENSUS_MISMATCH")
    if jobs or snapshot.cutoff != CUTOFF:
        raise ValueError("RELEASE_CENSUS_MISMATCH")


def verify_source(fixture, *, dated=False, demo=False, cs722=False):
    """Verify the generator against the independent calendar before loading the replica."""
    if (fixture.spec.etrac_dates == "complete") != dated:
        raise ValueError("RELEASE_ETRAC_MISMATCH")
    if demo and (fixture.spec.seed != SEED or fixture.spec.horizon_days != 90):
        raise ValueError("RELEASE_CENSUS_MISMATCH")
    if cs722 and (
        fixture.spec.cs722_profile is not True
        or fixture.spec.rework_weights != (1, 1, 4, 4)
        or fixture.spec.seed != SEED
        or fixture.spec.horizon_days != (90 if demo else 120)
    ):
        raise ValueError("RELEASE_CENSUS_MISMATCH")
    window = expected(fixture.size, dated=dated, demo=demo, cs722=cs722)
    inventory = fixture.inventory_summary()
    for actual, want in zip(inventory["lines"], window["lines"], strict=True):
        groups = [
            [g["station"], g["load_date"], g["baseline_jobs"], g["rework_jobs"]]
            for g in actual["stations"]
        ]
        if actual["line"] != want["line"] or groups != want["stations"]:
            raise ValueError("RELEASE_CENSUS_MISMATCH")
    if (
        fixture.cutoff != CUTOFF
        or inventory["all_jobs"] != window["visible_jobs"]
        or inventory["open_jobs"] != window["visible_jobs"]
    ):
        raise ValueError("RELEASE_CENSUS_MISMATCH")
    return window


def validate_window(doc):
    from focus.simulation.released_fleet import SQL_WORKLOADS, expected_window

    counts = doc["fleet_counts"]
    suite = doc.get("suite")
    demo = suite == "pipeline" and doc["fleet"] in ("dated-demo_50", "dated-722-demo_50")
    cs722 = suite == "pipeline" and doc["fleet"] in ("dated-722-demo_50", "dated-722_50")
    if (demo or cs722) and doc.get("seed") != SEED:
        raise ValueError("BENCHMARK_INVALID")
    dated = (
        demo
        or cs722
        or suite in ("dated", "released")
        or (suite == "pipeline" and doc["fleet"] == f"dated_{counts['aircraft']}")
    )
    profile = "dated-demo" if demo else "dated" if dated else "staggered"
    if cs722:
        profile = "dated-722-demo" if demo else "dated-722"
    workload = doc["fleet"].removesuffix("_50")
    if suite == "pipeline" and workload in SQL_WORKLOADS:
        if counts["aircraft"] != 50 or doc.get("seed") != SEED:
            raise ValueError("BENCHMARK_INVALID")
        profile = workload
        window = expected_window(SQL_WORKLOADS[workload])
    elif suite == "released":
        if counts["aircraft"] != 50 or doc.get("seed") != SEED:
            raise ValueError("BENCHMARK_INVALID")
        profile = f"released_{counts['all_jobs']}"
        window = expected_window(counts["all_jobs"])
    else:
        window = expected(counts["aircraft"], dated=dated, demo=demo, cs722=cs722)
    if (
        canonical_bytes(window) != canonical_bytes(doc["release_window"])
        or counts["all_jobs"] != window["visible_jobs"]
        or counts["open_jobs"] != window["visible_jobs"]
        or doc["fleet"] != f"{profile}_{counts['aircraft']}"
    ):
        raise ValueError("BENCHMARK_INVALID")
    if doc.get("suite") == "pipeline":
        if any(
            canonical_bytes(sample["window"]["data_cut_utc"]) != canonical_bytes(CUTOFF)
            for sample in doc["samples"]
        ):
            raise ValueError("BENCHMARK_INVALID")
    elif canonical_bytes(doc["cutoff"]) != canonical_bytes(CUTOFF) or any(
        {item["line"] for item in p["deliveries"]} != {row["line"] for row in window["lines"]}
        for p in doc["purposes"].values()
    ):
        raise ValueError("BENCHMARK_INVALID")

    if dated and suite != "pipeline":
        verify_dated_plans(doc["purposes"], counts)


def verify_dated_plans(plans, counts):
    """A valid plan can leave work blocked. This specific trial must place every order."""
    forecast = plans["FORECAST"]
    objective = forecast["objective"]
    actual = plans["EXECUTABLE"]["objective"]["unplanned_open_jobs_by_reason"]
    if (
        actual.get("PART_RELEASE_UNKNOWN", 0)
        or forecast["disposition_counts"] != {"CONDITIONAL": counts["all_jobs"]}
        or objective["unplanned_open_jobs"] != 0
        or objective["unplanned_open_jobs_by_reason"]
        or objective["cost_known"] != counts["aircraft"]
        or forecast["completion_states"] != {"CONDITIONAL": counts["aircraft"]}
        or any(
            row["state"] != "CONDITIONAL"
            or row["finish_minute"] is None
            or row["penalty_cents"] is None
            or row["daily_rate_cents"] is None
            or row["first_unplaced"] is not None
            for row in forecast["deliveries"]
        )
    ):
        raise ValueError("DATED_FORECAST_INCOMPLETE")
