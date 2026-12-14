"""Move one external prerequisite by one QA slot. Never revise the frozen grade."""

import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from fractions import Fraction
from itertools import combinations
from math import lcm

from tools.scoring_lab.fleet_choice import Withheld

from . import slots
from .decision import build, label


def reprice(line):
    """Every changed matching carries a newly checked equality to its dual bound."""
    source = slots.inputs()
    lines = [replace(x, ready=x.ready + slots.QA) if x.job.line == line else x for x in source]
    scale = lcm(*(item.job.rate_cents.denominator for item in lines))
    if sum(a != b for a, b in zip(source, lines, strict=True)) != 1:
        raise ValueError("EXPECTED_ONE_DELAY")
    return {
        done: Fraction(slots.certify(slots.matrix(lines, done, scale))[0], scale * 1440)
        for done in slots.fleet().costs
    }


def review(case, findings):
    table = build(case)
    alternatives = [
        {s: cost + Fraction(row["increase_cents"].get(label(s), "0")) for s, cost in case.costs.items()}
        for row in findings
    ]
    stable = []
    for done in case.costs:
        try:
            result = table.reviewed_points(done, alternatives=alternatives, certified=True)
        except Withheld as exc:
            if str(exc) != "ORDER_CHANGED":
                raise
        else:
            if result != table.points(done):
                raise ValueError("FROZEN_SCORE_CHANGED")
            stable.append(label(done))
    return sorted(stable)


def audit():
    case = slots.fleet()
    table = build(case)
    scores = {d: table.points(d).exact for d in case.costs}
    pairs = [(a, b) for a, b in combinations(case.costs, 2) if case.costs[a] != case.costs[b]]
    findings = []
    any_flip = set()
    with ProcessPoolExecutor(max_workers=3) as workers:
        for line, prices in zip(slots.LINES, workers.map(reprice, slots.LINES), strict=True):
            if any(prices[d] < cost for d, cost in case.costs.items()):
                raise ValueError("EARLIER_FINISH_REQUIRED")
            # Compare pre-shift points against the new feasible cost table.
            flips = {(a, b) for a, b in pairs if (scores[a] - scores[b]) * (prices[a] - prices[b]) > 0}
            any_flip.update(flips)
            findings.append(
                {
                    "line": line,
                    "reversals": len(flips),
                    "now_tied": sum(prices[a] == prices[b] for a, b in pairs),
                    "plan_still_best": prices[case.plan] == min(prices.values()),
                    "acf_minus_ab_cents": str(prices[frozenset("ACF")] - prices[frozenset("AB")]),
                    "increase_cents": {
                        label(d): str(price - case.costs[d])
                        for d, price in prices.items()
                        if price != case.costs[d]
                    },
                }
            )
    checked = review(case, findings)
    return {
        "unchanged_if_all_scenarios_plausible": checked,
        "synthetic": True,
        "minutes": slots.QA,
        "comparisons_per_scenario": len(pairs),
        "distinct_pairs_reversed": len(any_flip),
        "total_reversals": sum(r["reversals"] for r in findings),
        "scenarios_with_reversals": sum(bool(r["reversals"]) for r in findings),
        "scenarios_requiring_plan_review": sum(not r["plan_still_best"] for r in findings),
        "lines": findings,
    }


if __name__ == "__main__":
    print(json.dumps(audit(), sort_keys=True, indent=2))
