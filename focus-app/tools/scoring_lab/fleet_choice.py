"""Offline exploration of one score for a bounded set of verified team choices.

The cost table must price the whole fleet under a single frozen decision context.
It is supplied by a separate validator, never inferred from the actual shift.
No grade, scheduler, publication, dispatch or XP writes.
"""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import combinations, pairwise
from math import comb
from types import MappingProxyType

from focus.performance import score as canonical
from tools.scoring_lab.facts import grading

type Choice = frozenset[str]
ZERO = Fraction(0)
HUNDRED = Fraction(100)


class Withheld(ValueError):
    """The economic comparison cannot support a score."""


@dataclass(frozen=True)
class Points:
    exact: Fraction
    execution: Fraction
    cost_above_plan_cents: Fraction

    @property
    def displayed(self) -> Decimal:
        # Reserve the endpoints for exact zero and full performance.
        value = canonical.round_half_up(self.exact, 1)
        if 0 < self.exact < HUNDRED:
            return max(Decimal("0.1"), min(Decimal("99.9"), value))
        return value


def _exact(n):
    if type(n) not in (int, Fraction) or n < 0:
        raise Withheld("EXPECTED_EXACT_NONNEGATIVE_VALUE")
    return Fraction(n)


def _intervals(costs):
    """Reserve ordered bands around each distinct share of avoidable loss protected."""
    prices = sorted(set(costs), reverse=True)
    if len(prices) == 1:
        return {prices[0]: (ZERO, HUNDRED)}
    spread = prices[0] - prices[-1]
    centers = [HUNDRED * (prices[0] - cost) / spread for cost in prices]
    bounds = [ZERO, *((a + b) / 2 for a, b in pairwise(centers)), HUNDRED]
    return {price: (bounds[i], bounds[i + 1]) for i, price in enumerate(prices)}


def _points(policy, expected, paid, extra, band, ceiling, excess):
    """Calculate once per assessed scope using exact pooled work and fleet cost."""
    base = canonical.formula(expected, ZERO, paid, extra, ZERO, policy).base
    low, high = band
    return Points((HUNDRED * low + (high - low) * base) / ceiling, base, excess)


class Comparison:
    """One static decision window with independently executable units.

    Every subset of a feasible choice must also be feasible. Nonseparable
    prerequisites belong in a single bundle. Unknown or disputed evidence
    stops the comparison, including for unselected alternatives.
    """

    def __init__(
        self,
        *,
        plan: Choice,
        minutes: dict[str, int | Fraction],
        feasible: set[Choice],
        costs: dict[Choice, Fraction],
        certified: bool,
        approved: Choice = frozenset(),
        pending: bool = False,
        cleared: bool,
    ):
        if pending is not False:
            raise Withheld("REVIEW_OPEN")
        if cleared is not True:
            raise Withheld("CONSTRAINT_OR_SEQUENCE_REVIEW")
        if type(plan) is not frozenset or type(approved) is not frozenset:
            raise Withheld("INVALID_GOAL")
        if not plan:
            raise Withheld("NEUTRAL")
        if not plan <= minutes.keys() or not approved <= plan:
            raise Withheld("INVALID_GOAL")
        self.plan = plan - approved
        if not self.plan:
            raise Withheld("NEUTRAL")
        # Keep the ORIGINAL table. A reviewed blocker only disallows choices
        # containing that work. Any other change requires a fresh comparison.
        if plan not in feasible or self.plan not in feasible or frozenset() not in feasible:
            raise Withheld("PLAN_OR_IDLE_UNAVAILABLE")
        if feasible != costs.keys() or any(cost is None for cost in costs.values()):
            raise Withheld("MISSING_COMPARISON")
        if any(type(s) is not frozenset or not s <= minutes.keys() for s in costs):
            raise Withheld("INVALID_CHOICE")
        baseline = {s: _exact(v) for s, v in costs.items()}
        self.costs = MappingProxyType({s: v for s, v in baseline.items() if not s & approved})
        if min(baseline.values()) < baseline[plan]:
            raise Withheld("BETTER_THAN_PLAN")
        if min(self.costs.values()) < self.costs[self.plan]:
            raise Withheld("BETTER_THAN_PLAN")
        if certified is not True:
            raise Withheld("UNCERTIFIED_COMPARISON")
        self.minutes = MappingProxyType({k: _exact(v) for k, v in minutes.items()})
        if not all(self.minutes.values()):
            raise Withheld("ZERO_STANDARD")
        for choice, price in baseline.items():
            for k in choice:
                sub = choice - {k}
                if sub not in feasible or baseline[sub] < price:
                    raise Withheld("INCONSISTENT_SUBSET")
        self.expected = self.work(self.plan)
        self.bands = MappingProxyType(_intervals(baseline.values()))
        # Removing options can only decrease this ceiling. Recomputing
        # the intervals here can penalize teams for an approved blocker.
        self.ceiling = self.bands[baseline[self.plan]][1]
        self.policy = grading()
        if canonical.policy_status(self.policy) != "DEMONSTRATION":
            raise Withheld("DEMONSTRATION_ONLY")

    def work(self, keys):
        return sum((self.minutes[k] for k in keys), ZERO)

    def points(self, done: Choice) -> Points:
        """The input contains only verified work that passed all sequence checks."""
        if type(done) is not frozenset or done not in self.costs:
            raise Withheld("INFEASIBLE_OR_UNVERIFIED")
        paid = self.work(done & self.plan)
        extra = self.work(done - self.plan)
        cost = self.costs[done]
        return _points(
            self.policy,
            self.expected,
            paid,
            extra,
            self.bands[cost],
            self.ceiling,
            cost - self.costs[self.plan],
        )

    def reviewed_points(self, done: Choice, *, alternatives, certified: bool) -> Points:
        """Keep the frozen points unless a reviewed context reverses this choice.

        The reviewer supplies proof of identical feasible options, obligations
        and higher-priority constraints for each scenario. Never grant the crew
        a windfall or a loss based on a later forecast.
        """
        points = self.points(done)
        if certified is not True or not isinstance(alternatives, (list, tuple)) or not alternatives:
            raise Withheld("UNCERTIFIED_REVIEW")
        for prices in alternatives:
            if prices.keys() != self.costs.keys() or any(c is None for c in prices.values()):
                raise Withheld("CHANGED_OPTIONS_OR_COVERAGE")
            current = {k: _exact(c) for k, c in prices.items()}
            if min(current.values()) < current[self.plan]:
                raise Withheld("BETTER_THAN_PLAN")
            for other, price in current.items():
                if any(current[other - {key}] < price for key in other):
                    raise Withheld("INCONSISTENT_SUBSET")
                # Also withhold if a tie would award the costlier choice equal credit.
                difference = current[done] - price
                if difference and difference * (points.exact - self.points(other).exact) >= 0:
                    raise Withheld("ORDER_CHANGED")
        return points

    def allocate(self, done: Choice) -> dict[str, Fraction]:
        """Exact Shapley explanation over completed bundles only, with a hard size bound."""
        return self._allocate(done, frozenset(), lambda s: self.points(s).exact)

    def _allocate(self, done: Choice, fixed: Choice, value) -> dict[str, Fraction]:
        """Average the marginal change over additions to a fixed feasible subset."""
        if type(done) is not frozenset or done not in self.costs or not fixed <= done:
            raise Withheld("INFEASIBLE_OR_UNVERIFIED")
        members = sorted(done - fixed)
        size = len(members)
        if size > 10:
            raise Withheld("EXPLANATION_TOO_LARGE")
        values = {
            frozenset(s): value(fixed.union(s))
            for n in range(size + 1)
            for s in combinations(members, n)
        }
        credit = {}
        for job in members:
            # Each size occurs equally often in the orders of the completed set.
            credit[job] = sum(
                (values[s | {job}] - v) / (size * comb(size - 1, len(s)))
                for s, v in values.items()
                if job not in s
            )
        total = values[done - fixed] - values[frozenset()]
        if sum(credit.values()) != total or any(v < 0 for v in credit.values()):
            raise Withheld("ALLOCATION_MISMATCH")
        return credit
