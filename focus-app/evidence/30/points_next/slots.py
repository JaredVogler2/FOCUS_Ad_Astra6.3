"""Fully priced 50-line QA competition with independent matching certificates."""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from functools import cache
from itertools import combinations
from math import lcm
from random import Random

from focus.gridiron.roster import hungarian

from ..dated.audit import _midnight, _prices
from .oracle import Case, Job

SEED = 2601027
CAPACITY = 100
NEXT = 520
QA = 20
SPM = (20, 40, 30, 60, 15, 10)
LINES = range(1201, 1251)
BLOCKED = (9, 18, 19, 37)
SLOTS = tuple(CAPACITY + i * QA for i in range(60) if i not in BLOCKED)
DAY = date(2026, 10, 26)
CUT = _midnight(DAY) + 720


@dataclass(frozen=True)
class Line:
    job: Job
    customer: str
    model: int
    estimated: bool
    unload: date
    ready: int
    backup_finish: int

    def release(self, done):
        return max(self.ready, CAPACITY if self.job.key in done else self.backup_finish)


def inputs():
    prices = _prices(SEED, LINES)
    rng = Random(SEED)
    fleet = []
    backup = NEXT
    for i, line in enumerate(LINES):
        customer, model, _, estimated, rate = prices[line]
        if i < len(SPM):
            key = chr(65 + i)
            spm = SPM[i]
            backup += spm
            finish = backup
            ready = (100, 160, 140, 120, 260, 320)[i]
            tail = (600, 460, 500, 580, 320, 240)[i]
            unload = DAY - timedelta(days=2)
        else:
            key, spm, finish = f"L{line}", 0, 0
            ready = CAPACITY + 15 * (i - len(SPM))
            tail = 15 * rng.randrange(1, 42)
            unload = DAY - timedelta(days=1 if i % 11 == 0 else 2)
        due = _midnight(unload + timedelta(days=3)) - CUT
        job = Job(key, line, spm, QA, tail, due, rate)
        fleet.append(Line(job, customer, model, estimated, unload, ready, finish))
    return tuple(fleet)


def verify(costs, matching, u, v):
    """Check a rectangular assignment and a lower bound of equal value."""
    n, m = len(costs), len(costs[0])
    if (
        len(matching) != n
        or len(set(matching)) != n
        or len(u) != n
        or len(v) != m
        or max(v) > 0
        or any(j < 0 or j >= m or costs[i][j] is None for i, j in enumerate(matching))
        or any(
            u[i] + v[j] > c for i, row in enumerate(costs) for j, c in enumerate(row) if c is not None
        )
    ):
        raise ValueError("INVALID_ASSIGNMENT_CERTIFICATE")
    total = sum(costs[i][j] for i, j in enumerate(matching))
    if total != sum(u) + sum(v):
        raise ValueError("NONZERO_DUAL_GAP")
    return total


def certify(costs):
    """Solve with integer Hungarian, recover dual independently by difference constraints."""
    if any(all(c is None for c in row) for row in costs):
        raise ValueError("INFEASIBLE_QA")
    ceiling = 1 + sum(max(c for c in row if c is not None) for row in costs)
    matching = hungarian([[ceiling if c is None else c for c in row] for row in costs])
    if any(j < 0 or costs[i][j] is None for i, j in enumerate(matching)):
        raise ValueError("INFEASIBLE_QA")
    v = [0] * len(costs[0])
    # Each matched row implies v[j] <= v[assigned] + cost[j] - cost[assigned].
    for _ in range(len(v)):
        changed = False
        for row, k in zip(costs, matching, strict=True):
            offset = v[k] - row[k]
            for j, c in enumerate(row):
                if c is not None and v[j] > offset + c:
                    v[j] = offset + c
                    changed = True
        if not changed:
            break
    u = [row[j] - v[j] for row, j in zip(costs, matching, strict=True)]
    return verify(costs, matching, u, v), matching, u, v


def matrix(lines, done, scale):
    costs = []
    for item in lines:
        job = item.job
        price = job.rate_cents * scale
        if price.denominator != 1 or price <= 0:
            raise ValueError("MISSING_OR_INEXACT_RATE")
        ready = item.release(done)
        costs.append(
            [
                None if t < ready else price.numerator * max(0, t + QA + job.tail - job.due)
                for t in SLOTS
            ]
        )
    return costs


@cache
def experiment():
    lines = inputs()
    scale = lcm(*(item.job.rate_cents.denominator for item in lines))
    jobs = tuple(item.job for item in lines if item.job.spm)
    work, costs, finishes, proofs = {}, {}, {}, {}
    for n in range(len(jobs) + 1):
        for combo in combinations(jobs, n):
            minutes = sum(j.spm for j in combo)
            if minutes > CAPACITY:
                continue
            done = frozenset(j.key for j in combo)
            work[done] = minutes
            prices = matrix(lines, done, scale)
            total, assignment, u, v = certify(prices)
            # Counterfactual with independent inspectors on identical calendars.
            isolated = sum(min(c for c in row if c is not None) for row in prices)
            costs[done] = Fraction(total, scale * 1440)
            finishes[done] = {
                item.job.key: SLOTS[col] + QA + item.job.tail
                for item, col in zip(lines, assignment, strict=True)
            }
            proofs["".join(sorted(done))] = {
                "slots": assignment,
                "u": u,
                "v": v,
                "cents": str(costs[done]),
                "isolated_cents": str(Fraction(isolated, scale * 1440)),
            }
    plan = min(costs, key=lambda s: (costs[s], -work[s], sorted(s)))
    bookings = tuple((CAPACITY + i * QA, CAPACITY + (i + 1) * QA) for i in BLOCKED)
    case = Case("qa50", jobs, CAPACITY, NEXT, bookings, plan, costs, finishes)
    return case, lines, scale, proofs


def fleet():
    return experiment()[0]


def receipt():
    case, lines, scale, proofs = experiment()
    return {
        "synthetic": True,
        "model": case.name,
        "price_seed": SEED,
        "cut_utc_minute": CUT,
        "capacity": case.capacity,
        "next_start": case.next_start,
        "qa_minutes": QA,
        "qa_starts": list(SLOTS),
        "protected_qa": [list(b) for b in case.bookings],
        "plan": "".join(sorted(case.plan)),
        "units_per_cent": 1440 * scale,
        "lines": [
            {
                "line": item.job.line,
                "key": item.job.key,
                "spm": item.job.spm,
                "ready": item.ready,
                "backup_finish": item.backup_finish,
                "tail": item.job.tail,
                "cs744_unload": item.unload.isoformat(),
                "due": item.job.due,
                "customer": item.customer,
                "model": item.model,
                "estimated": item.estimated,
                "daily_cents": str(item.job.rate_cents),
            }
            for item in lines
        ],
        "alternatives": proofs,
    }


if __name__ == "__main__":
    print(json.dumps(receipt(), sort_keys=True, separators=(",", ":")))
