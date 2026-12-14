"""Freeze free slack on planned cross-team FS handoffs before simulated execution."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from focus.codec import content_sha256
from focus.sim import runner
from focus.timebase import to_minute
from focus.valuation.priority import SLIP_PROBE_MIN, TIER_HORIZON_MIN, _next_work

from ..horizon.shifts import SEED, study
from .backfill import FLEET, FLOOR, check_design, traits

REFERENCE = Path(__file__).parent.parent / "horizon/shifts.json"


def capture(plan, shift_id):
    first, last = {}, {}
    for a in sorted(plan.assignments, key=lambda x: x.start):
        first.setdefault(a.phase.id, a)
        last[a.phase.id] = a
    for goal in plan.history.goals:
        if goal.shift_id != shift_id:
            continue
        for unit in goal.units:
            pid = unit.phase.id
            a = last[pid]
            if (unit.segment or 1) != a.segment:
                continue
            assert a.pool.team == goal.team and a.shift_id == shift_id
            links = list(_next_work(pid, plan.ctx.phases, plan.ctx.succs))
            successors = []
            for link in links:
                if link is None:
                    continue
                successor, left, right, lag = link
                if left + right != "FS" or successor not in first:
                    continue
                b = first[successor]
                assert b.phase.job.line == a.phase.job.line
                if b.pool.team != goal.team:
                    successors.append((successor, to_minute(b.start), lag, b.shift_id))
            yield {
                "unit": unit.id,
                "phase": pid,
                "team": goal.team,
                "shift": shift_id,
                "assignment": a.id,
                "finish": to_minute(a.end),
                "successors": successors,
                "unknown": None in links,
            }


def generate(folder, pull=False):
    folder.mkdir()
    schedule = runner.schedule
    observations = []

    def collect(*args):
        result = schedule(*args)
        if args[5] == "EXECUTABLE":
            observations.extend(capture(result, args[4].id))
        return result

    options = {"floor": FLOOR, "traits": traits("IN_SEQUENCE")} if pull else {}
    with patch.object(runner, "schedule", collect):
        receipt = runner.simulate(
            folder / "floor.db", days=2, fleet=FLEET, seed=SEED, max_moves=0, max_repairs=0, **options
        )
    (folder / "run.json").write_text(json.dumps(receipt))
    (folder / "observations.json").write_text(json.dumps(observations))


def band(value):
    if value is None:
        return "no_planned_handoff"
    if value < 0:
        raise ValueError("INVALID_FS_SLACK")
    if value == 0:
        return "zero"
    if value <= 60:
        return "1_60"
    if value < SLIP_PROBE_MIN:
        return "61_419"
    return "420_plus"


def handoff(row):
    links = [
        (start - lag, shift, successor)
        for successor, start, lag, shift in row["successors"]
        if start < row["finish"] + TIER_HORIZON_MIN
    ]
    if row["unknown"]:
        return "unknown_graph", None, set()
    due = min(links)[0] if links else None
    slack = due - row["finish"] if due is not None else None
    return band(slack), due, {s for _, shift, s in links if shift == row["shift"]}


def summarize(db, observations):
    units = {
        row["unit_id"]: row
        for row in db.execute("""
        SELECT p.*,g.tier_reason,t.stored_score
        FROM perf_unit p JOIN perf_team_shift t USING(team,shift_id)
        JOIN plan_goal_unit g USING(goal_id,unit_id,phase_id)
    """)
    }
    work = {
        (row["shift_id"], row["assignment_id"]): row
        for row in db.execute("""
        SELECT * FROM exec_work WHERE offplan=0
    """)
    }
    waits = Counter()
    waiting = {}
    for row in db.execute("SELECT * FROM exec_wait WHERE team<>blocking_team"):
        key = row["shift_id"], row["blocking_team"], row["blocking_phase"]
        waits[*key, row["root_cause"]] += row["person_minutes"]
        waiting.setdefault(key, set()).add(row["phase_id"])
    groups = {}
    outcomes = {}
    seen = set()
    for row in observations:
        u = units[row["unit"]]
        key = row["shift"], row["team"], row["phase"]
        assert key not in seen and key == (u["shift_id"], u["team"], u["phase_id"])
        seen.add(key)
        w = work[row["shift"], row["assignment"]]
        assert w["status"] == u["status"] and w["phase_id"] == row["phase"]
        group, due, same_shift = handoff(row)
        counts = groups.setdefault(group, Counter())
        counts["phases"] += 1
        counts["must"] += u["tier"] == "MUST"
        counts["commitments"] += u["tier_reason"] == "COMMITMENT"
        counts["same_shift_link"] += bool(same_shift)
        # Reject an attempted match to a different phase, cut, or successor.
        assert waiting.get(key, set()) <= same_shift
        team_wait = waits[*key, "TEAM"]
        counts["team_wait_phases"] += team_wait > 0
        counts["team_wait_minutes"] += team_wait
        counts["external_wait_minutes"] += waits[*key, "EXTERNAL"]
        if u["status"] == "EARNED":
            state = "earned"
            if due is not None and to_minute(datetime.fromisoformat(w["end"])) > due:
                state = "earned_late"
        elif u["status"] == "DONE_BEFORE_SHIFT":
            state = "already_done"
        else:
            assert u["status"] == "MISSED"
            state = "approved_miss" if u["relieved"] else "unexcused_miss"
        counts[state] += 1
        if state == "unexcused_miss":
            counts["high_score_miss"] += Fraction(u["stored_score"]) >= 90
        if same_shift:
            bucket = outcomes.setdefault(state, Counter())
            bucket["phases"] += 1
            bucket["team_wait_minutes"] += team_wait
            bucket["team_wait_phases"] += team_wait > 0
            bucket["perfect_with_team_wait"] += bool(
                team_wait and u["stored_score"] is not None and Fraction(u["stored_score"]) == 100
            )
            bucket["chosen_skip"] += u["skipped_by_choice"]
    assert seen == {(u["shift_id"], u["team"], u["phase_id"]) for u in units.values()}
    assert waiting.keys() <= seen
    return {
        "groups": groups,
        "units": len(units),
        "final_phases": len(seen),
        "same_shift_outcomes": outcomes,
        "capture_sha256": content_sha256(observations),
        "cross_team_wait_minutes": {
            cause: sum(v for (*_, found), v in waits.items() if found == cause)
            for cause in ("TEAM", "EXTERNAL")
        },
    }


def report(folder, pull):
    if not __debug__:
        raise ValueError("Assertions required for the source audit")
    with closing(
        sqlite3.connect((folder / "floor.db").resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        receipt = json.loads((folder / "run.json").read_bytes())
        audit = study(db, receipt)
        if pull:
            check_design(db, receipt, "IN_SEQUENCE")
            ref = json.loads(Path(__file__).with_name("backfill.json").read_bytes())
            assert content_sha256(receipt["decision_digests"]) == ref["decisions_sha256"]
            assert (
                content_sha256([s["membership_sha"] for s in audit["shifts"]])
                == ref["membership_sha256"]
            )
        else:
            assert audit == json.loads(REFERENCE.read_bytes())
        return summarize(db, json.loads((folder / "observations.json").read_bytes()))


def compare(root, generate_fresh=False):
    results = {"synthetic": True, "seed": SEED, "horizon_minutes": TIER_HORIZON_MIN}
    for arm in ("baseline", "pull_stress"):
        folder = root / arm
        if generate_fresh:
            generate(folder, pull=arm != "baseline")
        results[arm] = report(folder, arm != "baseline")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, help="Save both synthetic runs below the given directory")
    parser.add_argument("--replay", action="store_true", help="Read existing runs under --work")
    args = parser.parse_args()
    if args.work:
        result = compare(args.work, not args.replay)
    elif args.replay:
        parser.error("--replay needs --work")
    else:
        with TemporaryDirectory() as root:
            result = compare(Path(root), True)
    print(json.dumps(result, indent=2, sort_keys=True))
