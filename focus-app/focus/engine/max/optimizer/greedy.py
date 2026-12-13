"""Stable, named whole-fleet decoder over the admitted hard-edge frontier."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from heapq import heappop, heappush

from focus.contracts.services import Segments
from focus.data.graph import edge_floors
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer.slots import Bounds, SlotSearch
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.policy import PolicyError

LEAD_DEFENDED, LEAD_CONE, LEAD_HINT, LEAD_OTHER = range(4)


@dataclass(frozen=True, slots=True)
class DefendedTask:
    phase_id: str
    incumbent_assignment_id: str
    shift_id: str
    start: int
    crew: tuple[str, ...]
    day_offset: int
    safety_reason: str | None = None


@dataclass(frozen=True, slots=True)
class CommitmentResult:
    phase: str
    job: str
    incumbent_assignment_id: str
    day_offset: int
    outcome: str
    attempt1: str
    attempt2: str
    reason: str
    new_assignment_id: str | None


@dataclass(frozen=True, slots=True)
class PhasePlacement:
    phase_id: str
    job: str
    line: int
    kind: str
    start: int
    end: int
    crew: tuple[str, ...]
    shift_id: str | None
    pool_id: str | None
    segments: Segments
    assignment_id: str | None
    conditional: bool
    committed: bool
    commitment_outcome: str | None
    notes: tuple[str, ...]


@dataclass(slots=True)
class DecodeResult:
    ledger: DutyLedger
    placements: dict[str, PhasePlacement] = field(default_factory=dict)
    deferred: dict[str, str] = field(default_factory=dict)
    satisfied: dict[str, int] = field(default_factory=dict)
    milestones: dict[str, int] = field(default_factory=dict)
    waits: dict[str, int] = field(default_factory=dict)
    commitment_results: list[CommitmentResult] = field(default_factory=list)
    attempts: int = 0
    kept: int = 0
    rehomed: int = 0
    paths_used: set[str] = field(default_factory=set)


class Decoder:
    def __init__(
        self,
        ctx: EngineContext,
        priority: Callable[[str], tuple],
        *,
        defended=None,
        committed=None,
        hints=None,
        exhaustive=False,
    ):
        self.ctx = ctx
        self.priority = priority
        self.defended = defended or {}
        self.committed = tuple(committed or ())
        self.hints = hints or {}
        self.exhaustive = exhaustive
        if self.defended or self.committed:
            # Missing, completed and merged pieces have separate results from
            # the incumbent mapper. Never let one mask a live phase's result.
            seen = {row.incumbent_assignment_id for row in self.committed}
            if len(seen) != len(self.committed):
                raise ValueError("COMMITMENT_RESULT_DUPLICATE")
            for ident, task in self.defended.items():
                p = ctx.phases.get(ident)
                if ident != task.phase_id or not p or p.kind == "RELEASE" or p.status != "OPEN":
                    raise ValueError("INVALID_DEFENDED_PHASE")
                if task.incumbent_assignment_id in seen:
                    raise ValueError("COMMITMENT_RESULT_DUPLICATE")
                seen.add(task.incumbent_assignment_id)

    def _incoming(self, ident):
        yield from self.ctx.preds[ident]
        for edge in self.ctx.partners[ident]:
            if edge.succ == ident:
                yield edge

    def _outgoing(self, ident):
        yield from self.ctx.succs[ident]
        for edge in self.ctx.partners[ident]:
            if edge.pred == ident:
                yield edge

    def _cone(self):
        seen = set(self.defended)
        pending = list(self.defended)
        while pending:
            for edge in self._incoming(pending.pop()):
                if edge.pred not in seen and edge.pred in self.ctx.phases:
                    seen.add(edge.pred)
                    pending.append(edge.pred)
        return seen.difference(self.defended)

    def _key(self, ident):
        if ident in self.pending:
            lead = LEAD_OTHER
        elif ident in self.defended:
            lead = LEAD_DEFENDED
        elif ident in self.cone:
            lead = LEAD_CONE
        elif ident in self.hints:
            return LEAD_HINT, self.hints[ident].start, ident
        else:
            lead = LEAD_OTHER
        return lead, self.priority(ident), ident

    def run(self) -> DecodeResult:
        ctx = self.ctx
        if ctx.policy.str("optimizer.horizon") != "CALENDAR_BOUNDS":
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "optimizer.horizon")
        ctx.reset_ready()
        result = self.result = DecodeResult(ctx.new_ledger())
        result.commitment_results.extend(self.committed)
        result.paths_used.update(("graph", "duty_ledger", "cs_facts"))
        if self.defended or self.committed:
            result.paths_used.add("commitment_defense")
        if self.hints:
            result.paths_used.add("repair_hints")
        self.search = SlotSearch(ctx, result, self.exhaustive)
        self.cone = self._cone()
        self.pending = {}
        self.conditional = {}
        self.part_floor = {}
        causes = {}
        for job, nodes in ctx.job_phases.items():
            if ctx.placeability(job).satisfied:
                for p in nodes:
                    result.satisfied[p.id] = ctx.anchor_minute(job)
        if ctx.releases:
            result.paths_used.add("part_releases")
        for ident in sorted(ctx.releases):
            minute, conditional, reason = ctx.release_floor(ident)
            if minute is None:
                causes[ident] = reason
            else:
                result.milestones[ident] = minute
                self.part_floor[ident] = minute
                if conditional:
                    self.conditional[ident] = reason.partition(":")[0]

        # Every edge, including a second type between the same pair, owns
        # one readiness token. Never drop a cyclic edge to empty the heap.
        remaining, blocked_by = {}, {}
        heap = []

        def ready(ident):
            if ident not in blocked_by and ctx.placeability(ctx.phases[ident].job).placeable:
                ctx.update_ready((ident,), ())
            heappush(heap, self._key(ident))

        for p in ctx.open_phases:
            count = 0
            for edge in self._incoming(p.id):
                if edge.pred in causes:
                    blocked_by.setdefault(p.id, edge.pred)
                elif edge.pred not in result.satisfied and edge.pred not in result.milestones:
                    count += 1
            remaining[p.id] = count
            if not count:
                ready(p.id)

        while heap:
            _, _, ident = heappop(heap)
            p = ctx.phases[ident]
            info = ctx.placeability(p.job)
            if ident in blocked_by:
                pred = blocked_by[ident]
                # Preserve direct predecessor and root cause, without quadratic
                # repeated nesting down a long blocked chain.
                causes[ident] = causes[pred]
                result.deferred[ident] = f"PREDECESSOR_UNPLACED: {pred} ({causes[pred]})"
            elif not info.placeable:
                causes[ident] = info.reasons[0] if info.reasons else "NOT_PLACEABLE"
                result.deferred[ident] = f"NOT_PLACEABLE: {causes[ident]}"
            else:
                placed, reason = self._place(p, info)
                if reason == "DEFENSE_FAILED_REQUEUED":
                    heappush(heap, self._key(ident))
                    continue
                ctx.update_ready((), (ident,))
                if placed:
                    result.placements[ident] = placed
                else:
                    causes[ident] = result.deferred[ident] = reason
            for edge in self._outgoing(ident):
                succ = edge.succ
                if succ not in remaining:
                    continue
                if ident in causes:
                    blocked_by.setdefault(succ, ident)
                remaining[succ] -= 1
                if remaining[succ] == 0:
                    ready(succ)

        for ident, count in remaining.items():
            if count:
                result.deferred[ident] = "PREDECESSOR_CYCLE_OR_UNRESOLVED: never became ready"
        if self.defended:
            self._unreached_commitments()
        return result

    def _unreached_commitments(self):
        """Blocked, cyclic or otherwise unreachable work never enters the two crew attempts."""
        result = self.result
        recorded = {r.incumbent_assignment_id for r in result.commitment_results}
        for ident, task in sorted(self.defended.items()):
            if task.incumbent_assignment_id not in recorded:
                reason = result.deferred.get(ident, "INCUMBENT_PHASE_MISSING")
                self._record(task, "UNSAFE", task.safety_reason or f"SAFETY_OVERRIDE: {reason}")

    def _bounds(self, p, notes):
        start = self.ctx.job_floor(p.job)[0]
        end, last = start, None
        dependencies = self.result
        for edge in self._incoming(p.id):
            pred = edge.pred
            # Even a negative lag or an end-to-end dependency cannot
            # authorize work before the inherited material is available.
            if pred in self.part_floor:
                release = self.part_floor[pred]
                start = max(start, release)
                if p.id not in self.part_floor or self.part_floor[p.id] < release:
                    self.part_floor[p.id] = release
            if pred in dependencies.placements:
                placed = dependencies.placements[pred]
                a, b = placed.start, placed.end
                notes.update(placed.notes)
            elif pred in dependencies.milestones:
                a = b = dependencies.milestones[pred]
                if pred in self.conditional:
                    notes.add(self.conditional[pred])
            else:
                a = b = dependencies.satisfied[pred]
            if edge.type in ("CONCURRENT", "NONCONCURRENT"):
                mode = edge.concurrency_mode
                if mode == "NO_OVERLAP":
                    start = max(start, b)
                elif mode in ("REQUIRED_OVERLAP", "SAME_START"):
                    start = max(start, a)
                    upper = b - 1 if mode == "REQUIRED_OVERLAP" else a
                    last = upper if last is None else min(last, upper)
                else:
                    return None, "CONCURRENCY_MODE_UNADMITTED"
            else:
                lo, hi = edge_floors(edge.type, edge.lag_minutes, a, b)
                if lo is not None:
                    start = max(start, lo)
                if hi is not None:
                    end = max(end, hi)
        if last is not None and start > last:
            return None, "CONCURRENCY_UNMET"
        return Bounds(start, end, last, self.ctx.job_latest(p.job)), ""

    def _place(self, p, info):
        notes = {r.partition(":")[0] for r in info.reasons} if info.conditional else set()
        bounds, reason = self._bounds(p, notes)
        if bounds is None:
            return None, reason
        if p.kind == "RELEASE":
            t = max(bounds.start, bounds.end)
            if bounds.last is not None and t > bounds.last:
                return None, "CONCURRENCY_UNMET"
            if bounds.latest is not None and t > bounds.latest:
                return None, "AFTER_CS_HARD_LATEST"
            return PhasePlacement(
                p.id,
                p.job,
                p.line,
                p.kind,
                t,
                t,
                (),
                None,
                None,
                (),
                None,
                bool(notes),
                False,
                None,
                tuple(sorted(notes)),
            ), ""
        if not p.role_demands or not p.role_demands[0].team or not p.elapsed_minutes:
            return None, "ROLE_DEMAND_MISSING"
        assignment_id = digest_id("ASG", (self.ctx.snapshot.id, p.id, 1))
        task = self.defended.get(p.id)
        if task is not None:
            booking, reason, outcome = self._defend(p, task, bounds, assignment_id)
        else:
            booking, outcome = None, None
            if hint := self.hints.get(p.id):
                booking, _ = self.search.exact(p, bounds, assignment_id, hint)
                if booking:
                    self.result.kept += 1
            if not booking:
                booking, reason = self.search.find(p, bounds, assignment_id)
                if hint and booking:
                    self.result.rehomed += 1
        if not booking:
            return None, reason
        for person in booking.crew:
            notes.update(self.ctx.member_notes(booking.pool_id, person))
        start, end = booking.segments[0][0], booking.segments[-1][1]
        self.result.waits[p.id] = start - bounds.start
        return PhasePlacement(
            p.id,
            p.job,
            p.line,
            p.kind,
            start,
            end,
            booking.crew,
            booking.shift_id,
            booking.pool_id,
            booking.segments,
            assignment_id,
            bool(notes),
            bool(task),
            outcome,
            tuple(sorted(notes)),
        ), ""

    def _record(self, task, outcome, reason, a1="NOT_TRIED", a2="NOT_TRIED", booking=None):
        self.result.commitment_results.append(
            CommitmentResult(
                task.phase_id,
                self.ctx.phases[task.phase_id].job,
                task.incumbent_assignment_id,
                task.day_offset,
                outcome,
                a1,
                a2,
                reason,
                booking.assignment_id if booking else None,
            )
        )

    def _qualification_detail(self, p, slot, crew):
        """Preserve attempt text. Explain only unsatisfied groups, without person identifiers."""
        start, end = slot.segments[0][0], slot.segments[-1][1]
        seats = (d.bundle for d in p.role_demands for _ in range(d.count))
        failures = {
            code.value
            for person, bundle in zip(crew, seats, strict=True)
            for group in self.ctx.eligibility.explain(person, bundle, start, end)
            if group.satisfied_by is None
            for _, code in group.reasons
        }
        return f" ({', '.join(sorted(failures))})" if failures else ""

    def _defend(self, p, task, bounds, assignment_id):
        if p.id not in self.pending:
            slot, reason = self.search.checked_slot(p, bounds, task)
            if slot is None:
                detail = "CALENDAR: CALENDAR_CHANGED" if reason == "CALENDAR_CHANGED" else reason
                self._record(task, "UNSAFE", detail)
                return None, reason, "UNSAFE"
            exact, a1 = self.search.book(p, slot, assignment_id, task.crew)
            if exact:
                self._record(task, "KEPT", "EXACT_INCUMBENT", "OK", booking=exact)
                return exact, "", "KEPT"
            detail = (
                self._qualification_detail(p, slot, task.crew)
                if a1.startswith("NOT_QUALIFIED:")
                else ""
            )
            alternate, a2 = self.search.book(p, slot, assignment_id)
            if alternate:
                self._record(
                    task, "CREW_CHANGED", "SAME_SLOT_ALTERNATE_CREW" + detail, a1, "OK", alternate
                )
                return alternate, "", "CREW_CHANGED"
            self.pending[p.id] = a1, a2, detail
            return None, "DEFENSE_FAILED_REQUEUED", None

        a1, a2, detail = self.pending.pop(p.id)
        # A later placement can change both neighbours. The rejected slot
        # itself is not a MOVED outcome and must not receive a third attempt.
        later = replace(bounds, start=task.start + 1)
        booking, reason = self.search.find(p, later, assignment_id)
        if not booking and bounds.start < task.start:
            booking, earlier = self.search.find(p, bounds, assignment_id, before=task.start)
            # An empty early window must not hide the actual later crew/duty
            # failure. This is common for a commitment at the first opening.
            if reason in ("NO_ELIGIBLE_SHIFT", "POOL_MISSING") and earlier != "NO_ELIGIBLE_SHIFT":
                reason = earlier
        if booking:
            delta = booking.segments[0][0] - task.start
            self._record(task, "MOVED", f"MOVED: {delta:+d} minutes{detail}", a1, a2, booking)
            return booking, "", "MOVED"
        self._record(task, "DEFERRED", reason + detail, a1, a2)
        return None, reason, "DEFERRED"
