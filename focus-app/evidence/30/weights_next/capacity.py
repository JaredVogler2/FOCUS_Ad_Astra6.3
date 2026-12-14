"""Hold each plan fixed, then reduce the mechanic window after the shift starts."""

import json
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
from itertools import combinations
from math import lcm
from random import Random

from focus.codec import canonical_bytes
from focus.performance.score import formula

from ..dated.audit import _prices
from ..points_next import slots
from .comparison import POLICIES
from .economic import _order, _ppm

WINDOWS = (60, 75, 90)
SEEDS = range(2601028, 2601076)


def fleet(seed, *, variable=False):
    """Vary airline mix and minutes remaining after shared inspection."""
    rng = Random(seed)
    prices = _prices(seed, slots.LINES)
    lines = []
    durations = Random(seed * 17)
    backup = slots.NEXT
    for line in slots.inputs():
        job = line.job
        customer, model, _, estimated, rate = prices[job.line]
        # Keep dates, mechanic time, backup windows, bookings and all release gates.
        changed = replace(job, rate_cents=rate, tail=max(15, job.tail + 15 * rng.randint(-12, 12)))
        if variable and changed.spm:
            changed = replace(changed, spm=durations.randrange(10, 61, 5))
            backup += changed.spm
            line = replace(line, backup_finish=backup)
        lines.append(replace(line, job=changed, customer=customer, model=model, estimated=estimated))
    return tuple(lines)


def priced(seed, *, variable=False):
    lines = fleet(seed, variable=variable)
    scale = lcm(*(line.job.rate_cents.denominator for line in lines))
    effort = {line.job.key: line.job.spm for line in lines if line.job.spm}
    costs = {}
    for count in range(len(effort) + 1):
        for combo in combinations(sorted(effort), count):
            if sum(effort[k] for k in combo) > slots.CAPACITY:
                continue
            done = frozenset(combo)
            total, *_ = slots.certify(slots.matrix(lines, done, scale))
            costs[done] = Fraction(total, scale * 1440)
    return effort, costs


def evaluate(minutes, costs, window):
    def work(jobs):
        return sum(minutes[k] for k in jobs)

    ordered = sorted(costs, key=lambda done: (costs[done], -work(done), sorted(done)))
    plan = ordered[0]
    target = work(plan)
    if target <= 0:
        raise ValueError("NO_OBLIGATION")
    # Never reset the goal to the best outcome under reduced capacity.
    available = [done for done in ordered if work(done) <= window]
    result = {
        "plan": "".join(sorted(plan)),
        "target": target,
        "choices": len(available),
        "splits": {},
    }
    for label, policy in POLICIES.items():
        scores = {
            s: formula(target, 0, work(s & plan), work(s - plan), 0, policy).score for s in available
        }
        high = max(scores.values())
        leaders = [s for s in available if scores[s] == high]
        regret = [costs[s] - costs[available[0]] for s in leaders]
        stats = Counter()
        gaps = Counter()
        for low, high in combinations(available, 2):
            gap = costs[high] - costs[low]
            if not gap:
                continue
            outcome = _order(scores[low], scores[high])
            stats[outcome] += 1
            gaps[outcome] += gap
            if work(high) == work(low):
                stats["equal_minutes_" + outcome] += 1
        result["splits"][label] = {
            "counts": dict(stats),
            "gaps": {k: str(v) for k, v in gaps.items()},
            "best_regret_cents": str(min(regret)),
            "worst_regret_cents": str(max(regret)),
            "mean_regret_cents": str(sum(regret) / len(regret)),
            "highest": ["".join(sorted(s)) for s in leaders],
        }
    return result


def summarize(cases):
    summary = {}
    for label in POLICIES:
        counts = Counter()
        gaps = Counter()
        best = worst = uniform = 0
        for row in cases:
            x = row["splits"][label]
            counts.update(x["counts"])
            gaps.update({k: Fraction(v) for k, v in x["gaps"].items()})
            best += Fraction(x["best_regret_cents"])
            worst += Fraction(x["worst_regret_cents"])
            value = Fraction(x["mean_regret_cents"])
            uniform += value
            other = Fraction(row["splits"]["80/20"]["mean_regret_cents"])
            counts[
                "lower_cost" if value < other else "higher_cost" if value > other else "same_cost"
            ] += 1
            counts["all_leaders_costlier"] += Fraction(x["best_regret_cents"]) > 0
            counts["some_leader_costlier"] += Fraction(x["worst_regret_cents"]) > 0
            diff = x["counts"].get("reversed", 0) - row["splits"]["80/20"]["counts"].get("reversed", 0)
            counts["better" if diff < 0 else "worse" if diff else "unchanged"] += 1
        summary[label] = {
            "counts": dict(counts),
            "gap_reversed_ppm": _ppm(gaps["reversed"], sum(gaps.values())),
            "mean_best_regret_cents": str(best / len(cases)),
            "mean_uniform_regret_cents": str(uniform / len(cases)),
            "mean_worst_regret_cents": str(worst / len(cases)),
        }
    return {"windows": len(cases), "splits": summary}


def report(*, variable=False):
    seeds = range(2601076, 2601172) if variable else SEEDS
    alternatives = 0
    screening = []
    cases = {w: [] for w in WINDOWS}
    digest = sha256()
    for seed in seeds:
        minutes, costs = priced(seed, variable=variable)
        alternatives += len(costs)
        if not variable and len(costs) != 40:
            raise ValueError("CHANGED_FEASIBLE_SET")
        bounds = {}
        for window, data in cases.items():
            scenario = evaluate(minutes, costs, window)
            digest.update(canonical_bytes((seed, window, scenario)))
            data.append(scenario)
            bounds[str(window)] = {key: x["mean_regret_cents"] for key, x in scenario["splits"].items()}
        screening.append({"seed": seed, "excess_cents": bounds})
    return {
        "synthetic": True,
        "first_seed": min(seeds),
        "last_seed": max(seeds),
        "fleet_cases": len(seeds),
        "aircraft": len(slots.LINES),
        "variable_minutes": variable,
        "alternatives": alternatives,
        "windows": {str(w): summarize(data) for w, data in cases.items()},
        "combined": summarize([row for data in cases.values() for row in data]),
        "digest": digest.hexdigest(),
        "fleet_results": screening,
    }


if __name__ == "__main__":
    import sys

    print(json.dumps(report(variable="--variable" in sys.argv[1:]), indent=2, sort_keys=True))
