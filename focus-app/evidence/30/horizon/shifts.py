"""Compare successive conditional estimates in a six-cut synthetic CS722 floor run."""

import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path

from focus.simulation.release_window import _day
from focus.timebase import to_minute

from ..dated.audit import _midnight, _prices
from ..staggered.simulation.verify_fleet import audit

STATIONS = ("700", "9901", "722", "9903")
LINES = range(1201, 1251)
SEED = 2601027


def compare(before, after):
    """An unpriced finish cannot support a cost comparison, including a zero."""
    both = before.keys() & after.keys()
    changes = [after[k][0] - before[k][0] for k in both]

    def subtotal(rows):
        return str(sum(rows[k][1] for k in both)) if both else None

    return {
        "comparable": len(both),
        "lost_finish": len(before) - len(both),
        "gained_finish": len(after) - len(both),
        "earlier": sum(n < 0 for n in changes),
        "later": sum(n > 0 for n in changes),
        "max_advance_minutes": max((-n for n in changes if n < 0), default=None),
        "max_slip_minutes": max((n for n in changes if n > 0), default=None),
        "prior_cents": subtotal(before),
        "current_cents": subtotal(after),
    }


def deliveries(db, plan, prices):
    known = {}
    rows = db.execute("SELECT * FROM plan_aircraft WHERE plan_id=? ORDER BY line", (plan["plan_id"],))
    for line, row in zip(LINES, rows, strict=True):
        code, model, _, _, rate = prices[line]
        assert (row["line"], row["customer"], int(row["model"])) == (line, code, model)
        # Day -12 + 34*i//49 loads P0. Unload after 16 working dates, then allow two local days.
        unload = _day(3 + 34 * (line - 1201) // 49)
        due = _midnight(unload + timedelta(days=3))
        assert to_minute(datetime.fromisoformat(row["due"])) == due
        if row["finish"] is None:
            assert row["reason"] == "COMPLETION_UNKNOWN"
            assert row["late_cost_cents"] is row["late_minutes"] is None
            continue
        finish = to_minute(datetime.fromisoformat(row["finish"]))
        delay = max(0, finish - due)
        cost = rate * delay / 1440
        assert row["reason"] is None and row["late_minutes"] == delay
        assert cost == Fraction(row["late_cost_cents"])
        known[line] = (finish, cost)
    if len(known) == len(LINES):
        assert Fraction(plan["late_cost_cents"]) == sum(c for _, c in known.values())
    else:
        assert plan["late_cost_cents"] is None
    return known


def study(db, receipt):
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    result = audit(db, receipt)
    fleet = result["profile"]["fleet"]
    assert fleet["cs722_profile"] and fleet["rework_weights"] == [1, 1, 4, 4]
    assert fleet["baseline_tasks"] == 16 and fleet["rework_tasks"] == 10
    assert fleet["etrac_dates"] == "complete" and fleet["seed"] == result["seed"] == SEED
    prices = _prices(SEED, LINES)
    # The replica keeps station and repair flags unchanged when a job completes.
    labels = {}
    for (payload,) in db.execute("SELECT payload FROM src_master_task_list"):
        job = json.loads(payload)
        key = job["LINE_NUMBER"], job["SHOP_ORDER_IDENTIFIER"]
        assert key not in labels
        labels[key] = (job["IS_REWORK"], STATIONS.index(job["CURRENT_CONTROL_STATION"]))

    previous, seen = None, set()
    for cut in result["shifts"]:
        sid = cut["shift_id"]
        for plan in db.execute("SELECT * FROM plan_run WHERE shift_id=?", (sid,)):
            key = (plan["plan_id"],)
            details = cut["plans"][plan["purpose"]]
            details["commitments"] = dict(
                db.execute(
                    "SELECT outcome, COUNT(*) FROM plan_commitment WHERE plan_id=? GROUP BY outcome",
                    key,
                )
            )
            if plan["purpose"] != "FORECAST":
                continue
            known = deliveries(db, plan, prices)
            assert len(known) == details["known_finish"] == details["known_late_cost"]
            cut["finish_minutes_utc"] = [known[k][0] if k in known else None for k in LINES]
            cut["forecast_cents"] = plan["late_cost_cents"]
            if previous is not None:
                cut["vs_previous"] = compare(previous, known)
            baseline = Counter()
            arrivals = {"released_rework": [0] * 4, "new_floor_rework": [0] * 4}
            reasons = Counter()
            before = len(seen)
            for row in db.execute("SELECT * FROM plan_job WHERE plan_id=?", key):
                if row["disposition"] in ("BLOCKED", "DEFERRED"):
                    reasons[row["reason"].split(":", 1)[0]] += 1
                order = row["line"], row["soi"]
                if order in seen:
                    continue
                seen.add(order)
                repair, pos = labels[order]
                if repair:
                    group = "new_floor_rework" if order[1].startswith("SIM-") else "released_rework"
                    arrivals[group][pos] += 1
                else:
                    baseline[order[0]] += 1
            assert sum(baseline.values()) == cut["released_baseline"]
            if previous is not None:
                cut["later_with_new_baseline"] = sum(
                    known[k][0] > previous[k][0]
                    for k in baseline.keys() & known.keys() & previous.keys()
                )
            previous = known
            assert all(sum(v) == cut[k] for k, v in arrivals.items())
            assert len(seen) == cut["source_jobs"]
            assert len(seen) - before == sum(cut[k] for k in (*arrivals, "released_baseline"))
            cut["new_by_position"] = arrivals
            cut["forecast_unplaced"] = dict(reasons)
    assert seen == labels.keys()
    return result


if __name__ == "__main__":
    db_file, run_file = map(Path, sys.argv[1:])
    with closing(sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        print(
            json.dumps(
                study(db, json.loads(run_file.read_bytes())), sort_keys=True, separators=(",", ":")
            )
        )
