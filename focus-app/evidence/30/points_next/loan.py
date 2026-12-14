"""A flexible second mechanic changes the joint menu even at equal staffing."""

import json
from collections import defaultdict
from fractions import Fraction
from functools import cache
from itertools import combinations, product
from math import lcm

from tools.scoring_lab.fleet_choice import Comparison, Withheld

from . import slots, team_slots
from .decision import label
from .joint_study import dollars


def assignments(*, flexible, walk):
    """Exact two-person assignments, with no splitting and fixed QA handoff.

    Both people have 60 minutes available. The second mechanic may start at
    either team. Every move between two jobs consumes the same number of minutes.
    Each job has its own aircraft. No trip is needed to reach the initial job.
    """
    jobs = {line.job.key: line.job.spm for line in slots.inputs() if line.job.spm}
    people = {"M1": set("ABC"), "M2": set("ABCDEF" if flexible else "DEF")}
    options = defaultdict(list)
    for choices in product((None, *people), repeat=len(jobs)):
        allocation = dict(zip(sorted(jobs), choices, strict=True))
        done = frozenset(j for j, who in allocation.items() if who)
        crews = {}
        for person, qualified in people.items():
            work = {j for j, who in allocation.items() if who == person}
            load = sum(jobs[j] for j in work) + max(0, len(work) - 1) * walk
            if work - qualified or load > 60:
                break
            crews[person] = label(work)
        else:
            options[done].append(crews)
    return dict(options)


@cache
def certificates():
    source = slots.inputs()
    divisor = lcm(*(x.job.rate_cents.denominator for x in source))
    result = {}
    for choice in assignments(flexible=True, walk=0):
        value, cols, u, v = slots.certify(slots.matrix(source, choice, divisor))
        result[choice] = (
            Fraction(value, divisor * 1440),
            tuple(cols),
            tuple(Fraction(i, divisor * 1440) for i in u),
            tuple(Fraction(i, divisor * 1440) for i in v),
        )
    return result


def make(feasible, plan=None):
    minutes = {line.job.key: line.job.spm for line in slots.inputs() if line.job.spm}
    costs = {s: certificates()[s][0] for s in feasible}
    if plan is None:
        plan = min(costs, key=lambda s: (costs[s], -sum(minutes[j] for j in s), label(s)))
    return Comparison(
        plan=plan, minutes=minutes, feasible=set(feasible), costs=costs, certified=True, cleared=True
    )


def experiment(walk):
    fixed = assignments(flexible=False, walk=walk)
    shared = assignments(flexible=True, walk=walk)
    baseline, changed = make(fixed), make(shared)
    if not walk:
        assert baseline.costs == team_slots.study()[-1]
    stale = None
    try:
        make(shared, baseline.plan)
    except Withheld as exc:
        stale = str(exc)
    prices = changed.costs
    outcomes = {}
    for done in sorted(shared, key=label):
        score = changed.points(done)
        shares = changed.allocate(done)
        if sum(shares.values()) != score.exact:
            raise ValueError("DOES_NOT_RECONCILE")
        outcomes[label(done)] = {
            "choices": shared[done],
            "extra_cents": str(score.cost_above_plan_cents),
            "points": str(score.exact),
            "display": str(score.displayed),
            "shares": {k: str(v) for k, v in shares.items()},
        }
    pairs = wins = ties = misses = 0
    for a, b in combinations(prices, 2):
        if prices[a] == prices[b]:
            continue
        pairs += 1
        x, y = (changed.points(c) for c in sorted((a, b), key=prices.get))
        wins += x.exact > y.exact
        ties += x.displayed == y.displayed
        misses += x.execution < y.execution
    return {
        "transfer_minutes": walk,
        "fixed_choices": len(fixed),
        "shared_choices": len(shared),
        "shared_assignments": sum(map(len, shared.values())),
        "fixed_plan": label(baseline.plan),
        "shared_plan": label(changed.plan),
        "fixed_plan_overhead_dollars": dollars(prices[baseline.plan] - prices[changed.plan]),
        "old_plan_in_new_menu": stale or "STILL_MINIMUM",
        "unequal_cost_pairs": pairs,
        "exact_cheaper_wins": wins,
        "execution_reversals": misses,
        "display_ties": ties,
        "outcomes": outcomes,
    }


def report():
    return {
        "synthetic": True,
        "approved": False,
        "aircraft": len(slots.LINES),
        "experiments": [experiment(walk) for walk in (0, 5, 10)],
    }


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, indent=2))
