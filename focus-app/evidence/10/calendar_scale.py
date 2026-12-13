"""Isolate the shared shift cache and calendar lookups on a synthetic year of variable work."""

from datetime import date, timedelta
from random import Random
from resource import RUSAGE_SELF, getrusage
from time import perf_counter_ns

from focus.calendar import CalendarService, ShiftPolicy, admit_line_calendars, shifts_between
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.policy import load_policy_set


def measure():
    policy = load_policy_set(load_settings({})).planning
    shifts = ShiftPolicy.from_policy(policy)
    start = date(2026, 1, 1)
    lines = range(1301, 1351)
    statuses = {}
    rng = Random(11490)
    for line in lines:
        for d in range(365):
            statuses[line, start + timedelta(days=d)] = rng.choice(
                ["WORKING"] * 7 + ["NONWORKING", "WEEKEND", "UNKNOWN"]
            )
    rows = [
        {
            "LINE_NUMBER": line,
            "CALENDAR_DATE": day.isoformat(),
            "DAY_STATUS": value,
            "LOAD_ID": 9100 + line,
            "IS_ACTIVE": True,
        }
        for (line, day), value in statuses.items()
    ]
    start_time = perf_counter_ns()
    calendars = admit_line_calendars(rows, policy, lines)
    service = CalendarService(calendars, shifts, "DEMO")
    indexed = perf_counter_ns()
    horizon = shifts_between(start, date(2026, 12, 31), shifts, "DEMO")
    admitted = {line: service.line_shifts(line, 0) for line in lines}
    ready = perf_counter_ns()
    for line in lines:
        expected = []
        for shift in horizon:
            status = statuses[line, shift.start_date]
            following = statuses.get((line, shift.start_date + timedelta(days=1)))
            if status == "WORKING" or (
                shift.number == 3 and status in ("WEEKEND", "NONWORKING") and following == "WORKING"
            ):
                expected.append(shift)
        assert admitted[line] == expected
    count = 375050
    calls = [(rng.choice(lines), rng.choice(horizon)) for _ in range(count)]
    began = perf_counter_ns()
    permitted = sum(service.eligible(line, shift).status == "allowed" for line, shift in calls)
    checked = perf_counter_ns()
    windows = sum(
        len(service.line_shifts(line, shift.start, shift.start + 720)) for line, shift in calls
    )
    finished = perf_counter_ns()
    for line, shift in calls[::101]:
        assert service.line_shifts(line, shift.start, shift.start + 720) == [
            other
            for other in admitted[line]
            if other.start < shift.start + 720 and other.ot_windows[-1][1] > shift.start
        ]
    return {
        "lines": len(lines),
        "days": len(rows),
        "shifts": len(horizon),
        "eligible": sum(map(len, admitted.values())),
        "queries": count,
        "allowed": permitted,
        "window_matches": windows,
        "admit_us": (indexed - start_time) // 1000,
        "index_us": (ready - indexed) // 1000,
        "decision_us": (checked - began) // 1000,
        "windows_us": (finished - checked) // 1000,
        "peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    print(canonical_bytes(measure()).decode())
