"""Typed, isolated overrides to one admitted scenario copy (A64, A65, P29-04).

The scenario worker seals the resulting snapshot with the base snapshot identity
and normalized changes. Neither the admitted facts nor the policy registry change.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from fractions import Fraction
from types import MappingProxyType

from focus.analytics.scenario_roster import extend_roster
from focus.calendar import CalendarService, calendar_coverage_enabled, indexed_coverage_gaps
from focus.data.graph_rules import propagate
from focus.data.parts import attach_part_releases
from focus.data.readiness import DispositionBook, sequence
from focus.data.snapshot_builder import Snapshot
from focus.policy import Policy
from focus.timebase import as_utc, ceil_minute, from_minute, to_minute

type Change = Mapping[str, str | int]

FIELDS = MappingProxyType(
    {
        "virtual_staffing": frozenset(("team", "date", "shift", "add")),
        "eta_forecast": frozenset(("release_id", "forecast_at")),
        "duration_statistic": frozenset(("statistic",)),
        "daily_cost": frozenset(("line", "daily_rate_cents")),
        "calendar_day": frozenset(("line", "date", "status")),
        "travel_minutes": frozenset(("changed_aircraft_minutes",)),
        "task_priority": frozenset(("job_id", "rank")),
    }
)
_LIMITS = {
    "line": (1, 999999),
    "shift": (1, 3),
    "add": (1, 10),
    "daily_rate_cents": (0, 10**12),
    "changed_aircraft_minutes": (0, 240),
    "rank": (1, 20),
}
_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_PATTERNS = {
    "team": r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}",
    "date": _DATE,
    "forecast_at": _DATE
    + r"T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
    "release_id": r"REL-[0-9a-f]{64}",
    "job_id": r"JOB-[0-9a-f]{64}",
    "statistic": r"P50|P55|MEAN|P75|P90",
    "status": r"WORKING|NONWORKING",
}


class ScenarioChangeError(ValueError):
    def __init__(self, code="UNSUPPORTED_CHANGE"):
        self.code = code
        super().__init__(code)


def _instant(value):
    instant = as_utc(datetime.fromisoformat(value))
    # ISO parsing truncates to microseconds. Even a sub-microsecond fraction
    # after an exact minute must advance a part's scheduling floor.
    if not instant.microsecond and "." in value:
        fraction = re.match(r"[0-9]+", value.split(".", 1)[1])[0]
        if fraction.strip("0"):
            instant = instant.replace(microsecond=1)
    return instant


def _validate(name, value):
    if name in _LIMITS:
        lo, hi = _LIMITS[name]
        if type(value) is not int or not lo <= value <= hi:
            raise ScenarioChangeError()
    elif type(value) is not str or not re.fullmatch(_PATTERNS[name], value):
        raise ScenarioChangeError()
    try:
        if name == "date":
            date.fromisoformat(value)
        elif name == "forecast_at":
            from_minute(ceil_minute(_instant(value)))
    except (ValueError, OverflowError):
        raise ScenarioChangeError() from None


def normalize_changes(changes) -> tuple[Change, ...]:
    """Revalidate persisted commands too. No flags, implicit casts or defaults."""
    if not isinstance(changes, (tuple, list)) or not 1 <= len(changes) <= 20:
        raise ScenarioChangeError()
    singles = set()
    result = []
    for item in changes:
        if not isinstance(item, Mapping):
            raise ScenarioChangeError()
        change = dict(item)
        kind = change.get("type")
        if type(kind) is not str or kind not in FIELDS or change.keys() != FIELDS[kind] | {"type"}:
            raise ScenarioChangeError()
        if kind in ("duration_statistic", "travel_minutes"):
            if kind in singles:
                raise ScenarioChangeError()
            singles.add(kind)
        for name in FIELDS[kind]:
            _validate(name, change[name])
        result.append(MappingProxyType(change))
    return tuple(result)


def _override(policy, grouped):
    values = dict(policy.values)
    for kind, key, field in (
        ("travel_minutes", "travel.changed_aircraft_minutes", "changed_aircraft_minutes"),
        ("duration_statistic", "duration.default_statistic", "statistic"),
    ):
        if kind in grouped:
            values[key] = replace(policy.raw(key), value=grouped[kind][0][field])
    return replace(policy, values=MappingProxyType(values))


def _assume_costs(terms, changes):
    updated = dict(terms)
    for change in changes:
        line, cents = change["line"], change["daily_rate_cents"]
        if line not in terms:
            raise ScenarioChangeError()
        term = terms[line]
        # The assumption supplies only a rate. A missing due or unsupported
        # curve/currency remains unpriceable, and caps and floors still apply.
        status = "KNOWN" if cents else "ZERO"
        if term.status == "UNSUPPORTED":
            status = "UNSUPPORTED"
        elif term.due_minute is None:
            status = "UNKNOWN"
        reasons = term.reasons if status in ("UNKNOWN", "UNSUPPORTED") else ()
        updated[line] = replace(
            term,
            status=status,
            authority="SCENARIO_ASSUMED",
            daily_rate_cents=Fraction(cents),
            daily_rate_text=f"{cents // 100}.{cents % 100:02d}00",
            reasons=(*reasons, "SCENARIO_ASSUMED"),
            selector=None,
            term_id=None,
            term_version=None,
            contract_key=None,
            assignment_id=None,
            scenario_revision_id=None,
            rate_source_reference="SCENARIO_ASSUMED",
            rate_table_id=None,
            rate_table_rate_text=None,
            rate_table_sha=None,
            active_rate_table_id=None,
        )
    return MappingProxyType(updated)


def apply_changes(snapshot: Snapshot, changes, policy: Policy) -> tuple[Snapshot, Policy]:
    """Derive new facts for the worker to seal. Never mutate an admission or a live policy."""
    if snapshot.namespace != "SCENARIO":
        raise ScenarioChangeError()
    if snapshot.policy != policy or snapshot.policy_id != policy.policy_id:
        raise ScenarioChangeError("POLICY_MISMATCH")
    grouped = defaultdict(list)
    for change in normalize_changes(changes):
        grouped[change["type"]].append(change)
    policy = _override(policy, grouped)
    sections = dict(snapshot.sections)
    if "virtual_staffing" in grouped:
        try:
            sections["pools"] = extend_roster(snapshot, grouped["virtual_staffing"])
        except ValueError:
            raise ScenarioChangeError() from None
    if "daily_cost" in grouped:
        sections["economics"] = _assume_costs(sections["economics"], grouped["daily_cost"])
    if "task_priority" in grouped:
        ranks = {x["job_id"]: x["rank"] for x in grouped["task_priority"]}
        if not ranks.keys() <= snapshot.census.by_id.keys():
            raise ScenarioChangeError()
        sections["scenario_priority"] = MappingProxyType(ranks)
    if "eta_forecast" in grouped:
        sections["parts"] = _retime(sections["parts"], grouped["eta_forecast"])
    if grouped.keys() & {"calendar_day", "eta_forecast", "duration_statistic"}:
        snapshot = _refresh(snapshot, sections, grouped, policy)
    return replace(snapshot, sections=MappingProxyType(sections), policy=policy), policy


def _retime(parts, changes):
    forecasts = {change["release_id"]: _instant(change["forecast_at"]) for change in changes}
    releases = {m.id: m for m in parts.releases}
    for release_id, eta in forecasts.items():
        release = releases.get(release_id)
        if release is None or release.kind != "PART":
            raise ScenarioChangeError()
        if release.status == "CONFIRMED" or release.ready_at is not None:
            raise ScenarioChangeError("RELEASE_CONFIRMED")
        # The forecast cannot precede a reopening or stand in for a receipt.
        floor = max(eta, release.reopened_at) if release.reopened_at else eta
        reasons = tuple(
            x
            for x in release.reasons
            if x not in ("DATE_ONLY_ECD_FLOOR", "PAST_ECD_NOT_RECEIPT", "UNKNOWN_ECD", "TIMED_ETA")
        )
        releases[release_id] = replace(
            release,
            status="REVOKED" if release.reopened_at else "CONDITIONAL",
            precision="TIMESTAMP",
            forecast_at=from_minute(ceil_minute(floor)),
            reasons=(*reasons, "TIMED_ETA", "SCENARIO_ASSUMED"),
        )
    shortages = []
    for row in parts.shortages:
        if row.release_id in forecasts:
            if row.received_at is not None or row.status == "RECEIVED":
                raise ScenarioChangeError("RELEASE_CONFIRMED")
            release = releases[row.release_id]
            row = replace(
                row,
                eta_at=forecasts[row.release_id],
                reasons=release.reasons,
                status="REOPENED" if release.reopened_at else "LINKED",
            )
        shortages.append(row)
    return replace(parts, releases=tuple(releases.values()), shortages=tuple(shortages))


def _calendar(snapshot, changes, book):
    facts = snapshot.sections["calendars"]
    calendars = dict(facts.calendars)
    last, coverage = dict(facts.last_eligible), dict(facts.coverage)
    edited = set()
    for change in changes:
        line, day = change["line"], date.fromisoformat(change["date"])
        cal = calendars.get(line)
        if cal is None or cal.status != "ADMITTED" or not any(x.day == day for x in cal.days):
            raise ScenarioChangeError()
        days = tuple(replace(x, status=change["status"]) if x.day == day else x for x in cal.days)
        calendars[line] = replace(cal, days=days)
        edited.add(line)
    service = CalendarService(calendars, facts.shift_policy, snapshot.site)
    cutoff = to_minute(snapshot.cutoff)
    for line in edited:
        last[line] = service.last_eligible_end(line, cutoff)
        coverage[line] = None
    active = {
        key: job.key.line
        for key, job in snapshot.census.by_id.items()
        if key not in snapshot.census.verified_complete and job.key.line in edited
    }
    due = {k: v[0] for k, v in snapshot.sections["cs_facts"].due.items()}
    warnings = calendar_coverage_enabled(snapshot.policy)
    gaps = [
        g
        for g in indexed_coverage_gaps(service, due, set(active.values()), cutoff)
        if warnings or g.effect == "BLOCKS_ALL_PLANS"
    ]
    coverage.update((g.line, g.code) for g in gaps)
    for key, line in active.items():
        if coverage[line] == "CALENDAR_NO_DAYS_LEFT":
            book.add(key, "BLOCKED", coverage[line])
    return replace(
        facts,
        calendars=MappingProxyType(calendars),
        coverage=MappingProxyType(coverage),
        last_eligible=MappingProxyType(last),
    ), gaps


def _refresh(snapshot, sections, grouped, policy):
    """Rebuild only derived constraints. Keep all other admission evidence."""
    from focus.analytics.scenario_durations import select_statistic

    calendar_lines = {x["line"] for x in grouped.get("calendar_day", ())}
    derived = {"PREDECESSOR_NOT_SCHEDULABLE", "PREDECESSOR_NOT_EXECUTABLE", "PREDECESSOR_CONDITIONAL"}
    if "eta_forecast" in grouped:
        derived.update(
            ("PART_RELEASE_UNKNOWN", "PART_NOT_RECEIVED", "SHORTAGE_REOPENED", "PART_CONDITIONAL")
        )
    book = DispositionBook(snapshot.census)
    for job, fact in snapshot.census.by_id.items():
        for kind in (
            "VERIFIED_COMPLETE",
            "ADMITTED",
            "BLOCKED",
            "QUARANTINED",
            "EXCLUDED",
            "executable_only",
            "conditional",
        ):
            for reason in snapshot.dispositions.reasons(job, kind):
                code = reason.partition(":")[0]
                if code in derived or (
                    code == "CALENDAR_NO_DAYS_LEFT" and fact.key.line in calendar_lines
                ):
                    continue
                if kind == "executable_only":
                    book.flag_executable_only(job, reason)
                elif kind == "conditional":
                    book.flag_conditional(job, reason)
                else:
                    book.add(job, kind, reason)

    original = Counter(snapshot.dispositions.job_gaps())
    gaps = []
    for gap in snapshot.gaps:
        if original[gap]:
            original[gap] -= 1
        elif gap.line not in calendar_lines or gap.code not in (
            "CALENDAR_NO_DAYS_LEFT",
            "CALENDAR_ENDS_BEFORE_DUE",
        ):
            gaps.append(gap)
    if calendar_lines:
        sections["calendars"], updates = _calendar(snapshot, grouped["calendar_day"], book)
        gaps.extend(updates)
    if "eta_forecast" in grouped:
        parts = sections["parts"]
        links = attach_part_releases(parts, snapshot.census, book)
        sections["graph"] = replace(
            sections["graph"], release_milestones=parts.releases, part_links=links
        )
    if "duration_statistic" in grouped:
        select_statistic(snapshot, sections, policy, book)
    propagate(
        sections["graph"].topology, book, snapshot.census.verified_complete, snapshot.census.label
    )
    book.seal()
    gaps.extend(book.job_gaps())
    n = Counter(book.values())
    counts = dict(
        snapshot.counts,
        AdmittedJobs=n["ADMITTED"] + n["VERIFIED_COMPLETE"],
        BlockedJobs=n["BLOCKED"],
        QuarantinedJobs=n["QUARANTINED"],
        ExcludedJobs=n["EXCLUDED"],
    )
    return replace(
        snapshot,
        dispositions=book,
        counts=MappingProxyType(counts),
        gaps=tuple(sequence(gaps)),
        gaps_summary=MappingProxyType(dict(Counter(g.code for g in gaps))),
    )
