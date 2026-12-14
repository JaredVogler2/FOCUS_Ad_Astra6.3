"""Choose a simultaneous, individually qualified crew for the duty ledger."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, repeat
from math import comb
from typing import TYPE_CHECKING

from focus.contracts.planning import DutyKind
from focus.contracts.runs import RequirementBundle, RoleDemand
from focus.contracts.services import Segments
from focus.eligibility import RoleSlot, match_crew, match_max_nodes
from focus.engine.duty_types import Booking, LedgerError
from focus.engine.ledger import validated_segments
from focus.policy import Policy, PolicyError

if TYPE_CHECKING:
    from focus.engine.ledger import DutyLedger
    from focus.engine.max.optimizer.slots import _SlotReuse
    from focus.engine.model import EngineContext


@dataclass(frozen=True, slots=True)
class CrewChoice:
    crew: tuple[str, ...]
    booking: Booking
    considered: int
    qualified: int
    preference: tuple[tuple[str, tuple], ...]


def rare_holders_max(policy: Policy) -> int:
    return policy.int("crew.rare_holders_max")


def preference_key(
    ctx: EngineContext,
    ledger: DutyLedger,
    person: str,
    team: str,
    line: int,
    shift_id: str,
    start: int,
    end: int,
    *,
    applicable: int | None = None,
) -> tuple:
    prior = ledger.last_located(person, shift_id, start)
    affinity = 0 if prior and prior.location_known and prior.line == line else 1
    regular, ot = ledger.duty_minutes(person, shift_id)
    return (
        ctx.crew_reserve().get((person, shift_id), 0),
        ctx.usable_applicable(person, team, start, end) if applicable is None else applicable,
        affinity,
        regular + ot,
        person,
    )


def _match_roles(ctx, demands, ordered, start, end, trial):
    """Match every individual seat in source role order, with a whole-crew veto."""
    seats = [
        RoleSlot(f"{i}:{j}", role.role, role.bundle)
        for i, role in enumerate(demands)
        for j in range(role.count)
    ]
    rank = {person: index for index, person in enumerate(ordered)}
    result = match_crew(
        seats,
        ordered,
        lambda p, slot: ctx.eligibility.check_bundle(p, slot.bundle, start, end),
        preference=lambda p: (rank[p],),
        feasible=trial,
        max_nodes=match_max_nodes(ctx.policy),
    )
    if result.code == "SEARCH_BOUND":
        return f"CREW_SEARCH_BOUND: {result.detail}"
    if result.people is None:
        return f"CREW_UNQUALIFIED: {result.code} {result.detail}"
    return None


def _first_crew(candidates, count, key, active, room, policy):
    """First combination under the selector's stable active-first ordering."""
    if room < 0 or len(candidates) < count:
        return ()
    try:
        if policy.int("crew.search_bound_combinations") < 1:
            return ()
    except PolicyError:
        # The full selector reads this policy only if enough people are free.
        return ()
    if room < count:
        preferred = [p for p in candidates if p in active]
        if len(preferred) + room < count:
            return ()
        if len(preferred) < count:
            return tuple(sorted(candidates, key=lambda p: (p not in active, key(p)))[:count])
        candidates = preferred
    if count == 1:
        return (candidates[0] if len(candidates) == 1 else min(candidates, key=key),)
    return tuple(sorted(candidates, key=key)[:count])


def choose_crew(
    ctx: EngineContext,
    ledger: DutyLedger,
    *,
    phase_id: str,
    assignment_id: str,
    line: int,
    team: str,
    shift_id: str,
    pool_id: str,
    count: int,
    bundle: RequirementBundle | None,
    segments: Segments,
    kind: DutyKind = "WORK",
    exact_crew: tuple[str, ...] | None = None,
    tools: tuple[str, ...] = (),
    window: tuple[int, int] | None = None,
    _reuse: _SlotReuse | None = None,
    _booking_only: bool = False,
    _book_first: bool = False,
) -> tuple[CrewChoice | None, str]:
    """Try an incumbent exactly or enumerate full crews within the policy limit.

    Probes return an uncommitted booking, including tools and any transfers.
    Only slot search can request immediate placement of the first ranked crew
    for ordinary work. In that case BOOKED explicitly reports a completed
    ledger operation. Every other success still requires a separate commit.
    """
    if type(count) is not int or count <= 0:
        return None, "CREW_DEMAND_UNAVAILABLE: no sourced positive crew demand (never clamped to 1)"
    try:
        segments = validated_segments(segments)
    except LedgerError as exc:
        return None, str(exc)
    start, end = segments[0][0], segments[-1][1]

    pool = ctx.pool_for(team, shift_id)
    if pool is None or pool.id != pool_id:
        return None, "NOT_POOL_MEMBER: pool does not belong to the requested team and shift"
    members = ctx.pool_members(pool_id)
    phase = ctx.phases.get(phase_id) if kind == "WORK" else None
    demands: tuple[RoleDemand, ...] = phase.role_demands if phase else ()
    if phase:
        if not demands or any(d.count <= 0 for d in demands):
            return None, "CREW_DEMAND_UNAVAILABLE: no sourced positive crew demand"
        if any(d.team != team for d in demands):
            return None, "NOT_POOL_MEMBER: role demands require a different team"
        if sum(d.count for d in demands) != count:
            return None, "CREW_SIZE_MISMATCH: requested crew differs from phase demand"
        if len(demands) == 1 and demands[0].bundle != bundle:
            return None, "NOT_QUALIFIED: requested bundle differs from the phase requirement"
    multi = len(demands) > 1

    def qualifies(person, required):
        if window is None:
            return ctx.qualifies(person, required, start, end)
        return ctx.qualifies_within(person, required, window, start, end)

    def plan(crew):
        return ledger.plan(assignment_id, crew, line, shift_id, pool_id, segments, kind, tools)

    reuse = _reuse

    def key(person):
        if reuse is None:
            return preference_key(ctx, ledger, person, team, line, shift_id, start, end)
        applicable = reuse.applicable(person, team, window)
        return preference_key(
            ctx, ledger, person, team, line, shift_id, start, end, applicable=applicable
        )

    if reuse is not None and (
        exact_crew is not None
        or multi
        or not window
        or not window[0] <= start < end <= window[1]
        or any(type(t) is not int for t in window)
        or bundle is None
        or bundle.census == "unknown"
        or reuse.eligibility is not ctx.eligibility
        or reuse.ledger is not ledger
    ):
        reuse = None

    if exact_crew is not None:
        if len(exact_crew) != count:
            return None, f"CREW_SIZE_MISMATCH: {len(exact_crew)} proposed for {count} seats"
        if len(set(exact_crew)) != count:
            return None, "CREW_DUPLICATE_PERSON: one person cannot fill simultaneous seats"
        if not members.issuperset(exact_crew):
            return None, f"NOT_POOL_MEMBER: exact crew outside {pool_id}"
        # Seat order is part of an incumbent assignment. Matching these people
        # in different roles would silently revise the proposed commitment.
        required = (
            (d.bundle for d in demands for _ in range(d.count)) if multi else repeat(bundle, count)
        )
        if not all(qualifies(p, b) for p, b in zip(exact_crew, required, strict=True)):
            return None, "NOT_QUALIFIED: exact crew lacks whole-interval qualification"
        try:
            booking = plan(exact_crew)
        except LedgerError as exc:
            return None, str(exc)
        preferences = tuple((p, key(p)) for p in exact_crew)
        return CrewChoice(exact_crew, booking, count, count, preferences), "EXACT_CREW"

    if multi:
        qualified = [p for p in members if any(qualifies(p, role.bundle) for role in demands)]
    else:
        qualified = reuse.qualified(members, bundle, window) if reuse is not None else None
        if qualified is None:
            qualified = [p for p in members if qualifies(p, bundle)]
    considered, qualified_count = len(members), len(qualified)
    if qualified_count < count:
        return (
            None,
            f"CREW_UNQUALIFIED: {qualified_count} qualified of {count} demanded in {pool_id}",
        )
    free = []
    singles = {}
    # Single-person probes only filter the free list. Never short-circuit
    # global errors (e.g. duplicate assignment), tools or an actual crew.
    simple_work = (
        qualified_count > 1
        and kind == "WORK"
        and type(line) is int
        and tools == ()
        and ledger.booking(assignment_id) is None
        and pool_id in ledger.pool_caps
    )
    conflict = ledger.conflict_at if reuse is not None else ledger.person_conflict
    active = None
    prefilter = _booking_only and reuse is not None and simple_work and kind in ledger.counted_kinds
    if prefilter:
        # For one homogeneous demand, rank a superset of free people before
        # deriving any walks. A successful whole-crew plan proves
        # every selected person would pass their individual probe. Removing
        # failures farther down the list cannot change the first combination.
        qualified = [p for p in qualified if not conflict(p, shift_id, pool_id, segments)]
        active = ledger.active(pool_id)
        room = ledger.pool_caps[pool_id] - len(active)
        crew = _first_crew(qualified, count, key, active, room, ctx.policy)
        if crew and ledger.cap_problem(pool_id, crew, kind, active) is None:
            # This combination wins as soon as its full ledger check passes.
            # Book it in one operation without exporting a saved proposal.
            immediate = _book_first and phase is not None and phase.kind == "WORK"
            try:
                first = (
                    ledger.book(assignment_id, crew, line, shift_id, pool_id, segments)
                    if immediate
                    else plan(crew)
                )
            except LedgerError:
                # Preserve the full free count, bound and precise failure.
                pass
            else:
                status = "BOOKED" if immediate else "SELECTED"
                return CrewChoice(first.crew, first, considered, qualified_count, ()), status
    for person in qualified:
        if not prefilter and conflict(person, shift_id, pool_id, segments):
            continue
        if simple_work and ledger.fits_without_transfer(person, shift_id, line, segments):
            # As for ACTIVATION_CAP below, the full crew still needs the
            # shared cap check, then its own fresh booking at trial time.
            free.append(person)
            continue
        try:
            probe = plan((person,))
            if count == 1:
                singles[person] = probe
        except LedgerError as exc:
            # Activation depends on the crew as a whole. A tool failure or
            # duplicate assignment applies to every crew for these segments.
            if exc.code in (
                "TOOL_UNKNOWN",
                "TOOL_UNAVAILABLE",
                "ASSIGNMENT_EXISTS",
                "SEGMENTS_INVALID",
                "DUTY_KIND_INVALID",
                "DUTY_TARGET_UNKNOWN",
                "POOL_UNKNOWN",
            ):
                return None, str(exc)
            if exc.code != "ACTIVATION_CAP":
                continue
        free.append(person)
    if len(free) < count:
        return None, f"CREW_UNAVAILABLE: {len(free)} of {count} free"
    if active is None:
        active = ledger.active(pool_id)
    if pool_id not in ledger.pool_caps:
        return None, f"POOL_UNKNOWN: no activation cap for {pool_id}"
    room = ledger.pool_caps[pool_id] - len(active)
    if (
        reuse is not None
        and room < count
        and kind in ledger.counted_kinds
        and len(active.intersection(free)) + room < count
    ):
        # Even selecting every available active head cannot meet the cap.
        # Every distinct combination would therefore fail the very first
        # trial check. Keep the search bound's exact unknown/error split.
        limit = ctx.policy.int("crew.search_bound_combinations")
        if comb(len(free), count) > limit:
            return None, f"CREW_SEARCH_BOUND: more than {limit} combinations; no crew asserted"
        return None, str(LedgerError("ACTIVATION_CAP", pool_id))
    ranks = {p: key(p) for p in free}
    ordered = sorted(free, key=ranks.__getitem__)
    if room < count:
        ordered.sort(key=lambda p: p not in active)  # stable within each preference group

    booking = None
    problem = None

    def trial(crew):
        nonlocal booking, problem
        problem = ledger.cap_problem(pool_id, crew, kind, active)
        if problem is not None:
            return False
        # A successful single-seat probe already checked this exact crew
        # against the unchanged ledger. Multi-seat checks still run together.
        if count == 1 and crew[0] in singles:
            booking = singles[crew[0]]
            return True
        try:
            booking = plan(crew)
        except LedgerError as exc:
            problem = exc
            return False
        return True

    if multi:
        reason = _match_roles(ctx, demands, ordered, start, end, trial)
        if reason and (problem is None or reason.startswith("CREW_SEARCH_BOUND")):
            return None, reason
    else:
        limit = ctx.policy.int("crew.search_bound_combinations")
        for tried, crew in enumerate(combinations(ordered, count), 1):
            if tried > limit:
                return None, f"CREW_SEARCH_BOUND: more than {limit} combinations; no crew asserted"
            if trial(crew):
                break
    if booking is None:
        return None, str(problem) if problem else "NO_FEASIBLE_CREW: no full booking fits"
    preferences = tuple((p, ranks[p]) for p in ordered)
    choice = CrewChoice(booking.crew, booking, considered, qualified_count, preferences)
    return choice, "SELECTED"
