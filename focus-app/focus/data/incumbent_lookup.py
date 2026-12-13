"""Read-only, scoped assignment evidence from the accepted publication head (R16.1)."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Literal

from focus import plan_wire
from focus.codec import Record, canonical_bytes, decode_canonical, strict_loads
from focus.data.incumbent_store import accepted_artifact
from focus.ids import require_id
from focus.runtime import Services
from focus.timebase import as_utc, from_minute


@dataclass(frozen=True, slots=True)
class IncumbentAssignment(Record):
    assignment_id: str
    line: int
    soi: str
    phase_kind: Literal["WORK", "IP_QA", "FINAL_QA", "OTHER_BUYOFF"]
    ordinal: int
    day: date
    shift: int
    start_local: str
    crew: tuple[str, ...] = field(repr=False)
    start_utc_minute: int | None = None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.assignment_id, "ASG")
        if (
            not self.soi.strip()
            or len(self.soi) > 40
            or not -(2**31) <= self.line < 2**31
            or not 0 <= self.ordinal < 2**31
            or self.shift not in (1, 2, 3)
        ):
            raise ValueError("INVALID_INCUMBENT_ASSIGNMENT")
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", self.start_local):
            raise ValueError("INVALID_INCUMBENT_START")
        if self.start_utc_minute is not None:
            try:
                from_minute(self.start_utc_minute)
            except OverflowError as exc:
                raise ValueError("INVALID_INCUMBENT_START") from exc
        if (
            not self.crew
            or any(not member.strip() or len(member) > 64 for member in self.crew)
            or len(set(self.crew)) != len(self.crew)
        ):
            raise ValueError("INVALID_INCUMBENT_CREW")


@dataclass(frozen=True, slots=True)
class IncumbentPlan(Record):
    id: str
    scope: str
    purpose: str
    policy_id: str
    previous_cutoff: datetime
    namespace: str
    origin: str
    assignments: tuple[IncumbentAssignment, ...]
    positions: tuple[int | None, ...] = ()
    policy_sha: str | None = None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        size = len(self.assignments)
        if len({a.assignment_id for a in self.assignments}) != size:
            raise ValueError("DUPLICATE_INCUMBENT_ASSIGNMENT")
        if (self.positions and len(self.positions) != size) or any(
            pos is not None and pos < 0 for pos in self.positions
        ):
            raise ValueError("INVALID_INCUMBENT_POSITIONS")


@dataclass(frozen=True, slots=True)
class IncumbentLookup(Record):
    plan: IncumbentPlan | None
    status: str
    detail: str
    head_id: str | None = None


def _decode(raw: bytes) -> IncumbentPlan:
    # A plan ID hashes the final bytes, so the authority for it is the publication
    # header. The id embedded by fixture builders is never used for defense.
    doc = (
        plan_wire.read_framed(raw, publication=True, incumbent_only=True)
        if raw.startswith(plan_wire.PUBLICATION_START)
        else strict_loads(raw)
    )
    block = canonical_bytes(doc["incumbent"])
    plan = decode_canonical(block, IncumbentPlan)
    if canonical_bytes(plan) != block:
        raise ValueError("NON_CANONICAL_INCUMBENT")
    return plan


def lookup_incumbent(
    services: Services,
    scope: str,
    purpose: str,
    *,
    policy_id: str,
    cutoff: datetime,
    namespaces: Iterable[str],
    policy_sha: str | None = None,
) -> IncumbentLookup:
    """Return no assignments unless all R16.1 checks pass, in order."""
    plans = services.repositories.plans
    artifact = accepted_artifact(plans.store, scope, purpose, max_bytes=plans.limit)
    if artifact is None:
        return IncumbentLookup(None, "NO_INCUMBENT", "No accepted head for this scope and purpose.")

    def reject(status, detail):
        return IncumbentLookup(None, status, detail, artifact.plan_id)

    try:
        if artifact.raw is None:
            raise ValueError("MISSING_BYTES")
        plan = _decode(artifact.raw)
    except (TypeError, ValueError, KeyError, RecursionError):
        return reject("ARTIFACT_MISSING", "Accepted assignment artifact unavailable or invalid.")
    if (artifact.scope, artifact.purpose) != (scope, purpose) or (plan.scope, plan.purpose) != (
        scope,
        purpose,
    ):
        return reject("INCOMPATIBLE_SCOPE", "Accepted scope or purpose differs.")
    # Revision IDs may change for text-only edits. PolicySha is the semantic
    # authority, including when replaying with the snapshot's original policy.
    active_sha = services.policies.planning.semantic_sha if policy_sha is None else policy_sha
    if artifact.policy_sha != active_sha:
        return reject("INCOMPATIBLE_POLICY", "Planning policy values changed.")
    if plan.policy_sha not in (None, active_sha) or artifact.policy_id not in (None, plan.policy_id):
        return reject("ARTIFACT_MISSING", "Accepted policy metadata does not match its artifact.")
    if plan.previous_cutoff > as_utc(cutoff):
        return reject("INCOMPATIBLE_SOURCE", "Accepted cutoff is after the snapshot cutoff.")
    if (
        plan.namespace.startswith("virtual:")
        or plan.namespace not in namespaces
        or plan.origin not in ("FIXTURE", "LIVE")
        or plan.origin != services.settings.mode.upper()
    ):
        return reject("INCOMPATIBLE_SOURCE", "Person namespace or origin differs.")
    accepted = replace(plan, id=artifact.plan_id, policy_sha=active_sha)
    return IncumbentLookup(accepted, "LOADED", "Compatible accepted plan.", artifact.plan_id)
