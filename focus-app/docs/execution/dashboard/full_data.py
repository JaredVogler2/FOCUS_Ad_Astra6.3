"""Export a public, aggregate-only view of a validated synthetic dated fleet receipt."""

import json
import sys
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

if __package__:
    from . import dated_data
else:
    import dated_data

ROOT = Path(__file__).resolve().parents[3]
ZONE = ZoneInfo("America/New_York")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _local(minute):
    return (EPOCH + timedelta(minutes=minute)).astimezone(ZONE).isoformat()


def _seconds(ms):
    return f"{ms // 1000}.{ms % 1000:03d}"


def _row(entry, stations):
    cost = dated_data.amount(entry["penalty_cents"])
    return {
        "line": entry["line"],
        "model": entry["minor_model"],
        "estimated": entry["model_estimate"],
        "unload": entry["cs744_unload"],
        "due": _local(entry["due_minute"]),
        "finish": _local(entry["finish_minute"]),
        "delay": entry["delay_minutes"],
        "rate": dated_data.usd(dated_data.amount(entry["daily_rate_cents"])),
        "cost": dated_data.usd(cost),
        "cents": round(cost),
        "stations": stations,
    }


def _payload(path, *, aircraft):
    # Also support running dashboard scripts directly from outside focus-app.
    sys.path.insert(0, str(ROOT))
    try:
        audit = import_module("evidence.30.dated.audit")
    finally:
        sys.path.pop(0)
    # The audit and projection must use identical bytes even if the receipt changes.
    raw = Path(path).read_bytes()
    result = audit.audit(SimpleNamespace(read_bytes=lambda: raw), aircraft=aircraft)
    doc = json.loads(raw)
    timing = result["timing"]
    stations = {r["line"]: r["stations"] for r in doc["release_window"]["lines"]}
    deliveries = doc["purposes"]["FORECAST"]["deliveries"]
    return {
        "jobs": result["jobs"],
        "crew": result["forecast_named_crew"],
        "scheduled": result["executable"]["SCHEDULED"],
        "reasons": result["blocked_by"],
        "cost": dated_data.usd(result["penalty_cents"]),
        "late": result["late_aircraft"],
        "links": doc["fleet_counts"]["edges"],
        "elapsed": _seconds(timing["worker_ms"]),
        "executableTime": _seconds(timing["through_executable_ms"]),
        "forecastTime": _seconds(timing["forecast_ms"]),
        "peak": result["peak_mib"],
        "input": _seconds(timing["input_ms"]),
        "rows": [_row(r, stations[r["line"]]) for r in sorted(deliveries, key=lambda x: x["line"])],
    }


def payload(path):
    """Only accept all released jobs in a full-density dated_50 file benchmark."""
    return _payload(path, aircraft=50)
