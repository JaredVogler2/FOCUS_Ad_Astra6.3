"""Check tiny fleet costs against independent permutations of both resources."""

from fractions import Fraction
from importlib import import_module
from itertools import combinations, permutations, product

import pytest

oracle = import_module("evidence.30.points_next.oracle")


def brute_force(case, done, inspection_orders):
    # For every combination of mechanic and inspector orders independently,
    # start each job as soon as both its own predecessor and the resource allow.
    best = None
    for order in permutations(j for j in case.jobs if j.key not in done):
        ready = dict.fromkeys(done, case.capacity)
        mechanic = case.next_start
        for j in order:
            mechanic += j.spm
            ready[j.key] = mechanic
        for inspection_order in inspection_orders:
            clock, cost = case.capacity, 0
            for j in inspection_order:
                clock = max(clock, ready[j.key])
                for left, right in case.bookings:
                    if not (clock + j.qa <= left or right <= clock):
                        clock = right
                clock += j.qa
                cost += max(clock + j.tail - j.due, 0) * j.rate_cents
            if best is None or cost < best:
                best = cost
    return Fraction(best, 1440)


def test_all_feasible_sets_have_minimum_cost_and_exact_finish_evidence():
    for case in (*oracle.examples(), *oracle.heldout()):
        orders = tuple(permutations(case.jobs))
        all_sets = set()
        for flags in product((False, True), repeat=len(case.jobs)):
            picked = [j for j, flag in zip(case.jobs, flags, strict=True) if flag]
            if sum(j.spm for j in picked) > case.capacity:
                continue
            done = frozenset(j.key for j in picked)
            all_sets.add(done)
            expected = brute_force(case, done, orders)
            assert case.costs[done] == expected
            assert case.loss(done) >= 0
            ends = case.finishes[done]
            assert (
                sum(Fraction(max(ends[j.key] - j.due, 0) * j.rate_cents, 1440) for j in case.jobs)
                == expected
            )
        assert all_sets == case.costs.keys() == case.finishes.keys()
        assert case.plan and case.loss(case.plan) == 0


def test_cost_can_be_on_another_line_even_if_the_delayed_job_still_meets_due():
    gate, qa, joint = oracle.examples()
    assert gate.plan == frozenset("AB")
    assert gate.loss("BCD") == Fraction(340 * 4_000_000, 1440)
    assert gate.loss("A") == 0
    with pytest.raises(KeyError):
        gate.loss("ABC")  # exceeds mechanic capacity
    assert qa.plan == frozenset("A")
    assert qa.finishes[frozenset("B")] == {"A": 160, "B": 210, "C": 190}
    assert qa.loss("B") == Fraction(10 * 4_000_000, 1440)
    unbooked = oracle.solve("unbooked", qa.jobs, qa.capacity, qa.next_start)
    assert unbooked.loss("B") == 0
    assert joint.loss("A") == joint.loss("B") == 0
    assert joint.loss("") == Fraction(15 * 4_000_000, 1440)


def test_validation_grid_contains_both_ties_and_conflicting_demands():
    cases = oracle.heldout()
    assert len(cases) == 128 and sum(len(c.costs) for c in cases) == 1515
    assert sum(bool(c.bookings) for c in cases) == 85
    assert sum(any(c.loss(s) for s in c.costs) for c in cases) == 113
    assert sum(any(c.loss(s) == 0 and s != c.plan for s in c.costs) for c in cases) == 84
    assert sum(sum(c.loss(c.plan - {k}) > 0 for k in c.plan) >= 2 for c in cases) == 67


def test_independent_job_points_cannot_reproduce_all_fleet_preferences():
    # If A alone beats D, adding the same C to both cannot reverse their
    # order in any fixed additive points system. Shared capacity can.
    case = oracle.heldout()[6]
    assert case.name == "grid-006" and case.plan == frozenset("ABCD")
    assert case.loss("A") - case.loss("D") == -Fraction(24_243_167, 144)
    assert case.loss("AC") - case.loss("CD") == Fraction(251_677, 9)

    def reversal(c):
        for left, right in combinations((j.key for j in c.jobs), 2):
            directions = set()
            for other in c.costs:
                if other & {left, right}:
                    continue
                a, b = other | {left}, other | {right}
                if a in c.costs and b in c.costs and c.costs[a] != c.costs[b]:
                    directions.add(c.costs[a] < c.costs[b])
            if len(directions) == 2:
                return True
        return False

    assert sum(reversal(c) for c in oracle.heldout()) == 15
