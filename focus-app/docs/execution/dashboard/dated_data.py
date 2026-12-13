"""Generate a small, independently checked view of synthetic, fully dated forecasts."""

import argparse
import json
from datetime import datetime
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
HTML = HERE / "index.html"
START = '<script type="application/json" id="dated-data">'


def amount(raw):
    return Fraction(raw["num"], raw["den"])


def usd(cents):
    value = round(cents)
    return f"${value // 100:,}.{value % 100:02d}"


def summary(doc):
    if doc["synthetic"] is not True or doc["spec"]["etrac_dates"] != "complete":
        raise ValueError("EXPECTED_DATED_FIXTURE")
    fleet = doc["fleet"]
    n, jobs = fleet["aircraft"], fleet["all_jobs"]
    if n != 50 or n != len(doc["deliveries"]) or jobs != fleet["open_jobs"]:
        raise ValueError("FLEET_MISMATCH")
    for mode in ("executable", "forecast"):
        plan = doc[mode]
        proof = plan["final_validation"]
        if (
            proof["valid"] is not True
            or proof["violations"]
            or proof["required_skips"]
            or not all(proof["check_counts"][f"V{i}"] for i in range(1, 10))
            or proof["check_counts"]["E_INVENTORY"] != jobs
            or sum(plan["dispositions"].values()) != jobs
        ):
            raise ValueError("INVALID_PLAN")
    if doc["forecast"]["dispositions"] != {"CONDITIONAL": jobs}:
        raise ValueError("INCOMPLETE_FORECAST")
    rows = []
    total = Fraction()
    for entry in doc["deliveries"]:
        due, finish = (datetime.fromisoformat(entry[key]) for key in ("due", "finish"))
        seconds = int((finish - due).total_seconds())
        delay = max(0, seconds // 60)
        rate = amount(entry["daily_rate_cents"])
        cost = rate * delay / 1440
        if (
            seconds % 60
            or delay != entry["delay_minutes"]
            or rate <= 0
            or cost != amount(entry["penalty_cents"])
        ):
            raise ValueError("LATE_COST_MISMATCH")
        total += cost
        rows.append(
            {
                "line": entry["line"],
                "due": entry["due"],
                "finish": entry["finish"],
                "delay": delay,
                "rate": usd(rate),
                "cost": usd(cost),
                "cents": round(cost),
            }
        )
    if (
        len({r["line"] for r in rows}) != n
        or amount(doc["total_conditional_penalty_cents"]) != total
        or sum(r["delay"] > 0 for r in rows) != doc["late_aircraft"]
    ):
        raise ValueError("DELIVERY_MISMATCH")
    checks = doc["material_and_precedence"]
    trace = checks["example"]
    if (
        datetime.fromisoformat(trace["start"]) < datetime.fromisoformat(trace["release_floor"])
        or datetime.fromisoformat(trace["successor_start"]) < datetime.fromisoformat(trace["release"])
        or trace["lag_minutes"] != 0
    ):
        raise ValueError("EARLY_START")
    return {
        "jobs": jobs,
        "crew": doc["forecast"]["named_crew"],
        "scheduled": doc["executable"]["dispositions"]["SCHEDULED"],
        "reasons": doc["executable"]["objective"]["unplanned_open_jobs_by_reason"],
        "cost": usd(total),
        "late": doc["late_aircraft"],
        "shortages": checks["dated_shortages"],
        "links": checks["hard_fs"],
        "trace": trace,
        "rows": rows,
    }


def render(source):
    doc = json.loads((ROOT / "evidence/30/dated/reduced.json").read_bytes())
    if source.count(START) != 1:
        raise ValueError("DATED_MARKER")
    prefix, rest = source.split(START)
    _, suffix = rest.split("</script>", 1)
    data = json.dumps(summary(doc), separators=(",", ":"), sort_keys=True)
    if "<" in data:
        raise ValueError("UNSAFE_INLINE_CONTENT")
    return prefix + START + data + "</script>" + suffix


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--embed", action="store_true")
    args = parser.parse_args()
    source = HTML.read_text(encoding="utf8")
    result = render(source)
    if args.embed:
        HTML.write_text(result, encoding="utf8")
    elif source != result:
        raise SystemExit("Stale embedded forecast")
