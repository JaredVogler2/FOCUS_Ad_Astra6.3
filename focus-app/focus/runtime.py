"""Injectable host services. Default synthetic state is durable and isolated by scenario."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from hashlib import sha256
from threading import Lock
from typing import Protocol

from focus.clock import FIXTURE_CLOCK, Clock, SystemClock
from focus.config import Settings, load_settings
from focus.policy import PolicySet, load_policy_set


@dataclass(frozen=True, slots=True)
class SourceHead:
    run_id: str
    version: int
    cutoff_utc: datetime
    updated_at: datetime
    freshness_hours: str | None = None


@dataclass(frozen=True, slots=True)
class PlanHead:
    plan_id: str
    version: int
    accepted_at: datetime
    manifest_ok: bool


@dataclass(frozen=True, slots=True)
class Heads:
    """Scoped read-model headers. Absent facts remain unknown."""

    source: SourceHead | None = None
    executable: PlanHead | None = None
    forecast: PlanHead | None = None
    schema_version: str | None = None
    schema_matches: bool | None = None
    policy_status: str | None = None


@dataclass(frozen=True, slots=True)
class WorkerRun:
    run_id: str
    kind: str
    scope_key: str
    idempotency_key: str = field(repr=False)
    role: str
    requested_by: str = field(repr=False)
    request_payload: bytes = field(repr=False)
    budget_seconds: int | None
    created_at: datetime
    status: str = "queued"
    attempts: int = 0
    cancel_requested_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result_receipt: bytes | None = field(default=None, repr=False)
    error_code: str | None = None

    @property
    def request_sha(self) -> str:
        return sha256(self.request_payload).hexdigest()


class RepositoryUnavailable(Exception):
    """There is no available data store for this deployment."""


class IdempotencyConflict(Exception):
    """The idempotency key is already bound to different request bytes."""


class RunNotCancellable(Exception):
    """A worker has already finished the run."""


class WorkerRuns(Protocol):
    """Restrict reads by scope and, for non-operators, by requesting subject."""

    def get(self, run_id: str, *, scope_key: str, requested_by: str | None) -> WorkerRun | None: ...

    def insert(self, run: WorkerRun) -> tuple[WorkerRun, bool]: ...

    def request_cancel(
        self, run_id: str, at: datetime, *, scope_key: str, requested_by: str | None
    ) -> WorkerRun | None: ...


class Repositories(Protocol):
    kind: str

    @property
    def worker_runs(self) -> WorkerRuns: ...

    def heads(self, scope_key: str) -> Heads: ...


class _FixtureWorkerRuns:
    """Process-local only. The lock covers each complete check and mutation."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._rows: dict[str, WorkerRun] = {}

    def _visible(self, run_id: str, scope_key: str, requested_by: str | None) -> WorkerRun | None:
        run = self._rows.get(run_id)
        if run is None or run.scope_key != scope_key:
            return None
        if requested_by is not None and requested_by != run.requested_by:
            return None
        return run

    def get(self, run_id: str, *, scope_key: str, requested_by: str | None) -> WorkerRun | None:
        with self._lock:
            return self._visible(run_id, scope_key, requested_by)

    def insert(self, run: WorkerRun) -> tuple[WorkerRun, bool]:
        with self._lock:
            prior = self._rows.get(run.run_id)
            if prior is None:
                self._rows[run.run_id] = run
                return run, False
            if (
                prior.requested_by != run.requested_by
                or prior.scope_key != run.scope_key
                or prior.request_sha != run.request_sha
            ):
                raise IdempotencyConflict
            return prior, True

    def request_cancel(
        self, run_id: str, at: datetime, *, scope_key: str, requested_by: str | None
    ) -> WorkerRun | None:
        with self._lock:
            run = self._visible(run_id, scope_key, requested_by)
            if run is None:
                return None
            if run.status not in ("queued", "running"):
                raise RunNotCancellable
            # Only the worker can mark the run cancelled (P03-26).
            if run.cancel_requested_at is None:
                run = replace(run, cancel_requested_at=at)
                self._rows[run_id] = run
            return run


class FixtureRepositories:
    """Explicit in-memory test double for host tests with injected records."""

    kind = "fixture"

    def __init__(self, heads: Mapping[str, Heads] | None = None) -> None:
        self.worker_runs = _FixtureWorkerRuns()
        self._heads = dict(heads or {})

    def heads(self, scope_key: str) -> Heads:
        return self._heads.get(scope_key, Heads())


class UnavailableRepositories:
    kind = "unavailable"

    @property
    def worker_runs(self) -> WorkerRuns:
        raise RepositoryUnavailable

    def heads(self, scope_key: str) -> Heads:
        raise RepositoryUnavailable


@dataclass(frozen=True, slots=True)
class Services:
    settings: Settings
    clock: Clock
    repositories: Repositories
    policies: PolicySet


def build_services(
    settings: Settings | None = None,
    *,
    repositories: Repositories | None = None,
    clock: Clock | None = None,
) -> Services:
    """Bind the policy set and dependencies. No database connections or filesystem updates."""
    if settings is None:
        settings = load_settings()
    fixture = settings.mode == "fixture"
    if clock is None:
        clock = FIXTURE_CLOCK if fixture else SystemClock()
    if repositories is None:
        if fixture:
            from focus.data.fixture_store import FixtureStore
            from focus.data.runtime_store import RuntimeRepositories

            repositories = RuntimeRepositories(
                FixtureStore(settings.runtime_dir / settings.scenario_id)
            )
        else:
            repositories = UnavailableRepositories()
    return Services(settings, clock, repositories, load_policy_set(settings))
