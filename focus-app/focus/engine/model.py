"""Purpose-bound crew, calendar and duty services for one admitted source cut."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from itertools import chain
from types import MappingProxyType
from typing import TYPE_CHECKING, get_args

from focus.calendar import CalendarService, shift_containing
from focus.contracts.planning import Purpose
from focus.data.holdings import synthetic_holdings
from focus.eligibility import Eligibility, HoldingIndex
from focus.engine.duty_types import PersonWindow
from focus.simulation.pools import is_synthetic_person
from focus.timebase import ceil_minute, to_minute

if TYPE_CHECKING:
    from focus.contracts.runs import RequirementBundle, Shift
    from focus.data.pools import Pool
    from focus.data.snapshot_builder import Snapshot
    from focus.engine.ledger import DutyLedger

type Window = tuple[int, int]


def _authority(snapshot, phases):
    facts = snapshot.sections["qualifications"]
    support = snapshot.sections["pools"].support
    virtual = synthetic_holdings(support, snapshot.source_run_id, facts.date_timezone)
    demanded = defaultdict(set)
    for phase in phases:
        # An unknown base census blocks every slot including a policy-supplied inspector.
        if facts.requirements[phase.job].state == "unknown":
            continue
        for role in phase.role_demands:
            if role.team is not None and role.bundle is not None and role.count > 0:
                for group in role.bundle.groups:
                    demanded[role.team].update(group)
    return Eligibility(
        snapshot.id,
        snapshot.policy.content_sha,
        HoldingIndex(chain(facts.holdings, virtual)),
        facts.requirements,
        {team: frozenset(codes) for team, codes in demanded.items()},
    )


def _pool_windows(snapshot, purpose, shifts):
    """Use the pool builder's admitted denominator, cap and individual overtime authorization."""
    book = snapshot.sections["pools"].book
    workforce = snapshot.sections["workforce"]
    windows, caps = {}, {}
    for pool in book.pools():
        shift = shifts.get(pool.shift_id)
        members = pool.purpose_members[purpose]
        cap = pool.activation_cap[purpose]
        if (
            shift is None
            or pool.key.source_run_id != snapshot.source_run_id
            or shift.site != snapshot.site
            or book.pool_for(pool.team, shift) is not pool
            or len(members) != pool.cap_denominator_n[purpose]
            or not 0 <= cap <= len(members)
        ):
            raise ValueError("POOL_SNAPSHOT_MISMATCH")
        caps[pool.id] = cap
        for person in members:
            row = book.member(pool.id, person)
            if not row or not row.forecast:
                raise ValueError("POOL_MEMBER_MISMATCH")
            if purpose == "EXECUTABLE" and (
                not row.executable
                or row.how != "ASSIGNED"
                or row.basis not in ("ATTENDANCE_CONFIRMED", "SCHEDULED_ROSTER")
                or person not in workforce.people
                or is_synthetic_person(workforce.people[person])
            ):
                raise ValueError("INVALID_EXECUTABLE_MEMBER")
            windows[person, shift.id] = PersonWindow(
                person,
                shift.id,
                pool.id,
                row.regular_windows,
                (row.ot_window,) if row.ot_window else (),
                row.regular_cap,
                row.ot_cap,
            )
    return MappingProxyType(windows), MappingProxyType(caps)


class EngineContext:
    """Only the ready frontier and lookup caches change. Each decoder owns a fresh ledger."""

    @classmethod
    def from_snapshot(
        cls,
        snapshot: Snapshot,
        purpose: Purpose = "EXECUTABLE",
        *,
        tool_capacity: Mapping[str, int] | None = None,
    ) -> EngineContext:
        return cls(snapshot, purpose, tool_capacity)

    def __init__(self, snapshot: Snapshot, purpose: Purpose, tool_capacity: Mapping[str, int] | None):
        from focus.engine.crew_selection import rare_holders_max
        from focus.engine.ledger import counted_duty_kinds, tool_reservation_policy
        from focus.engine.travel import TravelPolicy

        if purpose not in get_args(Purpose):
            raise ValueError("INVALID_PURPOSE")
        if snapshot.policy is None or snapshot.policy_id != snapshot.policy.policy_id:
            raise ValueError("POLICY_MISMATCH")
        if (
            not {"calendars", "qualifications", "workforce", "pools", "phases"}
            <= snapshot.sections.keys()
        ):
            raise ValueError("SNAPSHOT_INCOMPLETE")
        self.snapshot = snapshot
        self.policy = snapshot.policy
        self.purpose = purpose
        self.site = snapshot.site
        self.cutoff_minute = ceil_minute(snapshot.cutoff)
        self.jobs = snapshot.census.by_id
        self.dispositions = snapshot.dispositions
        phases = snapshot.sections["phases"]
        self.phases = MappingProxyType({p.id: p for p in phases})
        facts = snapshot.sections["calendars"]
        self.shifts = MappingProxyType({s.id: s for s in facts.shifts})
        if len(self.shifts) != len(facts.shifts) or len(self.phases) != len(phases):
            raise ValueError("DUPLICATE_ENGINE_KEY")
        self.shift_policy = facts.shift_policy
        self.calendar = CalendarService(facts.calendars, self.shift_policy, snapshot.site)
        self._book = snapshot.sections["pools"].book
        self.pools = MappingProxyType({p.id: p for p in self._book.pools()})
        self.windows, self.pool_caps = _pool_windows(snapshot, purpose, self.shifts)
        self.travel = TravelPolicy.from_policy(self.policy)
        self.counted_kinds = counted_duty_kinds(self.policy)
        self.tool_policy = tool_reservation_policy(self.policy)
        self.tool_capacity = MappingProxyType(dict(tool_capacity or {}))
        self.eligibility = _authority(snapshot, phases)
        self._rare_max = rare_holders_max(self.policy)
        self._qualified = set()
        self._frontiers: dict[str, frozenset[str]] = {}
        self._reserve: dict[tuple[str, str], int] = {}
        self._locked = tuple(self._locked_items())

    def pool_members(self, pool_id: str) -> frozenset[str]:
        pool = self.pools.get(pool_id)
        return pool.purpose_members[self.purpose] if pool else frozenset()

    def pool_for(self, team: str, shift: Shift | str) -> Pool | None:
        if isinstance(shift, str):
            shift = self.shifts.get(shift)
        if shift is None:
            return None
        return self._book.pool_for(team, shift)

    def line_shifts(self, line: int) -> list[Shift]:
        return self.calendar.line_shifts(line, self.cutoff_minute)

    def qualifies(self, person: str, bundle: RequirementBundle | None, start: int, end: int) -> bool:
        return self.eligibility.check_bundle(person, bundle, start, end).status == "allowed"

    def qualifies_within(
        self, person: str, bundle: RequirementBundle | None, window: Window, start: int, end: int
    ) -> bool:
        """A whole-window proof covers subintervals. A denial never rules out a shorter booking."""
        a, b = window
        if type(start) is not int or type(end) is not int or not a <= start < end <= b:
            return self.qualifies(person, bundle, start, end)
        key = person, bundle, a, b
        if key in self._qualified:
            return True
        if self.qualifies(person, bundle, a, b):
            if len(self._qualified) >= 32768:
                self._qualified.clear()
            self._qualified.add(key)
            return True
        return False if (start, end) == window else self.qualifies(person, bundle, start, end)

    def usable_applicable(self, person: str, team: str, start: int, end: int) -> int:
        return self.eligibility.usable_applicable(person, team, start, end)

    def set_ready(self, shift_id: str, phase_ids: Iterable[str]) -> None:
        """Replace this shift's ready work. Cache contents belong only to this cut and policy."""
        shift = self.shifts[shift_id]
        frontier = frozenset(phase_ids)
        if self._frontiers.get(shift_id) == frontier:
            return
        window = shift.start, max([shift.end, *(b for _, b in shift.ot_windows)])
        counts = Counter()
        seen = set()
        for ident in frontier:
            phase = self.phases[ident]
            requirement = self.eligibility.requirements[phase.job]
            if requirement.state == "unknown":
                continue
            for role in phase.role_demands:
                bundle = role.bundle
                if role.count <= 0 or not bundle or bundle.census == "unknown":
                    continue
                pool = self.pool_for(role.team, shift)
                if pool is None:
                    continue
                # A distinct approved group is a separate bundle, even with the same codes.
                key = (
                    pool.id,
                    role.role,
                    bundle.census,
                    bundle.groups,
                    requirement.groups if role.role == "MECHANIC" else (),
                )
                if key in seen:
                    continue
                seen.add(key)
                holders = self.eligibility.rare_holders(
                    self.pool_members(pool.id), bundle, window, self._rare_max
                )
                if holders:
                    counts.update(holders)
        self._frontiers[shift_id] = frontier
        self._reserve = {k: v for k, v in self._reserve.items() if k[1] != shift_id}
        self._reserve.update({(person, shift_id): n for person, n in counts.items()})

    def crew_reserve(self) -> dict[tuple[str, str], int]:
        return self._reserve

    def _locked_items(self):
        # Keep the original start-shift label even if it predates this horizon or the
        # interval extends into a second shift. The ledger checks physical overlap.
        for row in self.snapshot.sections["workforce"].locked_duty:
            start, end = to_minute(row.start), ceil_minute(row.end)
            shift = shift_containing(start, self.shift_policy, self.site)
            shift_id = shift.id if shift else "UNASSIGNED"
            window = self.windows.get((row.person, shift_id))
            yield (
                row.id,
                row.person,
                start,
                end,
                row.kind,
                row.line,
                shift_id,
                window.pool_id if window else None,
            )

    def new_ledger(self) -> DutyLedger:
        from focus.engine.ledger import DutyLedger, ToolCalendar

        ledger = DutyLedger(
            self.windows,
            self.travel,
            self.pool_caps,
            self.counted_kinds,
            ToolCalendar(self.tool_capacity),
        )
        for row in self._locked:
            ledger.add_locked(*row)
        return ledger
