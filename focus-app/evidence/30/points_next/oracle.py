"""Exact one-window experiments, independent of FOCUS scheduling and scoring.

There is one ready, nonpreemptive mechanic job per aircraft. The mechanic
works in [0, capacity) and again from next_start. One shared inspector works
from capacity, around fixed, nonpreemptible bookings. Each line needs its own
mechanic job, then inspection, then its independent tail through delivery.
Times are minutes from the opening of this synthetic window. Due already
includes the CS744 grace. All alternatives retain the fixed bookings.
"""

from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from itertools import combinations, permutations
from random import Random


@dataclass(frozen=True)
class Job:
    key: str
    line: int
    spm: int
    qa: int
    tail: int
    due: int
    rate_cents: int


@dataclass(frozen=True)
class Case:
    name: str
    jobs: tuple[Job, ...]
    capacity: int
    next_start: int
    bookings: tuple[tuple[int, int], ...]
    plan: frozenset[str]
    costs: dict[frozenset[str], Fraction]
    finishes: dict[frozenset[str], dict[str, int]]

    def loss(self, done):
        return self.costs[frozenset(done)] - self.costs[self.plan]


def solve(name, jobs, capacity, next_start, bookings=()):
    """Enumerate all feasible current subsets and future inspection orders.

    For a fixed inspection order we can build the deferred jobs in its order.
    At each inspection start, all earlier inspections' mechanic jobs and this
    one must already be complete. Putting just those jobs first maximizes
    readiness for that prefix. No other mechanic order can improve a start.
    The earliest inspection fitting each remaining calendar is optimal for a
    fixed order because every penalty is nondecreasing in completion time.
    """
    jobs = tuple(jobs)
    bookings = tuple(sorted(bookings))
    if (
        not 2 <= len(jobs) <= 5
        or len({j.line for j in jobs}) != len(jobs)
        or len({j.key for j in jobs}) != len(jobs)
        or next_start < capacity
        or any(a >= b for a, b in bookings)
        or any(min(j.spm, j.qa, j.rate_cents) <= 0 or j.spm > capacity or j.tail < 0 for j in jobs)
    ):
        raise ValueError("INVALID_ORACLE_INPUT")

    orders = tuple(permutations(jobs))
    costs, finishes, work = {}, {}, {}
    for n in range(len(jobs) + 1):
        for subset in combinations(jobs, n):
            minutes = sum(j.spm for j in subset)
            if minutes > capacity:
                continue
            done = frozenset(j.key for j in subset)
            work[done] = minutes
            best = None
            for order in orders:
                mechanic, inspector = next_start, capacity
                finish = {}
                numerator = 0
                for j in order:
                    if j.key not in done:
                        mechanic += j.spm
                        inspector = max(inspector, mechanic)
                    for a, b in bookings:
                        if inspector < b and inspector + j.qa > a:
                            inspector = b
                    inspector += j.qa
                    finish[j.key] = inspector + j.tail
                    numerator += j.rate_cents * max(0, finish[j.key] - j.due)
                if best is None or numerator < best:
                    best, finishes[done] = numerator, finish
            costs[done] = Fraction(best, 1440)
    plan = min(costs, key=lambda s: (costs[s], -work[s], sorted(s)))
    return Case(name, jobs, capacity, next_start, bookings, plan, costs, finishes)


@cache
def examples():
    return (
        solve(
            "short_gate",
            (
                Job("A", 1, 20, 10, 30, 140, 4_000_000),
                Job("B", 2, 80, 10, 10, 750, 6_000_000),
                Job("C", 3, 10, 10, 20, 800, 7_000_000),
                Job("D", 4, 10, 10, 40, 810, 8_000_000),
                Job("E", 5, 10, 10, 0, 790, 5_000_000),
            ),
            100,
            420,
            ((110, 180),),
        ),
        solve(
            "shared_qa",
            (
                Job("A", 1, 20, 20, 0, 170, 6_000_000),
                Job("B", 2, 20, 20, 0, 400, 8_000_000),
                Job("C", 3, 20, 30, 0, 180, 4_000_000),
            ),
            20,
            30,
            ((40, 140),),
        ),
        solve(
            "joint_miss",
            (
                Job("A", 1, 20, 10, 0, 75, 6_000_000),
                Job("B", 2, 20, 10, 0, 75, 4_000_000),
            ),
            40,
            40,
        ),
    )


@cache
def heldout():
    """Fixed validation grid. All inputs drawn before score comparisons."""
    random = Random(2601210)
    cases = []
    for i in range(128):
        n = 2 + i % 4
        capacity = random.choice((40, 60, 80, 100))
        next_start = capacity + random.choice((0, 20, 90, 420))
        first = capacity + random.choice((10, 20, 30, 45))
        bookings = () if i % 3 == 0 else ((first, first + random.choice((15, 60, 180))),)
        jobs = []
        for k in range(n):
            spm = random.choice((5, 10, 15, 20, 30, 40))
            qa = random.choice((10, 15, 20, 30))
            tail = random.choice((0, 30, 120, 240))
            due = capacity + qa + tail + random.choice((-30, 0, 15, 45, 90, 240, 600))
            rate = random.randrange(3_950_000, 8_400_001)
            jobs.append(Job(chr(65 + k), k + 1, spm, qa, tail, due, rate))
        cases.append(solve(f"grid-{i:03}", jobs, capacity, next_start, bookings))
    return tuple(cases)
