"""Read-only demonstration of long range reports. There is no HTTP route or write."""

from dataclasses import dataclass
from datetime import date, timedelta
from threading import Event

from focus.calendar import parse_shift_id
from focus.data.fixture_store import FixtureStore
from focus.performance import history, rollup
from focus.web.security import fixture_identity, require_grants

DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class Assignment:
    """Synthetic expected ledger membership, independent of the observed grades."""

    team: str
    superintendent: str | None
    business_unit: str
    first: date
    last: date
    shifts: tuple[int, ...] = (1, 2, 3)


class ReportStopped(Exception):
    pass


class _Changed(Exception):
    pass


def windows(first, last, policy):
    if type(first) is not date or type(last) is not date or first > last:
        raise ReportStopped("INVALID_PERIOD")
    limit = policy.int("performance.rollup_max_custom_days")
    if limit < 1:
        raise ReportStopped("INVALID_LIMIT")
    while True:
        end = first + min((last - first).days, limit - 1) * DAY
        yield rollup.period_bounds("custom", start=first, end=end, policy=policy)
        if end == last:
            break
        first = end + DAY


def report(
    services,
    identity,
    roster,
    first,
    last,
    *,
    level="business_unit",
    node=None,
    cancel=None,
    progress=lambda event: None,
    max_restarts=1,
):
    """Use a trusted immutable roster and an authenticated, server-selected demo identity."""
    if type(first) is not date or type(last) is not date or first > last:
        raise ReportStopped("INVALID_PERIOD")
    cfg, policy = services.settings, services.policies.grading
    store = services.repositories.plans.store
    if (
        cfg.mode != "fixture"
        or cfg.sql_configured
        or not isinstance(store, FixtureStore)
        or identity != fixture_identity(identity.persona, cfg)
    ):
        raise ReportStopped("FIXTURE_ONLY")
    require_grants(identity, frozenset({"reader"}))
    scope = identity.scope
    node = rollup._node(services, level, node, scope)
    if level == "team":
        rollup.require_team(services, scope, node)
    if (
        not isinstance(roster, tuple)
        or not roster
        or any(not isinstance(a, Assignment) for a in roster)
    ):
        raise ReportStopped("ROSTER_REQUIRED")
    if type(max_restarts) is not int or not 0 <= max_restarts <= 3:
        raise ReportStopped("INVALID_RESTART_LIMIT")
    cancel = cancel or Event()

    def check():
        if cancel.is_set():
            raise ReportStopped("CANCELLED")

    def version():
        check()
        return store.revision_id("history:" + cfg.scope_key)

    def pinned():
        if version() != revision:
            raise _Changed

    def authorize(team):
        if not scope.all_teams and team not in scope.teams:
            raise ReportStopped("OUT_OF_SCOPE")

    filters = rollup._filters(level, node, None)
    members = tuple(
        a
        for a in roster
        if a.first <= last and a.last >= first and (getattr(a, level) or rollup.UNASSIGNED) == node
    )
    for a in members:
        authorize(a.team)
        if (
            a.first > a.last
            or not isinstance(a.shifts, tuple)
            or not a.shifts
            or any(type(n) is not int or n not in (1, 2, 3) for n in a.shifts)
        ):
            raise ReportStopped("INVALID_ROSTER")
    if not members:
        raise ReportStopped("NO_EXPECTED_MEMBERS")
    total_days = (last - first).days + 1

    def stream():
        nonlocal count
        for start, end in windows(first, last, policy):
            pinned()
            last_order = None
            seen = set()
            for row in history.iter_rows(services, start, end, **scoped):
                check()
                authorize(row.team)
                d, n = row.shift.production_day, row.shift.shift_number
                order = d, n
                if (
                    not start <= d <= end
                    or (last_order and order < last_order)
                    or parse_shift_id(row.shift_id) != (cfg.site, d, n)
                ):
                    raise ReportStopped("INVALID_SHIFT_ORDER")
                if order != last_order:
                    seen.clear()
                    last_order = order
                if row.team in seen:
                    raise ReportStopped("DUPLICATE_TEAM_SHIFT")
                seen.add(row.team)
                owner = row.shift.superintendent
                if not any(
                    a.first <= d <= a.last
                    and n in a.shifts
                    and a.superintendent == owner
                    and a.business_unit == row.shift.business_unit
                    for a in by_team.get(row.team, ())
                ):
                    raise ReportStopped("UNEXPECTED_MEMBER")
                count += 1
                yield row
            pinned()
            progress(
                {
                    "event": "window",
                    "attempt": attempt,
                    "through": end,
                    "days": (end - first).days + 1,
                    "total_days": total_days,
                }
            )

    # One accounting slot per expected team and shift number per day. Reject
    # ambiguous ownership, including overlaps across two assignments.
    by_team = {}
    expected = 0
    for member in members:
        check()
        others = by_team.setdefault(member.team, [])
        if len(set(member.shifts)) != len(member.shifts) or any(
            max(member.first, a.first, first) <= min(member.last, a.last, last)
            and set(member.shifts).intersection(a.shifts)
            for a in others
        ):
            raise ReportStopped("AMBIGUOUS_ROSTER")
        others.append(member)
        expected += len(member.shifts) * ((min(last, member.last) - max(first, member.first)).days + 1)
    scoped = filters if scope.all_teams else {**filters, "teams": tuple(sorted(scope.teams))}
    for attempt in range(1, max_restarts + 2):
        revision = version()
        try:
            # All-window preflight. A denial at the very end prevents even
            # the first performance row from being read.
            for start, end in windows(first, last, policy):
                check()
                for team, _, _ in history.membership(services, start, end, **filters):
                    authorize(team)
                pinned()
            count = 0
            summary = rollup.summarize(stream(), policy)
            missing = expected - count
            pinned()
            return {
                "status": "MISSING_TEAM_SHIFTS" if missing else "complete",
                "first": first,
                "last": last,
                "level": level,
                "node": node,
                "attempts": attempt,
                "revision": revision,
                "expected": expected,
                "missing": missing,
                "policy_id": policy.policy_id,
                "summary": None if missing else summary,
                "covered_only": summary if missing else None,
            }
        except _Changed:
            if attempt > max_restarts:
                raise ReportStopped("REVISION_DRIFT") from None
            progress({"event": "restart", "attempt": attempt, "days": 0, "total_days": total_days})
