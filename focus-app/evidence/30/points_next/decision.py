"""Reproducible, synthetic, read-only comparison of single-score methods."""

import json
from collections import Counter
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path

from focus.performance.score import round_half_up
from tools.scoring_lab.fleet_choice import Comparison, Withheld

from . import oracle, slots

HERE = Path(__file__).parent


def build(case, approved=frozenset()):
    minutes = {j.key: j.spm for j in case.jobs}
    feasible = {
        frozenset(s)
        for n in range(len(minutes) + 1)
        for s in combinations(sorted(minutes), n)
        if sum(minutes[k] for k in s) <= case.capacity
    }
    return Comparison(
        plan=case.plan,
        minutes=minutes,
        feasible=feasible,
        costs=case.costs,
        cleared=True,
        certified=True,  # Only exhaustive, fixed-booking or independently certified matching fixtures.
        approved=approved,
    )


def label(done):
    return "".join(sorted(done))


def ledger(case):
    table = build(case)
    rows = {}
    for done in case.costs:
        p = table.points(done)
        credit = table.allocate(done)
        rows[label(done)] = {
            "planned_spm": str(table.work(done & case.plan)),
            "extra_spm": str(table.work(done - case.plan)),
            "loss_cents": str(p.cost_above_plan_cents),
            "current": str(round_half_up(p.execution, 1)),
            "candidate": str(p.displayed),
            "exact": str(p.exact),
            "contributions": {k: str(v) for k, v in credit.items()},
        }
    return {"plan": label(case.plan), "outcomes": rows}


def check_impact():
    # Impose a next-shift floor for each missing work package. The reference
    # optimizer is heuristic. Even a plausible table is ineligible without proof.
    data = json.loads((HERE / "impact.json").read_bytes())
    if not data["synthetic"]:
        raise ValueError("SYNTHETIC_ONLY")
    jobs = data["frozen"]["jobs"]
    baseline = sum(F(r[-1]) for r in data["baseline"].values())
    plan = frozenset(jobs)
    prices = {plan: baseline}
    for held, row in data["runs"].items():
        prices[plan - set(held)] = baseline + F(row["net_cents"])
    try:
        Comparison(
            plan=plan,
            minutes={k: F(v["spm"]) for k, v in jobs.items()},
            feasible={frozenset(s) for n in range(len(plan) + 1) for s in combinations(plan, n)},
            costs=prices,
            cleared=True,
            certified=False,
        )
    except Withheld as exc:
        return str(exc)
    raise AssertionError("UNCERTIFIED_PRICE_ACCEPTED")


def compare(cases):
    stats = Counter()
    for case in cases:
        table = build(case)
        scores = {s: table.points(s) for s in case.costs}
        stats["contexts"] += 1
        if scores[case.plan].exact != 100 or scores[frozenset()].exact != 0:
            raise ValueError("UNEXPECTED_ANCHORS")
        stats["choices"] += len(scores)
        for lhs, rhs in combinations(scores, 2):
            a, b = scores[lhs], scores[rhs]
            if a.cost_above_plan_cents == b.cost_above_plan_cents:
                stats["equal_cost"] += 1
                if (a.execution - b.execution) * (a.exact - b.exact) < 0:
                    stats["execution_reversed_at_equal_cost"] += 1
                continue
            stats["different_cost"] += 1
            better, worse = sorted((a, b), key=lambda p: p.cost_above_plan_cents)
            winner, loser = (lhs, rhs) if better is a else (rhs, lhs)
            if table.work(winner) == table.work(loser) and table.work(winner & case.plan) < table.work(
                loser & case.plan
            ):
                stats["lower_cost_with_less_planned_at_same_output"] += 1
            for method in ("execution", "exact", "displayed"):
                delta = getattr(better, method) - getattr(worse, method)
                if delta <= 0:
                    stats[method + ("_reversed" if delta < 0 else "_tied")] += 1

        for done, value in scores.items():
            if value.exact == 100:
                stats["full_points"] += 1
            for key in done:
                if scores[done - {key}].exact > value.exact:
                    stats["extra_completion_hurts"] += 1
            # Check the special case of equal-minute, one-for-one substitutions.
            for off in sorted(done - case.plan):
                for planned in sorted(case.plan - done):
                    if table.minutes[off] != table.minutes[planned]:
                        continue
                    other = done - {off} | {planned}
                    stats["equal_work_swaps"] += 1
                    if value.exact > scores[other].exact:
                        stats["substitute_beats_planned"] += 1
                        if value.cost_above_plan_cents >= scores[other].cost_above_plan_cents:
                            stats["unjustified_swap"] += 1
        # Simulate a reviewed blocker preventing a single planned operation this shift.
        for approved in sorted(case.plan):
            try:
                adjusted = build(case, frozenset({approved}))
            except Withheld as exc:
                stats["excusal_" + str(exc)] += 1
                continue
            # Negative control. Rebuilding the scale can harm an excused team.
            rebased = Comparison(
                plan=adjusted.plan,
                minutes=table.minutes,
                feasible=set(adjusted.costs),
                costs=adjusted.costs,
                certified=True,
                cleared=True,
            )
            for done in adjusted.costs:
                stats["excusal_comparisons"] += 1
                if scores[done].exact > rebased.points(done).exact:
                    stats["rebased_excusal_lower"] += 1
                if scores[done].exact > adjusted.points(done).exact:
                    stats["excusal_lower"] += 1
    for name in (
        "displayed_tied",
        "displayed_reversed",
        "exact_tied",
        "exact_reversed",
        "execution_reversed_at_equal_cost",
        "extra_completion_hurts",
        "unjustified_swap",
        "excusal_lower",
        "rebased_excusal_lower",
        "substitute_beats_planned",
    ):
        stats.setdefault(name, 0)
    return stats


def report():
    fixture = slots.fleet()
    return {
        "synthetic": True,
        "adopted": False,
        "grid": compare(oracle.heldout()),
        "shared_qa_50": compare([fixture]),
        "heuristic_50": check_impact(),
        "examples": {case.name: ledger(case) for case in (*oracle.examples(), fixture)},
    }


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, indent=2))
