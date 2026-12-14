"""Read-only audit of reissued work against the original six-shift captures."""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

from focus.codec import content_sha256
from focus.ids import digest_id
from focus.performance import score as canonical
from focus.timebase import to_minute
from tools.scoring_lab.candidates import SC0, score
from tools.scoring_lab.components import extended
from tools.scoring_lab.facts import grading, read_sim

from ..points_next import compare, slack

ARCHIVE = Path(slack.__file__).parent
ARMS = ("baseline", "pull_stress")


def check(ok):
    if not ok:
        raise ValueError("FROZEN_BINDING_MISMATCH")


def minute(value):
    return to_minute(datetime.fromisoformat(value))


def bind(db, observations):
    """Rebuild segment positions from each plan before linking to the graded shift."""
    order = {s: i for i, (s,) in enumerate(db.execute("SELECT shift_id FROM sim_shift ORDER BY start"))}
    check(len(order) == 6)
    assignments = defaultdict(list)
    for row in db.execute("""
        SELECT a.* FROM plan_assignment a JOIN plan_run r USING(plan_id)
        JOIN plan_job j USING(plan_id,job,line,soi)
        WHERE r.purpose='EXECUTABLE' ORDER BY a.start,a.assignment_id
    """):
        assignments[row["plan_id"], row["phase_id"]].append(row)

    groups = defaultdict(list)
    final = {}
    total = 0
    for u in db.execute("""
        SELECT t.plan_id,t.stored_score,g.membership_sha,g.b0,g.grading_policy_id,
               p.*,u.segment,u.tier_reason
        FROM perf_unit p JOIN perf_team_shift t USING(team,shift_id,goal_id)
        JOIN plan_run r USING(plan_id,shift_id)
        JOIN plan_goal g USING(plan_id,goal_id,team,shift_id)
        JOIN plan_goal_unit u USING(unit_id,goal_id,phase_id,line,spm,tier)
        WHERE r.purpose='EXECUTABLE'
    """):
        goal, unit, pid, phase = u["goal_id"], u["unit_id"], u["plan_id"], u["phase_id"]
        check(goal == digest_id("GOAL", (pid, u["team"], u["shift_id"])))
        check(unit == digest_id("UNIT", (goal, phase, u["segment"])))
        check(u["grading_policy_id"] == grading().policy_id and u["origin"] == "planned")
        segments = assignments[pid, phase]
        segment = u["segment"] if u["segment"] is not None else 1
        check(1 <= segment <= len(segments) and (len(segments) == 1) == (u["segment"] is None))
        a = segments[segment - 1]
        check(all(a[k] == u[k] for k in ("team", "shift_id", "phase_id", "line", "tier", "spm")))
        groups[goal, u["membership_sha"], u["b0"]].append(
            (a["start"], a["assignment_id"], unit, Fraction(u["spm"]))
        )
        total += 1
        if segment == len(segments):
            check(unit not in final)
            final[unit] = (u, a)
    check(total == db.execute("SELECT COUNT(*) FROM perf_unit").fetchone()[0])
    for (_, sha, b0), members in groups.items():
        check(content_sha256(tuple(x[2] for x in sorted(members))) == sha)
        check(sum(x[3] for x in members) == Fraction(b0))

    rows = []
    for obs in observations:
        check(obs["unit"] in final)
        u, a = final.pop(obs["unit"])
        check(
            (a["shift_id"], a["phase_id"], a["team"], a["assignment_id"], minute(a["end"]))
            == (obs["shift"], obs["phase"], obs["team"], obs["assignment"], obs["finish"])
        )
        for successor, start, _, shift in obs["successors"]:
            check((a["plan_id"], successor) in assignments)
            other = assignments[a["plan_id"], successor][0]
            check(other["line"] == a["line"] and other["team"] != a["team"])
            check(shift == other["shift_id"] and start == minute(other["start"]))
        band, due, _ = slack.handoff(obs)
        rows.append(
            {
                **{
                    k: u[k]
                    for k in (
                        "team",
                        "shift_id",
                        "unit_id",
                        "phase_id",
                        "tier",
                        "status",
                        "plan_id",
                        "goal_id",
                        "tier_reason",
                        "stored_score",
                        "segment",
                        "membership_sha",
                    )
                },
                **{k: a[k] for k in ("line", "soi", "job", "assignment_id", "phase_kind")},
                "cut": order[u["shift_id"]] + 1,
                "relieved": bool(u["relieved"]),
                "slack_minutes": None if due is None else due - obs["finish"],
                "band": band,
                "finish_minute": obs["finish"],
                "required_finish": due,
            }
        )
    check(not final)
    return rows, {"nonempty_goals": len(groups), "units": total, "final_segments": len(rows)}


def histories(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["line"], row["job"], row["phase_id"]].append(row)
    for group in grouped.values():
        group.sort(key=lambda r: r["cut"])
        for k in ("cut", "plan_id", "shift_id", "goal_id", "unit_id"):
            check(len({r[k] for r in group}) == len(group))
        check(len({(r["soi"], r["phase_kind"]) for r in group}) == 1)
    return grouped


def changes(groups):
    counts = Counter()
    directions = Counter()
    examples = []
    touched = defaultdict(set)
    latest = Counter()
    for key, group in sorted(groups.items()):
        for earlier in group[:-1]:
            older, newest = earlier["slack_minutes"], group[-1]["slack_minutes"]
            latest["changed_minutes"] += None not in (older, newest) and older != newest
            latest["changed_availability"] += (older is None) != (newest is None)
            latest["changed_must"] += (earlier["tier"] == "MUST") != (group[-1]["tier"] == "MUST")
            latest["changed_tier"] += earlier["tier"] != group[-1]["tier"]
        for a, b in pairwise(group):
            x, y = a["slack_minutes"], b["slack_minutes"]
            known = x is not None and y is not None
            tier = a["tier"] != b["tier"]
            must = (a["tier"] == "MUST") != (b["tier"] == "MUST")
            different = known and x != y
            events = {
                "reissued": True,
                "tier_changed": tier,
                "must_changed": must,
                "slack_comparable": known,
                "minutes_changed": different,
                "minutes_and_must_changed": different and must,
                "availability_changed": (x is None) != (y is None),
                "neither_measured": x is None and y is None,
                "prior_missed": a["status"] == "MISSED",
                "miss_then_comparable": a["status"] == "MISSED" and known,
                "miss_then_minutes_changed": a["status"] == "MISSED" and different,
                "miss_then_must_changed": a["status"] == "MISSED" and must,
                "prior_already_done": a["status"] == "DONE_BEFORE_SHIFT",
                "prior_earned": a["status"] == "EARNED",
                "nonadjacent": b["cut"] > a["cut"] + 1,
            }
            for event, flag in events.items():
                if flag:
                    counts[event] += 1
                    touched[event].add(key)
            if must:
                directions["entered" if b["tier"] == "MUST" else "left"] += 1
            if different and must and a["status"] == "MISSED" and b["status"] == "EARNED":
                examples.append((a, b))
    return {
        "distinct_phases": len(groups),
        "latest_overwrite": dict(latest),
        "transitions": dict(counts),
        "distinct_phases_affected": {k: len(v) for k, v in touched.items()},
        "must_transitions": dict(directions),
        "example": list(next((pair for pair in examples if pair[1]["slack_minutes"] == 0), examples[0]))
        if examples
        else None,
    }


def grade(path, groups):
    """Compare the exact demonstration result after tier changes on isolated copies."""
    policy = grading()
    check(
        canonical.attainment_weight(policy) == Fraction(4, 5)
        and canonical.adherence_weight(policy) == Fraction(1, 5)
    )
    latest = {u["unit_id"]: history[-1]["tier"] for history in groups.values() for u in history}
    counts = Counter()
    seen, teams = set(), set()
    for fact in read_sim(path):
        check((fact.team, fact.shift_id) not in teams)
        teams.add((fact.team, fact.shift_id))
        counts[fact.stored_status] += 1
        original = score(extended(fact), SC0, policy)
        check((original.status, original.rounded) == (fact.stored_status, fact.stored_score))
        revised = []
        for u in fact.units:
            if u.unit_id in latest:
                check(u.unit_id not in seen)
                seen.add(u.unit_id)
            revised.append(replace(u, tier=latest.get(u.unit_id, u.tier)))
        counts["latest_tier_misbindings"] += sum(
            a.tier != b.tier for a, b in zip(fact.units, revised, strict=True)
        )
        counts["affected_team_shifts"] += tuple(revised) != fact.units
        check(score(extended(replace(fact, units=tuple(revised))), SC0, policy) == original)
        flipped = tuple(replace(u, tier="PLAN" if u.tier == "MUST" else "MUST") for u in fact.units)
        check(score(extended(replace(fact, units=flipped)), SC0, policy) == original)
    check(seen == latest.keys() and counts["demonstration"] + counts["neutral"] == len(teams) == 186)
    return {**counts, "sc0_changes_latest": 0, "sc0_changes_inverted_must": 0}


def run(root):
    if not __debug__:
        raise RuntimeError("Archived checks require assertions")
    baseline = root / "baseline"
    reference = compare.compare(baseline / "floor.db", baseline / "run.json")
    check(reference == json.loads((ARCHIVE / "paired.json").read_bytes()))
    captures = slack.compare(root)
    check(captures == json.loads((ARCHIVE / "slack.json").read_bytes()))
    result = {"synthetic": True, "seed": slack.SEED, "aircraft": 50, "cuts": 6}
    for arm in ARMS:
        path = root / arm / "floor.db"
        observations = json.loads((root / arm / "observations.json").read_bytes())
        check(content_sha256(observations) == captures[arm]["capture_sha256"])
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            rows, counts = bind(db, observations)
        groups = histories(rows)
        transitions = changes(groups)
        replay = grade(path, groups)
        check(replay["latest_tier_misbindings"] == transitions["latest_overwrite"]["changed_tier"])
        result[arm] = {
            **counts,
            **transitions,
            "grade_replay": replay,
            "bindings_sha256": content_sha256(sorted(rows, key=lambda x: x["unit_id"])),
            "capture_sha256": captures[arm]["capture_sha256"],
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.root), sort_keys=True, indent=2))
