"""Combine synthetic windows at equal weight and compare choices within each window."""

import json
from collections import Counter
from fractions import Fraction as F
from pathlib import Path

from focus.codec import strict_loads
from focus.performance.score import round_half_up

from .comparison import POLICIES

HERE = Path(__file__).resolve().parent


def dollars(cents):
    return str(round_half_up(cents / 100, 2))


def comparison(rows, label, control):
    # Keep the three outcomes for the same fleet together for sensitivity analysis.
    diffs = [
        [F(option[label]) - F(option[control]) for option in row["excess_cents"].values()]
        for row in rows
    ]
    gaps = [sum(d) for d in diffs]
    all_windows = sum(gaps)
    remaining = [(all_windows - gap) / (3 * (len(rows) - 1)) for gap in gaps]
    return {
        "cheaper": sum(delta < 0 for d in diffs for delta in d),
        "dearer": sum(delta > 0 for d in diffs for delta in d),
        "same": sum(delta == 0 for d in diffs for delta in d),
        "mean_difference_usd": dollars(all_windows / (3 * len(rows))),
        "omit_one_fleet_usd": [dollars(min(remaining)), dollars(max(remaining))],
    }


def report():
    docs = [strict_loads((HERE / file).read_bytes()) for file in ("capacity.json", "variable.json")]
    rows = [row for doc in docs for row in doc["fleet_results"]]
    n = len(rows) * 3
    if len({row["seed"] for row in rows}) != len(rows):
        raise ValueError("DUPLICATE_FLEETS")
    results = {}
    for label in POLICIES:
        totals = Counter()
        gaps = Counter()
        for doc in docs:
            combined = doc["combined"]
            data = combined["splits"][label]
            totals.update(data["counts"])
            for mode in ("best", "uniform", "worst"):
                gaps[mode] += F(data[f"mean_{mode}_regret_cents"]) * combined["windows"]
        pairs = sum(totals[key] for key in ("correct", "reversed", "tie"))
        results[label] = {
            "unequal_cost_pairs": pairs,
            "correct": totals["correct"],
            "reversed": totals["reversed"],
            "ties": totals["tie"],
            "reversal_percent": str(round_half_up(F(100 * totals["reversed"], pairs), 2)),
            "equal_effort_reversed": totals["equal_minutes_reversed"],
            "equal_effort_tie": totals["equal_minutes_tie"],
            "equal_effort_correct": totals["equal_minutes_correct"],
            "all_highest_costlier": totals["all_leaders_costlier"],
            "at_least_one_highest_costlier": totals["some_leader_costlier"],
            "mean_excess_usd": {k: dollars(v / n) for k, v in gaps.items()},
            "vs_current": comparison(rows, label, "80/20"),
        }
    return {
        "synthetic": True,
        "policy_changed": False,
        "fleets": len(rows),
        "windows": n,
        "splits": results,
        "75_vs_70": comparison(rows, "75/25", "70/30"),
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True))
