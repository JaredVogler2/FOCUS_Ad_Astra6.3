"""Admission against a real signed fixture shift and an independent evaluator clock."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from shutil import copytree

import pytest

from focus.data.observation_store import Observations
from focus.data.sql import SqlError
from focus.performance.actuals import FixtureObservationReader, NotProbedObservationReader
from focus.performance.cli import plan, review
from focus.performance.collection import collect_observations
from focus.performance.context import registry_with_history
from focus.performance.disruption import approved_units
from focus.performance.lifecycle import credit_completions, unit_facts
from tests.integration.test_pipeline_flow import progress, setup

EARLY = datetime(2026, 10, 26, 13, tzinfo=UTC)
LATE = EARLY + timedelta(hours=7)
NEXT = LATE + timedelta(minutes=5)
SHIFT = "DEMO:2026-10-26:S1"


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    root = tmp_path_factory.mktemp("publication")
    ctx = setup(root)
    progress(ctx, "source", "app", "stager", "signer")
    return root


@pytest.fixture
def evaluator(published, tmp_path):
    from focus.config import load_settings
    from focus.runtime import build_services

    copytree(published, tmp_path / "runtime")
    services = build_services(
        load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path / "runtime"), "FOCUS_ROLE": "evaluator"})
    )
    return services, Observations(services.repositories.plans.store), services.settings.scope_key


def totals(run):
    return tuple(
        sum(getattr(item, k) for item in run.receipts)
        for k in ("rows_seen", "admitted", "duplicates", "quarantined")
    )


def test_collection_is_idempotent_and_head_moves_last(evaluator):
    svc, db, scope = evaluator
    first = collect_observations(svc, EARLY)
    assert totals(first) == (9, 9, 0, 0)
    assert db.head(scope) == (1, first)
    assert len(db.history(scope, EARLY).events) == 3

    def crash(checkpoint):
        assert checkpoint == "before_head"
        raise TimeoutError()

    with pytest.raises(TimeoutError):
        collect_observations(svc, LATE, checkpoint=crash)
    assert db.head(scope) == (1, first)
    assert db.read_run(scope, first.id) == first
    recovered = collect_observations(svc, LATE)
    assert totals(recovered) == (15, 0, 14, 1)
    assert db.head(scope) == (2, recovered)
    facts = db.history(scope, LATE)
    assert (len(facts.events), len(facts.claims), len(facts.decisions), len(facts.violations)) == (
        5,
        9,
        1,
        1,
    )
    assert collect_observations(svc, LATE, reader=NotProbedObservationReader()) == recovered
    assert db.head(scope) == (2, recovered)
    assert collect_observations(svc, EARLY) == first
    with pytest.raises(SqlError, match="HEAD_ONLY_MOVES_FORWARD"):
        collect_observations(svc, LATE - timedelta(seconds=1))
    assert totals(collect_observations(svc, NEXT)) == (15, 0, 14, 1)
    assert db.history(scope, NEXT) == facts


def test_eight_feeds_keep_original_goal_and_link_review(evaluator):
    svc, db, scope = evaluator
    before, _ = registry_with_history(svc, EARLY)
    original = before.goal_of_record("PROD-A", SHIFT)
    run = collect_observations(svc, LATE)
    assert len(run.receipts) == 8 and all(r.complete and r.status == "ROWS" for r in run.receipts)
    assert totals(run) == (15, 14, 0, 1)
    assert [(r.source_key, r.code) for r in run.quarantine] == [
        ("INVALID-REPORT", "REPORTED_NOT_VERIFIED")
    ]
    reg, h = registry_with_history(svc, LATE)
    goal = reg.goal_of_record("PROD-A", SHIFT)
    assert original == goal and goal.b0 == 550 and len(goal.units) == 4
    assert len(reg.units_for(goal)) == 5
    assert sum(u.standard_person_minutes for u in reg.units_for(goal)) == 730
    credits = credit_completions(reg, h.events, as_of=LATE)
    facts = unit_facts(reg, goal, credits)
    assert [(f.status, f.standard_person_minutes) for f in facts if f.status == "EARNED"] == [
        ("EARNED", 240)
    ]
    relief = approved_units(goal, h.decisions, h.claims, facts, as_of=LATE)
    assert [(f.status, f.standard_person_minutes) for f in facts if f.unit_id in relief] == [
        ("MISSED", 240)
    ]
    assert len(db.review_queue(scope, LATE)) == 6
    assert [(v.work.job.line, v.classification, v.is_discretionary) for v in h.violations] == [
        (1303, "UNCLASSIFIED", None)
    ]


def test_changed_revision_quarantined_and_missing_feeds_visible(evaluator):
    svc, db, scope = evaluator
    collect_observations(svc, LATE)
    facts = db.history(scope, LATE)
    directory = svc.settings.app_root / "fixtures/inputs/manufacturing_demo/observations"

    class Changed(FixtureObservationReader):
        def read_all(self, as_of):
            batches = list(super().read_all(as_of))
            rows = tuple(
                {**r, "EFFECTIVE_AT_UTC": "2026-10-26T10:00:30Z"}
                if r["SOURCE_EVENT_KEY"] == "A1-START"
                else r
                for r in batches[0].rows
            )
            batches[0] = replace(batches[0], rows=rows)
            return batches

    conflict = collect_observations(svc, NEXT, reader=Changed(directory))
    assert ("A1-START", "REVISION_CONTENT_CONFLICT") in [
        (q.source_key, q.code) for q in conflict.quarantine
    ]
    assert db.history(scope, NEXT) == facts
    outage = collect_observations(svc, NEXT + timedelta(minutes=1), reader=NotProbedObservationReader())
    assert all(r.status == "NOT_PROBED" and not r.complete for r in outage.receipts)
    assert db.head(scope) == (3, outage)


def test_commands_check_scope_and_role_before_reads(evaluator, monkeypatch):
    svc, db, scope = evaluator
    monkeypatch.setattr("focus.performance.cli.load_settings", lambda: svc.settings)
    args = ["--scope", scope, "--as-of", LATE.isoformat()]
    assert review(["--scope", "another"])["code"] == "SCOPE_MISMATCH"
    assert review([*args, "--limit", "501"])["code"] == "INVALID_LIMIT"
    response = plan([*args, "--team", "PROD-A", "--shift-id", SHIFT])
    assert response["frozen_units"] == 4 and response["original_spm"] == 550
    assert db.head(scope) is None
    monkeypatch.setattr(
        "focus.performance.cli.load_settings", lambda: replace(svc.settings, role="web")
    )
    monkeypatch.setenv("FOCUS_ROLE", "web")
    assert review(args)["code"] == "ROLE_MISMATCH"
