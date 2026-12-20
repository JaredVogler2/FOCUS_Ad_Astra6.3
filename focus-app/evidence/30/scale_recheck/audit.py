"""Review each observed fleet at its actual search stop, keeping misses visible."""

from collections import Counter
from datetime import date, datetime, time, timedelta
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

from focus.codec import canonical_bytes
from focus.simulation.benchmark_receipts import PURPOSES, read_receipt

HERE = Path(__file__).parent


def exact(amount):
    if type(amount) is dict:
        return Fraction(amount["num"], amount["den"])
    return Fraction(amount)


def _require(ok):
    if not ok:
        raise ValueError("Scale evidence mismatch")


def economics(plan, aircraft):
    """Recheck CS744 local end of day and line pricing, summing exact cents once."""
    unknown, late, minutes, cents = [], 0, 0, Fraction()
    rows = plan["deliveries"]
    _require(len(rows) == len({r["line"] for r in rows}) == aircraft)
    _require(Counter(r["state"] for r in rows) == plan["completion_states"])
    for row in rows:
        due, finish = row["due_minute"], row["finish_minute"]
        if row["cs744_unload"]:
            next_day = date.fromisoformat(row["cs744_unload"]) + timedelta(days=3)
            end = datetime.combine(next_day, time.min, ZoneInfo("America/New_York"))
            _require(due == int(end.timestamp()) // 60)
        else:
            _require(due is None)
        if finish is None:
            _require(row["state"] == "UNKNOWN")
            unknown.append(row["line"])
        if finish is None or due is None:
            _require(row["delay_minutes"] is None and row["penalty_cents"] is None)
            continue
        delay = max(0, finish - due)
        _require(row["delay_minutes"] == delay)
        late += int(delay > 0)
        minutes += delay
        if row["daily_rate_cents"] is None:
            _require(row["penalty_cents"] is None)
            continue
        amount = exact(row["daily_rate_cents"]) * delay / 1440
        _require(exact(row["penalty_cents"]) == amount)
        cents += amount
    _require(sorted(unknown) == sorted(plan["objective"]["aircraft_without_finish"]))
    return {
        "unknown_finishes": len(unknown),
        "late": late,
        "late_minutes": minutes,
        "known_penalty_cents": str(cents),
    }


def review(path):
    receipt = read_receipt(path)
    _require(receipt["dirty"] is False and receipt["synthetic"] is True)
    _require(receipt["experiment"]["mode"] == "POLICY_DEFAULTS")
    _require(receipt["experiment"]["overrides"] == {})
    config = receipt["config"]
    _require((config["max_moves"], config["max_repairs"]) == (400, 20))
    n = receipt["aircraft"]
    counts = receipt["fleet_counts"]
    _require(counts["aircraft"] == n and counts["all_jobs"] == receipt["all_jobs"])
    purposes = {}
    for label in PURPOSES:
        p = receipt["purposes"][label]
        _require(
            p["valid"]
            and p["inventory_complete"]
            and p["coverage_nonzero"]
            and p["violations"] == p["required_skips"] == 0
            and not p["global_optimality_proven"]
        )
        _require(sum(p["disposition_counts"].values()) == p["dispositions"] == counts["all_jobs"])
        _require(len(p["checks"]) == 15 and p["coverage"].keys() == p["checks"].keys())
        for group, check in p["coverage"].items():
            _require(
                check["required"] is True
                and check["items"] == p["checks"][group]
                and check["status"] == ("CHECKED" if check["items"] else "VACUOUS")
            )
        _require(not (p["repeatable"] and p["stop_reason"] == "DEADLINE"))
        _require(not (label == "EXECUTABLE" and p["completion_states"].get("CONDITIONAL")))
        purposes[label] = {
            **economics(p, n),
            **{
                key: p[key]
                for key in (
                    "decision_digest",
                    "moves",
                    "repeatable",
                    "accepted_moves",
                    "first_pass_ms",
                    "final_validation_ms",
                    "stop_reason",
                    "validated",
                    "validator_rejections",
                    "disposition_counts",
                    "solver",
                )
            },
        }
    return {
        "source_sha256": sha256(path.read_bytes()).hexdigest(),
        **{k: receipt[k] for k in ("commit", "fleet_counts", "elapsed_ms", "peak_rss_mb", "suite")},
        "engine": receipt["engine"]["used"],
        "solver": config["solver"],
        "purposes": purposes,
    }


def summarize():
    raw = sorted(
        path
        for folder in ("template", "production", "released")
        for path in (HERE / folder).rglob("*.json")
    )
    return {str(path.relative_to(HERE)): review(path) for path in raw}


if __name__ == "__main__":
    import sys

    sys.stdout.buffer.write(canonical_bytes(summarize()) + b"\n")
