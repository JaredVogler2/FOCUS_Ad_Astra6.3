"""A86. Replay and late changes against a signed and finalized synthetic shift."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from shutil import copytree

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.observation_store import Observations
from focus.data.sql import SqlError
from focus.performance import history, lifecycle, score
from focus.performance.actuals import FixtureObservationReader
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from focus.performance.registry import load_registry
from tests.integration.test_pipeline_flow import progress, setup
from tests.integration.test_publication_service import role

AT = datetime(2026, 10, 26, 20, tzinfo=UTC)
LATER = AT + timedelta(minutes=10)
SHIFT = "DEMO:2026-10-26:S1"


def _late_void(svc, destination):
    """Leave the first producer cut intact. A new event retracts an old completion."""
    original = svc.settings.app_root / "fixtures/inputs/manufacturing_demo/observations"
    copytree(original, destination)
    path = destination / "lifecycle_events.json"
    doc = strict_loads(path.read_bytes())
    done = next(r for r in doc["rows"] if r["SOURCE_EVENT_KEY"] == "A1-DONE")
    doc["rows"].append(
        {
            **done,
            "KIND": "VOIDED",
            "SOURCE_SEQUENCE": 7,
            "SOURCE_EVENT_KEY": "A1-LATE-VOID",
            "SUPERSEDES_EVENT_KEY": "A1-DONE",
            "EVIDENCE_REF": "fixture-audit-retraction",
            "RECORDED_AT_UTC": "2026-10-26T20:06:00Z",
            "OBSERVED_AT_UTC": "2026-10-26T20:08:00Z",
        }
    )
    doc["receipt"].update(
        captured_at_utc="2026-10-26T20:10:00Z", covered_through_utc="2026-10-26T20:10:00Z"
    )
    path.write_bytes(canonical_bytes(doc))
    return FixtureObservationReader(destination)


def _current(svc):
    return {row.team: row.evaluation for row in history.rows(svc, shift_id=SHIFT)}


def test_revisions_append_only_when_evidence_changes(tmp_path):
    ctx = setup(tmp_path / "runtime")
    progress(ctx, "source", "app", "stager", "signer")
    svc = replace(role(ctx[0], "evaluator"), clock=FixedClock(AT))
    scope = svc.settings.scope_key
    plan = svc.repositories.plans.head(scope, "EXECUTABLE")
    goals = load_registry(svc, AT).goals
    original = canonical_bytes(goals)
    first_run = collect_observations(svc, AT)
    first, _ = evaluate_cut(svc, AT, run=first_run)
    before = _current(svc)
    assert len(before) >= 2 and all(r.appended and r.version == 1 for r in first)
    a = before["PROD-A"]
    assert a.components.Cp == 240 and a.components.B0 == 550 and a.components.B == 730
    proof = history.evidence(svc, a)
    assert content_sha256(proof) == a.evidence_sha
    assert [f["status"] for f in proof["unit_facts"]].count("EARNED") == 1
    same, _ = evaluate_cut(svc, AT)
    assert all(not r.appended for r in same) and before == _current(svc)

    later = replace(svc, clock=FixedClock(LATER))
    run = collect_observations(later, LATER, reader=_late_void(later, tmp_path / "corrected"))
    batch = next(r for r in run.receipts if r.feed == "lifecycle_events")
    assert batch.admitted == 1, run.quarantine
    obs = Observations(svc.repositories.plans.store)
    events = obs.history(scope, LATER).events
    assert "A1-DONE" in {e.source_key for e in lifecycle.effective_events(events, as_of=AT)}
    assert "A1-DONE" not in {e.source_key for e in lifecycle.effective_events(events, as_of=LATER)}
    # An older knowledge cut replayed against the newer observation head never
    # sees the void. After the correction commits it cannot move a grade back.
    assert score.evaluate_shift("PROD-A", SHIFT, AT, later) == a
    with pytest.raises(SqlError, match="OBSERVATION_RECEIPT_MISMATCH"):
        evaluate_cut(later, LATER, run=first_run)
    corrected, _ = evaluate_cut(later, LATER, run=run)
    assert [r.evaluation.team for r in corrected if r.appended] == ["PROD-A"]
    after = _current(later)
    assert set(after) == set(before)
    assert all(after[t] == before[t] for t in before if t != "PROD-A")
    revised = after["PROD-A"]
    assert revised.revision == 2 and revised.supersedes == a.evaluation_id
    assert revised.knowledge_time_utc == LATER and revised.cutoff_utc == a.cutoff_utc
    assert revised.goal_set_sha == a.goal_set_sha and revised.goal_id == a.goal_id
    assert revised.evidence_sha != a.evidence_sha and revised.policy_sha == a.policy_sha
    assert revised.components.Cp == 0 and revised.score < a.score
    assert revised.components.B == a.components.B and revised.components.E == a.components.E
    assert history.evidence(later, a) == proof
    assert history.evidence(later, revised) != proof
    revisions = history.revisions(later, "PROD-A", SHIFT)
    assert [(r.evaluation, r.is_current) for r in revisions] == [(revised, True), (a, False)]
    assert canonical_bytes(load_registry(later, LATER).goals) == original
    assert later.repositories.plans.head(scope, "EXECUTABLE") == plan
    assert not any(r.appended for r in evaluate_cut(later, LATER)[0])
    with pytest.raises(SqlError, match="EVALUATION_KNOWLEDGE_REGRESSION"):
        score.evaluate_shift("PROD-A", SHIFT, AT, later)
    assert _current(later) == after
