"""Check a published display's binding without any access to signing secrets."""

from dataclasses import dataclass
from datetime import date, datetime

from focus.data.fixture_store import FixtureStore
from focus.data.read_models import FixtureReadModels, SqlReadModels
from focus.data.sql_store import SqlStore


@dataclass(frozen=True, slots=True)
class PlanBinding:
    plan_id: str | None
    status: str
    reason: str | None
    purpose: str | None = None
    manifest_sha: str | None = None
    row_counts: dict | None = None
    source_run_id: str | None = None
    policy_id: str | None = None
    snapshot_id: str | None = None
    candidate_id: str | None = None
    accepted_at: datetime | None = None
    cutoff_utc: datetime | None = None
    target_shift: tuple[date, int] | None = None


class _Injected:
    """Injected host-level test doubles and explicitly unavailable stores."""

    store = None

    def __init__(self, services):
        self.services = services

    def heads(self, scope_key):
        return self.services.repositories.heads(scope_key)

    def revision_stamp(self, scope_key):
        heads = self.heads(scope_key)
        return (
            *(
                item.version if item else None
                for item in (heads.source, heads.executable, heads.forecast)
            ),
            None,
            None,
            self.services.policies.planning.policy_id,
        )

    def context(self, scope_key, heads, scope, now):
        return {}

    def current_head(self, purpose):
        heads = self.heads(self.services.settings.scope_key)
        head = {"EXECUTABLE": heads.executable, "FORECAST": heads.forecast}.get(purpose)
        return (head.plan_id, head.version, head.accepted_at) if head else None

    def plan_binding(self, plan_id):
        return None


def read_models_for_services(services):
    store = getattr(getattr(services.repositories, "plans", None), "store", None)
    if isinstance(store, FixtureStore):
        return FixtureReadModels(services)
    if isinstance(store, SqlStore):
        return SqlReadModels(services)
    return _Injected(services)


def read_models_for(ctx):
    return read_models_for_services(ctx.services)


def bind_plan(ctx, purpose="EXECUTABLE", *, plan_id=None):
    repo = read_models_for(ctx)
    head = None
    if plan_id is None:
        head = repo.current_head(purpose)
        if head is None:
            return PlanBinding(None, "unknown", "NO_ACCEPTED_PLAN", purpose)
        plan_id = head[0]
    row = repo.plan_binding(plan_id)
    if row is None and head is None:
        return PlanBinding(None, "unknown", "NO_ACCEPTED_PLAN", purpose)
    if row is not None and row.manifest_purged_at and head is None:
        current = repo.current_head(row.purpose)
        if not current or current[0] != plan_id:
            return PlanBinding(plan_id, "unknown", "READ_MODEL_PURGED", row.purpose)
    if (
        not row
        or not row.verified
        or row.plan_id != plan_id
        or head
        and (purpose != row.purpose or head[2] != row.accepted_at)
    ):
        return PlanBinding(plan_id, "blocked", "READ_MODEL_NOT_VERIFIED", purpose)
    return PlanBinding(
        plan_id,
        "ready",
        None,
        row.purpose,
        row.manifest_sha,
        row.counted_rows,
        row.source_run_id,
        row.policy_id,
        row.snapshot_id,
        row.candidate_id,
        row.accepted_at,
        row.cutoff_utc,
        row.target_shift,
    )
