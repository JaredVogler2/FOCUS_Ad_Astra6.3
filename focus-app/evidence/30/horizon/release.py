"""Census the 26 October 2026 released fleet without rerunning admission or scheduling.

Run `python -m evidence.30.horizon.release` from focus-app. Source rows come from
focus/data/fullscale_fixture.py, build_staggered_fixture(50, 2601027, lead_days=30,
etrac_dates="complete"). The archived evidence/30/dated/50/native.json supplies
release_window and purposes.FORECAST.deliveries. evidence/30/dated/audit.py
independently checks that receipt and the original fixtures/economics CSVs.

Count open source rows already released at the 05:40 America/New_York cut.
For N days, keep all prior-load carryover plus station loads on days in
[Oct 26, Oct 26 + N days), using local dates. A load on Oct 26 is a cut-day
load, not carryover. Include every released position in "full". Station counts
are distinct aircraft/position pairs with released work. Empty stations and
future unwritten work never enter the released denominator. "Included" means
only the load passes this test. All other constraints still apply.

Use all 50 priced, conditional aircraft finishes from the original whole-fleet
forecast for each comparison. No aircraft is rescheduled here. Due is local
midnight after CS744 unload plus two full local days. Due by the boundary
includes an instant exactly at midnight. A finish exactly
at the boundary is neither before nor after it. Report exact fractional cents
for all lateness on later-finishing aircraft and separately just the penalty
minutes accruing beyond the boundary. No realized loss or speedup is inferred.
"""

from datetime import UTC, date, datetime, time, timedelta
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from zoneinfo import ZoneInfo

from focus.codec import canonical_bytes, strict_loads
from focus.data.fullscale_fixture import build_staggered_fixture

RECEIPT = Path(__file__).resolve().parents[1] / "dated/50/native.json"
LOCAL = ZoneInfo("America/New_York")
CUT = datetime(2026, 10, 26, 5, 40, tzinfo=LOCAL)
HORIZONS = (7, 14, 21, 28, None)
SEED = 2601027


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _midnight(day):
    return datetime.combine(day, time.min, tzinfo=LOCAL)


def _minute(instant):
    return (instant.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(minutes=1)


def _fraction(value):
    _check(
        type(value) is dict
        and type(value.get("num")) is int
        and type(value.get("den")) is int
        and value["num"] >= 0
        and value["den"] > 0,
        "missing or invalid forecast amount",
    )
    return Fraction(value["num"], value["den"])


def _source(fleet, receipt):
    """Reconcile actual released orders and load dates at line/station granularity."""
    _check(fleet.cutoff == CUT == datetime.fromisoformat(receipt["cutoff"]), "cut mismatch")
    loads, unloads = {}, {}
    for row in fleet.iter_rows("cs_windows"):
        line, station = row["LINE_NUMBER"], row["CONTROL_STATION"]
        _check(row["IS_ACTIVE"] is True, "inactive synthetic station")
        if station == 744:
            _check(line not in unloads, "duplicate CS744 reference")
            unloads[line] = date.fromisoformat(row["CS_OP_UNLOAD"])
        else:
            key = line, str(station)
            _check(key not in loads, "duplicate station")
            loads[key] = date.fromisoformat(row["CS_OP_LOAD"])
    groups = {key: [day, 0, 0] for key, day in loads.items()}
    for row in fleet.iter_rows("master_task_list"):
        pair = row["LINE_NUMBER"], row["CURRENT_CONTROL_STATION"]
        repair = row["IS_REWORK"]
        _check(
            pair in groups and type(repair) is bool and row["SHOP_ORDER_STATUS"] == "AVAILABLE",
            "invalid released order",
        )
        groups[pair][1 + repair] += 1
    archived = {
        (line["line"], str(code)): [date.fromisoformat(day), baseline, rework]
        for line in receipt["release_window"]["lines"]
        for code, day, baseline, rework in line["stations"]
    }
    _check(archived == groups and len(groups) == 200, "station release mismatch")
    _check(set(unloads) == {line for line, _ in groups}, "missing CS744 reference")
    return {key: group for key, group in groups.items() if group[1] or group[2]}, unloads


def _count(groups):
    baseline = sum(g[1] for g in groups.values())
    rework = sum(g[2] for g in groups.values())
    return {
        "line_count": len({line for line, _ in groups}),
        "station_pairs": len(groups),
        "baseline": baseline,
        "rework": rework,
        "jobs": baseline + rework,
    }


def _terms(deliveries, unloads):
    """Recompute due minutes from the actual source CS744 unload local dates."""
    terms = {}
    for row in deliveries:
        line = row["line"]
        _check(line in unloads and line not in terms, "duplicate or foreign aircraft")
        unload = unloads[line]
        due = _minute(_midnight(unload + timedelta(days=3)))
        _check(
            unload.isoformat() == row["cs744_unload"] and row["due_minute"] == due,
            "CS744 due mismatch",
        )
        finish = row["finish_minute"]
        _check(type(finish) is int and row["state"] == "CONDITIONAL", "missing conditional finish")
        rate = _fraction(row["daily_rate_cents"])
        delay = max(0, finish - due)
        cost = delay * rate / 1440
        _check(
            row["delay_minutes"] == delay and _fraction(row["penalty_cents"]) == cost,
            "penalty mismatch",
        )
        terms[line] = due, finish, rate, cost
    _check(terms.keys() == unloads.keys(), "missing aircraft finish")
    return terms


def _forecast(terms, boundary):
    before = at = after = due_by = due_at = late_minutes_after = 0
    due_by_finish_after = []
    later_cost = after_cost = Fraction()
    stop = _minute(boundary) if boundary else None
    for line, (due, finish, rate, cost) in terms.items():
        due_by += stop is None or due <= stop
        due_at += due == stop
        if stop is None or finish < stop:
            before += 1
        elif finish == stop:
            at += 1
        else:
            after += 1
            if due <= stop:
                due_by_finish_after.append(line)
            later_cost += cost
            minutes = max(0, finish - max(due, stop))
            late_minutes_after += minutes
            after_cost += minutes * rate / 1440
    return {
        "priced_finish_before": before,
        "priced_finish_at": at,
        "priced_finish_after": after,
        "due_by": due_by,
        "due_at_boundary": due_at,
        "due_by_finish_after": len(due_by_finish_after),
        "due_by_finish_after_lines": sorted(due_by_finish_after),
        "whole_penalty_cents_for_later_finishes": later_cost,
        "late_minutes_after": late_minutes_after,
        "penalty_cents_after": after_cost,
    }


def _cohort(groups, unloads, terms, days):
    end = _midnight(CUT.date() + timedelta(days=days)) if days is not None else None
    keep = {key: row for key, row in groups.items() if end is None or row[0] < end.date()}
    excluded = {key: row for key, row in groups.items() if key not in keep}
    lines = {line for line, _ in keep}
    deferred = {line for line, _ in excluded}
    return {
        "last_local_date": (end.date() - timedelta(days=1)).isoformat() if end else None,
        "end_local_exclusive": end.isoformat() if end else None,
        "included": _count(keep),
        "excluded": _count(excluded),
        "all_released_stations_included_lines": len(lines - deferred),
        "partially_included_lines": len(lines & deferred),
        "wholly_excluded_lines": len(deferred - lines),
        "cs744_unload_before": sum(end is None or day < end.date() for day in unloads.values()),
        "forecast": _forecast(terms, end),
    }


def census():
    raw = RECEIPT.read_bytes()
    doc = strict_loads(raw)
    audit = import_module("evidence.30.dated.audit").audit(RECEIPT, aircraft=50, expect_engine="native")
    _check(doc["seed"] == SEED and doc["synthetic"] is True, "unexpected workload")
    fleet = build_staggered_fixture(50, SEED, lead_days=30, etrac_dates="complete")
    groups, unloads = _source(fleet, doc)
    terms = _terms(doc["purposes"]["FORECAST"]["deliveries"], unloads)
    _check(
        _count(groups)["jobs"] == audit["jobs"]
        and sum(term[3] for term in terms.values()) == audit["penalty_cents"],
        "receipt totals",
    )
    return {
        "synthetic": True,
        "scope": "Released load-date cohorts with the same archived conditional forecast in every row",
        "receipt": "evidence/30/dated/50/native.json",
        "receipt_sha256": sha256(raw).hexdigest(),
        "snapshot_id": doc["snapshot_id"],
        "local_cut": CUT.isoformat(),
        "timezone": LOCAL.key,
        "baseline_release_lead_days": fleet.spec.release_lead_days,
        "unreleased_baseline": doc["release_window"]["unreleased_baseline"],
        "unwritten_rework": doc["release_window"]["unwritten_rework"],
        "carryover": _count({k: row for k, row in groups.items() if row[0] < CUT.date()}),
        "cut_date_loads": _count({k: row for k, row in groups.items() if row[0] == CUT.date()}),
        "estimated_rates": audit["estimated_rates"],
        "forecast_late_aircraft": audit["late_aircraft"],
        "forecast_late_minutes": audit["late_minutes"],
        "forecast_penalty_cents": audit["penalty_cents"],
        "horizons": {
            str(days) if days else "full": _cohort(groups, unloads, terms, days) for days in HORIZONS
        },
    }


if __name__ == "__main__":
    print(canonical_bytes(census()).decode())
