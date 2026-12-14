"""Compare 1,200 possible histories of two disjoint 50-aircraft delivery cohorts."""

import json
from collections import Counter
from fractions import Fraction
from itertools import combinations, product

from focus.performance.score import round_half_up
from tools.scoring_lab.period import Period, Window

from . import joint_study, slots
from .decision import build, label


def cohorts():
    # Use independent copies of the same calendar and rates. The generated
    # delivery identifiers are distinct only by construction. No real dates
    # or line identifiers here can prove that two shift forecasts are disjoint.
    first = build(slots.fleet())
    second = joint_study.window()[0].comparison
    return tuple(
        Window(key, frozenset(f"{key}-{line}" for line in slots.LINES), table)
        for key, table in (("early", first), ("late", second))
    )


def histories():
    windows = cohorts()
    period = Period(windows, required=frozenset(("early", "late")), independent=True)
    tables = [window.table for window in windows]
    units = [{c: t.points(c) for c in t.costs} for t in tables]
    for a, b in product(*[sorted(t.costs, key=label) for t in tables]):
        x, y = units[0][a], units[1][b]
        pooled = period.points({"early": a, "late": b}, unchanged=True)
        weighted = (x.exact * tables[0].expected + y.exact * tables[1].expected) / period.expected
        yield {
            "early": label(a),
            "late": label(b),
            "cents": pooled.cost_above_plan_cents,
            "execution": pooled.execution,
            "average": (x.exact + y.exact) / 2,
            "weighted": weighted,
            "pooled": pooled.exact,
            "displayed": Fraction(pooled.displayed),
        }


def describe(row):
    return {
        **{k: str(v) for k, v in row.items()},
        "dollars": str(round_half_up(row["cents"] / 100, 2)),
    }


def report():
    rows = list(histories())
    totals = Counter()
    methods = ("average", "weighted", "execution", "pooled", "displayed")

    # Convert exact values to dense integer ranks, retaining ties. This avoids
    # large-denominator rational arithmetic in the pairwise audit.
    def ranks(key):
        index = {v: i for i, v in enumerate(sorted({r[key] for r in rows}))}
        return [index[r[key]] for r in rows]

    order = sorted(range(len(rows)), key=lambda i: rows[i]["cents"])
    costs = ranks("cents")
    scores = {k: ranks(k) for k in methods}
    counts = {k: {"reversed": 0, "tied": 0} for k in methods}
    example = None
    for i, j in combinations(order, 2):
        if costs[i] == costs[j]:
            totals["equal_cost"] += 1
            if (scores["execution"][i] - scores["execution"][j]) * (
                scores["pooled"][i] - scores["pooled"][j]
            ) < 0:
                raise ValueError("TIE_BREAK_REVERSED")
            continue
        totals["different_cost"] += 1
        for k, values in scores.items():
            if values[i] < values[j]:
                counts[k]["reversed"] += 1
            elif values[i] == values[j]:
                counts[k]["tied"] += 1
        if (
            scores["average"][i] < scores["average"][j]
            and scores["weighted"][i] < scores["weighted"][j]
        ) and (example is None or rows[j]["cents"] - rows[i]["cents"] > example[0]):
            example = (rows[j]["cents"] - rows[i]["cents"], i, j)
    gap, i, j = example
    return {
        "synthetic": True,
        "adopted": False,
        "disjoint_cohorts": 2,
        "aircraft_per_cohort": len(slots.LINES),
        "histories": len(rows),
        "distinct_costs": len(set(costs)),
        "pairs": dict(totals),
        "methods": counts,
        "largest_joint_reversal": {
            "cheaper": describe(rows[i]),
            "costlier": describe(rows[j]),
            "difference_dollars": str(round_half_up(gap / 100, 2)),
        },
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True))
