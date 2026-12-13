"""P26-20. Dispatch checks persist assessed additions in the active shift only."""

import os
from dataclasses import replace
from datetime import timedelta

import pytest

from focus.clock import FixedClock
from focus.data.addition_store import AdditionStore
from focus.data.sql import SqlError
from focus.orchestration import Pipeline
from focus.performance.amendments import current_addition
from focus.performance.context import plan_inputs
from focus.performance.registry import load_registry
from focus.pipeline_source import create_request
from focus.publication.dispatch import dispatch_check
from tests.integration.test_pipeline_flow import progress, setup, worker
from tests.integration.test_pipeline_sql import _replica_roles
from tests.sql.test_pipeline_grants import principals  # noqa: F401


def _exercise(app, evaluator, reader):
    scope = app.settings.scope_key
    at = app.clock.now() + timedelta(minutes=15, microseconds=345678)
    app = replace(app, clock=FixedClock(at))
    registry = load_registry(app, at)
    (record,) = registry.finalized_executable
    goal = next(g for g in record.goals if g.team == "PROD-A" and g.shift_id.endswith(":S1"))
    plan, snapshot = plan_inputs(app, record.plan_id)
    action = next(
        a for a in plan.assignments if (a.pool.team, a.shift_id) == (goal.team, goal.shift_id)
    )
    original = {u.phase.id for u in goal.units}
    expected = {
        p.id
        for p in snapshot.sections["phases"]
        if p.id not in original
        and p.role_demands
        and p.role_demands[0].team == goal.team
        and p.standard_person_minutes > 0
        and p.status == "OPEN"
    }
    assert expected and goal.window.contains(at)
    key = (goal.plan_id, goal.team, goal.shift_id)
    store = AdditionStore(reader, scope)
    assert not store.read(*key, at)
    dispatch_check(app, goal.plan_id, action.id)
    rows = store.read(*key, at)
    assert {r.phase_id for r in rows} == expected
    assert all(
        r.goal_id == goal.id and r.assessed_at == at and r.source_run_id == record.source_run_id
        for r in rows
    )
    assert not AdditionStore(reader, scope + "-other").read(*key, at)
    assert current_addition(evaluator, goal, rows[0].phase_id, now=at) == rows[0]
    dispatch_check(app, goal.plan_id, action.id)
    assert store.read(*key, at) == rows
    writer = AdditionStore(app.repositories.plans.store, scope)
    head = app.repositories.plans.head(scope, "EXECUTABLE")
    source = app.repositories.sources.head(scope)
    with pytest.raises(SqlError, match="ADDITION_ID_REUSED_WITH_DIFFERENT_CONTENT"):
        writer.record((replace(rows[0], evidence=("changed",)), *rows[1:]), head, source)
    assert store.read(*key, at) == rows
    outside = goal.window.end
    dispatch_check(replace(app, clock=FixedClock(outside)), goal.plan_id, action.id)
    assert not store.read(*key, outside)


def test_dispatched_proposals_fixture(tmp_path):
    ctx = setup(tmp_path, "proposal-fixture")
    progress(ctx, "source", "app", "stager", "signer")
    app = worker(ctx, "app").services
    _exercise(app, worker(ctx, "evaluator").services, app.repositories.plans.store)


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_dispatched_proposals_sql(_disposable, principals, tmp_path):  # noqa: F811
    _, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "proposal-contract", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for role in ("source", "app", "stager", "signer"):
        result = Pipeline(roles[role], request).run_role()
        assert result["status"] == "ok", result
    _exercise(roles["app"], roles["evaluator"], principals["reader"])
    for role in ("reader", "command", "evaluator"):
        with principals[role].transaction() as cur:
            cur.execute("SELECT HAS_PERMS_BY_NAME('focus.AdditionProposal','OBJECT','INSERT')")
            assert cur.fetchone()[0] in (0, None)
