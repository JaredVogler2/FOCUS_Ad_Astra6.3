"""Independent fixture rate and due checks on the economics section of each frame."""

import json
import resource
import sys
from array import array
from base64 import b64decode
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from fractions import Fraction
from pathlib import Path
from time import perf_counter_ns, process_time_ns
from zoneinfo import ZoneInfo

from focus.codec import _convert, canonical_bytes, strict_loads
from focus.economics.evaluator import line_costs
from focus.economics.registry import EconomicsRegistry
from focus.economics.types import AircraftEconomics, Completion
from focus.policy import load_policy_set

from .aggregate import (
    CUTOFF,
    HERE,
    NUMBERS,
    base,
    check,
    load_settings,
    manifest,
    read_frame,
    work_limits,
)
from .fleet import PROFILE, TRIAL_STATIONS, _calendar, prepare

OFFSETS = (-1, 0, 1, 719, 1440, 1441)
ZONE = "America/New_York"


def extract(row):
    """Read the small economics array from trusted frames without materializing full V1."""
    raw = read_frame(row["line"])
    check(base.digest(raw) == row["wire_sha"] and len(raw) == row["wire_bytes"], "frame")
    header = json.loads(raw)
    check(header["version"] == base.VERSION and header["source_sha256"] == row["v1_sha"], "header")
    reader = base.Reader(b64decode(header["payload"], validate=True))
    values = base.read_dictionary(
        base.Reader(reader.take(base.count(header["dictionary_bytes"], len(reader.data)))),
        base.count(header["dictionary_count"], base.LIMITS["dict"]),
        header["types"],
    )
    fields = header["fields"]
    k = base.count(len(fields), base.LIMITS["columns"])
    first, *series = header["streams"]
    check(len(series) == k, "columns")
    order = array("I", base.read_series(reader, first, k))
    check(len(order) == row["event_count"], "order")
    begin = '"economics":'
    end = ',"graph":'
    (start_key,) = [i for i, x in enumerate(fields) if begin in x]
    (end_key,) = [i for i, x in enumerate(fields) if end in x]
    start = order.index(start_key)
    stop = order.index(end_key, start + 1)
    check(0 < stop - start < 128, "economics range")
    needed = set(order[start:stop])
    prior = Counter(order[:start])
    selected = {}
    for i, desc in enumerate(series):
        stream = base.read_series(reader, desc, len(values))
        if i in needed:
            selected[i] = stream
    reader.done()
    buf = bytearray()
    for i in order[start:stop]:
        buf.extend(fields[i].encode())
        buf.extend(values[selected[i][prior[i]]])
        prior[i] += 1
    buf.extend(fields[end_key].partition(end)[0].encode())
    (rec,) = strict_loads(bytes(buf).partition(begin.encode())[2])
    return _convert(rec, AircraftEconomics, True)


def reference():
    _, source, _, aircraft, _ = prepare()
    rates = {}
    operators = {}
    for r in source["econ_customer_operator"]:
        check(r["CustomerCode"] not in operators, "ambiguous operator")
        operators[r["CustomerCode"]] = r["OperatorName"]
    for r in source["econ_rate_table"]:
        key = (r["OperatorName"], r["MinorModel"])
        check(key not in rates, "ambiguous rate")
        rates[key] = Fraction(r["DailyRateText"]) * 100
    samples = {m: [v for (_, model), v in rates.items() if model == m] for m in (8, 9, 10)}
    means = {m: sum(s, Fraction(0)) / len(s) for m, s in samples.items()}
    calendar = {"cday_op_plan": [], "cs_windows": []}
    _calendar(calendar, source, aircraft, PROFILE, TRIAL_STATIONS)
    dates = {
        r["LINE_NUMBER"]: date.fromisoformat(r["CS_OP_UNLOAD"])
        for r in calendar["cs_windows"]
        if r["CONTROL_STATION"] == 744
    }
    return aircraft, rates, operators, means, dates, {str(m): len(s) for m, s in samples.items()}


def minute(dt):
    delta = dt.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    return delta.days * 1440 + delta.seconds // 60


def assess(rows):
    wall = perf_counter_ns()
    cpu = process_time_ns()
    policy = load_policy_set(load_settings({})).planning
    aircraft, rates, operators, means, dates, sizes = reference()
    facts = {r["line"]: extract(r) for r in rows}
    registry = EconomicsRegistry(facts, policy)
    counts = {str(m): {"exact": 0, "model_mean": 0} for m in (8, 9, 10)}
    due_counts = Counter()
    for r in rows:
        line = r["line"]
        term = facts[line]
        check(r["policy_id"] == policy.policy_id and registry.supported(line), "pricing policy")
        customer, model = aircraft[line]
        operator = operators.get(customer)
        check(
            (term.line, term.minor_model, term.customer_code, term.operator_name)
            == (line, model, customer, operator),
            "mapping",
        )
        exact = rates.get((operator, model))
        rate = means[model] if exact is None else exact
        check(
            term.authority == "ASSUMED" and term.status == "KNOWN" and term.daily_rate_cents == rate,
            "rate",
        )
        check(
            (exact is None) == ("MODEL_RATE_ESTIMATE" in term.reasons) == r["estimated_price"],
            "rate source",
        )
        counts[str(model)]["model_mean" if exact is None else "exact"] += 1
        unload = dates[line]
        check(
            term.cs744_unload == unload and term.due_proxy_date == unload + timedelta(days=2), "grace"
        )
        due = datetime.combine(unload + timedelta(days=3), time.min, ZoneInfo(ZONE))
        at = minute(due)
        check(term.due_minute == at, "due minute")
        due_counts[due.isoformat()] += 1
        for offset in OFFSETS:
            check(registry.penalty(line, at + offset) == rate * max(offset, 0) / 1440, "penalty")
    unknown = line_costs(
        registry, {n: Completion(n, "UNKNOWN", None, None, None) for n in facts}, minute(CUTOFF)
    )
    check(
        all(
            c.status == "UNKNOWN" and c.penalty_cents is None and c.reason == "COMPLETION_UNKNOWN"
            for c in unknown.values()
        ),
        "unknown finish",
    )
    return {
        "scope": "SYNTHETIC_ASSUMED_RATES_HYPOTHETICAL_BOUNDARIES_ONLY",
        "counts": counts,
        "distinct_operator_rates_per_model": sizes,
        "first_instant_after_grace": dict(due_counts),
        "timezone": ZONE,
        "offsets_minutes": OFFSETS,
        "rate_probes": len(rows) * len(OFFSETS),
        "unknown_finish_preserved": len(unknown),
        "wall_ns": perf_counter_ns() - wall,
        "cpu_ns": process_time_ns() - cpu,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    work_limits(NUMBERS[0])
    report = strict_loads(
        (Path(sys.argv[1]) if len(sys.argv) == 2 else HERE / "result.json").read_bytes()
    )
    rows = [
        dict(r, policy_id=report["policy_id"], shared_sha=report["shared_captures"])
        for r in report["lines"]
    ]
    sha = base.digest(canonical_bytes(manifest(rows)))
    check(sha == report["packed"]["manifest_sha256"], "manifest")
    print(json.dumps(dict(assess(rows), manifest_sha256=sha), indent=2, sort_keys=True))
