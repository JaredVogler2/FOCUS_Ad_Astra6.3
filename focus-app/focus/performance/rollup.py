"""Canonical team-shift rollups. Calendar labels come from the stored production day.

Read paths use the permanent light projections. Only an explicit report freeze
creates a revision. No period query loads a snapshot, plan or unit evidence.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date as Day
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import groupby

from focus.calendar import ShiftPolicy, local_date_of, shift_containing, shifts_between
from focus.contracts.evaluation import Evaluation
from focus.performance import history, score
from focus.performance.outcomes import job_rows, record
from focus.timebase import to_minute

__all__ = (
    "LEVELS",
    "UNASSIGNED",
    "RollupError",
    "freeze_period",
    "job_patterns",
    "job_rows",
    "performance_jobs",
    "period_bounds",
    "periods",
    "record",
    "repeat_miss_page",
    "require_team",
    "result_data",
    "rollup",
    "spread",
    "summarize",
)
LEVELS = ("team", "superintendent", "business_unit")
UNASSIGNED = "UNASSIGNED"
_PERIOD_NAMES = {
    "SHIFT": "shift",
    "DAY": "day",
    "ISO_WEEK": "week",
    "ROLLING_30_DAYS": "rolling30",
    "MONTH": "month",
    "QUARTER": "quarter",
    "YEAR": "year",
    "CUSTOM": "custom",
}
_BY = ("none", "shift", "day", "week", "month", "quarter")
_OUTCOMES = ("done", "missed", "excused", "open", "unplanned", "no_plan")
_DAY = timedelta(days=1)


class RollupError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def periods(policy):
    try:
        return tuple(_PERIOD_NAMES[key] for key in policy.seq("performance.rollup_periods"))
    except KeyError:
        raise RollupError("INVALID_PERIOD_POLICY") from None


def _date(value):
    if type(value) is Day:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return Day.fromisoformat(value)
        except ValueError:
            pass
    raise RollupError("INVALID_PERIOD")


def _shift(value):
    if value is None:
        return None
    if type(value) is int and 1 <= value <= 3:
        return value
    if isinstance(value, str) and re.fullmatch("S?[123]", value):
        return int(value[-1])
    raise RollupError("INVALID_SHIFT")


def _target(value, policy):
    if value is None:
        value = policy.int("performance.team_target_score")
    if (
        type(value) not in (str, int, Decimal)
        or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]+)?", str(value))
        or not 0 <= Decimal(value) <= 100
    ):
        raise RollupError("INVALID_TARGET")
    return Decimal(value)


def _bounds(period, day):
    if period in ("shift", "day"):
        return day, day
    if period == "week":
        first = day - day.weekday() * _DAY
        return first, first + 6 * _DAY
    if period == "rolling30":
        return day - 29 * _DAY, day
    if period == "year":
        return Day(day.year, 1, 1), Day(day.year, 12, 31)
    month = day.month
    if period == "quarter":
        month -= (month - 1) % 3
    last = month + 2 if period == "quarter" else month
    return Day(day.year, month, 1), Day(day.year, last, monthrange(day.year, last)[1])


def period_bounds(period="day", date=None, shift=None, start=None, end=None, *, policy):
    """Inclusive local production days. An explicit range must match its named period."""
    if period not in periods(policy):
        raise RollupError("INVALID_PERIOD")
    if _shift(shift) is None and period == "shift":
        raise RollupError("SHIFT_REQUIRED")
    if period == "custom":
        if date is not None:
            raise RollupError("INVALID_PERIOD")
        first, last = _date(start), _date(end)
        if first > last:
            raise RollupError("INVALID_PERIOD")
        if (last - first).days + 1 > policy.int("performance.rollup_max_custom_days"):
            raise RollupError("PERIOD_TOO_LONG")
        return first, last
    anchor = date if date is not None else end if period == "rolling30" else start
    try:
        first, last = _bounds(period, _date(anchor))
    except OverflowError:
        raise RollupError("INVALID_PERIOD") from None
    if (start is not None and _date(start) != first) or (end is not None and _date(end) != last):
        raise RollupError("INVALID_PERIOD")
    return first, last


def _node(services, level, key, scope=None):
    if level not in LEVELS:
        raise RollupError("INVALID_LEVEL")
    if key is None:
        if level == "business_unit":
            return services.settings.scope_key
        if level == "team":
            if scope and not scope.all_teams and len(scope.teams) == 1:
                return next(iter(scope.teams))
            raise RollupError("TEAM_REQUIRED")
        raise RollupError("NODE_REQUIRED")
    size = {"team": 80, "superintendent": 50, "business_unit": 128}[level]
    if (
        not isinstance(key, str)
        or not key.strip()
        or not key.isprintable()
        or len(key.encode("utf-16le")) > 2 * size
    ):
        raise RollupError("INVALID_NODE")
    return key


def require_team(services, scope, team):
    """Authorize against the trusted caller scope before asking if a team exists."""
    if not scope.all_teams and not scope.teams:
        raise RollupError("OUT_OF_SCOPE")
    team = _node(services, "team", team, scope)
    if not scope.all_teams and team not in scope.teams:
        raise RollupError("OUT_OF_SCOPE")
    return team


def _filters(level, key, shift):
    result = {"shift_number": shift}
    if level == "team":
        result["teams"] = (key,)
    else:
        result[level] = key
    return result


@dataclass(frozen=True, slots=True)
class _Selection:
    level: str
    key: str
    start: Day
    end: Day
    shift: int | None
    choices: tuple[str, ...]
    teams: tuple[str, ...] | None

    def filters(self):
        result = _filters(self.level, self.key, self.shift)
        if self.teams is not None:
            result["teams"] = self.teams
        return result


def _select(services, scope, level, key, period, date, shift, start, end):
    key = _node(services, level, key, scope)
    if level == "team":
        require_team(services, scope, key)
    elif not scope.all_teams and not scope.teams:
        raise RollupError("OUT_OF_SCOPE")
    shift = _shift(shift)
    if period != "custom" and date is None and start is None and end is None:
        now = to_minute(services.clock.now())
        calendar = ShiftPolicy.from_policy(services.policies.planning)
        active = shift_containing(now, calendar, services.settings.site)
        date = active.start_date if active else local_date_of(now, calendar)
        if period == "shift" and shift is None and active:
            shift = active.number
    first, last = period_bounds(period, date, shift, start, end, policy=services.policies.grading)
    # Membership is a distinct attribution-only lookup. Never load performance to
    # discover the teams, nor silently filter a larger group's result to a subset.
    if level == "team" and not scope.all_teams:
        return _Selection(level, key, first, last, shift, tuple(sorted(scope.teams)), (key,))
    groups = defaultdict(set)
    for team, superintendent, business in history.membership(services, first, last, shift_number=shift):
        node = {
            "team": team,
            "superintendent": superintendent or UNASSIGNED,
            "business_unit": business,
        }[level]
        groups[node].add(team)
    choices = tuple(sorted(k for k, v in groups.items() if scope.all_teams or v <= scope.teams))
    if not scope.all_teams and key not in choices:
        raise RollupError("OUT_OF_SCOPE")
    teams = None if scope.all_teams else tuple(sorted(groups[key]))
    return _Selection(level, key, first, last, shift, choices, teams)


def result_data(evaluation: Evaluation | score.PeriodResult | None):
    """Expose the stored trace, including nulls on withheld and neutral results."""
    trace = evaluation.result if evaluation else None
    c = evaluation.components if evaluation else None
    a, h = (trace.A, trace.H) if trace else (None, None)
    return {
        "status": evaluation.status if evaluation else "unknown",
        "score": evaluation.score if evaluation else None,
        "grade": evaluation.grade if evaluation else None,
        "reasons": evaluation.status_reasons if evaluation else ("NO_MEMBERS",),
        "components": {
            **{
                name.lower(): getattr(c, name, None)
                for name in ("B0", "B", "E", "D", "Cp", "U", "Uc", "O", "oos_affected")
            },
            "base": trace.base if trace else None,
            "final": trace.final if trace else None,
            "attainment_a": a,
            "adherence_h": h,
        },
    }


def _summary(accumulator):
    summary = accumulator.finish()
    partial = None
    if summary.unscored:
        partial = {
            "label": "PARTIAL",
            "scored": summary.count - summary.unscored,
            "missing": summary.unscored,
            **result_data(summary.partial),
        }
    return {
        "team_shifts": summary.count,
        "unscored": summary.unscored,
        "official": result_data(summary.official),
        "partial": partial,
    }


def summarize(rows, policy):
    """Single-pass pooling of distinct current rows, including neutral shifts."""
    accumulator = score.RollupAccumulator(policy)
    for row in rows:
        accumulator.add(row)
    return _summary(accumulator)


def _spread(teams, threshold):
    scores = [t["score"] for t in teams if t["score"] is not None]
    return {
        "teams": teams,
        "at_or_above_target": sum(v >= threshold for v in scores),
        "lowest": min(scores, default=None),
        "highest": max(scores, default=None),
        "range": max(scores) - min(scores) if scores else None,
        "grades": dict(Counter(t["grade"] for t in teams if t["grade"] is not None)),
    }


def _team_data(accumulators):
    return [
        {"team": team, **result_data(acc.finish().official)}
        for team, acc in sorted(accumulators.items())
    ]


def spread(rows, policy, target=None):
    threshold = _target(target, policy)
    teams = defaultdict(lambda: score.RollupAccumulator(policy))
    for row in rows:
        teams[row.team].add(row)
    return _spread(_team_data(teams), threshold)


def _bucket(by, selection, shift):
    first, last = _bounds(by, shift.production_day)
    number = shift.shift_number if by == "shift" else None
    return max(first, selection.start), min(last, selection.end), number


def _series(buckets, by):
    return [
        {
            "period": {"kind": by, "start": start, "end": end},
            "shift": shift,
            **_summary(acc),
        }
        for (start, end, shift), acc in sorted(buckets.items())
    ]


def rollup(
    level, key, period, start, end, scope, *, services, date=None, shift=None, by="none", target=None
):
    """Fold current rows once. Retain only the requested partitions and their sums."""
    from focus.performance.diagnostics import pooled_diagnostics

    if by not in _BY:
        raise RollupError("INVALID_BREAKDOWN")
    policy = services.policies.grading
    target = _target(target, policy)
    s = _select(services, scope, level, key, period, date, shift, start, end)

    def accumulator():
        return score.RollupAccumulator(policy, scope_key=services.settings.scope_key)

    total = accumulator()
    teams = defaultdict(accumulator)
    owners = defaultdict(accumulator)
    buckets = defaultdict(accumulator)
    notes = Counter()

    def fold():
        for row in history.iter_rows(services, s.start, s.end, **s.filters()):
            total.add(row)
            owner = row.shift.superintendent or UNASSIGNED
            if level != "team":
                teams[row.team].add(row)
            if level == "business_unit":
                owners[owner].add(row)
            if by != "none":
                buckets[_bucket(by, s, row.shift)].add(row)
            if note := row.shift.superintendent_note:
                notes[row.team, owner, note] += 1
            # The diagnostics consumer drives the same stream. Diagnostic maps and
            # exact evaluation objects can be released immediately after each row.
            yield row

    diagnostics = pooled_diagnostics(
        fold(),
        fleet=level == "business_unit" and s.key == services.settings.scope_key and s.shift is None,
    )
    children = []
    comparison = None
    if level == "superintendent":
        children = [
            {"node": team, "level": "team", **_summary(acc)} for team, acc in sorted(teams.items())
        ]
        comparison = _spread([{"team": r["node"], **r["official"]} for r in children], target)
    elif level == "business_unit":
        children = [
            {"node": owner, "level": "superintendent", **_summary(acc)}
            for owner, acc in sorted(owners.items())
        ]
        comparison = _spread(_team_data(teams), target)
    return {
        "level": level,
        "node": s.key,
        "choices": s.choices,
        **_summary(total),
        "children": children,
        "series": _series(buckets, by),
        "spread": comparison,
        "diagnostics": diagnostics,
        "attribution_notes": [
            {"team": team, "superintendent": owner, "note": note, "team_shifts": count}
            for (team, owner, note), count in sorted(notes.items())
        ],
        "period": {"start": s.start, "end": s.end, "kind": period},
    }


def freeze_period(
    services, *, level="business_unit", node=None, period="custom", start, end, shift=None
):
    """Append an evaluator report for a closed production period.

    A single shift uses node:S1 (or :S2/:S3) so one date's three reports
    cannot supersede one another in AGG:<level>:<node>:<period>:<from>:<to>.
    """
    if services.settings.role != "evaluator":
        raise RollupError("ROLE_MISMATCH")
    key = _node(services, level, node)
    number = _shift(shift)
    if number is not None and period != "shift":
        raise RollupError("INVALID_SHIFT")
    policy = services.policies.grading
    first, last = period_bounds(period, shift=number, start=start, end=end, policy=policy)
    label = key if number is None else f"{key}:S{number}"
    series = f"AGG:{level}:{label}:{period}:{first}:{last}"
    if not series.isascii() or len(series) > 160:
        raise RollupError("INVALID_SERIES_KEY")
    calendar = ShiftPolicy.from_policy(services.policies.planning)
    now = services.clock.now()
    if last >= Day.max - _DAY or any(
        s.end > to_minute(now)
        for s in shifts_between(last, last, calendar, services.settings.site)
        if number is None or s.number == number
    ):
        raise RollupError("PERIOD_OPEN")
    prior = history.current(services, series)

    def members():
        found = False
        for row in history.iter_rows(services, first, last, **_filters(level, key, number)):
            found = True
            if (
                max(
                    row.shift.window_end_utc,
                    row.evaluation.cutoff_utc,
                    row.evaluation.knowledge_time_utc,
                )
                > now
            ):
                raise RollupError("PERIOD_OPEN")
            yield row.evaluation
        if not found:
            raise RollupError("NO_MEMBERS")

    result, evidence = score.aggregate_with_evidence(
        members(),
        policy,
        series_key=series,
        team=key if level == "team" else None,
        scope_key=services.settings.scope_key,
    )
    return history.freeze(services, result, evidence, expected_version=prior[0] if prior else 0)


def _quantities():
    return dict.fromkeys(("planned_minutes", *_OUTCOMES, "out_of_sequence"), Fraction())


def _add(metrics, name, value):
    metrics[name] = None if value is None or metrics[name] is None else metrics[name] + value


def _observe(metrics, job):
    _add(metrics, job.outcome, job.minutes)
    if job.outcome not in ("unplanned", "no_plan"):
        _add(metrics, "planned_minutes", job.minutes)
    if job.out_of_sequence:
        _add(metrics, "out_of_sequence", job.minutes)


def _metrics(jobs, *, details):
    metrics = _quantities()
    causes = Counter()
    observed = set()
    name = None
    for r in jobs:
        job = r.job
        _observe(metrics, job)
        observed.add(job.outcome)
        if job.out_of_sequence:
            observed.add("out_of_sequence")
        if details:
            name = name or r.name
            if job.causes:
                causes.update(set(job.causes.split(",")))
    return metrics, observed, name, dict(causes)


def _adherence(metrics, has_open):
    done, missed = metrics["done"], metrics["missed"]
    if has_open or done is None or missed is None or done + missed == 0:
        return None
    return done / (done + missed)


def job_patterns(rows, *, group="job", outcome="all", limit=50):
    """Fold a repository stream ordered by SOI and line. Memory is bounded by the page.

    An outcome filter selects groups. Every selected group retains its complete
    minute breakdown and causes (counts of units); filtering for misses must
    not discard the successful attempts from that job's adherence.
    """
    if group not in ("job", "job_aircraft") or outcome not in ("all", *_OUTCOMES, "out_of_sequence"):
        raise RollupError("INVALID_GROUP")
    if type(limit) is not int or not 1 <= limit <= 500:
        raise RollupError("INVALID_LIMIT")

    def key(row):
        job = row.job
        return (job.soi or job.job_id, job.line_number if group == "job_aircraft" else None)

    totals = _quantities()
    jobs = []
    count = 0
    for (soi, line), items in groupby(rows, key):
        details = len(jobs) < limit
        if not details and outcome == "all":
            # Fold the rest directly into the period totals, without constructing
            # a breakdown or a cause map per job outside the requested page.
            count += 1
            for item in items:
                _observe(totals, item.job)
            continue
        metrics, seen, name, causes = _metrics(items, details=details)
        if outcome != "all" and outcome not in seen:
            continue
        count += 1
        for metric, value in metrics.items():
            _add(totals, metric, value)
        if details:
            item = {
                "soi": soi,
                "description": name,
                **metrics,
                "causes": causes,
                "adherence": _adherence(metrics, "open" in seen),
            }
            if group == "job_aircraft":
                item["line"] = line
            jobs.append(item)
    return {"jobs": jobs, "totals": {**totals, "groups": count}}


def repeat_miss_page(services, scope, level, key, end, shift, page):
    """Resolve membership for the full IE window, which can extend beyond the score period."""
    from focus.performance.diagnostics import REPEAT_DAYS, repeat_miss_jobs

    if type(page) is not int or not 1 <= page <= 1_000_000:
        raise RollupError("INVALID_PAGE")
    first = end - (REPEAT_DAYS - 1) * _DAY if end.toordinal() >= REPEAT_DAYS else Day.min
    s = _select(services, scope, level, key, "custom", None, shift, first, end)
    rows = history.jobs(services, first, end, **s.filters())
    # Both stores stream complete SOI groups. The diagnostic retains at most
    # the threshold number of distinct team-shifts for one SOI at a time.
    size = 50
    offset = (page - 1) * size
    candidates = []
    count = 0
    evidence = False
    for soi, group in groupby(rows, lambda r: r.job.soi or r.job.job_id):
        evidence = True
        if not repeat_miss_jobs(group, end):
            continue
        if offset <= count < offset + size:
            candidates.append(soi)
        count += 1
    return {
        "repeat_miss_jobs": candidates if evidence else None,
        "repeat_miss_count": count if evidence else None,
        "repeat_miss_pages": (count + size - 1) // size if evidence else None,
        "repeat_miss_page": page,
        "repeat_miss_start": first,
        "repeat_miss_end": end,
    }


def performance_jobs(
    level,
    key,
    period,
    start,
    end,
    scope,
    *,
    services,
    date=None,
    shift=None,
    group="job",
    outcome="all",
    limit=50,
):
    s = _select(services, scope, level, key, period, date, shift, start, end)
    filters = s.filters()
    data = job_patterns(
        history.jobs(services, s.start, s.end, **filters), group=group, outcome=outcome, limit=limit
    )
    return {**data, "team_shifts": history.shift_count(services, s.start, s.end, **filters)}
