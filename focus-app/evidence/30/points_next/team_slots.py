"""Two independent production teams compete for the same 50-aircraft QA calendar.

Use the exact price table, unload dates, six work standards, 44 background releases,
fixed backup reservations and protected inspection slots in slots.py (seed 2601027).
T1 alone can perform A/B/C and T2 alone can perform D/E/F. Each has one mechanic
with 60 free minutes in the original 100-minute window. Their work runs in parallel.
Other time is unavailable. A handoff remains at minute 100, so doing a job now
changes only the release rule already specified in slots.Line. Unused mechanic
capacity cannot move between teams. A fully released inspection may start exactly
at its release. All prices below are exact fractional cents for the whole fleet.

This is a bounded synthetic test of cross-team attribution. It issues no grades.
"""

from fractions import Fraction
from functools import cache
from itertools import combinations, product
from math import lcm

from . import slots

_TEAMS = (("T1", frozenset("ABC"), 60), ("T2", frozenset("DEF"), 60))


def _choices(jobs, budget, minutes):
    for size in range(len(jobs) + 1):
        for group in combinations(sorted(jobs), size):
            if sum(minutes[key] for key in group) <= budget:
                yield frozenset(group)


@cache
def certificates():
    """Return immutable choices, total cents, slot indices and duals in cents."""
    lines = slots.inputs()
    scale = lcm(*(row.job.rate_cents.denominator for row in lines))
    divisor = scale * 1440
    minutes = {row.job.key: row.job.spm for row in lines if row.job.spm}
    options = [_choices(jobs, budget, minutes) for _, jobs, budget in _TEAMS]
    result = []
    for first, second in product(*options):
        done = first | second
        value, assignment, u, v = slots.certify(slots.matrix(lines, done, scale))
        result.append(
            (
                done,
                Fraction(value, divisor),
                tuple(assignment),
                tuple(Fraction(x, divisor) for x in u),
                tuple(Fraction(x, divisor) for x in v),
            )
        )
    return tuple(result)


def study():
    """Return fresh mappings so a perturbation cannot contaminate subsequent replays."""
    teams = {team: jobs for team, jobs, _ in _TEAMS}
    budgets = {team: budget for team, _, budget in _TEAMS}
    minutes = {row.job.key: row.job.spm for row in slots.inputs() if row.job.spm}
    costs = {done: total for done, total, *_ in certificates()}
    plan = min(costs, key=lambda done: (costs[done], -sum(minutes[k] for k in done), sorted(done)))
    return teams, budgets, minutes, plan, costs
