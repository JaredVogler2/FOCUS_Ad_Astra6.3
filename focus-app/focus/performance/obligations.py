"""D-26 membership independent of the presence of a completed evaluation."""

from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from focus.calendar import ShiftPolicy, build_shift
from focus.data.command_reads import CommandReads
from focus.data.performance_obligations import absent, amendment_revision
from focus.data.sql import SqlError
from focus.performance import history
from focus.performance.lifecycle import GoalRegistry, PlanHistory, ShiftKey
from focus.publication.serializer import obligation_dates
from focus.timebase import Interval, as_utc, from_minute, to_minute


def revision(services):
    return to_minute(services.clock.now()), amendment_revision(
        history._store(services), services.settings.scope_key
    )


def missing(services, start, end, shift=None, *, teams=None, as_of=None):
    """Consider exactly the covering plans, even those assigning zero work.

    The absence of assignments in a new finalized plan does not revive an old
    goal. The store returns no performance details during scope resolution.
    """
    now = as_utc(as_of or services.clock.now())
    planning = services.policies.planning
    template = ShiftPolicy.from_policy(planning)
    zone = ZoneInfo(template.timezone)
    if start > now.astimezone(zone).date():
        return ()
    store = history._store(services)
    reader = CommandReads(
        store, services.settings.scope_key, None if teams is None else frozenset(teams)
    )
    horizon = len(obligation_dates(SimpleNamespace(policy=planning, cutoff=now)))
    left = max(start.toordinal() - horizon + 1, 1)
    earliest = (
        datetime.combine(date.fromordinal(left), time.min, zone)
        if left > 1
        else datetime.min.replace(tzinfo=UTC)
    )
    latest = (
        datetime.combine(end + timedelta(days=1), time.min, zone)
        if end < date.max
        else datetime.max.replace(tzinfo=UTC)
    )
    plans = []
    days = set()
    for pid, at, version, cutoff, policy in reader.finalized(now, earliest, latest):
        if policy != planning.policy_id:
            raise SqlError("GOAL_HISTORY_MISMATCH")
        covered = obligation_dates(SimpleNamespace(policy=planning, cutoff=cutoff))
        days.update(day for day in covered if start <= day <= end)
        plans.append(PlanHistory(pid, at, (), covered, head_version=version))
    if not plans:
        return ()
    registry = GoalRegistry(plans, services.policies.grading)
    selected = {}
    for day in sorted(days):
        for number in (shift,) if shift else (1, 2, 3):
            item = build_shift(day, number, template, services.settings.site)
            window = Interval(from_minute(item.start), from_minute(item.end))
            record = registry.plan_of_record("", ShiftKey(item.id, window))
            if record:
                selected[item.id] = (record.plan_id, window.start, window.end)
    return absent(reader, selected, start, end, shift, now)
