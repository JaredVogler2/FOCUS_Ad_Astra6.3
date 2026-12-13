"""Embed the verified synthetic fleet summaries in the standalone dashboard."""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from importlib import import_module
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
HTML = HERE / "index.html"
OPEN = b"<!-- fleet-data -->"
CLOSE = b"<!-- /fleet-data -->"
ZONE = ZoneInfo("America/New_York")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def currency(cents):
    """Keep the exact fraction until formatting the final amount to cents."""
    amount = round(cents)
    return f"${amount // 100:,}.{amount % 100:02d}"


def line_summary(row):
    finish = EPOCH + timedelta(minutes=row["finish_minute"])
    rate, cost = row["daily_cents"], row["penalty_cents"]
    return {
        "line": row["line"],
        "customer": row["customer"],
        "operator": row["operator"],
        "model": row["model"],
        "unload": row["cs744_unload"],
        "due": row["due_local"],
        "finish": finish.astimezone(ZONE).isoformat(),
        "estimated": row["pricing"] == "model_estimate",
        "rate": currency(Fraction(rate["num"], rate["den"])),
        "delay": row["delay_minutes"],
        "cost": currency(Fraction(cost["num"], cost["den"])),
    }


def coverage(result):
    checks = result["checks"]
    published = result["published"]
    counts = published["row_counts"]
    objective = result["objective"]
    return {
        "jobs": counts["PlanJobDisposition"],
        "assignments": counts["PlanAssignment"],
        "crew": counts["PlanCrewMember"],
        "duties": counts["PlanDuty"],
        "finishes": objective["finish_known"] + objective["finish_conditional"],
        "goals": published["goals"],
        "units": published["units"],
        "groups": checks["candidate"]["groups"],
        "artifactGroups": checks["readback"]["groups"],
        "violations": sum(proof["violations"] for proof in checks.values()),
        "skips": sum(proof["required_skips"] for proof in checks.values()),
        "checks": [
            {"name": name, "items": count} for name, count in checks["candidate"]["items"].items()
        ],
    }


def timing(name, trial, order):
    cold = trial["cold"]
    steps = cold["steps"]
    return {
        "name": name,
        "executable": steps["project_executable"]["cumulative_ms"] / 1000,
        "forecast": steps["project_forecast"]["cumulative_ms"] / 1000,
        "total": cold["wall_ms"] / 1000,
        "replay": trial["idempotent_replay"]["wall_ms"] / 1000,
        "peakMiB": round(trial["peak_kib_after_audit"] / 1024, 1),
        "steps": [
            {
                "step": key,
                "seconds": steps[key]["wall_ms"] / 1000,
                "cumulative": steps[key]["cumulative_ms"] / 1000,
            }
            for key in order
        ],
    }


def fleet_data():
    if not __debug__:
        raise ValueError("Fleet evidence checks require assertions")
    # Also support direct execution from outside the application directory.
    sys.path.insert(0, str(ROOT))
    try:
        audit = import_module("evidence.20.fleet.audit")
    finally:
        sys.path.pop(0)
    fixture, sql, repeat = (
        audit.read(audit.DIRECTORY / name) for name in ("fixture.json", "sql.json", "repeat.json")
    )
    digests = audit.audit(fixture, sql, repeat)
    total = Fraction(audit.verify_reference(digests["EXECUTABLE"]))
    reference = audit.read(ROOT / "evidence/18/fleet/inspector.json")["full"]
    assert reference["decision_digest"] == digests["EXECUTABLE"]
    lines = [line_summary(row) for row in reference["economics"]["lines"]]
    return {
        "aircraft": sql["aircraft"],
        "jobs": sql["jobs"],
        "priced": sql["results"]["EXECUTABLE"]["objective"]["rate_known"],
        "estimated": sum(row["estimated"] for row in lines),
        "late": sum(row["delay"] > 0 for row in lines),
        "delay": sum(row["delay"] for row in lines),
        "cost": currency(total),
        "zone": ZONE.key,
        "lines": lines,
        "coverage": {purpose: coverage(result) for purpose, result in sql["results"].items()},
        "runs": [timing("SQL", sql, audit.STEPS), timing("Repeat", repeat, audit.STEPS)],
        "display": "UNOBSERVED",
    }


def render(source, payload):
    if source.count(OPEN) != 1 or source.count(CLOSE) != 1 or source.index(OPEN) >= source.index(CLOSE):
        raise ValueError("Expected a single pair of ordered fleet data markers")
    prefix, body = source.split(OPEN)
    _, suffix = body.split(CLOSE)
    data = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    # A literal close tag can terminate even an inert application/json script.
    safe = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    block = f'<script type="application/json" id="fleet-data">{safe}</script>'.encode("ascii")
    newline = b"\r\n" if prefix.endswith(b"\r\n") else b"\n"
    return prefix + OPEN + newline + block + newline + CLOSE + suffix


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify the embedded data without writing")
    check = parser.parse_args().check
    payload = fleet_data()
    current = HTML.read_bytes()
    updated = render(current, payload)
    if updated != current:
        if check:
            raise SystemExit("Stale fleet data. Run python docs/execution/dashboard/fleet_data.py")
        if current != HTML.read_bytes():
            raise SystemExit("Dashboard changed during generation. Retry with the latest file.")
        HTML.write_bytes(updated)
    print(f"Verified {len(payload['lines'])} aircraft across both SQL runs")


if __name__ == "__main__":
    main()
