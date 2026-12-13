"""Typed entry point for persistent FOCUS repositories.

Give every adapter the same explicit store. SQL failures propagate to the caller.
No file fallback, eager connection, implicit migration or policy registration.
"""

from dataclasses import dataclass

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
    ReadModelRepository,
    ValidationRepository,
)
from focus.data.runtime_store import PipelineRepository, Pipelines, WorkerRepository, Workers
from focus.data.snapshot_store import SnapshotRepository, Snapshots
from focus.data.source_store import PolicyRepository, SourceRunRepository, Sources
from focus.data.sql_store import SqlStore

__all__ = [
    "CommitmentRepository",
    "DiscoveryRepository",
    "EvaluationRepository",
    "GridironRepository",
    "ObservationRepository",
    "PipelineRepository",
    "PlanRepository",
    "PolicyRepository",
    "PublicationRepository",
    "ReadModelRepository",
    "Repositories",
    "SnapshotRepository",
    "SourceRunRepository",
    "ValidationRepository",
    "WorkerRepository",
]


@dataclass(frozen=True, slots=True)
class Repositories:
    policies: PolicyRepository
    discovery: DiscoveryRepository
    sources: SourceRunRepository
    snapshots: SnapshotRepository
    plans: PlanRepository
    validations: ValidationRepository
    publication: PublicationRepository
    read_model: ReadModelRepository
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
