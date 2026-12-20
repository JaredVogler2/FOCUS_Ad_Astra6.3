"""Fixed, synthetic 50-aircraft cuts for comparing schedulers at released job volumes.

The rework mix and station dates are assumptions. The counts below belong to
the initial cut only. Never use them to select or filter production work.
"""

from datetime import date, timedelta

from focus.data.fullscale_fixture import FleetSpec
from focus.simulation import release_window

# Lifetime baseline and possible repairs per aircraft in physical station order.
# Pin the allocations so the check is independent of WorkloadProfile rounding.
_POSITIONS = {
    120_000: ((660, 660, 659, 659), (176, 176, 703, 703)),
    135_000: ((743, 742, 742, 742), (197, 197, 787, 787)),
    150_000: ((824, 824, 824, 823), (222, 222, 887, 887)),
    200_000: ((1100, 1100, 1099, 1099), (292, 292, 1170, 1170)),
}
TARGETS = tuple(_POSITIONS)
SQL_WORKLOADS = {f"released-{target}": target for target in TARGETS}


def _positions(target):
    if type(target) is not int or target not in _POSITIONS:
        raise ValueError("BENCHMARK_INVALID")
    return _POSITIONS[target]


def fleet_spec(target: int) -> FleetSpec:
    """Configure the existing generator without truncating a larger fleet."""
    orders, repairs = _positions(target)
    return FleetSpec(
        aircraft=50,
        baseline_tasks=sum(orders),
        rework_tasks=sum(repairs),
        release_lead_days=30,
        etrac_dates="complete",
        cs722_profile=True,
        rework_weights=(1, 1, 4, 4),
    )


def expected_window(target: int) -> dict:
    """Reuse the independent CS722 calendar and replace all volume-dependent counts."""
    orders, repairs = _positions(target)
    window = release_window.expected(50, dated=True, cs722=True)
    cut = date.fromisoformat(window["local_cut_date"])
    lead = timedelta(days=window["assumed_baseline_lead_calendar_days"])
    baseline = rework = future = 0
    for line in window["lines"]:
        for position, station in enumerate(line["stations"]):
            load = date.fromisoformat(station[1])
            visible = orders[position] if load <= cut + lead else 0
            # Four working days receive round-robin repairs. The earliest days
            # receive one extra whenever the position total is not divisible by four.
            elapsed = min(4, sum((load.weekday() + i) % 7 < 5 for i in range((cut - load).days + 1)))
            daily, extra = divmod(repairs[position], 4)
            written = daily * elapsed + min(elapsed, extra)
            station[2:] = [visible, written]
            baseline += visible
            rework += written
            if load > cut:
                future += visible
    if baseline + rework != target:
        raise ValueError("RELEASE_CENSUS_MISMATCH")
    window.update(
        lifetime_stress_jobs=50 * (sum(orders) + sum(repairs)),
        visible_baseline=baseline,
        visible_rework=rework,
        visible_jobs=target,
        station_loaded=target - future,
        awaiting_station_load=future,
        unreleased_baseline=50 * sum(orders) - baseline,
        unwritten_rework=50 * sum(repairs) - rework,
    )
    return window


def _check_counts(row, baseline, rework, **identity):
    expected = dict(
        identity,
        baseline_jobs=baseline,
        rework_jobs=rework,
        open_jobs=baseline + rework,
        all_jobs=baseline + rework,
    )
    if type(row) is not dict or any(
        type(row.get(key)) is not type(value) or row[key] != value for key, value in expected.items()
    ):
        raise ValueError("RELEASE_CENSUS_MISMATCH")


def _pairs(actual, expected):
    if type(actual) is not list or len(actual) != len(expected):
        raise ValueError("RELEASE_CENSUS_MISMATCH")
    return zip(actual, expected, strict=True)


def check_inventory(target: int, inventory: dict) -> None:
    """Verify every aggregate in FleetSources.inventory_summary, even empty positions."""
    window = expected_window(target)
    _check_counts(inventory, window["visible_baseline"], window["visible_rework"], visible_aircraft=50)
    for line, expected in _pairs(inventory.get("lines"), window["lines"]):
        stations = expected["stations"]
        _check_counts(
            line, sum(s[2] for s in stations), sum(s[3] for s in stations), line=expected["line"]
        )
        for row, (code, day, baseline, rework) in _pairs(line.get("stations"), stations):
            _check_counts(row, baseline, rework, station=code, load_date=day)
