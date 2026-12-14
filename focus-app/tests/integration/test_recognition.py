"""Recognition follows committed revisions and cannot affect the signed plan or its grade."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction

import pytest

from focus.analytics.recognition_worker import after_evaluation, reconcile
from focus.cli import main
from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.data.recognition_store import RecognitionStore
from focus.data.sql import SqlError
from focus.orchestration import Pipeline
from focus.performance import history
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from focus.performance.registry import load_registry
from focus.pipeline_source import create_request
from focus.web.recognition_api import arena_recognition, get_progression, get_recognition
from focus.web.security import Scope
from tests.integration.test_api_commands import _manual_review
from tests.integration.test_pipeline_flow import progress, setup, worker
from tests.integration.test_shift_evaluation import AT, LATER, _late_void


@pytest.mark.parametrize(("policy", "decisions"), [("grading-demo-v2", 0), ("grading-demo-v1", 1)])
def test_recognition_failure_never_blocks_evaluation(tmp_path, monkeypatch, capsys, policy, decisions):
    ctx = setup(tmp_path)
    if policy == "grading-demo-v1":
        source = _manual_review(ctx[0])
        ctx = source, create_request(source, "gate", max_moves=0, solver_enabled=False)
    assert ctx[0].policies.grading.policy_key == policy
    progress(ctx, "source", "app", "stager", "signer", "app", "stager", "signer", "app", "retention")
    svc = worker(ctx, "evaluator", clock=FixedClock(AT)).services
    scope = svc.settings.scope_key
    store = RecognitionStore(svc.repositories.plans.store, role="evaluator")
    previous_plan = svc.repositories.plans.head(scope, "EXECUTABLE")
    before = canonical_bytes(load_registry(svc, AT).goals)
    req = create_request(svc, "first", part="evaluate", cutoff=AT)
    pipeline = Pipeline(svc, req)
    failed = []

    def offline(*_args, **_kwargs):
        failed.append(True)
        raise RuntimeError("do not disclose server details")

    with monkeypatch.context() as m:
        m.setattr(RecognitionStore, "append", offline)
        assert pipeline.run_role()["status"] == "ok"
    report = pipeline.status()["evaluation"]
    assert failed and report["appended"] == report["evaluated"] == 3
    assert report["recognition"]["status"] == "RETRY"
    assert b"server details" not in canonical_bytes(report)
    progress((svc, req), "gridiron")
    heads = history.rows(svc)
    assert len(heads) == 3 and not store.events(scope)
    known = AT + timedelta(minutes=5)
    later = replace(svc, clock=FixedClock(known))
    request = create_request(later, "after-recovery", part="evaluate", cutoff=known)
    runner = Pipeline(later, request)
    assert runner.run_role()["status"] == "ok"
    receipt = runner.status()["evaluation"]
    assert receipt["appended"] == 0 and receipt["unchanged"] == 3
    # Only historical manual decisions issue an excusal event. Automatic
    # relief must leave completion credit and dependency recognition intact.
    assert receipt["recognition"]["events_appended"] == 3 + decisions
    assert history.rows(svc) == heads
    recorded = store.snapshot(scope)
    assert recorded.xp == {"PROD-A": 48, "PROD-B": Fraction(2, 5)}
    assert sum(r.event_type == "dependency_unlocked" for r in recorded.events) == 1
    assert sum(r.event_type == "excusal_decided" for r in recorded.events) == decisions
    assert all(r.value == 0 for r in recorded.events if r.event_type != "completion_credited")
    assert reconcile(later, known)["events_appended"] == 0
    assert store.snapshot(scope) == recorded
    assert svc.repositories.plans.head(scope, "EXECUTABLE") == previous_plan
    assert canonical_bytes(load_registry(later, known).goals) == before

    # Read the original receipt through both service methods and the read-only CLI.
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("FOCUS_ROLE", "web")
    monkeypatch.setenv("FOCUS_GRADING_POLICY_ID", policy)
    assert main(["recognition", "--scope", scope, "--week", "2026-W44"]) == 0
    result = strict_loads(capsys.readouterr().out)
    assert result["policy"]["status"] == "DEMONSTRATION"
    web = replace(later, settings=replace(later.settings, role="web"))
    building = Scope(True, frozenset(), None, "ALL_TEAMS")
    for fn in (get_progression, get_recognition):
        for k, v in fn(web, building, week="2026-W44").items():
            assert canonical_bytes(result[k]) == canonical_bytes(v)
    assert canonical_bytes(result["events"]) == canonical_bytes(
        arena_recognition(web, building, week="2026-W44")["recent_events"]
    )
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        reconcile(web, known)

    # A late void removes a single earned unit and its zero-value release.
    correction = replace(svc, clock=FixedClock(LATER))
    collect_observations(correction, LATER, reader=_late_void(correction, tmp_path / "void"))
    saved, _ = evaluate_cut(correction, LATER)
    assert [s.evaluation.team for s in saved if s.appended] == ["PROD-A"]
    assert reconcile(correction, LATER)["events_appended"] == 2
    updated = store.snapshot(scope)
    assert {e.dedupe_key for e in recorded.events} <= {e.dedupe_key for e in updated.events}
    assert updated.xp == {"PROD-A": 0, "PROD-B": Fraction(2, 5)}
    assert sorted(e.value for e in updated.events if e.event_type == "correction_applied") == [-48, 0]
    assert reconcile(correction, LATER)["events_appended"] == 0
    assert after_evaluation(svc, AT)["status"] == "RETRY"
    assert store.snapshot(scope) == updated
    assert svc.repositories.plans.head(scope, "EXECUTABLE") == previous_plan
    assert canonical_bytes(load_registry(svc, LATER).goals) == before
    # An unknown shift blocks the whole month's award.
    next_month = datetime(2026, 11, 2, 15, tzinfo=UTC)
    assert "MONTH_NOT_CLOSED" in reconcile(correction, next_month)["reasons"]
    assert store.snapshot(scope) == updated
