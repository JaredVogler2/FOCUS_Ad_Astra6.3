"""Bounded offline attribution of a single score along permissible job orders."""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from types import MappingProxyType

from tools.scoring_lab.fleet_choice import HUNDRED, ZERO, Choice, Withheld


@dataclass(frozen=True, slots=True)
class Attribution:
    shares: Mapping[str, Fraction]
    orders: int
    states: int


def explain(
    done: Choice, predecessors: Mapping[str, Choice], points: Mapping[Choice, Fraction]
) -> Attribution:
    """Average marginal points evenly across valid orders, respecting every predecessor.

    Decisions are small, checked work packages. Every prefix is a feasible
    counterfactual in one frozen study. An infeasible or missing prefix cannot
    silently give a different package more weight.
    """
    if type(done) is not frozenset or any(type(j) is not str or not j.strip() for j in done):
        raise Withheld("INVALID_CHOICE")
    if len(done) > 10:
        raise Withheld("EXPLANATION_TOO_LARGE")
    if (
        not isinstance(predecessors, Mapping)
        or done != predecessors.keys()
        or not isinstance(points, Mapping)
    ):
        raise Withheld("MISSING_HISTORY")
    jobs = sorted(done)
    if any(type(predecessors[k]) is not frozenset or not predecessors[k] <= done for k in jobs):
        raise Withheld("MISSING_PREDECESSOR")
    empty = frozenset()
    if points.get(empty) != ZERO:
        raise Withheld("NONZERO_ORIGIN")

    @cache
    def count(prefix):
        if (
            prefix not in points
            or type(points[prefix]) not in (int, Fraction)
            or not ZERO <= points[prefix] <= HUNDRED
        ):
            raise Withheld("INVALID_OR_MISSING_PREFIX")
        if prefix == done:
            return 1
        paths = 0
        for job in jobs:
            if job not in prefix and predecessors[job] <= prefix:
                after = prefix | {job}
                paths += count(after)
                if points[after] < points[prefix]:
                    raise Withheld("NEGATIVE_CONTRIBUTION_REVIEW")
        if not paths:
            raise Withheld("PREDECESSOR_CYCLE")
        return paths

    orders = count(empty)
    shares = dict.fromkeys(jobs, ZERO)
    active = {empty: 1}
    for _ in range(len(jobs)):
        following = {}
        for prefix, ways in active.items():
            for job in jobs:
                if job not in prefix and predecessors[job] <= prefix:
                    after = prefix | {job}
                    following[after] = following.get(after, 0) + ways
                    shares[job] += Fraction(ways * count(after), orders) * (
                        points[after] - points[prefix]
                    )
        active = following
    if active != {done: orders} or sum(shares.values(), ZERO) != points[done]:
        raise Withheld("EXPLANATION_MISMATCH")
    states = count.cache_info().currsize
    count.cache_clear()
    return Attribution(MappingProxyType(shares), orders, states)


def shared_credit(
    done: Choice, predecessors: Mapping[str, Choice], points: Mapping[Choice, Fraction]
) -> Attribution:
    """Share complementarity with enabling jobs without pricing impossible combinations.

    A subset represents evidence available to the explanation, never an actual
    schedule. A successor counts only when all required work can be verified.
    """
    # Demand a well-formed acyclic network and complete feasibility ledger first.
    explain(done, predecessors, points)
    effective = {frozenset(): frozenset()}
    jobs = sorted(done)
    for job in jobs:
        for selection in tuple(effective):
            selected = selection | {job}
            accepted = effective[selection]
            while True:
                more = frozenset(k for k in selected - accepted if predecessors[k] <= accepted)
                if not more:
                    break
                accepted |= more
            effective[selected] = accepted
    return explain(done, dict.fromkeys(done, frozenset()), {s: points[v] for s, v in effective.items()})
