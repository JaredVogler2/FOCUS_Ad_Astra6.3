"""Bounded, offline cross-team analysis. No new score formula or operational writes."""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from itertools import product
from types import MappingProxyType

from tools.scoring_lab.fleet_choice import Choice, Comparison, Points, Withheld


@dataclass(frozen=True, slots=True)
class Share:
    points: Fraction
    cents: Fraction


@dataclass(frozen=True, slots=True)
class Explanation:
    # Earned from idle. Missed and recovered have a DIFFERENT, shared origin.
    earned: Mapping[str, Share]
    missed: Mapping[str, Share]
    recovered: Mapping[str, Share]


def _owners(menus, minutes):
    """Require a partition into independently selectable team menus."""
    if len(minutes) > 10:
        raise Withheld("EXPLANATION_TOO_LARGE")
    if not menus or not minutes or any(type(k) is not str or not k.strip() for k in minutes):
        raise Withheld("INVALID_OWNERSHIP")
    owners = {}
    covered = set()
    for team, choices in menus.items():
        if (
            type(team) is not str
            or not team.strip()
            or not isinstance(choices, (set, frozenset))
            or frozenset() not in choices
            or any(type(s) is not frozenset or not s <= minutes.keys() for s in choices)
        ):
            raise Withheld("INVALID_MENU")
        jobs = frozenset().union(*choices)
        if not jobs or jobs & covered:
            raise Withheld("INVALID_OWNERSHIP")
        owners[team] = jobs
        covered.update(jobs)
    if covered != minutes.keys():
        raise Withheld("INVALID_OWNERSHIP")
    return MappingProxyType(owners)


class JointWindow:
    """One certified fleet price table, with an independent labor budget per team.

    The shared downstream constraints must be priced in every combination. If a
    choice by one team changes another team's feasible menu, withhold this study.
    All inputs describe the frozen window, before reviewed removals.
    """

    def __init__(
        self, *, plan, minutes, menus, costs, certified, cleared, pending=False, approved=frozenset()
    ):
        self.owners = _owners(menus, minutes)
        feasible = {frozenset().union(*parts) for parts in product(*menus.values())}
        self.comparison = Comparison(
            plan=plan,
            minutes=minutes,
            costs=costs,
            feasible=feasible,
            certified=certified,
            cleared=cleared,
            pending=pending,
            approved=approved,
        )
        self._plan = plan
        self._original = MappingProxyType(dict(costs))
        self._approved = approved

    def team_points(self, team: str, done: Choice) -> Points:
        """Review the team's frozen grade against the other teams' observed choices.

        An unstable order or a cheaper alternative to that team's plan withholds
        the grade. Never sum the separate frozen cost differences across teams.
        """
        if team not in self.owners:
            raise Withheld("UNKNOWN_TEAM")
        self.comparison.points(done)
        jobs = self.owners[team]
        reference = {s & jobs: c for s, c in self._original.items() if s - jobs == self._plan - jobs}
        table = Comparison(
            plan=self._plan & jobs,
            minutes={j: self.comparison.minutes[j] for j in jobs},
            feasible=set(reference),
            costs=reference,
            certified=True,
            cleared=True,
            approved=self._approved & jobs,
        )
        observed = {s & jobs: c for s, c in self.comparison.costs.items() if s - jobs == done - jobs}
        return table.reviewed_points(done & jobs, alternatives=[observed], certified=True)

    def _shares(self, goal: Choice, fixed: Choice) -> Mapping[str, Share]:
        table = self.comparison
        points = table._allocate(goal, fixed, lambda s: table.points(s).exact)
        # A reduction in penalty is positive. The constant offset cancels.
        cents = table._allocate(goal, fixed, lambda s: -table.costs[s])
        return MappingProxyType({k: Share(v, cents[k]) for k, v in points.items()})

    def explain(self, done: Choice) -> Explanation:
        """Attribute the joint score and reconcile a change in the work mix.

        Use only subsets of the actual choice or of the remaining plan. The
        union might exceed a team's budget. The net gap can have signed shares.
        """
        table = self.comparison
        total = table.points(done)
        common = table.plan & done
        result = Explanation(
            self._shares(done, frozenset()),
            self._shares(table.plan, common),
            self._shares(done, common),
        )
        for attr, earned, gap in (
            ("points", total.exact, 100 - total.exact),
            ("cents", table.costs[frozenset()] - table.costs[done], total.cost_above_plan_cents),
        ):
            actual, missed, recovered = (
                sum(getattr(v, attr) for v in group.values())
                for group in (result.earned, result.missed, result.recovered)
            )
            if actual != earned or missed - recovered != gap:
                raise Withheld("ALLOCATION_MISMATCH")
        return result
