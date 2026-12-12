"""Lifecycle facts, claims and reviews shared with the observation adapters (P02-23)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from focus.codec import Record
from focus.contracts.runs import EvidenceRef
from focus.ids import PersonKey, PhaseKey, require_id


@dataclass(frozen=True, slots=True)
class LifecycleEvent(Record):
    id: str
    feed: str | None
    origin: Literal["SOURCE", "REPORTED", "DERIVED"]
    kind: str
    work: PhaseKey | None
    person: PersonKey | None
    effective_at: datetime
    recorded_at: datetime
    observed_at: datetime
    ingested_at: datetime
    source_sequence: int | None
    source_revision: str
    verified: bool
    supersedes: str | None
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "EVT")
        if self.supersedes is not None:
            require_id(self.supersedes, "EVT")
        if not self.recorded_at <= self.observed_at <= self.ingested_at:
            raise ValueError("CLOCK_ORDER")
        if self.kind in ("STARTED", "PROGRESS", "COMPLETED") and self.effective_at > self.recorded_at:
            raise ValueError("EFFECTIVE_AFTER_RECORDED")
        if self.verified and (self.origin == "REPORTED" or self.kind == "REPORTED_COMPLETION"):
            raise ValueError("REPORTED_EVENT_VERIFIED")
        if self.kind == "DISAPPEARED" and self.origin != "DERIVED":
            raise ValueError("DISAPPEARED_NOT_DERIVED")


@dataclass(frozen=True, slots=True)
class DisruptionClaim(Record):
    id: str
    goal_id: str
    units: tuple[str, ...]
    cause: str
    status: Literal["PROPOSED", "SUBMITTED", "WITHDRAWN"]
    attribution: Literal["AUTO", "MANUAL"]
    origin_team: str | None
    executing_team: str | None
    notes: str | None
    reported_by: str
    reported_at: datetime

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "CLM")
        require_id(self.goal_id, "GOAL")
        for unit in self.units:
            require_id(unit, "UNIT")
        if self.status == "PROPOSED" and self.attribution != "AUTO":
            raise ValueError("INVALID_PROPOSAL_ATTRIBUTION")


@dataclass(frozen=True, slots=True)
class ExcusalDecision(Record):
    id: str
    goal_id: str
    claim_ids: tuple[str, ...]
    approved_units: tuple[str, ...]
    decision: Literal["APPROVED", "REJECTED", "PENDING"]
    review_track: Literal["STANDARD", "PLAN_CHURN"]
    authority: str
    authority_role: Literal["excusal_decider"]
    decided_at: datetime
    supersedes: str | None

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "DEC")
        require_id(self.goal_id, "GOAL")
        if self.supersedes is not None:
            require_id(self.supersedes, "DEC")
        for claim in self.claim_ids:
            require_id(claim, "CLM")
        for unit in self.approved_units:
            require_id(unit, "UNIT")
        if self.approved_units and self.decision != "APPROVED":
            raise ValueError("UNAPPROVED_RELIEF")
