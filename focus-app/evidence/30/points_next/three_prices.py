"""Exact cost-order test. Only the offline test oracle enumerates alternatives."""

import json
from collections import Counter
from fractions import Fraction
from itertools import combinations
from pathlib import Path

from focus.performance import score
from tools.scoring_lab.facts import grading
from tools.scoring_lab.three_prices import protected_points

from . import checkpoints, slots

HERE = Path(__file__).parent


def price_one(row, fleet, scale):
    from dataclasses import replace

    if len(row) != 6 or sum(row) > slots.CAPACITY:
        raise ValueError("BAD_CHOICE")
    selected = set()
    lines = list(fleet)
    for i, value in enumerate(row):
        if value and value not in checkpoints.STEPS[i]:
            raise ValueError("UNKNOWN_WORK")
        item = lines[i]
        if value == item.job.spm:
            selected.add(item.job.key)
        else:
            lines[i] = replace(item, backup_finish=item.backup_finish - value)
    matrix = slots.matrix(lines, selected, scale)
    total, _, _, _ = slots.certify(matrix)
    return total


def calculate(goal, row, planned, observed, idle):
    paid = sum(min(a, b) for a, b in zip(row, goal, strict=True))
    result = score.formula(sum(goal), 0, paid, sum(row) - paid, 0, grading())
    return protected_points(
        planned=planned,
        observed=observed,
        idle=idle,
        execution=result.final,
        comparable=True,
        certified=True,
    )


def report():
    # Only these three inputs enter the direct calculation. The goal is the
    # already established optimum in the bounded shared-inspector experiment.
    from math import lcm
    from time import perf_counter_ns

    fleet = slots.inputs()
    scale = lcm(*(line.job.rate_cents.denominator for line in fleet))
    goal = (20, 40, 30, 0, 0, 10)
    observed = (20, 20, 0, 60, 0, 0)
    empty = (0,) * 6
    start = perf_counter_ns()
    planned, idle, actual = [price_one(state, fleet, scale) for state in (goal, empty, observed)]
    direct = calculate(goal, observed, planned, actual, idle)
    end = perf_counter_ns()
    # Independent exhaustive archive is for evaluation only.
    data = json.loads((HERE / "checkpoints.json").read_bytes())
    prices, points, displayed = {}, {}, {}
    counts = Counter()
    unit = scale * 1440
    if Fraction(planned, unit) != Fraction(data["best_cents"]) or list(goal) != data["goal"]:
        raise ValueError("INVALID_PLAN")
    for record in data["rows"]:
        row = tuple(record["verified"])
        p = planned + Fraction(record["extra_cents"]) * unit
        if p.denominator != 1:
            raise ValueError("OFF_GRID")
        prices[row] = p.numerator
        points[row] = calculate(goal, row, planned, p.numerator, idle)
        displayed[row] = score.round_half_up(points[row], 1)
    if prices[empty] != idle or prices[observed] != actual or direct != points[observed]:
        raise ValueError("MISMATCH")
    for x, y in combinations(prices, 2):
        cheaper, other = sorted((x, y), key=prices.get)
        if prices[cheaper] == prices[other]:
            counts["equal_prices"] += 1
            counts["execution_hidden"] += points[x] != points[y] and displayed[x] == displayed[y]
            continue
        counts["different_prices"] += 1
        counts["wrong_exact_order"] += points[cheaper] <= points[other]
        counts["display_ties"] += displayed[x] == displayed[y]
    return {
        "synthetic": True,
        "adopted": False,
        "units_per_cent": unit,
        "goal": goal,
        "observed": observed,
        "planned": planned,
        "idle": idle,
        "actual": actual,
        "direct": str(direct),
        "display": str(displayed[observed]),
        "three_matches_ns": end - start,
        "counts": dict(counts),
        "indistinguishable_from_full_plan": sum(v == 100 for v in displayed.values()) - 1,
    }


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, indent=2))
