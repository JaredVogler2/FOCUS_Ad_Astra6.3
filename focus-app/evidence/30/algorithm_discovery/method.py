"""Offline ranking hint only. All placement, search and proof remain under MAX."""

from fractions import Fraction


def weighted_critical_ratio(ctx, registry, seed, weights):
    """A time-pressure proposal. Never invent a duration, date, start or price."""
    result = {}
    for phase in ctx.open_phases:
        weight = weights.get(phase.line)
        term = registry.economics.get(phase.line)
        if weight is None or weight.status != "WEIGHTED" or term is None or term.due_minute is None:
            continue
        cost = weight.marginal_cents
        critical, duration = ctx.tails.get(phase.id), phase.elapsed_minutes
        if (
            cost is None
            or cost <= 0
            or not critical
            or not duration
            or critical < duration
            or duration <= 0
        ):
            continue
        if hasattr(seed, "start_of"):
            start = seed.start_of(phase)
        else:
            booked = seed.placements.get(phase.id)
            start = booked.start if booked else None
        if start is not None:
            available = max(critical, term.due_minute - start)
            result[phase.id] = Fraction(cost) * critical / (duration * available)
    return result
