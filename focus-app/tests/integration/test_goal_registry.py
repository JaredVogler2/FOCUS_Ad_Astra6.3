"""Build D-26 from actual publication receipts without decoding the plan in a reader."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.data.sql import SqlError
from focus.performance.registry import load_registry
from tests.integration.test_publication_service import role, seed


def test_registry_as_known_authorized_and_independent_of_plan_payload(tmp_path, monkeypatch):
    app, snap, _, _, done = seed(tmp_path)
    now = app.clock.now()
    evaluator = role(app, "evaluator")
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        load_registry(role(app, "signer"), now)
    other = replace(
        evaluator,
        settings=replace(evaluator.settings, scope_key=evaluator.settings.scope_key + "-elsewhere"),
    )
    assert not load_registry(other, now).finalized_executable
    assert not load_registry(evaluator, now - timedelta(microseconds=1)).finalized_executable

    def fail(*args, **kwargs):
        pytest.fail("historical obligation lookup tried to decode a plan")

    monkeypatch.setattr("focus.publication.serializer.read_document", fail)
    reader = load_registry(role(app, "app"), now)
    (record,) = reader.finalized_executable
    assert record.plan_id == done.plan_id
    assert (record.snapshot_id, record.source_run_id, record.source_cutoff) == (
        snap.id,
        snap.source_run_id,
        snap.cutoff,
    )
    assert all(reader.is_of_record(g) for g in record.goals)
    assert all(reader.goal_of_record("NO-SUCH-TEAM", g.shift_id).b0 == 0 for g in record.goals)
    assert load_registry(evaluator, now).finalized_executable == reader.finalized_executable
    with app.repositories.plans.store.transaction("publication:" + app.settings.scope_key) as state:
        state["goals"].pop(record.goals[0].id)
    with pytest.raises(SqlError, match="GOAL_HISTORY_MISMATCH"):
        load_registry(evaluator, now)
