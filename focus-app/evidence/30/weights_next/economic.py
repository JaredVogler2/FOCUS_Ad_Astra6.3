"""Vary only D-27 weights. Pair choices within the same priced synthetic window.

Each eligible job is verified in full. There are no excusals or sequence charges.
Costs are exact fleet penalties, and each unordered pair is counted once. A
reversal means the costlier choice got a higher score. Compare one-decimal
scores, retaining exact-score counts for the historical reference.
"""

import json
from collections import Counter
from fractions import Fraction
from itertools import combinations
from pathlib import Path

from focus.performance import score

from ..points_next import oracle, slots
from .comparison import POLICIES

CONTROL = "80/20"
SPLITS = ("60/40", "65/35", "70/30", "75/25", CONTROL)
ORDER = ("correct", "tie", "reversed")
REFERENCE = Path(__file__).resolve().parents[1] / "points_next" / "decision.json"


def _effort(case):
    """Classify completed standard minutes against this context's frozen plan."""
    return {
        done: (
            sum(j.spm for j in case.jobs if j.key in done and j.key in case.plan),
            sum(j.spm for j in case.jobs if j.key in done and j.key not in case.plan),
        )
        for done in case.costs
    }


def _grade(case):
    effort = _effort(case)
    target = effort[case.plan][0]
    return {
        label: {
            done: score.formula(target, 0, planned, extra, 0, POLICIES[label])
            for done, (planned, extra) in effort.items()
        }
        for label in SPLITS
    }


def _order(lower_cost, higher_cost):
    if lower_cost == higher_cost:
        return "tie"
    return "correct" if lower_cost > higher_cost else "reversed"


def _ppm(numerator, denominator):
    # Ratio of summed cost gaps. Overlapping comparisons are not additive losses.
    return int(score.round_half_up(1_000_000 * numerator / denominator, 0)) if denominator else None


def compare(cases):
    comparisons = Counter()
    summary = {key: Counter() for key in SPLITS}
    gaps = {key: Counter() for key in SPLITS}
    total_gap = Fraction(0)
    for case in cases:
        grades = _grade(case)
        comparisons["contexts"] += 1
        comparisons["choices"] += len(case.costs)
        local = Counter()
        changed = set()
        comparisons["contexts_with_unequal_costs"] += len(set(case.costs.values())) > 1
        for first, second in combinations(case.costs, 2):
            if case.costs[first] == case.costs[second]:
                comparisons["equal_cost"] += 1
                continue
            comparisons["different_cost"] += 1
            low, high = sorted((first, second), key=case.costs.get)
            gap = case.costs[high] - case.costs[low]
            total_gap += gap
            before = _order(grades[CONTROL][low].score, grades[CONTROL][high].score)
            for key, choices in grades.items():
                a, b = choices[low], choices[high]
                after = _order(a.score, b.score)
                summary[key]["exact_" + _order(a.final, b.final)] += 1
                summary[key][after] += 1
                summary[key][before + "_to_" + after] += 1
                if after != before:
                    changed.add(key)
                gaps[key][after] += gap
                local[key] += after == "reversed"
        for key, count in summary.items():
            count["contexts_with_any_ranking_change"] += key in changed
            delta = local[key] - local[CONTROL]
            count["fewer" if delta < 0 else "more" if delta else "same"] += 1
    splits = {}
    for key, count in summary.items():
        splits[key] = {
            "displayed": {r: count[r] for r in ORDER},
            "exact": {r: count["exact_" + r] for r in ORDER},
            "change_from_80": {a + "_to_" + b: count[a + "_to_" + b] for a in ORDER for b in ORDER},
            "contexts_with_any_ranking_change": count["contexts_with_any_ranking_change"],
            "contexts_by_reversals_vs_80": {r: count[r] for r in ("fewer", "same", "more")},
            "share_of_cost_gap_ppm": {r: _ppm(gaps[key][r], total_gap) for r in ORDER},
        }
    return {**comparisons, "splits": splits}


def examples(case, choices):
    grades, effort = _grade(case), _effort(case)
    return {
        name: {
            "planned_spm": effort[done][0],
            "extra_spm": effort[done][1],
            "above_plan_cents": str(case.loss(done)),
            "scores": {key: str(table[done].score) for key, table in grades.items()},
        }
        for name in choices
        for done in (frozenset(name),)
    }


def report():
    for label in SPLITS:
        policy = POLICIES[label]
        actual = (score.attainment_weight(policy), score.adherence_weight(policy))
        if score.policy_status(policy) != "DEMONSTRATION" or actual != tuple(
            Fraction(int(p), 100) for p in label.split("/")
        ):
            raise ValueError("INVALID_DEMONSTRATION_SPLIT")
    reference = json.loads(REFERENCE.read_bytes())
    fleet = slots.fleet()
    results = {"grid": compare(oracle.heldout()), "shared_qa_50": compare([fleet])}
    for name, item in results.items():
        counts = reference[name]
        exact = item["splits"][CONTROL]["exact"]
        if (
            any(item[k] != counts[k] for k in ("choices", "contexts", "equal_cost", "different_cost"))
            or exact["reversed"] != counts["execution_reversed"]
            or exact["tie"] != counts["execution_tied"]
        ):
            raise ValueError("ARCHIVED_EXECUTION_CONTROL_MISMATCH")
    return {
        "synthetic": True,
        "adopted": False,
        "control": CONTROL,
        "reference_matched": True,
        **results,
        "examples": {
            "qa50": examples(fleet, ("AB", "ACF", "CDF", "AD", "BCF", "AC", "DF", "BEF")),
            "short_gate": examples(oracle.examples()[0], ("A", "BCD")),
        },
    }


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, indent=2))
