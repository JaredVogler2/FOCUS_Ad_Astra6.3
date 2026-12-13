"""Immutable, per-cut independent validation indexes. No decoder or ledger state."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import chain
from types import MappingProxyType as frozen

from focus.calendar import build_shift
from focus.contracts.planning import Purpose
from focus.data.holdings import synthetic_holdings
from focus.data.payloads import payload_digest
from focus.data.qualifications import bundle_id, inspector_groups
from focus.policy import Policy
from focus.timebase import ceil_minute


@dataclass(frozen=True, slots=True)
class Rules:
    same: int
    changed: int
    unknown: int | None
    counted: frozenset[str]
    numerator: int
    denominator: int
    max_ot: int
    max_segment: int
    effort_basis: str
    carve: bool
    ip: int
    final: int
    inspector_team: str
    wait_for_inspection: bool
    commitment_enabled: bool
    horizon_days: int
    obligation_days: int
    dispatch_max_age_hours: int

    @classmethod
    def read(cls, policy):
        unknown = policy.values.get("travel.unknown_origin_minutes")
        return cls(
            policy.int("travel.same_aircraft_minutes"),
            policy.int("travel.changed_aircraft_minutes"),
            unknown.value if unknown else None,
            frozenset(policy.seq("activation.counted_duty_kinds")),
            policy.int("activation.fraction_numerator"),
            policy.int("activation.fraction_denominator"),
            policy.int("shift.maximum_ot_minutes"),
            policy.int("duration.max_segment_minutes"),
            policy.str("duration.standard_effort_basis"),
            policy.bool("qa.standard_includes_inspection_minutes"),
            policy.int("qa.total_ip_minutes"),
            policy.int("qa.final_minutes"),
            policy.str("qa.inspector_team"),
            policy.str("qa.crew_during_ip") == "WAIT",
            policy.bool("commitment.enabled"),
            policy.int("commitment.horizon_calendar_days"),
            policy.int("goals.obligation_days"),
            policy.int("dispatch.max_source_age_hours"),
        )


def _index(groups):
    return frozen({key: tuple(values) for key, values in groups.items()})


def _order(phases, edges):
    incoming, children = defaultdict(list), defaultdict(list)
    degrees = dict.fromkeys(phases, 0)
    for edge in edges:
        if edge.hard:
            incoming[edge.succ].append(edge)
            # A hard concurrency partner also resolves before its dependent.
            if edge.pred in phases and edge.succ in phases and phases[edge.succ].status != "COMPLETE":
                degrees[edge.succ] += 1
                children[edge.pred].append(edge.succ)
    queue = deque(k for k, count in degrees.items() if count == 0)
    result = []
    while queue:
        phase = queue.popleft()
        result.append(phase)
        for child in children.get(phase, ()):
            degrees[child] -= 1
            if not degrees[child]:
                queue.append(child)
    return _index(incoming), tuple(result)


def _holdings(facts, support, run_id):
    """Preserve row boundaries and veto a credential at its latest adverse date."""
    grouped = defaultdict(list)
    for h in chain(facts.holdings, synthetic_holdings(support, run_id, facts.date_timezone)):
        if len(h.cert) <= 20:
            grouped[h.person, h.cert].append(h)
    result = {}
    for key, rows in grouped.items():
        dated = [(h.start_date or (h.valid_from.date() if h.valid_from else None), h) for h in rows]
        latest = max((d for d, _ in dated if d), default=None)
        if latest and any(h.status != "ACTIVE" and day == latest for day, h in dated):
            continue
        result[key] = tuple(sorted((h for h in rows if h.status == "ACTIVE"), key=lambda h: h.id))
    return frozen(result)


@dataclass(frozen=True, slots=True)
class ValidationInput:
    snapshot: object
    policy: Policy
    purpose: Purpose
    snapshot_sha: str
    rules: Rules
    cutoff: int
    phases: Mapping
    by_job: Mapping
    releases: Mapping
    incoming: Mapping
    order: tuple[str, ...]
    days: Mapping
    shifts: Mapping
    pools: Mapping
    members: Mapping
    windows: Mapping
    holdings: Mapping
    inspector_id: str
    synthetic: frozenset[str]
    cs_index: Mapping

    @classmethod
    def build(cls, snapshot, policy: Policy, purpose: Purpose) -> ValidationInput:
        from focus.validation.capability import index_cs

        digest = payload_digest(snapshot.payload)
        if digest != snapshot.content_sha:
            raise ValueError("SNAPSHOT_HASH_MISMATCH")
        sections = snapshot.sections
        phases = {p.id: p for p in sections["phases"]}
        if len(phases) != len(sections["phases"]):
            raise ValueError("DUPLICATE_PHASE")
        by_job = defaultdict(list)
        for p in phases.values():
            by_job[p.job].append(p)
        graph = sections["graph"]
        releases = {r.id: r for r in graph.release_milestones}
        incoming, order = _order(phases, graph.edges)
        calendars = sections["calendars"]
        days = {(line, d.day): d.status for line, cal in calendars.calendars.items() for d in cal.days}
        shifts = {}
        for s in calendars.shifts:
            shift = build_shift(s.start_date, s.number, calendars.shift_policy, snapshot.site)
            shifts[shift.id] = shift

        workforce = sections["workforce"]
        book = sections["pools"].book
        support = sections["pools"].support
        synthetic = frozenset(
            p.id
            for p in chain(workforce.people.values(), support.people)
            if p.namespace.startswith("virtual:")
            or p.synthetic
            or p.key.namespace.startswith("virtual:")
            or p.origin == "SYNTHETIC_VIRTUAL"
            or p.purpose_scope == "FORECAST_ONLY"
        )
        windows = {}
        members = defaultdict(set)
        for row in book.member_rows:
            if purpose == "EXECUTABLE":
                if (
                    not row.executable
                    or not row.forecast
                    or row.how != "ASSIGNED"
                    or row.person in synthetic
                    or row.basis not in ("ATTENDANCE_CONFIRMED", "SCHEDULED_ROSTER")
                    or row.person not in workforce.people
                ):
                    continue
            elif not row.forecast:
                continue
            windows[row.person, row.shift_id] = row
            members[row.pool_id].add(row.person)
        facts = sections["qualifications"]
        return cls(
            snapshot,
            policy,
            purpose,
            digest,
            Rules.read(policy),
            ceil_minute(snapshot.cutoff),
            frozen(phases),
            _index(by_job),
            frozen(releases),
            incoming,
            order,
            frozen(days),
            frozen(shifts),
            frozen({p.id: p for p in book.pool_rows}),
            frozen({p.id: frozenset(members[p.id]) for p in book.pool_rows}),
            frozen(windows),
            _holdings(facts, support, snapshot.source_run_id),
            bundle_id("QA_POLICY", inspector_groups(facts.inspector)),
            synthetic,
            index_cs(sections["cs_facts"].raw_cs_rows),
        )

    def activation_cap(self, pool_id):
        return len(self.members[pool_id]) * self.rules.numerator // self.rules.denominator
