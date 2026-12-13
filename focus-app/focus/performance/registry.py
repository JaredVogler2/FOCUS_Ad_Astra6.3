"""Load the finalized obligation registry for one exact scope and collection time."""

from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from focus.calendar import ShiftPolicy, parse_shift_id, shifts_between
from focus.data.goal_history import finalized_goals
from focus.data.sql import SqlError
from focus.performance.lifecycle import GoalRegistry, PlanHistory, ShiftKey
from focus.publication.serializer import obligation_dates
from focus.timebase import Interval, as_utc, from_minute


def load_registry(services, as_of, *, observed_days=()) -> GoalRegistry:
    """Only frozen goals and read-model metadata. No plan or source payload decoding."""
    cfg, policies = services.settings, services.policies
    if cfg.role not in {"app", "evaluator"}:
        raise SqlError("ROLE_MISMATCH")
    as_of = as_utc(as_of)
    template = ShiftPolicy.from_policy(policies.planning)
    days = {as_of.astimezone(ZoneInfo(template.timezone)).date()}
    plans = []
    for record, goals in finalized_goals(services.repositories.plans.store, cfg.scope_key, as_of):
        if record.planning_policy_id != policies.planning.policy_id:
            # Never reinterpret the historical shift calendar under a new policy.
            raise SqlError("GOAL_HISTORY_MISMATCH")
        # The target execution date can differ from the day whose work is
        # obligated. Use the signer's cutoff-day rule, including empty days.
        dates = obligation_dates(SimpleNamespace(policy=policies.planning, cutoff=record.cutoff))
        for g in goals:
            site, production_day, _ = parse_shift_id(g.shift_id)
            if (
                site != cfg.site
                or production_day not in dates
                or g.grading_policy_id != policies.grading.policy_id
            ):
                raise SqlError("GOAL_HISTORY_MISMATCH")
        days.update(dates)
        plans.append(
            PlanHistory(
                record.plan_id,
                record.finalized,
                goals,
                dates,
                head_version=record.version,
                source_cutoff=record.cutoff,
                snapshot_id=record.snapshot,
                source_run_id=record.source,
            )
        )
    # Also retain the preceding overnight window and uncovered days in the
    # interval, so work there remains locatable as NO_OBLIGATION_PLAN.
    # A delayed import may describe work predating the first plan. Only
    # materialize the extra production days and their overnight boundaries.
    start = min(days) - timedelta(days=1)
    extra = {d - timedelta(days=k) for d in observed_days for k in (0, 1) if d <= max(days)}
    calendar = shifts_between(start, max(days), template, cfg.site)
    for d in sorted(day for day in extra if day < start):
        calendar.extend(shifts_between(d, d, template, cfg.site))
    shifts = (ShiftKey(s.id, Interval(from_minute(s.start), from_minute(s.end))) for s in calendar)
    return GoalRegistry(plans, policies.grading, shifts=shifts)
