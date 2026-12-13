"""Reconcile a synthetic dated file benchmark, without rerunning the scheduler.

Run from focus-app with python -m evidence.30.dated.audit [PATH] [--expect-engine native].
This audits the published receipt fields and source pricing tables. The receipt does
not carry individual assignments, actual delivery events or operating permissions.
"""

import argparse
import csv
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from fractions import Fraction
from pathlib import Path
from random import Random
from zoneinfo import ZoneInfo

from focus.simulation.benchmark_receipts import read_receipt

HERE = Path(__file__).resolve().parent
TABLES = HERE.parents[2] / "fixtures/economics"
LOCAL = ZoneInfo("America/New_York")


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _count(n):
    _require(type(n) is int and n >= 0, "invalid non-negative integer")
    return n


def _fraction(value):
    _require(type(value) is dict and value.keys() == {"num", "den"}, "missing exact fraction")
    n, d = _count(value["num"]), _count(value["den"])
    _require(d > 0, "invalid denominator")
    return Fraction(n, d)


def _rows(name):
    with (TABLES / name).open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def _prices(seed, lines):
    """Recreate customer selections and D-36 fallback from the three original CSVs."""
    mapping = {r["CustomerCode"]: r["RateCustomer"] for r in _rows("customer_operator_map.csv")}
    rates = {}
    for r in _rows("airline_economic_proxy.csv"):
        key = r["operator"], int(r["minor_model"].removeprefix("787-"))
        value = Fraction(r["daily_airline_economic_proxy_usd"]) * 100
        _require(key not in rates and value > 0, "ambiguous pricing table")
        rates[key] = value
    weighted = []
    for r in _rows("ticket_revenue_proxy.csv"):
        weighted.extend([(r["customer_code"], int(r["minor_model"]))] * int(r["open_orders"]))
    rng = Random(seed)
    answers = {}
    for line in sorted(lines):
        code, model = rng.choice(weighted)
        operator = mapping[code]
        exact = rates.get((operator, model))
        group = [v for (_, m), v in rates.items() if m == model]
        answers[line] = code, model, operator, exact is None, exact or sum(group) / len(group)
    return answers


def _midnight(day):
    local = datetime.combine(day, time.min, tzinfo=LOCAL)
    return (local.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(minutes=1)


def _delivery(row, stations, prices, forecast, cutoff):
    line = _count(row["line"])
    _require(type(row["model_estimate"]) is bool and row["authority"] == "ASSUMED", "rate source")
    rate = _fraction(row["daily_rate_cents"])
    terms = row["customer"], _count(row["minor_model"]), row["operator"], row["model_estimate"], rate
    _require(terms == prices[line], f"rate mismatch on line {line}")
    # In this fixture CS744 unloads on the fourth workday of the final position.
    unload = date.fromisoformat(stations[-1][1])
    remaining = 3
    while remaining:
        unload += timedelta(days=1)
        remaining -= unload.weekday() < 5
    _require(row["cs744_unload"] == unload.isoformat(), f"CS744 unload on line {line}")
    # Allow the two full local calendar days following unload, including DST changes.
    due = _midnight(unload + timedelta(days=3))
    _require(_count(row["due_minute"]) == due, f"due minute on line {line}")
    if not forecast and row["state"] == "UNKNOWN":
        _require(
            row["first_unplaced"]
            and row["reason"] == "COMPLETION_UNKNOWN"
            and all(row[k] is None for k in ("finish_minute", "delay_minutes", "penalty_cents")),
            f"unsupported executable finish on line {line}",
        )
        return None
    _require(
        row["state"] == ("CONDITIONAL" if forecast else "KNOWN")
        and row["reason"] is None
        and row["first_unplaced"] is None,
        "invalid completion",
    )
    finish = _count(row["finish_minute"])
    first_possible = max(_midnight(date.fromisoformat(s[1])) for s in stations if s[2] or s[3])
    _require(finish >= max(first_possible, cutoff), f"finish before cut or load on line {line}")
    delay = max(finish - due, 0)
    _require(_count(row["delay_minutes"]) == delay, f"late minutes on line {line}")
    penalty = rate * delay / 1440
    _require(_fraction(row["penalty_cents"]) == penalty, f"penalty on line {line}")
    return delay, penalty


def _outcomes(plan, stations, prices, forecast, cutoff):
    obj = plan["objective"]
    states = Counter()
    unknown = []
    total = Fraction()
    late = minutes = 0
    for row in plan["deliveries"]:
        result = _delivery(row, stations[row["line"]], prices, forecast, cutoff)
        states[row["state"]] += 1
        if result is None:
            unknown.append(row["line"])
        else:
            delay, penalty = result
            minutes += delay
            late += delay > 0
            total += penalty
    _require(plan["completion_states"] == dict(states), "completion counts")
    _require(
        bool(unknown) == bool(obj["unplanned_open_jobs"])
        and len(unknown) <= obj["unplanned_open_jobs"],
        "unknown finishes versus blocked jobs",
    )
    for state in ("KNOWN", "UNKNOWN", "CONDITIONAL"):
        _require(_count(obj["finish_" + state.lower()]) == states[state], "objective finish counts")
    _require(
        obj["aircraft_without_finish"] == sorted(unknown)
        and obj["cost_unknown_by_reason"] == ({"COMPLETION_UNKNOWN": len(unknown)} if unknown else {})
        and _count(obj["cost_known"]) == len(stations) - len(unknown)
        and _count(obj["due_date_known"]) == _count(obj["rate_known"]) == len(stations)
        and obj["aircraft_without_rate"] == obj["aircraft_without_due_date"] == [],
        "objective cost coverage",
    )
    return late, minutes, total


def _checks(plan, counts, forecast):
    # read_receipt already rejects invalid/skipped checks and empty required groups,
    # with a documented exception for commitments on the initial cut.
    checks = plan["checks"]
    n = counts["all_jobs"]
    status = plan["disposition_counts"]
    blocked = status.get("BLOCKED", 0)
    reasons = plan["objective"]["unplanned_open_jobs_by_reason"]
    _require(
        sum(_count(v) for v in reasons.values())
        == blocked
        == _count(plan["objective"]["unplanned_open_jobs"]),
        "blocked jobs",
    )
    if forecast:
        _require(status == {"CONDITIONAL": n} and not plan["deferred_by_reason"], "partial forecast")
    else:
        _require(
            set(status) == {"BLOCKED", "SCHEDULED"}
            and status.get("SCHEDULED", 0) > 0
            and reasons.get("PART_NOT_RECEIVED", 0) > 0
            and set(reasons) <= {"PART_NOT_RECEIVED", "PREDECESSOR_NOT_EXECUTABLE"},
            "executable dispositions",
        )
    _require(
        checks["E_INVENTORY"] == n
        and checks["E_ECONOMICS"] == counts["aircraft"]
        and checks["V2"] == counts["edges"],
        "inventory validation counts",
    )
    phases = sum(_count(v) for v in plan["phases_assigned"].values())
    _require(
        checks["V3"] == phases <= counts["phases"]
        and checks["V6"] == sum(_count(v) for v in plan["duties"].values()),
        "phase or duty counts",
    )
    _require(
        n - blocked <= phases <= plan["assignments"]
        and all(checks[k] == plan["assignments"] for k in ("V1", "V4", "V5", "E_CAPABILITY")),
        "assignment counts",
    )
    _require(
        plan["named_crew"] <= counts["people"]
        and _count(plan["virtual_crew"]) <= counts["virtual_people"],
        "crew counts",
    )


def _timing(doc, plans):
    acq = doc["acquisition_stages_ms"]
    for v in acq.values():
        _count(v)
    replay = acq["rebuild_and_verify"]
    first = acq["acquire_admit"] + replay
    _require(first + acq["fixture_setup"] <= doc["acquire_ms"], "input timing")
    for p in plans:
        stages = p["stages_ms"]
        _require(
            stages["acquire_admit"] == acq["acquire_admit"]
            and stages["load"] == replay + _count(p["context_ms"])
            and stages["schedule"] == replay + p["elapsed_ms"] - p["final_validation_ms"]
            and stages["assembly"] == _count(p["assembly_ms"])
            and p["context_ms"]
            + p["first_pass_ms"]
            + p["search_ms"]
            + p["assembly_ms"]
            + p["final_validation_ms"]
            <= p["elapsed_ms"],
            "planning timing",
        )
    extra = doc["elapsed_ms"] - doc["acquire_ms"] - sum(p["elapsed_ms"] for p in plans)
    _require(extra >= 0, "worker timing")
    return {
        "fixture_ms": acq["fixture_setup"],
        "input_ms": first,
        "through_executable_ms": first + plans[0]["elapsed_ms"],
        "forecast_ms": plans[1]["elapsed_ms"],
        "through_both_ms": first + sum(p["elapsed_ms"] for p in plans),
        "worker_ms": doc["elapsed_ms"],
        "other_ms": extra + doc["acquire_ms"] - first - acq["fixture_setup"],
    }


def audit(path, *, aircraft=50, expect_engine=None):
    doc = read_receipt(path)
    _require(doc["suite"] == "dated" and doc["aircraft"] == aircraft, "wrong dated fleet size or suite")
    counts, window = doc["fleet_counts"], doc["release_window"]
    stations = {r["line"]: r["stations"] for r in window["lines"]}
    jobs = sum(b + r for positions in stations.values() for _, _, b, r in positions)
    _require(
        jobs == counts["open_jobs"] == counts["all_jobs"]
        and len(stations) == aircraft
        and window["etrac_dates"] == "complete",
        "released inventory",
    )
    _require(
        doc["admission"]
        == {
            "CensusAircraft": aircraft,
            "CensusJobs": jobs,
            "AdmittedJobs": jobs,
            "BlockedJobs": 0,
            "ExcludedJobs": 0,
            "QuarantinedJobs": 0,
        }
        and not doc["readiness_gaps"].get("PART_RELEASE_UNKNOWN"),
        "source admission",
    )
    _require(
        (_count(doc["peak_rss_kib"]) + 1023) // 1024 == doc["peak_rss_mb"]["scheduler"], "peak memory"
    )
    prices = _prices(doc["seed"], stations)
    estimates = sum(price[3] for price in prices.values())
    _require(estimates == doc["readiness_gaps"].get("MODEL_RATE_ESTIMATE", 0), "estimated rate count")
    cutoff = datetime.fromisoformat(doc["cutoff"])
    cut_minute = (cutoff - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(minutes=1)
    plans = [doc["purposes"][key] for key in ("EXECUTABLE", "FORECAST")]
    executable, forecast = plans
    # E_CS counts distinct placed line/station pairs. Only the complete forecast
    # must cover every position with released work, since holds can exclude a station.
    released_stations = sum(
        baseline + repairs > 0
        for positions in stations.values()
        for _, _, baseline, repairs in positions
    )
    _require(
        executable["checks"]["E_CS"] <= released_stations == forecast["checks"]["E_CS"],
        "station validation counts",
    )
    # V8 checks every pool in the same sealed snapshot for both purposes.
    # Eligible members and activation caps can differ even though the pool count cannot.
    _require(executable["checks"]["V8"] == forecast["checks"]["V8"], "pool validation counts")
    for key in ("candidate_id", "validation_id", "decision_digest"):
        _require(executable[key] != forecast[key], "duplicate purpose identity")
    sweeps = doc.get("acceleration", {}).get("sweeps", {})
    engines, outcomes = {}, {}
    for p in plans:
        purpose = p["objective"]["plan"]
        engine = p["engine"]["used"]
        rust = sweeps.get(purpose, {}).get("rust", 0)
        _require((engine == "native") == bool(rust), "native start searches")
        _require(expect_engine is None or engine == expect_engine, "unexpected scheduling engine")
        engines[purpose] = {"used": engine, "rust_start_sweeps": rust}
        is_forecast = purpose == "FORECAST"
        _checks(p, counts, is_forecast)
        outcomes[purpose] = _outcomes(p, stations, prices, is_forecast, cut_minute)
    late, minutes, penalty = outcomes["FORECAST"]
    return {
        "aircraft": aircraft,
        "jobs": jobs,
        "engine": engines,
        "executable": executable["disposition_counts"],
        "blocked_by": executable["objective"]["unplanned_open_jobs_by_reason"],
        "forecast": forecast["disposition_counts"],
        "forecast_named_crew": forecast["named_crew"],
        "forecast_virtual_crew": forecast["virtual_crew"],
        "late_aircraft": late,
        "late_minutes": minutes,
        "estimated_rates": estimates,
        "penalty_cents": penalty,
        "timing": _timing(doc, plans),
        "peak_mib": doc["peak_rss_mb"]["scheduler"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", nargs="?", type=Path, default=HERE / "50/native.json")
    parser.add_argument("--aircraft", type=int, default=50)
    parser.add_argument("--expect-engine", choices=("native", "python"))
    args = parser.parse_args()
    try:
        summary = audit(args.receipt, aircraft=args.aircraft, expect_engine=args.expect_engine)
    except (ArithmeticError, AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(f"Receipt rejected ({error})")
    t = summary["timing"]
    print(
        f"{summary['aircraft']} synthetic aircraft, {summary['jobs']:,} released jobs. "
        "Both FINAL validation receipts report zero violations and zero required skips."
    )
    print(f"Executable {summary['executable']}. Blocked by {summary['blocked_by']}.")
    print(
        f"Forecast {summary['forecast']}, {summary['forecast_named_crew']:,} named crew, "
        f"{summary['forecast_virtual_crew']:,} virtual crew."
    )
    for purpose, engine in summary["engine"].items():
        print(f"{purpose} {engine['used']}, {engine['rust_start_sweeps']:,} Rust start sweeps.")
    cents = round(summary["penalty_cents"])
    print(
        f"Conditional late aircraft {summary['late_aircraft']}, {summary['late_minutes']:,} late minutes, "
        f"${cents // 100:,}.{cents % 100:02d} simulated cost. Estimated rates {summary['estimated_rates']}."
    )
    print(
        f"Stage sum from first pull through executable validation {t['through_executable_ms'] / 1000:,.3f} s. "
        f"Forecast adds {t['forecast_ms'] / 1000:,.3f} s for {t['through_both_ms'] / 1000:,.3f} s total. "
        f"Worker including setup and overhead {t['worker_ms'] / 1000:,.3f} s, peak {summary['peak_mib']:,} MiB."
    )
    print(
        "Receipt reconciliation only. No assignment replay, SQL publication or authorized display measurement."
    )


if __name__ == "__main__":
    main()
