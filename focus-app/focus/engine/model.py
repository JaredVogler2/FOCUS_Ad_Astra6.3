"""Purpose-bound crew, calendar and duty services for one admitted source cut."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import chain
from operator import attrgetter
from types import MappingProxyType
from typing import TYPE_CHECKING, get_args

from focus.calendar import CalendarService, shift_containing
from focus.contracts.planning import Purpose
from focus.data.cs_windows import required_for_scheduling
from focus.data.graph import anchor_minute
from focus.data.holdings import synthetic_holdings
from focus.data.parts import release_floor
from focus.data.payloads import payload_digest
from focus.data.readiness import DispositionBook
from focus.data.scope import reconcile
from focus.eligibility import Eligibility, HoldingIndex
from focus.engine.duty_types import PersonWindow
from focus.engine.frontier import ReadyReserve
from focus.ids import digest_id
from focus.simulation.pools import is_synthetic_person
from focus.timebase import ceil_minute, to_minute

if TYPE_CHECKING:
    from focus.contracts.runs import RequirementBundle, Shift
    from focus.data.pools import Pool
    from focus.data.snapshot_builder import Snapshot
    from focus.engine.ledger import DutyLedger
    from focus.policy import Policy

type Window = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Placeability:
    satisfied: bool
    placeable: bool
    conditional: bool
    reasons: tuple[str, ...]


_COMPLETE = Placeability(True, False, False, ())
_UNCONDITIONAL = Placeability(False, True, False, ())


def _capability(book, job, purpose):
    status = book[job]
    if status == "VERIFIED_COMPLETE":
        return _COMPLETE
    limited = book.reasons(job, "executable_only")
    if status != "ADMITTED" or (purpose == "EXECUTABLE" and limited):
        reasons = book.reasons(job)
        if purpose == "EXECUTABLE":
            reasons += limited
        return Placeability(False, False, False, reasons)
    # A forecast-only status or unresolved CS semantics may carry only the
    # executable restriction. Retain that evidence even without a separate note.
    notes = book.reasons(job, "conditional") or limited
    return Placeability(False, True, True, notes) if notes else _UNCONDITIONAL


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _IndexView(Mapping):
    """Reuse an immutable index for exactly the same keys and iteration order."""

    _domain: Mapping

    def __len__(self):
        return len(self._domain)

    def __iter__(self):
        return iter(self._domain)

    def __reversed__(self):
        return reversed(self._domain)

    def __contains__(self, key):
        return key in self._domain

    def copy(self):
        return dict(self)


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _Partners(_IndexView):
    _pairs: Mapping

    def __getitem__(self, node):
        if node not in self._domain:
            raise KeyError(node)
        return self._pairs.get(node, ())


class _JobChain(_IndexView):
    __slots__ = ()

    def __getitem__(self, job):
        return tuple(phase.id for phase in self._domain[job])


def _append_group(index, key, value):
    # Most nodes have at most one edge in a direction. Only branching nodes
    # need a mutable bucket. No per-node allocation for an empty group.
    group = index.get(key)
    if not group:
        index[key] = (value,)
    elif type(group) is list:
        group.append(value)
    else:
        index[key] = [group[0], value]


def _freeze_groups(index, order):
    # Sorting each bucket is the same stable order as sorting the entire input
    # then grouping it, without a second fleet-sized list or dictionary.
    for key, group in index.items():
        if type(group) is list:
            group.sort(key=order)
            index[key] = tuple(group)
    return MappingProxyType(index)


def _index_edges(phases, releases, edges):
    preds = dict.fromkeys(phases, ())
    for release in releases:
        preds[release] = ()
    succs = preds.copy()
    partners = {}
    advisory = []
    for edge in edges:
        if edge.succ not in phases or edge.pred not in preds:
            raise ValueError("EDGE_ENDPOINT_MISSING")
        if not edge.hard:
            advisory.append(edge)
        elif edge.type in ("CONCURRENT", "NONCONCURRENT"):
            # Both endpoints can discover a partner. The original direction
            # still governs which endpoint must resolve first (P11-07).
            _append_group(partners, edge.succ, edge)
            _append_group(partners, edge.pred, edge)
        else:
            _append_group(preds, edge.succ, edge)
            _append_group(succs, edge.pred, edge)

    order = attrgetter("id")
    advisory.sort(key=order)
    incoming = _freeze_groups(preds, order)
    outgoing = _freeze_groups(succs, order)
    pairs = _Partners(incoming, _freeze_groups(partners, order))
    return incoming, outgoing, MappingProxyType(pairs), tuple(advisory)


def _tails(phases, preds, succs):
    """Reverse Kahn traversal over the four typed constraints. No recursion.

    Completed work is a fixed observation. An unresolved hard cycle has no
    finite critical path. Keep its nodes and edges intact for decoder deferral,
    retaining only the work already known for its ordering hint.
    """
    tails = {pid: phase.elapsed_minutes for pid, phase in phases.items()}
    remaining = {
        pid: sum(phases[e.succ].status == "OPEN" for e in succs[pid])
        for pid, phase in phases.items()
        if phase.status == "OPEN"
    }
    ready = deque(pid for pid, count in remaining.items() if not count)
    while ready:
        pid = ready.popleft()
        for edge in preds[pid]:
            pred = edge.pred
            if pred not in remaining:
                continue
            tails[pred] = max(
                tails[pred],
                phases[pred].elapsed_minutes + max(0, edge.lag_minutes) + tails[pid],
            )
            remaining[pred] -= 1
            if not remaining[pred]:
                ready.append(pred)
    return MappingProxyType(tails)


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
    def build(
        cls,
        snapshot: Snapshot,
        policy: Policy,
        purpose: Purpose = "EXECUTABLE",
        services=None,
        *,
        tool_capacity: Mapping[str, int] | None = None,
    ) -> EngineContext:
        if policy is None or snapshot.policy != policy:
            raise ValueError("POLICY_MISMATCH")
        return cls(snapshot, purpose, tool_capacity)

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
        if "scenario_priority" in snapshot.sections and (
            purpose != "SCENARIO" or snapshot.namespace != "SCENARIO"
        ):
            raise ValueError("UNSUPPORTED_CHANGE")
        if snapshot.namespace == "SCENARIO" and purpose != "SCENARIO":
            raise ValueError("INVALID_PURPOSE")
        if snapshot.policy is None or snapshot.policy_id != snapshot.policy.policy_id:
            raise ValueError("POLICY_MISMATCH")
        if (
            not {
                "calendars",
                "qualifications",
                "workforce",
                "pools",
                "phases",
                "graph",
                "cs_facts",
                "phase_index",
            }
            <= snapshot.sections.keys()
        ):
            raise ValueError("SNAPSHOT_INCOMPLETE")
        if payload_digest(snapshot.payload) != snapshot.content_sha:
            raise ValueError("SNAPSHOT_HASH_MISMATCH")
        if (
            not isinstance(snapshot.dispositions, DispositionBook)
            or not snapshot.dispositions.sealed
            or snapshot.dispositions.census is not snapshot.census
            or not reconcile(snapshot.census, snapshot.dispositions).ok
            or snapshot.counts["CensusJobs"] != len(snapshot.census.by_id)
            or snapshot.counts["CensusAircraft"] != len(snapshot.census.lines)
        ):
            raise ValueError("SNAPSHOT_NOT_ADMITTED")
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
        self._init_graph()
        self._init_floors()
        self._rare_max = rare_holders_max(self.policy)
        self._ready = ReadyReserve(self)
        self._qualified: dict[tuple, tuple[Window, ...]] = {}
        self._frontiers: dict[str, frozenset[str]] = {}
        self._reserve: Mapping[tuple[str, str], int] = {}
        self._locked = tuple(self._locked_items())

    def _init_graph(self):
        snapshot = self.snapshot
        graph = snapshot.sections["graph"]
        index = snapshot.sections["phase_index"]
        grouped = dict.fromkeys(sorted(self.jobs), ())
        for phase in self.phases.values():
            if phase.job not in grouped:
                raise ValueError("PHASE_INVENTORY_MISMATCH")
            _append_group(grouped, phase.job, phase)
        if not all(grouped.values()):
            raise ValueError("PHASE_INVENTORY_MISMATCH")
        jobs = _freeze_groups(grouped, attrgetter("sequence_in_job"))
        capabilities = {}
        anchors = {}
        for job, nodes in jobs.items():
            first, last = nodes[0], nodes[-1]
            info = _capability(self.dispositions, job, self.purpose)
            if (
                last.kind != "RELEASE"
                or first.id != index.start_node(job)
                or last.id != index.finish_node(job)
                or any(p.line != self.jobs[job].key.line for p in nodes)
                or any((p.status == "COMPLETE") != info.satisfied for p in nodes)
                or info.satisfied != (job in snapshot.census.verified_complete)
                or (info.satisfied and len(nodes) != 1)
            ):
                raise ValueError("PHASE_INVENTORY_MISMATCH")
            if info.satisfied:
                anchors[job] = anchor_minute(snapshot.job_facts[job], self.cutoff_minute)
            capabilities[job] = info
        self._anchors = anchors
        self._placeability = capabilities
        self.job_phases = jobs
        self.job_chain = MappingProxyType(_JobChain(jobs))
        self.open_phases = tuple(p for nodes in jobs.values() for p in nodes if p.status == "OPEN")
        self.releases = MappingProxyType({m.id: m for m in graph.release_milestones})
        if len(self.releases) != len(graph.release_milestones):
            raise ValueError("DUPLICATE_ENGINE_KEY")
        self._release_floors = {m.id: release_floor(m, self.purpose) for m in self.releases.values()}
        self.preds, self.succs, self.partners, self.advisory_edges = _index_edges(
            self.phases, self.releases, graph.edges
        )
        self.tails = _tails(self.phases, self.preds, self.succs)

    def _init_floors(self):
        stations = self.snapshot.sections["cs_facts"].cs_facts
        source_id = digest_id("DS", (self.snapshot.source_run_id, "cs_windows"))
        for pair, fact in stations.items():
            if fact.source_dataset_id != source_id or (fact.line, fact.station_text) != pair:
                raise ValueError("CS_FACT_FOREIGN_RUN")
        required = required_for_scheduling(self.policy)
        self._floors, self._latest = {}, {}
        for ident, job in self.jobs.items():
            station = stations.get((job.key.line, job.station or ""))
            if ident not in self._anchors and station is None:
                raise ValueError("CS_FACT_MISSING")
            floors = {"CUTOFF": self.cutoff_minute}
            earliest = self.snapshot.job_facts[ident].earliest
            if earliest is not None:
                floors["FIRST_AVAILABLE"] = ceil_minute(earliest)
            latest = None
            if station is not None:
                if (
                    required
                    and self._placeability[ident].placeable
                    and (station.status != "ADMITTED" or station.earliest_at is None)
                ):
                    raise ValueError("CS_FACT_NOT_ADMITTED")
                if station.earliest_at is not None:
                    floors["CS_EARLIEST"] = ceil_minute(station.earliest_at)
                if station.hard_latest_at is not None:
                    latest = to_minute(station.hard_latest_at)
            self._floors[ident] = max(floors.values()), tuple(f"{k}: {v}" for k, v in floors.items())
            self._latest[ident] = latest

    def placeability(self, job_id: str) -> Placeability:
        return self._placeability[job_id]

    def anchor_minute(self, job_id: str) -> int:
        return self._anchors[job_id]

    def job_floor(self, job_id: str) -> tuple[int, tuple[str, ...]]:
        return self._floors[job_id]

    def job_latest(self, job_id: str) -> int | None:
        return self._latest[job_id]

    def release_floor(self, milestone_id: str) -> tuple[int | None, bool, str]:
        return self._release_floors[milestone_id]

    def member_notes(self, pool_id: str, person: str) -> tuple[str, ...]:
        if person not in self.pool_members(pool_id):
            raise ValueError("POOL_MEMBER_MISMATCH")
        row = self._book.member(pool_id, person)
        if self.purpose == "EXECUTABLE" or row.basis == "ATTENDANCE_CONFIRMED":
            return ()
        if row.basis == "SYNTHETIC":
            return ("VIRTUAL_SUPPORT_POOL",)
        return (row.basis,)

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
        """Reuse maximal coverage pieces from the shift search on this cut.

        Each piece is the intersection of whole credentials across all AND
        groups. Never stitch two partial credentials together or join across
        a revocation. Evidence remains with the original job for validation.
        """
        a, b = window
        if type(start) is not int or type(end) is not int or not a <= start < end <= b:
            return self.qualifies(person, bundle, start, end)
        if type(a) is not int or type(b) is not int:
            raise ValueError("INTERVAL_EMPTY_OR_REVERSED")
        if bundle is None or bundle.census == "unknown":
            return self.qualifies(person, bundle, start, end)
        key = person, bundle.census, bundle.groups, (a, b)
        pieces = self._qualified.get(key)
        if pieces is None:
            pieces = self.eligibility.bundle_intervals(person, bundle, (a, b))
            if len(self._qualified) >= 32768:
                self._qualified.clear()
            self._qualified[key] = pieces
        for left, right in pieces:
            if left > start:
                break
            if end <= right:
                return True
        return False

    def usable_applicable(self, person: str, team: str, start: int, end: int) -> int:
        return self.eligibility.usable_applicable(person, team, start, end)

    def set_ready(self, shift_id: str, phase_ids: Iterable[str]) -> None:
        """Replace one explicit, prefiltered shift frontier for direct crew selection."""
        shift = self.shifts[shift_id]
        frontier = frozenset(phase_ids)
        if self._frontiers.get(shift_id) == frontier:
            return
        counts = dict(self._ready.for_shift(shift, frontier))
        self._frontiers[shift_id] = frontier
        prior = {} if self._reserve is self._ready else self._reserve
        self._reserve = {k: v for k, v in prior.items() if k[1] != shift_id} | counts

    def reset_ready(self) -> None:
        """Start a decoder pass without inheriting ready phases from a previous plan."""
        self._frontiers.clear()
        self._ready.reset()
        self._reserve = self._ready

    def update_ready(self, added: Iterable[str], removed: Iterable[str]) -> None:
        if self._reserve is not self._ready:
            self.reset_ready()
        self._ready.update_ready(added, removed)

    def crew_reserve(self) -> Mapping[tuple[str, str], int]:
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
