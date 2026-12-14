"""Read-only test of the same fleet score over independent decision windows.

Only a certified partition of delivery exposures may be composed. A later
forecast of an earlier aircraft is never another independent dollar outcome.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from tools.scoring_lab.fleet_choice import (
    ZERO,
    Choice,
    Comparison,
    Points,
    Withheld,
    _intervals,
    _points,
)

# Offline resource limits. Never approximate, round cents or drop alternatives to fit.
_DISTINCT = 4096
_EXPANSIONS = 65536


@dataclass(frozen=True)
class Window:
    key: str
    deliveries: frozenset[str]
    table: Comparison


def _ids(keys):
    return (
        type(keys) is frozenset and keys and all(type(k) is str and k and k.strip() == k for k in keys)
    )


@dataclass(frozen=True)
class _Frozen:
    plan: Choice
    minutes: Mapping[str, Fraction]
    costs: Mapping[Choice, Fraction]
    expected: Fraction
    prices: tuple[Fraction, ...]

    def work(self, keys):
        return sum((self.minutes[k] for k in keys), ZERO)


class Period:
    """Freeze the exact reachable prices once, without enumerating work histories."""

    def __init__(
        self,
        windows: Iterable[Window],
        *,
        required: frozenset[str],
        independent: bool,
    ):
        if independent is not True or not _ids(required):
            raise Withheld("UNCERTIFIED_PERIOD")
        if len(required) > _EXPANSIONS:
            raise Withheld("PERIOD_SEARCH_LIMIT")
        tables = {}
        seen = set()
        prices = {ZERO}
        remaining = _EXPANSIONS
        for item in windows:
            if not isinstance(item, Window) or type(item.key) is not str or item.key not in required:
                raise Withheld("UNEXPECTED_WINDOW")
            if item.key in tables:
                raise Withheld("DUPLICATE_WINDOW")
            if not _ids(item.deliveries) or not seen.isdisjoint(item.deliveries):
                raise Withheld("UNRESOLVED_DELIVERY_EXPOSURE")
            seen.update(item.deliveries)
            table = item.table
            if not isinstance(table, Comparison):
                raise Withheld("MISSING_WINDOW_EVIDENCE")
            # Retain the checked read-only mappings, never a mutable Comparison.
            tables[item.key] = _Frozen(
                table.plan, table.minutes, table.costs, table.expected, tuple(table.bands)
            )
            if len(tables) > 1 and table.policy.policy_id != self.policy.policy_id:
                raise Withheld("MIXED_GRADING_POLICIES")
            self.policy = table.policy
        if tables.keys() != required:
            raise Withheld("INCOMPLETE_PERIOD")

        def order(key):
            levels = tables[key].prices
            return len(levels), max(levels) - min(levels), key

        # The guard must make the same decision in any input order.
        for key in sorted(tables, key=order):
            levels = tables[key].prices
            # Original bands preserve options removed by a reviewed blocker.
            remaining -= len(prices) * len(levels)
            if remaining < 0:
                raise Withheld("PERIOD_SEARCH_LIMIT")
            prices = {prior + cost for prior in prices for cost in levels}
            if len(prices) > _DISTINCT:
                raise Withheld("PERIOD_PRICE_LIMIT")
        self.tables = MappingProxyType(tables)
        self.bands = MappingProxyType(_intervals(prices))
        self.expected = sum((t.expected for t in tables.values()), ZERO)
        self.reference = sum((t.costs[t.plan] for t in tables.values()), ZERO)
        self.ceiling = self.bands[self.reference][1]

    def points(self, completed: Mapping[str, Choice], *, unchanged: bool) -> Points:
        """One calculation from pooled components and a single exact price interval."""
        if unchanged is not True:
            raise Withheld("PERIOD_REVIEW_REQUIRED")
        if not isinstance(completed, Mapping) or completed.keys() != self.tables.keys():
            raise Withheld("INCOMPLETE_PERIOD")
        planned = extra = cost = Fraction()
        for key, table in self.tables.items():
            choice = completed[key]
            if type(choice) is not frozenset or choice not in table.costs:
                raise Withheld("INFEASIBLE_OR_UNVERIFIED")
            planned += table.work(choice & table.plan)
            extra += table.work(choice - table.plan)
            cost += table.costs[choice]
        return _points(
            self.policy,
            self.expected,
            planned,
            extra,
            self.bands[cost],
            self.ceiling,
            cost - self.reference,
        )
