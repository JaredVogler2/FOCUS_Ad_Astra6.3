"""Rebuild all 30 joint outcomes and study the incentive to change one's work."""

import json
from collections import Counter
from fractions import Fraction
from itertools import combinations

from focus.performance.score import round_half_up
from tools.scoring_lab.joint import JointWindow, Withheld

from .decision import label
from .team_slots import study


def dollars(cents):
    return f"{round_half_up(cents / 100, 2):,.2f}"


def tenths(shares, display):
    """Apportion the display remainder once with a deterministic job-ID tie break."""
    exact = {job: 10 * v.points for job, v in shares.items()}
    units = {job: int(v) for job, v in exact.items()}
    extra = int(display * 10) - sum(units.values())
    order = sorted(units, key=lambda j: (units[j] - exact[j], j))
    if extra < 0 or extra > len(order):
        raise ValueError("CANNOT_RECONCILE_DISPLAY")
    for job in order[:extra]:
        units[job] += 1
    return {j: f"{v // 10}.{v % 10}" for j, v in units.items()}


def window():
    teams, budgets, minutes, plan, costs = study()
    menus = {
        team: {
            frozenset(option)
            for size in range(len(jobs) + 1)
            for option in combinations(sorted(jobs), size)
            if sum(minutes[j] for j in option) <= budgets[team]
        }
        for team, jobs in teams.items()
    }
    trial = JointWindow(
        plan=plan, minutes=minutes, menus=menus, costs=costs, certified=True, cleared=True
    )
    return trial, menus, budgets, minutes


def report():
    trial, menus, budgets, minutes = window()
    table = trial.comparison
    outcomes = {}
    choices = sorted(table.costs, key=label)
    stats = Counter()
    for done in choices:
        result = table.points(done)
        parts = trial.explain(done)
        separate = sum(
            table.costs[(table.plan - jobs) | (done & jobs)] - table.costs[table.plan]
            for jobs in trial.owners.values()
        )
        delta = separate - result.cost_above_plan_cents
        stats["overstated" if delta > 0 else "understated" if delta < 0 else "same"] += 1
        row = {
            "display": str(result.displayed),
            "points": str(result.exact),
            "cost_cents": str(table.costs[done]),
            "loss_usd": dollars(result.cost_above_plan_cents),
            "separate_usd": dollars(separate),
            "error_cents": str(delta),
            "job_points": tenths(parts.earned, result.displayed),
            "teams": {},
        }
        outcomes[label(done)] = row
        for name in ("earned", "missed", "recovered"):
            row[name] = {
                k: {"points": str(v.points), "cents": str(v.cents)}
                for k, v in getattr(parts, name).items()
            }
        for team, jobs in trial.owners.items():
            group = {"review": None, "display": None, "points": None}
            row["teams"][team] = group
            group["share"] = str(sum(v.points for j, v in parts.earned.items() if j in jobs))
            try:
                points = trial.team_points(team, done)
            except Withheld as exc:
                if str(exc) not in ("ORDER_CHANGED", "BETTER_THAN_PLAN"):
                    raise
                group["review"] = str(exc)
                stats[str(exc)] += 1
            else:
                group.update(display=str(points.displayed), points=str(points.exact))
                stats["retained"] += 1

    def compare(metric, a, b):
        stats[metric + "_compared"] += 1
        if a < b:
            stats[metric + "_reversed"] += 1
        if a == b:
            stats[metric + "_tied"] += 1

    for pair in combinations(choices, 2):
        a, b = sorted(pair, key=table.costs.get)
        if table.costs[a] == table.costs[b]:
            stats["same_cost"] += 1
            continue
        pa, pb = table.points(a), table.points(b)
        compare("execution", pa.execution, pb.execution)
        compare("joint", pa.exact, pb.exact)
        compare("display", pa.displayed, pb.displayed)
        for team, jobs in trial.owners.items():
            if a - jobs != b - jobs:
                continue
            left, right = (outcomes[label(x)]["teams"][team] for x in (a, b))
            compare("share", Fraction(left["share"]), Fraction(right["share"]))
            if left["review"] or right["review"]:
                stats["pair_needs_review"] += 1
                continue
            compare("team", Fraction(left["points"]), Fraction(right["points"]))
    for name in ("execution", "joint", "display", "share", "team"):
        for suffix in ("tied", "reversed"):
            stats.setdefault(name + "_" + suffix, 0)
    return {
        "synthetic": True,
        "adopted": False,
        "aircraft": 50,
        "minutes": minutes,
        "plan": label(table.plan),
        "budgets": budgets,
        "teams": {k: sorted(map(label, v), key=lambda j: (len(j), j)) for k, v in menus.items()},
        "outcomes": outcomes,
        "stats": dict(stats),
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True))
