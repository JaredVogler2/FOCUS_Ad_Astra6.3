"""Offline shared-QA experiment. Score a single observed work vector without a menu of subsets."""

import json
from collections import Counter
from fractions import Fraction
from itertools import combinations
from math import lcm
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from . import checkpoints, slots

HERE = Path(__file__).parent
PLAN = (20, 40, 30, 0, 0, 10)
IDLE = (0,) * len(PLAN)


def calendar(fleet, scale, verified):
    if (
        len(verified) != len(PLAN)
        or sum(verified) > slots.CAPACITY
        or any(
            type(n) is not int or n not in (0, *steps)
            for n, steps in zip(verified, checkpoints.STEPS, strict=True)
        )
    ):
        raise ValueError("INVALID_CHECKPOINT")
    rows = slots.matrix(fleet, "ABCDEF", scale)
    for i, amount in enumerate(verified):
        line = fleet[i]
        if amount < line.job.spm:
            ready = line.backup_finish - amount
            rows[i] = [c if t >= ready else None for t, c in zip(slots.SLOTS, rows[i], strict=True)]
    return rows


def _insert(source, matrix, owner, u, v):
    """Shortest alternating path from one released row to a free column."""
    parent = {}
    slack = {}
    tree = set()
    seen = set()
    row = source
    while True:
        tree.add(row)
        for j, cost in enumerate(matrix[row]):
            if j in seen or cost is None:
                continue
            reduced = cost - u[row] - v[j]
            if j not in slack or reduced < slack[j]:
                parent[j], slack[j] = row, reduced
        if not slack:
            raise ValueError("INFEASIBLE_QA")
        delta, col = min((value, j) for j, value in slack.items())
        for i in tree:
            u[i] += delta
        for j in seen:
            v[j] -= delta
        for j in slack:
            slack[j] -= delta
        del slack[col]
        seen.add(col)
        row = owner[col]
        if row is None:
            break
    # Do not change the matching until the whole path is known.
    old = {r: j for j, r in enumerate(owner) if r is not None}
    while True:
        row = owner[col] = parent[col]
        if row == source:
            return
        col = old[row]


def repair(original, proof, current):
    """Start from a verified frozen matching. All resource changes must stay in scope."""
    n, m = len(original), len(original[0])
    if len(current) != n or any(len(row) != m for row in current):
        raise ValueError("DIFFERENT_CALENDAR")
    total, assigned, upper, lower = proof
    if slots.verify(original, assigned, upper, lower) != total:
        raise ValueError("STALE_BASE")
    # Pad to a square so a released slot with a nonzero price cannot be left
    # unaccounted for. The dummy rows merely absorb unused slots at zero cost.
    matrix = list(current) + [[0] * m for _ in range(m - n)]
    u, v = list(upper) + [0] * (m - n), list(lower)
    owner = [None] * m
    changed = []
    for i, (old, new) in enumerate(zip(original, current, strict=True)):
        if old != new:
            options = [cost - v[j] for j, cost in enumerate(new) if cost is not None]
            if not options:
                raise ValueError("INFEASIBLE_QA")
            u[i] = min(options)
            changed.append(i)
        else:
            owner[assigned[i]] = i
    for i, j in enumerate(sorted(set(range(m)) - set(assigned)), n):
        owner[j] = i
    # Before rebooking, frozen column prices and updated row prices supply
    # a lower bound, even when earlier slots newly become eligible.
    bound = sum(u) + sum(v)
    for i in changed:
        _insert(i, matrix, owner, u, v)
    bookings = [None] * n
    for j, row in enumerate(owner):
        if row < n:
            bookings[row] = j
    # Dummy rows are identical and all tight at the maximum column price.
    # Shift the potentials so unused slots have zero price in the rectangle.
    offset = max(v) if n < m else 0
    value = slots.verify(current, bookings, [p + offset for p in u[:n]], [p - offset for p in v])
    return value, bound, bookings


def report():
    fleet = slots.inputs()
    scale = lcm(*(line.job.rate_cents.denominator for line in fleet))
    plan = calendar(fleet, scale, PLAN)
    origin = slots.certify(plan)
    # The archived menu supplies independent evaluation data only.
    archive = json.loads((HERE / "checkpoints.json").read_bytes())
    if list(PLAN) != archive["goal"] or Fraction(origin[0], scale * 1440) != Fraction(
        archive["best_cents"]
    ):
        raise ValueError("PLAN_MISMATCH")
    rows = [tuple(item["verified"]) for item in archive["rows"]]
    inputs = [calendar(fleet, scale, state) for state in rows]
    times, cold, answers = [], [], {}
    for index, matrix in enumerate(inputs):
        for incremental in (index % 2 == 0, index % 2 != 0):
            start = perf_counter_ns()
            if incremental:
                result = repair(plan, origin, matrix)
                times.append(perf_counter_ns() - start)
                answers[rows[index]] = result
            else:
                value = slots.certify(matrix)[0]
                cold.append(perf_counter_ns() - start)
        expected = origin[0] + Fraction(archive["rows"][index]["extra_cents"]) * scale * 1440
        if not (result[1] <= result[0] == value == expected):
            raise ValueError("REBOOK_MISMATCH")
    counts = Counter()
    errors = []
    for a, b in combinations(rows, 2):
        if answers[a][0] == answers[b][0]:
            continue
        a, b = sorted((a, b), key=lambda row: answers[row][0])
        counts["unequal"] += 1
        if answers[a][1] > answers[b][1]:
            counts["bound_reversals"] += 1
            errors.append((answers[b][0] - answers[a][0], a, b))
        elif answers[a][1] == answers[b][1]:
            counts["bound_ties"] += 1
    moved = {
        state: sum(x != y for x, y in zip(origin[1][6:], match[6:], strict=True))
        for state, (_, _, match) in answers.items()
    }
    summary = {
        "synthetic": True,
        "adopted": False,
        "checks": len(rows),
        "tight_bounds": sum(val == bound for val, bound, _ in answers.values()),
        "max_changed_other_lines": max(moved.values()),
        "counts": dict(counts),
        "median_ns": {"fresh": median(cold), "repair": median(times)},
        "units_per_cent": scale * 1440,
        "plan": PLAN,
        "idle": IDLE,
    }
    if errors:
        loss, a, b = max(errors)
        summary["worst"] = {
            "loss": loss,
            "cheaper": a,
            "costlier": b,
            "prices": [answers[x][:2] for x in (a, b)],
        }
    return summary


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True))
