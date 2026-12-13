"""Whole-booking certificate decisions, scarcity inputs and distinct-person role matching."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from functools import lru_cache
from types import MappingProxyType
from typing import TYPE_CHECKING

from focus.codec import content_sha256
from focus.contracts.runs import Phase, PlanningSnapshot, RequirementBundle, RoleDemand
from focus.policy import Policy, PolicyError
from focus.reasons import RuleDecision
from focus.timebase import Interval, ceil_minute, to_minute

if TYPE_CHECKING:
    from focus.contracts.planning import Purpose
    from focus.data.holdings import Holding
    from focus.data.pools import PoolBook, ShiftLike
    from focus.data.qualifications import JobRequirement

type Window = tuple[int, int]
type Pieces = tuple[Window, ...]


def inspector_groups_policy(policy: Policy) -> tuple[tuple[str, ...], ...]:
    if not policy.bool("qualifications.full_bundle_every_member"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "qualifications.full_bundle_every_member")
    groups = policy.seq("qa.inspector_cert_groups")
    if not groups or not all(groups):
        raise PolicyError("QA_BUNDLE_EMPTY", "qa.inspector_cert_groups")
    return groups


def match_max_nodes(policy: Policy) -> int:
    return policy.int("crew.match_max_nodes")


class Reason(StrEnum):
    VALID = "VALID"
    NOT_HELD = "NOT_HELD"
    STATUS_EXPIRED = "STATUS_EXPIRED"
    STATUS_REVOKED = "STATUS_REVOKED"
    STATUS_SUSPENDED = "STATUS_SUSPENDED"
    STATUS_INACTIVE = "STATUS_INACTIVE"
    STATUS_UNKNOWN = "STATUS_UNKNOWN"
    VALIDITY_UNKNOWN = "VALIDITY_UNKNOWN"
    NOT_YET_VALID = "NOT_YET_VALID"
    EXPIRES_DURING_INTERVAL = "EXPIRES_DURING_INTERVAL"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"


class NotPlaceable(ValueError):
    """An unresolved requirement must not yield a projected eligibility decision."""


def _validate(s: int, e: int):
    if type(s) is not int or type(e) is not int or s >= e:
        raise ValueError("INTERVAL_EMPTY_OR_REVERSED")


def _maximal(pieces: Iterable[Window]) -> Pieces:
    """Keep every maximal piece. Joining overlapping or touching certificates would invent coverage."""
    result = []
    for s, e in sorted(pieces, key=lambda iv: (iv[0], -iv[1])):
        if s < e and (not result or e > result[-1][1]):
            result.append((s, e))
    return tuple(result)


def _intersect(left: Pieces, right: Pieces) -> Pieces:
    # Both starts and ends increase strictly in maximal lists. The earlier-ending piece
    # cannot have a larger intersection with any later piece on the opposite side.
    i = j = 0
    pieces = []
    while i < len(left) and j < len(right):
        a, b = left[i]
        c, d = right[j]
        if a < d and c < b:
            pieces.append((max(a, c), min(b, d)))
        if b <= d:
            i += 1
        if d <= b:
            j += 1
    return _maximal(pieces)


@dataclass(frozen=True, slots=True)
class IndexedHolding:
    id: str
    status: str
    validity: str
    start: int | None
    end: int | None
    revoked: int | None
    windows: Pieces
    start_date: date | None

    @property
    def known_validity(self) -> bool:
        if self.start is None:
            return False
        if self.validity == "PERPETUAL":
            return self.end is None
        return self.validity == "BOUNDED" and self.end is not None

    @classmethod
    def from_holding(cls, row: Holding) -> IndexedHolding:
        # Grant only whole minutes inside the source interval. A revocation affecting
        # part of a minute removes that entire minute.
        return cls(
            row.id,
            row.status,
            row.validity,
            ceil_minute(row.valid_from) if row.valid_from is not None else None,
            to_minute(row.valid_to) if row.valid_to is not None else None,
            to_minute(row.revoked_at) if row.revoked_at is not None else None,
            tuple(sorted((to_minute(a), ceil_minute(b)) for a, b in row.revoked_windows)),
            row.start_date or (row.valid_from.date() if row.valid_from is not None else None),
        )


def blocking_status(rows: Sequence[IndexedHolding]) -> Reason | None:
    """Y01-04(b). A non-active status at the latest parsed certification date vetoes the code."""
    latest = max((row.start_date for row in rows if row.start_date is not None), default=None)
    if latest is None:
        return None
    return min(
        (
            Reason(f"STATUS_{row.status}")
            for row in rows
            if row.start_date == latest and row.status != "ACTIVE"
        ),
        default=None,
    )


class HoldingIndex:
    """Index all source rows, including failed ones needed for precise explanations."""

    def __init__(self, holdings: Iterable[Holding]):
        from focus.data.holdings import is_holdable

        grouped = defaultdict(list)
        codes = defaultdict(set)
        for h in holdings:
            if not is_holdable(h.cert):
                continue
            grouped[h.person, h.cert].append(IndexedHolding.from_holding(h))
            codes[h.person].add(h.cert)
        self._codes = {p: frozenset(cs) for p, cs in codes.items()}
        self._rows = {key: tuple(sorted(rows, key=lambda h: h.id)) for key, rows in grouped.items()}
        self._blocked = {
            key: reason
            for key, rows in self._rows.items()
            if (reason := blocking_status(rows)) is not None
        }

    @staticmethod
    def covers(h: IndexedHolding, s: int, e: int) -> Reason:
        _validate(s, e)
        if h.status != "ACTIVE":
            return Reason(f"STATUS_{h.status}")
        if not h.known_validity:
            return Reason.VALIDITY_UNKNOWN
        if h.start > s:
            return Reason.NOT_YET_VALID
        if h.end is not None and h.end < e:
            return Reason.EXPIRED if h.end <= s else Reason.EXPIRES_DURING_INTERVAL
        if h.revoked is not None and h.revoked < e:
            return Reason.REVOKED
        if h.windows and any(a < e and s < b for a, b in h.windows):
            return Reason.REVOKED
        return Reason.VALID

    def holds(self, person: str, cert: str, s: int, e: int) -> tuple[bool, Reason, str | None]:
        _validate(s, e)
        key = person, cert
        rows = self._rows.get(key)
        if not rows:
            return False, Reason.NOT_HELD, None
        if key in self._blocked:
            return False, self._blocked[key], None
        failure = None
        for h in rows:
            reason = self.covers(h, s, e)
            if reason is Reason.VALID:
                return True, reason, h.id
            if failure is None or reason < failure:
                failure = reason
        return False, failure, None

    def held_intervals(self, person: str, cert: str, window: Window) -> Pieces:
        s, e = window
        _validate(s, e)
        key = person, cert
        if key in self._blocked:
            return ()
        pieces = []
        for h in self._rows.get(key, ()):
            if h.status != "ACTIVE" or not h.known_validity:
                continue
            start = max(s, h.start)
            end = min(e, h.end) if h.end is not None else e
            if h.revoked is not None:
                end = min(end, h.revoked)
            for a, b in h.windows:
                if a >= end or start >= end:
                    break
                if start < a:
                    pieces.append((start, a))
                start = max(start, b)
            if start < end:
                pieces.append((start, end))
        return _maximal(pieces)

    def usable_certs(
        self, person: str, s: int, e: int, applicable: frozenset[str] | None = None
    ) -> frozenset[str]:
        _validate(s, e)
        codes = self._codes.get(person, frozenset())
        if applicable is not None:
            codes = codes & applicable
        return frozenset(c for c in codes if self.holds(person, c, s, e)[0])


@dataclass(frozen=True, slots=True)
class GroupResult:
    ordinal: int
    satisfied_by: str | None
    holding: str | None
    reasons: tuple[tuple[str, Reason], ...]
    holding_ids: tuple[str | None, ...] = ()


@dataclass(frozen=True, slots=True)
class WindowDecision:
    decision: str
    code: str
    pieces: Pieces
    missing: str | None
    groups: tuple[GroupResult, ...]


def _missing(groups: tuple[GroupResult, ...]) -> str:
    failed = (
        "(" + " OR ".join(f"{code}:{reason.value}" for code, reason in g.reasons) + ")"
        for g in groups
        if g.satisfied_by is None
    )
    return "missing " + " AND ".join(failed)


def _unknown(bundle: RequirementBundle | None) -> bool:
    return bundle is None or bundle.census == "unknown"


def _explain(
    index: HoldingIndex, person: str, bundle: RequirementBundle, start: int, end: int
) -> tuple[GroupResult, ...]:
    groups = []
    for ordinal, options in enumerate(bundle.groups, 1):
        chosen = holding = None
        reasons, ids = [], []
        for code in options:
            ok, reason, ident = index.holds(person, code, start, end)
            reasons.append((code, reason))
            ids.append(ident)
            if ok and chosen is None:
                chosen, holding = code, ident
        groups.append(GroupResult(ordinal, chosen, holding, tuple(reasons), tuple(ids)))
    return tuple(groups)


def _decision_cache(index: HoldingIndex):
    # Share identical immutable outputs within this service. Interning happens only after
    # the exact person and interval check, and retains the original bundle evidence.
    answer = lru_cache(maxsize=1024)(RuleDecision)

    @lru_cache(maxsize=32768)
    def check(person, bundle, start, end):
        if _unknown(bundle):
            return answer(
                "REQUIREMENTS_UNKNOWN", "unknown", "requirements unknown (never cert-free)", ()
            )
        if not bundle.groups:
            return answer(
                "AFFIRMATIVELY_NONE", "allowed", "affirmative no-certificate census", bundle.evidence
            )
        groups = _explain(index, person, bundle, start, end)
        if any(g.satisfied_by is None for g in groups):
            return answer("CERT_BUNDLE_NOT_HELD", "denied", _missing(groups), bundle.evidence)
        return answer(
            "CERT_BUNDLE_HELD",
            "allowed",
            "every AND group held by this person for the whole interval",
            bundle.evidence,
        )

    return check


class Eligibility:
    def __init__(
        self,
        snapshot_id: str,
        policy_sha: str,
        index: HoldingIndex,
        requirements: Mapping[str, JobRequirement],
        team_demand: Mapping[str, frozenset[str]],
    ):
        self.snapshot_id = snapshot_id
        self.policy_sha = policy_sha
        self.index = index
        self.requirements = MappingProxyType(requirements)
        self.team_demand = MappingProxyType(team_demand)
        # This bounded cache is private to one snapshot, policy and holding index.
        # The complete immutable bundle includes the exact option order and source evidence.
        self._decision = _decision_cache(index)

    def check(
        self,
        person: str,
        role: RoleDemand,
        phase: Phase,
        interval: Interval,
        snapshot: PlanningSnapshot | None = None,
    ) -> RuleDecision:
        if snapshot is not None and snapshot.id != self.snapshot_id:
            raise ValueError("SNAPSHOT_MISMATCH")
        request = self.requirements.get(phase.job)
        bundle = None if request is None or request.state == "unknown" else role.bundle
        return self.check_bundle(person, bundle, to_minute(interval.start), ceil_minute(interval.end))

    def check_bundle(
        self, person: str, bundle: RequirementBundle | None, start: int, end: int
    ) -> RuleDecision:
        _validate(start, end)
        return self._decision(person, bundle, start, end)

    def explain(
        self, person: str, bundle: RequirementBundle | None, start: int, end: int
    ) -> tuple[GroupResult, ...]:
        _validate(start, end)
        if _unknown(bundle):
            return ()
        return _explain(self.index, person, bundle, start, end)

    def bundle_intervals(self, person: str, bundle: RequirementBundle, window: Window) -> Pieces:
        _validate(*window)
        if _unknown(bundle):
            raise NotPlaceable("REQUIREMENTS_UNKNOWN")
        pieces = (window,)
        for options in bundle.groups:
            group = _maximal(
                piece for code in options for piece in self.index.held_intervals(person, code, window)
            )
            pieces = _intersect(pieces, group)
            if not pieces:
                break
        return pieces

    def decide_window(
        self, person: str, bundle: RequirementBundle | None, window: Window
    ) -> WindowDecision:
        _validate(*window)
        if _unknown(bundle):
            raise NotPlaceable("REQUIREMENTS_UNKNOWN")
        if not bundle.groups:
            return WindowDecision("NO_REQUIREMENTS", "AFFIRMATIVELY_NONE", (window,), None, ())
        groups = self.explain(person, bundle, *window)
        if all(g.satisfied_by is not None for g in groups):
            return WindowDecision("QUALIFIED_WHOLE_WINDOW", "CERT_BUNDLE_HELD", (window,), None, groups)
        pieces = self.bundle_intervals(person, bundle, window)
        if pieces:
            return WindowDecision(
                "QUALIFIED_PART_WINDOW", "CERT_BUNDLE_PARTLY_HELD", pieces, _missing(groups), groups
            )
        return WindowDecision("NOT_QUALIFIED", "CERT_BUNDLE_NOT_HELD", (), _missing(groups), groups)

    def evidence(self, person: str, bundle: RequirementBundle, start: int, end: int) -> tuple[str, ...]:
        if _unknown(bundle):
            raise NotPlaceable("REQUIREMENTS_UNKNOWN")
        groups = self.explain(person, bundle, start, end)
        if any(g.holding is None for g in groups):
            raise NotPlaceable("CERT_BUNDLE_NOT_HELD")
        return tuple(g.holding for g in groups)

    def usable_applicable(self, person: str, team: str, start: int, end: int) -> int:
        codes = self.team_demand.get(team, frozenset())
        return len(self.index.usable_certs(person, start, end, codes))

    def rare_holders(
        self, members: Iterable[str], bundle: RequirementBundle, window: Window, rare_max: int
    ) -> frozenset[str] | None:
        holders = set()
        for person in members:
            if self.check_bundle(person, bundle, *window).status == "allowed":
                holders.add(person)
                if len(holders) > rare_max:
                    return None
        return frozenset(holders) if holders else None

    def eligible_members(
        self,
        book: PoolBook,
        shift: ShiftLike,
        purpose: Purpose,
        role: RoleDemand,
        start: int,
        end: int,
        *,
        placeable: bool,
        executable_eligible: bool,
    ) -> frozenset[str]:
        """Exact team, purpose and certificates. A crew still needs individual windows and a ledger probe."""
        _validate(start, end)
        if (
            not placeable
            or not role.team
            or role.count <= 0
            or (purpose == "EXECUTABLE" and not executable_eligible)
        ):
            return frozenset()
        pool = book.pool_for(role.team, shift)
        if pool is None:
            return frozenset()
        return frozenset(
            person
            for person in book.members(pool.id, purpose)
            if self.check_bundle(person, role.bundle, start, end).status == "allowed"
        )


@dataclass(frozen=True, slots=True)
class RoleSlot:
    slot_id: str
    role: str
    bundle: RequirementBundle | None


@dataclass(frozen=True, slots=True)
class MatchResult:
    status: str
    code: str
    detail: str
    people: tuple[str, ...] | None
    candidates: tuple[tuple[str, int], ...]
    nodes: int


def match_crew(
    slots: Sequence[RoleSlot],
    people: Iterable[str],
    qualifies: Callable[[str, RoleSlot], RuleDecision],
    *,
    preference: Callable[[str], tuple] | None = None,
    feasible: Callable[[tuple[str, ...]], bool] | None = None,
    max_nodes: int,
) -> MatchResult:
    """Most-constrained-first search on individual seats. Preserve input order on output."""
    if len({slot.slot_id for slot in slots}) != len(slots):
        raise ValueError("DUPLICATE_ROLE_SLOT")
    if not slots:
        return MatchResult("INFEASIBLE", "CREW_DEMAND_UNAVAILABLE", "no seats requested", None, (), 0)
    pool = sorted(set(people), key=str.encode)

    def rank(person):
        return (preference(person) if preference else (), person.encode())

    eligible = [
        sorted((person for person in pool if qualifies(person, slot).status == "allowed"), key=rank)
        for slot in slots
    ]
    candidates = tuple(
        (slot.slot_id, len(choices)) for slot, choices in zip(slots, eligible, strict=True)
    )
    for slot, choices in zip(slots, eligible, strict=True):
        if not choices:
            return MatchResult(
                "INFEASIBLE",
                "SLOT_NO_ELIGIBLE_PERSON",
                f"{slot.slot_id} ({slot.role})",
                None,
                candidates,
                0,
            )
    if len({p for choices in eligible for p in choices}) < len(slots):
        return MatchResult(
            "INFEASIBLE",
            "CREW_CARDINALITY",
            f"{len(slots)} distinct people needed",
            None,
            candidates,
            0,
        )
    order = sorted(range(len(slots)), key=lambda i: (len(eligible[i]), slots[i].slot_id.encode()))
    chosen = [""] * len(slots)
    used = set()
    nodes = depth = 0
    # Explicit depth-first stack avoids a recursion limit below the configured node budget.
    stack = [iter(eligible[order[0]])]
    while stack:
        i = order[depth]
        person = next(stack[-1], None)
        if person is None:
            stack.pop()
            if stack:
                depth -= 1
                used.remove(chosen[order[depth]])
            continue
        if person in used:
            continue
        nodes += 1
        if nodes > max_nodes:
            return MatchResult(
                "UNKNOWN",
                "SEARCH_BOUND",
                f"more than {max_nodes} nodes; no crew asserted",
                None,
                candidates,
                nodes,
            )
        chosen[i] = person
        if depth + 1 == len(slots):
            crew = tuple(chosen)
            if feasible is None or feasible(crew):
                return MatchResult(
                    "MATCHED",
                    "MATCHED",
                    "every slot has a distinct qualified person",
                    crew,
                    candidates,
                    nodes,
                )
        else:
            used.add(person)
            depth += 1
            stack.append(iter(eligible[order[depth]]))
    return MatchResult(
        "INFEASIBLE",
        "NO_DISTINCT_FEASIBLE_CREW",
        "no assignment of distinct people satisfies every slot",
        None,
        candidates,
        nodes,
    )


def qualification_sha(
    person_id: str, bundle_id: str, start: int, end: int, holding_ids: Sequence[str], code: str
) -> str:
    _validate(start, end)
    return content_sha256(
        {
            "bundle": bundle_id,
            "code": code,
            "end": end,
            "holdings": tuple(holding_ids),
            "person": person_id,
            "start": start,
        }
    )
