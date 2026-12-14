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
from itertools import chain, groupby

from focus.calendar import ShiftPolicy, local_date_of, shift_containing, shifts_between
from focus.contracts.evaluation import Evaluation
from focus.data.performance_obligations import Missing
from focus.performance import history, obligations, score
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
    missing: tuple[Missing, ...]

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
    # Resolve all assigned teams before loading scores. Count a missing result
    # only at the end of the credit window, including authorized overtime.
    now = services.clock.now()
    absent = obligations.missing(
        services,
        first,
        last,
        shift,
        teams=(key,) if level == "team" and not scope.all_teams else None,
        as_of=now,
    )
    due = tuple(r for r in absent if r.deadline <= now)
    if level == "team" and not scope.all_teams:
        return _Selection(level, key, first, last, shift, tuple(sorted(scope.teams)), (key,), due)
    groups = defaultdict(set)

    def group(team, superintendent, business):
        return {
            "team": team,
            "superintendent": superintendent or UNASSIGNED,
            "business_unit": business,
        }[level]

    for team, superintendent, business in history.membership(services, first, last, shift_number=shift):
        groups[group(team, superintendent, business)].add(team)
    for row in absent:
        if level == "superintendent" and not row.owner_known:
            # A purged roster does not prove absence from a named group.
            raise RollupError("ATTRIBUTION_UNAVAILABLE" if scope.all_teams else "OUT_OF_SCOPE")
        groups[group(row.team, row.superintendent, row.business_unit)].add(row.team)
    choices = tuple(sorted(k for k, v in groups.items() if scope.all_teams or v <= scope.teams))
    if not scope.all_teams and key not in choices:
        raise RollupError("OUT_OF_SCOPE")
    teams = None if scope.all_teams else tuple(sorted(groups[key]))
    missing = tuple(r for r in due if group(r.team, r.superintendent, r.business_unit) == key)
    return _Selection(level, key, first, last, shift, choices, teams, missing)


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


def pool_summary(accumulator, missing=0):
    """Withhold official scores where the finalized plan has unevaluated assignments."""
    summary = accumulator.finish()
    total = summary.count + missing
    unscored = summary.unscored + missing
    official = result_data(summary.official)
    partial = None
    if unscored:
        known = summary.partial if summary.unscored else summary.official
        partial = {
            "label": "PARTIAL",
            "scored": total - unscored,
            "missing": unscored,
            **result_data(known),
        }
    if missing:
        # Preserve the known subset only in the labeled partial. Unknown minutes
        # cannot be inserted as zero or blended into the official denominator.
        other = tuple(
            code
            for code in official["reasons"]
            if code != "NO_MEMBERS" and not code.startswith("SHIFTS_NOT_SCORED:")
        )
        official = result_data(None)
        official["reasons"] = (
            f"SHIFTS_NOT_SCORED: {unscored} of {total}",
            "MISSING_EVALUATION",
            *other,
        )
    return {"team_shifts": total, "unscored": unscored, "official": official, "partial": partial}


def summarize(rows, policy, *, missing=0):
    """Single-pass pooling of distinct current rows, including neutral shifts."""
    accumulator = score.RollupAccumulator(policy)
    for row in rows:
        accumulator.add(row)
    return pool_summary(accumulator, missing)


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


def _team_data(accumulators, gaps=None):
    return [
        {"team": team, **pool_summary(acc, gaps[acc] if gaps else 0)["official"]}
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


def _series(buckets, by, gaps):
    return [
        {
            "period": {"kind": by, "start": start, "end": end},
            "shift": shift,
            **pool_summary(acc, gaps[acc]),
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
        for row in history.iter_rows(services, s.start, s.end, summary=True, **s.filters()):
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
    gaps = Counter()
    for row in s.missing:
        if level != "team":
            gaps[teams[row.team]] += 1
        if level == "business_unit" and row.owner_known:
            gaps[owners[row.superintendent or UNASSIGNED]] += 1
        if by != "none":
            gaps[buckets[_bucket(by, s, row)]] += 1
    if level == "business_unit" and any(not r.owner_known for r in s.missing):
        # No child can be certified complete after losing a missing goal's binding.
        owners.clear()
    if s.missing:
        diagnostics = {"swap": None, "executability": None}
    children = []
    comparison = None
    if level == "superintendent":
        children = [
            {"node": team, "level": "team", **pool_summary(acc, gaps[acc])}
            for team, acc in sorted(teams.items())
        ]
        comparison = _spread([{"team": r["node"], **r["official"]} for r in children], target)
    elif level == "business_unit":
        children = [
            {"node": owner, "level": "superintendent", **pool_summary(acc, gaps[acc])}
            for owner, acc in sorted(owners.items())
        ]
        comparison = _spread(_team_data(teams, gaps), target)
    return {
        "level": level,
        "node": s.key,
        "choices": s.choices,
        **pool_summary(total, len(s.missing)),
        "children": children,
        "series": _series(buckets, by, gaps),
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
    absent = obligations.missing(
        services, first, last, number, teams=(key,) if level == "team" else None, as_of=now
    )
    for row in absent:
        if level == "business_unit" and row.business_unit != key:
            continue
        if level == "superintendent":
            if not row.owner_known:
                raise RollupError("ATTRIBUTION_UNAVAILABLE")
            if (row.superintendent or UNASSIGNED) != key:
                continue
        raise RollupError("PERIOD_OPEN" if row.deadline > now else "MISSING_EVALUATION")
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


def _unexplained_must(job):
    # The missed work, priority and absence of a reason must be on one unit.
    return (
        job.outcome == "missed"
        and job.priority_tier == "MUST"
        and "NO_REASON_ON_RECORD" in (job.causes or "").split(",")
    )


def _matches(job, outcome):
    if outcome == "out_of_sequence":
        return job.out_of_sequence
    if outcome == "unexplained_must":
        return _unexplained_must(job)
    return job.outcome == outcome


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
        if _unexplained_must(job):
            observed.add("unexplained_must")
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


def _validate_page(group, outcome, limit, job_page):
    if group not in ("job", "job_aircraft") or outcome not in (
        "all",
        *_OUTCOMES,
        "out_of_sequence",
        "unexplained_must",
    ):
        raise RollupError("INVALID_GROUP")
    if type(limit) is not int or not 1 <= limit <= 500:
        raise RollupError("INVALID_LIMIT")
    if type(job_page) is not int or not 1 <= job_page <= 1_000_000:
        raise RollupError("INVALID_PAGE")


def job_patterns(rows, *, group="job", outcome="all", limit=50, job_page=1):
    """Fold a repository stream ordered by SOI and line. Memory is bounded by the page.

    An outcome filter selects groups. Every selected group retains its complete
    minute breakdown and causes (counts of units); filtering for misses must
    not discard the successful attempts from that job's adherence.
    """
    _validate_page(group, outcome, limit, job_page)
    offset = (job_page - 1) * limit

    def key(row):
        job = row.job
        return (job.soi or job.job_id, job.line_number if group == "job_aircraft" else None)

    totals = _quantities()
    jobs = []
    count = 0
    for (soi, line), items in groupby(rows, key):
        # Count matched groups, not rows. An aircraft can have several
        # attempts and outcomes for a single job within this date range.
        details = offset <= count < offset + limit
        if not details and outcome == "all":
            # Fold the rest directly into the period totals, without constructing
            # a breakdown or a cause map per job outside the requested page.
            count += 1
            for item in items:
                _observe(totals, item.job)
            continue
        if not details:
            # Many line-specific jobs have a single outcome. Fold them
            # directly without building eight quantities and a cause map.
            # Inspect at most two items, then put both back for the full fold.
            stream = iter(items)
            first = next(stream)
            second = next(stream, None)
            if second is None:
                if _matches(first.job, outcome):
                    count += 1
                    _observe(totals, first.job)
                continue
            items = chain((first, second), stream)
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
    from focus.performance.diagnostics import REPEAT_DAYS, REPEAT_MIN_SHIFTS, repeat_miss_jobs

    if type(page) is not int or not 1 <= page <= 1_000_000:
        raise RollupError("INVALID_PAGE")
    first = end - (REPEAT_DAYS - 1) * _DAY if end.toordinal() >= REPEAT_DAYS else Day.min
    s = _select(services, scope, level, key, "custom", None, shift, first, end)
    size = 50
    offset = (page - 1) * size
    result = (
        ([], None)
        if s.missing
        else history.repeat_page(
            services, first, end, minimum=REPEAT_MIN_SHIFTS, offset=offset, limit=size, **s.filters()
        )
    )
    if result is None:
        # Fixture history is sorted by SOI. Keep only one group and the requested page.
        rows = history.jobs(services, first, end, **s.filters())
        candidates = []
        count = None
        for soi, group in groupby(rows, lambda r: r.job.soi or r.job.job_id):
            if count is None:
                count = 0
            if repeat_miss_jobs(group, end):
                if offset <= count < offset + size:
                    candidates.append(soi)
                count += 1
    else:
        candidates, count = result
    return {
        "repeat_miss_jobs": candidates if count is not None else None,
        "repeat_miss_count": count,
        "repeat_miss_pages": (count + size - 1) // size if count is not None else None,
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
    job_page=1,
):
    s = _select(services, scope, level, key, period, date, shift, start, end)
    filters = s.filters()
    _validate_page(group, outcome, limit, job_page)
    # SQL selects groups and totals. Both stores fold every attempt on the
    # displayed page with the same canonical breakdown.
    page = history.job_page(
        services,
        s.start,
        s.end,
        group=group,
        limit=limit,
        job_page=job_page,
        outcome=outcome,
        **filters,
    )
    if page is None:
        data = job_patterns(
            history.jobs(services, s.start, s.end, **filters),
            group=group,
            outcome=outcome,
            limit=limit,
            job_page=job_page,
        )
    else:
        rows, totals = page
        data = job_patterns(rows, group=group, limit=limit)
        data["totals"] = totals
    if s.missing:
        data["totals"] = {
            **dict.fromkeys(_quantities()),
            "groups": None,
            "missing_evaluations": len(s.missing),
            "observed": data["totals"],
        }
    return {
        **data,
        "team_shifts": history.shift_count(services, s.start, s.end, **filters) + len(s.missing),
    }
