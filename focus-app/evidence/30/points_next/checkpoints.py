"""Offline comparison of verified partial work competing for a shared QA calendar."""

import json
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from functools import cache
from itertools import combinations, product
from math import lcm
from types import MappingProxyType

from focus.performance.score import policy_status
from tools.scoring_lab.facts import grading
from tools.scoring_lab.fleet_choice import Withheld, _intervals, _points
from tools.scoring_lab.precedence_credit import explain

from . import slots
from .joint_study import dollars

# The cut determines the only safe stopping points. One cumulative verified
# checkpoint per job can be counted. A later report does not add another job.
STEPS = ((20,), (20, 40), (10, 30), (30, 60), (15,), (10,))
KEYS = "ABCDEF"


def states():
    for row in product(*((0, *steps) for steps in STEPS)):
        if sum(row) <= slots.CAPACITY:
            yield row


def observed(events, *, closed):
    """A reconciled set of positive cumulative milestones from this fixed cut only."""
    if closed is not True:
        raise Withheld("REVIEW_OPEN")
    result = [0] * len(KEYS)
    for line, key, amount in events:
        if type(key) is not str or len(key) != 1 or key not in KEYS:
            raise Withheld("INVALID_CHECKPOINT")
        idx = KEYS.index(key)
        if (
            type(line) is not int
            or line != slots.LINES[idx]
            or type(amount) is not int
            or amount not in STEPS[idx]
        ):
            raise Withheld("INVALID_CHECKPOINT")
        result[idx] = max(result[idx], amount)
    if sum(result) > slots.CAPACITY:
        raise Withheld("CAPACITY_EXCEEDED")
    return tuple(result)


@cache
def price():
    fleet = slots.inputs()
    scale = lcm(*(item.job.rate_cents.denominator for item in fleet))
    assert tuple(j[-1] for j in STEPS) == slots.SPM
    costs, proofs = {}, {}
    for row in states():
        # Any remainder starts at the original backup start. Protected
        # reservations never migrate to another aircraft.
        lines = list(fleet)
        completed = set()
        for i, earned in enumerate(row):
            if earned == lines[i].job.spm:
                completed.add(lines[i].job.key)
            elif earned:
                lines[i] = replace(lines[i], backup_finish=lines[i].backup_finish - earned)
        matrix = slots.matrix(lines, completed, scale)
        total, assignment, u, v = slots.certify(matrix)
        costs[row] = Fraction(total, scale * 1440)
        proofs[row] = {"slots": assignment, "u": u, "v": v}
    return MappingProxyType(costs), proofs


def comparison():
    costs, proofs = price()
    goal = min(costs, key=lambda row: (costs[row], -sum(row), row))
    bands = _intervals(costs.values())
    policy = grading()
    if policy_status(policy) != "DEMONSTRATION":
        raise Withheld("DEMONSTRATION_ONLY")
    scores = {}
    for row, cost in costs.items():
        planned = sum(min(a, b) for a, b in zip(row, goal, strict=True))
        scores[row] = _points(
            policy, sum(goal), planned, sum(row) - planned, bands[cost], 100, cost - costs[goal]
        )
    return goal, scores, proofs


def shares(row, scores):
    # Keep the whole verified prefix together in every marginal comparison.
    # No permutation of the evidence is allowed to create a second job.
    jobs = frozenset(k for k, v in zip(KEYS, row, strict=True) if v)
    ledger = {}
    for n in range(len(jobs) + 1):
        for subset in combinations(sorted(jobs), n):
            prefix = tuple(v if k in subset else 0 for k, v in zip(KEYS, row, strict=True))
            ledger[frozenset(subset)] = scores[prefix].exact
    return explain(jobs, dict.fromkeys(jobs, frozenset()), ledger).shares


def closed_only(row):
    return tuple(v if v == steps[-1] else 0 for v, steps in zip(row, STEPS, strict=True))


def report():
    goal, scores, proofs = comparison()
    counts = Counter()
    rows = []
    examples = []
    for row, p in scores.items():
        collapsed = scores[closed_only(row)]
        partial = row != closed_only(row)
        savings = collapsed.cost_above_plan_cents - p.cost_above_plan_cents
        if savings < 0:
            raise Withheld("NEGATIVE_PROGRESS_REVIEW")
        if partial:
            counts["partial"] += 1
            counts["lower_cost" if savings else "same_cost"] += 1
        rows.append(
            {
                "verified": row,
                "extra_cents": str(p.cost_above_plan_cents),
                "execution": str(p.execution),
                "exact": str(p.exact),
                "display": str(p.displayed),
                "shares": {k: str(v) for k, v in shares(row, scores).items()},
                **proofs[row],
            }
        )
    for x, y in combinations(scores, 2):
        a, b = sorted((x, y), key=lambda r: scores[r].cost_above_plan_cents)
        diff = scores[b].cost_above_plan_cents - scores[a].cost_above_plan_cents
        if not diff:
            counts["equal_cost"] += 1
            continue
        counts["different_cost"] += 1
        for method, delta in (
            ("exact", scores[a].exact - scores[b].exact),
            ("display", scores[a].displayed - scores[b].displayed),
            ("execution", scores[a].execution - scores[b].execution),
            ("completed_only", scores[closed_only(a)].exact - scores[closed_only(b)].exact),
        ):
            counts[method + "_reversed"] += int(delta < 0)
            counts[method + "_tied"] += int(delta == 0)
        if (
            sum(a) == sum(b)
            and a != closed_only(a)
            and scores[closed_only(a)].exact < scores[closed_only(b)].exact
        ):
            examples.append((diff, a, b))
    gap, a, b = max(examples)
    return {
        "synthetic": True,
        "adopted": False,
        "steps": STEPS,
        "goal": goal,
        "best_cents": str(price()[0][goal]),
        "distinct_prices": len(set(price()[0].values())),
        "counts": dict(counts),
        "rows": rows,
        "equal_effort": {"cheaper": a, "costlier": b, "gap_usd": dollars(gap)},
    }


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, separators=(",", ":")))
