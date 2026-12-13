"""Typed entry point for persistent FOCUS repositories.

Give every adapter the same explicit store. SQL failures propagate to the caller.
No file fallback, eager connection, implicit migration or policy registration.
"""

from dataclasses import dataclass
from typing import Protocol

from focus.clock import Clock
from focus.data.discovery_store import Discoveries, DiscoveryRepository
from focus.data.fixture_store import FixtureStore
from focus.data.gridiron_store import Gridiron, GridironRepository
from focus.data.history_store import CommitmentRepository, EvaluationRepository, History
from focus.data.observation_store import ObservationRepository, Observations
from focus.data.plan_store import (
    PlanRepository,
    Plans,
    PublicationRepository,
    ValidationRepository,
)
from focus.data.plan_store import ReadModelRepository as ProjectionRepository
from focus.data.runtime_store import PipelineRepository, Pipelines, WorkerRepository, Workers
from focus.data.snapshot_store import SnapshotRepository, Snapshots
from focus.data.source_store import PolicyRepository, SourceRunRepository, Sources
from focus.data.sql_store import SqlStore

__all__ = [
    "CommitmentRepository",
    "DiscoveryRepository",
    "EvaluationRepository",
    "GridironGameRepository",
    "GridironRatingRepository",
    "GridironRepository",
    "GridironWeekRepository",
    "ObservationRepository",
    "PipelineRepository",
    "PlanRepository",
    "PolicyRepository",
    "ProjectionRepository",
    "PublicationRepository",
    "ReadModelRepository",
    "Repositories",
    "SnapshotRepository",
    "SourceRunRepository",
    "ValidationRepository",
    "WorkerRepository",
]


class ReadModelRepository(Protocol):
    """Request-scoped headers. Projection writes remain exclusively on ProjectionRepository."""

    def heads(self, scope_key: str): ...
    def revision_stamp(self, scope_key: str) -> tuple: ...
    def current_head(self, purpose: str): ...
    def plan_binding(self, plan_id: str): ...
    def context(self, scope_key: str, heads, scope, now) -> dict: ...


class GridironWeekRepository(Protocol):
    """Worker-only capabilities. Readers never receive these writers."""

    def season_closed(self, season_id): ...
    def close_season(self, season_id, now): ...
    def week(self, week_id): ...
    def weeks(self, season_id, states=None): ...
    def closed_week_numbers_after(self, season_id, n): ...
    def week_run(self, week_id, key): ...
    def claim_week_run(
        self, week_id, key, trigger_kind, owner, lease_seconds, *, now, max_attempts
    ): ...
    def finish_week_run(self, run, status, receipt, *, now, error_code=None): ...
    def fixtures(self, week_id): ...
    def write_fixtures(self, week_id, fixtures, *, now): ...
    def advance_week(
        self, week_id, expected_version, to_state, rating_run_id, actor, request_id, now
    ): ...
    def revise_week_ratings(
        self, week_id, expected_version, rating_run_id, reason, actor, request_id, now
    ): ...
    def standings(self, season_id, through_week): ...
    def rebuild_standings(self, season_id, through_week, rows, *, now): ...
    def awards(self, season_id): ...
    def append_awards(self, awards, *, now): ...


class GridironRatingRepository(Protocol):
    def rating_run(self, scope, week_id, revision): ...
    def franchise_result(self, scope, week_id, revision): ...
    def write_rating_run(
        self,
        scope,
        result,
        *,
        policy_id,
        algorithm_version,
        cutoff_utc,
        now,
        franchise_meta,
        expected_version=None,
    ): ...


class GridironGameRepository(Protocol):
    def game_result(self, scope, fixture_id, revision=None): ...
    def write_game_result(self, scope, result, slots=None, plays=None, box=None, *, now): ...
    def current_results(self, scope, season_id, through_week, *, include_box=False): ...


@dataclass(frozen=True, slots=True)
class Repositories:
    policies: PolicyRepository
    discovery: DiscoveryRepository
    sources: SourceRunRepository
    snapshots: SnapshotRepository
    plans: PlanRepository
    validations: ValidationRepository
    publication: PublicationRepository
    read_model: ProjectionRepository
    commitments: CommitmentRepository
    observations: ObservationRepository
    evaluations: EvaluationRepository
    workers: WorkerRepository
    pipelines: PipelineRepository
    gridiron: GridironRepository

    @classmethod
    def bind(cls, store: FixtureStore | SqlStore, *, clock: Clock | None = None) -> "Repositories":
        if not isinstance(store, (FixtureStore, SqlStore)):
            raise TypeError("An explicit fixture or SQL store is required")
        sources = Sources(store, clock=clock)
        plans = Plans(store)
        history = History(store)
        return cls(
            policies=sources,
            discovery=Discoveries(store),
            sources=sources,
            snapshots=Snapshots(store),
            plans=plans,
            validations=plans,
            publication=plans,
            read_model=plans,
            commitments=history,
            observations=Observations(store),
            evaluations=history,
            workers=Workers(store, clock=clock),
            pipelines=Pipelines(store, clock=clock),
            gridiron=Gridiron(store),
        )
