"""Structural interfaces for the rule services and modules in stage 02 §6.4.

Type parameters stand for records owned by later stages. Implementations can
bind them without importing an engine, repository or web host here. P02-24
assigns repository protocols to focus.data.repositories in stage 04.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from contextlib import AbstractContextManager
    from datetime import datetime

    from focus.domain import (
        Assignment,
        CandidatePlan,
        DurationEstimate,
        DutyKind,
        Evaluation,
        ExcusalDecision,
        FrozenGoal,
        Interval,
        Job,
        LifecycleEvent,
        Phase,
        PlanningSnapshot,
        Policy,
        Purpose,
        ReleaseMilestone,
        RequirementBundle,
        RoleDemand,
        RuleDecision,
        Shift,
        Unavailable,
        ValidationReceipt,
    )


type Segments = tuple[tuple[int, int, bool], ...]  # start minute, end minute, overtime


class Eligibility(Protocol):
    def check(
        self,
        person: str,
        role: RoleDemand,
        phase: Phase,
        interval: Interval,
        snapshot: PlanningSnapshot | None = None,
    ) -> RuleDecision: ...


class CalendarService(Protocol):
    """The calendar is bound to the snapshot when constructed (P10-09)."""

    def eligible(self, line: int, shift: Shift) -> RuleDecision: ...


class Graph(Protocol):
    def release_requirements(
        self, phase: Phase, snapshot: PlanningSnapshot
    ) -> tuple[ReleaseMilestone, ...]: ...


class Duration[CensusJob, SnapshotInputs](Protocol):
    def resolve(
        self, job: CensusJob, policy: Policy, snapshot: SnapshotInputs
    ) -> DurationEstimate | Unavailable: ...


class DutyLedger[Booking, BookingRequest](Protocol):
    """Plan without mutating. Commit or book atomically, raising LedgerError on failure."""

    def plan(
        self,
        assignment_id: str,
        crew: tuple[str, ...],
        line: int,
        shift_id: str,
        pool_id: str,
        segments: Segments,
        kind: DutyKind = "WORK",
        tools: tuple[str, ...] = (),
    ) -> Booking: ...

    def commit(self, booking: Booking) -> None: ...

    def book(
        self,
        assignment_id: str,
        crew: tuple[str, ...],
        line: int,
        shift_id: str,
        pool_id: str,
        segments: Segments,
        kind: DutyKind = "WORK",
        tools: tuple[str, ...] = (),
    ) -> Booking: ...

    def remove(self, assignment_id: str) -> Booking: ...

    def swap(
        self, first_id: str, second_id: str, first_new: BookingRequest, second_new: BookingRequest
    ) -> tuple[Booking, Booking]: ...

    def transaction(self) -> AbstractContextManager[None]: ...


class CrewSelector[EngineContext, Booking, BookingRequest, CrewChoice](Protocol):
    def choose_crew(
        self,
        ctx: EngineContext,
        ledger: DutyLedger[Booking, BookingRequest],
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
    ) -> tuple[CrewChoice | None, str]: ...


class EconomicsRegistry[WeightRecord](Protocol):
    def derive_priority_weights(
        self, completions: Mapping[int, int | None]
    ) -> dict[int, WeightRecord]: ...


class EconomicsEvaluator[Disposition, Release, Completion, WeightRecord, LineCost, CostSummary](
    Protocol
):
    def aircraft_completions(
        self,
        open_jobs: Iterable[Job],
        dispositions: Mapping[str, Disposition],
        releases: Mapping[str, Release],
        lines: Iterable[int],
    ) -> dict[int, Completion]: ...

    def line_costs(
        self,
        registry: EconomicsRegistry[WeightRecord],
        completions: Mapping[int, Completion],
        cutoff_minute: int,
    ) -> dict[int, LineCost]: ...

    def summarize(self, costs: Mapping[int, LineCost]) -> CostSummary: ...

    def objective_status(
        self, plan: CandidatePlan, snapshot: PlanningSnapshot, planned_at: datetime
    ) -> dict[str, object]: ...


class MaxOptimizer[MaxRun](Protocol):
    def run(self) -> MaxRun: ...


class Orchestrator[EngineContext, Services, PlanningDecision](Protocol):
    def plan(
        self,
        ctx: EngineContext,
        services: Services,
        *,
        purpose: Purpose,
        requested_mode: Literal["auto", "full", "repair"] | None,
        budget: int,
    ) -> tuple[CandidatePlan, ValidationReceipt, PlanningDecision]: ...


class IndependentValidator[IncumbentPlan, ValidationInput](Protocol):
    def validate(
        self,
        snapshot: PlanningSnapshot,
        policy: Policy,
        plan: CandidatePlan,
        *,
        purpose: Purpose | None = None,
        kind: Literal["PATH", "FINAL", "DETACHED", "READBACK", "DISPATCH"] = "FINAL",
        required: tuple[str, ...] = ...,
        incumbent: IncumbentPlan | None = None,
        inp: ValidationInput | None = None,
    ) -> ValidationReceipt: ...


class Publisher[PublishResult](Protocol):
    def publish(
        self,
        candidate_id: str,
        purpose: Literal["EXECUTABLE", "FORECAST"],
        idempotency_key: str,
        *,
        until: Literal["readback", "accepted"],
    ) -> PublishResult: ...

    def recover(self, idempotency_key: str) -> PublishResult: ...


class Dispatch[CurrentFacts, DispatchCheck](Protocol):
    def assess_action(self, assignment: Assignment, current: CurrentFacts) -> RuleDecision: ...

    def dispatch_check(self, plan_id: str, assignment_id: str) -> DispatchCheck: ...


class Performance(Protocol):
    def evaluate(
        self,
        goals: tuple[FrozenGoal, ...],
        events: tuple[LifecycleEvent, ...],
        decisions: tuple[ExcusalDecision, ...],
        cutoff: datetime,
        policy: Policy,
    ) -> Evaluation: ...
