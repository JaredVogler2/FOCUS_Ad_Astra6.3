"""Bind the per-line working calendar, shift geometry and station evidence to one source cut."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from focus.calendar import (
    CalendarService,
    LineCalendar,
    Shift,
    ShiftPolicy,
    admit_line_calendars,
    calendar_coverage_enabled,
    horizon_dates,
    indexed_coverage_gaps,
    shifts_between,
)
from focus.data.cs_windows import (
    CSFact,
    build_cs_facts,
    due_instant,
    needed_pairs,
    required_for_scheduling,
)
from focus.data.readiness import GAP_CATALOG, Gap
from focus.data.snapshot_builder import AdmissionContext, StepResult
from focus.ids import digest_id
from focus.timebase import to_minute


@dataclass(frozen=True, slots=True)
class CalendarFacts:
    calendars: Mapping[int, LineCalendar]
    shifts: tuple[Shift, ...]
    last_eligible: Mapping[int, int | None]
    coverage: Mapping[int, str | None]
    timezone: str
    shift_policy: ShiftPolicy

    def document(self):
        # The immutable policy id already binds shift_policy. Keep original numeric
        # identities internally and use decimal keys only at the JSON boundary.
        return {
            "calendars": {str(k): v for k, v in self.calendars.items()},
            "shifts": self.shifts,
            "last_eligible": {str(k): v for k, v in self.last_eligible.items()},
            "coverage": {str(k): v for k, v in self.coverage.items()},
            "timezone": self.timezone,
        }


@dataclass(frozen=True, slots=True)
class StationFacts:
    raw_cs_rows: tuple[Mapping, ...]
    cs_facts: Mapping[tuple[int, str], CSFact]
    due: Mapping[int, tuple[datetime | None, str | None]]

    def document(self):
        # Preserve verbatim source wall clocks, including their original precision.
        return {
            "raw_cs_rows": [
                {key: v.isoformat() if isinstance(v, datetime) else v for key, v in row.items()}
                for row in self.raw_cs_rows
            ],
            "cs_facts": [self.cs_facts[key] for key in sorted(self.cs_facts)],
            "due": {str(k): v for k, v in self.due.items()},
        }


def _station_facts(ctx, calendars, zone):
    source = ctx.captures["cs_windows"]
    rows = source.rows if source.status == "ROWS" else ()
    # Stage receipts are validated before sealing in freshness._generation_rejection.
    # Do not infer a generation on cuts which have no such receipt.
    cs = build_cs_facts(
        rows,
        needed_pairs(ctx.census),
        source.receipt.get("active_loads"),
        ctx.policy,
        zone,
        calendars,
        digest_id("DS", (ctx.run.id, "cs_windows")),
    )
    due = {line: due_instant(cs.get((line, "744")), ctx.policy) for line in ctx.census.lines}
    return StationFacts(
        tuple(MappingProxyType(dict(row)) for row in rows), MappingProxyType(cs), MappingProxyType(due)
    )


def _gaps_and_blocks(ctx, calendars, stations, coverage):
    blocked = defaultdict(list)
    for line, calendar in calendars.items():
        for code in calendar.reasons:
            spec = GAP_CATALOG[code]
            if spec.effect == "BLOCKS_ALL_PLANS":
                blocked[line].append(code)
            detail = f"Load {calendar.load_id}, holes {len(calendar.holes)}, conflicting days {len(calendar.conflict_days)}"
            yield Gap(code, spec.scope, spec.effect, detail, line=line)
    for gap in coverage:
        if gap.effect == "BLOCKS_ALL_PLANS":
            blocked[gap.line].append(gap.code)
        yield gap
    policy_errors = set()
    for (line, station), fact in stations.cs_facts.items():
        if fact.status == "ADMITTED":
            continue
        spec = GAP_CATALOG[fact.reason]
        if spec.scope == "POLICY":
            if fact.reason not in policy_errors:
                yield Gap(
                    fact.reason, spec.scope, spec.effect, "Invalid station date conversion policy"
                )
                policy_errors.add(fact.reason)
        else:
            yield Gap(
                fact.reason,
                spec.scope,
                spec.effect,
                f"Control station {station!r}",
                line=line,
                entity_key=station or None,
            )
    for line, (_, reason) in stations.due.items():
        if reason:
            yield Gap("DUE_UNKNOWN", "AIRCRAFT", "INFO", reason, line=line)
    required = required_for_scheduling(ctx.policy)
    complete = ctx.census.verified_complete
    for ident, job in ctx.census.by_id.items():
        if ident in complete:
            continue
        line = job.key.line
        for code in blocked.get(line, ()):
            ctx.book.add(ident, "BLOCKED", code)
        fact = stations.cs_facts[line, job.station or ""]
        if required and fact.status != "ADMITTED":
            ctx.book.add(ident, "BLOCKED", fact.reason)
        if ctx.mode == "LIVE" and fact.date_semantics == "UNCONFIRMED":
            ctx.book.flag_executable_only(ident, "CS_DATE_SEMANTICS_UNCONFIRMED")


class CalendarsStep:
    name = "calendars_cs"
    order = 10
    requires = ("durations",)

    def apply(self, ctx: AdmissionContext) -> StepResult:
        policy = ShiftPolicy.from_policy(ctx.policy)
        source = ctx.captures["cday_op_plan"]
        lines = ctx.census.lines
        calendars = admit_line_calendars(
            source.rows if source.status == "ROWS" else (), ctx.policy, lines
        )
        site = ctx.scope.site
        bounds = horizon_dates(calendars)
        shifts = tuple(shifts_between(*bounds, policy, site)) if bounds else ()
        stations = _station_facts(ctx, calendars, policy.timezone)
        open_lines = {
            job.key.line
            for ident, job in ctx.census.by_id.items()
            if ident not in ctx.census.verified_complete
        }
        cutoff = to_minute(ctx.cutoff)
        due = {k: v[0] for k, v in stations.due.items()}
        svc = CalendarService(calendars, policy, site)
        coverage = tuple(indexed_coverage_gaps(svc, due, open_lines, cutoff))
        if not calendar_coverage_enabled(ctx.policy):
            coverage = tuple(gap for gap in coverage if gap.effect == "BLOCKS_ALL_PLANS")
        gaps = tuple(_gaps_and_blocks(ctx, calendars, stations, coverage))
        last = {
            line: svc.last_eligible_end(line, cutoff) if calendars[line].status == "ADMITTED" else None
            for line in lines
        }
        issues = dict.fromkeys(lines)
        issues.update({gap.line: gap.code for gap in coverage})
        calendar_facts = CalendarFacts(
            MappingProxyType(calendars),
            shifts,
            MappingProxyType(last),
            MappingProxyType(issues),
            policy.timezone,
            policy,
        )
        return StepResult({"calendars": calendar_facts, "cs_facts": stations}, gaps)
