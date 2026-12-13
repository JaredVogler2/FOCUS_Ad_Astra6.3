"""Independent accounting for the synthetic staggered release experiment.

Only the fixture models source arrival dates. Neither these expectations nor
the hidden population can enter the schedule, the validator or a live query.
"""

from collections import Counter
from datetime import date, timedelta

from focus.codec import canonical_bytes
from focus.data.scale_fixture import CUTOFF

_LEAD_DAYS = 30
_STATIONS = (700, 9901, 9902, 9903)
_DAY = date(2026, 10, 26)


def _day(index):
    weeks, remainder = divmod(index, 5)
    return _DAY + timedelta(days=7 * weeks + remainder)


def expected(aircraft):
    """Independent oracle for the default size and cut. O(aircraft), no job objects."""
    if type(aircraft) is not int or not 1 <= aircraft <= 999:
        raise ValueError("BENCHMARK_INVALID")
    lines = []
    future = baseline = rework = 0
    for i in range(aircraft):
        first = -12 + 34 * i // (aircraft - 1) if aircraft > 1 else 0
        stations = []
        for position, station in enumerate(_STATIONS):
            index = first + 4 * position
            day = _day(index)
            # 4,500 baseline tasks evenly split. Synthetic defects are written
            # over the four working dates of each position, 750 per position.
            visible = 1125 if (day - _DAY).days <= _LEAD_DAYS else 0
            defects = sum(n for j, n in enumerate((188, 188, 187, 187)) if index + j <= 0)
            future += visible if day > _DAY else 0
            baseline += visible
            rework += defects
            stations.append([station, day.isoformat(), visible, defects])
        lines.append({"line": 1201 + i, "stations": stations})
    return {
        "scope": "RELEASED_JOBS_ONLY",
        "local_cut_date": _DAY.isoformat(),
        "assumed_baseline_lead_calendar_days": _LEAD_DAYS,
        "lifetime_stress_jobs": 7500 * aircraft,
        "visible_baseline": baseline,
        "visible_rework": rework,
        "visible_jobs": baseline + rework,
        "station_loaded": baseline + rework - future,
        "awaiting_station_load": future,
        "unreleased_baseline": 4500 * aircraft - baseline,
        "unwritten_rework": 3000 * aircraft - rework,
        "lines": lines,
    }


def reconcile(snapshot, window):
    """Check every line/position in the sealed source against the release experiment."""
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


def verify_source(fixture):
    """Verify the generator against the independent calendar before loading the replica."""
    window = expected(fixture.size)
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
    counts = doc["fleet_counts"]
    window = expected(counts["aircraft"])
    if (
        canonical_bytes(window) != canonical_bytes(doc["release_window"])
        or counts["all_jobs"] != window["visible_jobs"]
        or counts["open_jobs"] != window["visible_jobs"]
        or doc["fleet"] != f"staggered_{counts['aircraft']}"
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
