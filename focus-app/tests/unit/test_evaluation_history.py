"""The sealed evaluation and permanent job history outlive detailed evidence."""

from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction

import pytest

from focus.clock import FixedClock
from focus.codec import content_sha256
from focus.config import load_settings
from focus.contracts.evaluation import Components
from focus.data.history_store import JobOutcome, TeamShift
from focus.data.sql import SqlError
from focus.performance import details, history, score
from focus.runtime import build_services

DAY = date(2026, 10, 26)
SHIFT = "DEMO:2026-10-26:S1"


@pytest.fixture
def svc(tmp_path):
    settings = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "evaluator"})
    s = build_services(settings)
    s.repositories.sources.register(s.policies.grading)
    return s


def _role(services, role):
    return replace(services, settings=replace(services.settings, role=role))


def _proposal(s, team="A", *, work=True, correction=None):
    z = Fraction()
    at = s.clock.now()
    jobs = (JobOutcome("A100", None, "no_plan", Fraction(8), False, line_number=101),) if work else ()
    row = TeamShift(
        DAY,
        1,
        at - timedelta(hours=8),
        at,
        "BUILDING",
        None,
        None,
        None,
        None,
        jobs,
        loss_by_cause={"flags": ("DEMO",)},
    )
    data = {"scope": s.settings.scope_key, "shift": row, "team": team, "correction": correction}
    evaluation = score.build_evaluation(
        scope_key=s.settings.scope_key,
        series_key=history.series(s, team, SHIFT),
        revision=1,
        supersedes=None,
        goal_id=None,
        team=team,
        shift_id=SHIFT,
        cutoff_utc=at,
        knowledge_time_utc=at,
        policy=s.policies.grading,
        goal_set_sha=content_sha256(()),
        evidence_sha=content_sha256(data),
        components=Components(z, z, z, z, z, z, z, z, z, ()),
        coverage_reasons=("NO_OBLIGATION_PLAN",),
    )
    return evaluation, data


def test_revisions_append_only_when_evidence_changes(svc):
    e, data = _proposal(svc)
    first = history.append(svc, e, data, expected_version=0)
    assert first == (1, e, True)
    later = replace(e, knowledge_time_utc=e.knowledge_time_utc + timedelta(hours=1))
    assert history.append(svc, later, data) == (1, e, False)
    with pytest.raises(SqlError, match="HEAD_MOVED"):
        history.append(svc, e, data, expected_version=0)
    with pytest.raises(SqlError, match="EVIDENCE_SHA_MISMATCH"):
        history.append(svc, e, {**data, "unknown": "new"})
    second = history.append(svc, *_proposal(svc, correction="VOIDED"))
    assert second.version == 2 and second.evaluation.supersedes == first.evaluation.evaluation_id
    assert history.evidence(svc, e)["correction"] is None
    stored = history.revisions(svc, e.team, e.shift_id)
    assert [x.evaluation for x in stored] == [second.evaluation, e]
    assert [x.is_current for x in stored] == [True, False]
    assert history.current(svc, e.series_key) == (2, second.evaluation)
    assert history.canonical(svc, e.team, e.shift_id) == second.evaluation
    assert len(list(history.jobs(svc, DAY, DAY))) == 1
    assert history.rows(svc, DAY, DAY)[0].shift.loss_by_cause["flags"] == ("DEMO",)
    assert history.rebuild(svc, DAY + timedelta(days=1))["reviewed"] == 0
    assert history.rebuild(svc)["reviewed"] == 2


def test_evidence_purged_after_90_days_only_with_job_record(svc):
    current = history.append(svc, *_proposal(svc)).evaluation
    no_jobs = history.append(svc, *_proposal(svc, "B", work=False)).evaluation
    now = svc.clock.now()
    recent = replace(svc, clock=FixedClock(now + timedelta(days=61)))
    newer = history.append(recent, *_proposal(recent, "C")).evaluation
    retention = _role(svc, "retention")
    assert details.retention(retention, as_of=now + timedelta(days=89))["eligible"] == 0
    late = now + timedelta(days=91)
    report = details.retention(retention, as_of=late)
    assert (report["eligible"], report["deleted"], report["applied"]) == (1, 0, False)
    assert report["kept"]["without_job_outcomes"] == report["kept"]["retention_window"] == 1
    assert history.evidence(svc, current) is not None
    saved = details.retention(retention, apply=True, as_of=late, key="purge")
    assert saved["deleted"] == 1 and saved == details.retention(
        retention, apply=True, as_of=late, key="purge"
    )
    assert (
        history.evidence(svc, current) is None
        and history.evidence(svc, no_jobs)
        and history.evidence(svc, newer)
    )
    assert history.rows(svc, teams=("A",))[0].details_expired
    assert history.revisions(svc, "A")[0].details_expired
    assert history.canonical(svc, "A", SHIFT) == current
    assert len(tuple(history.jobs(svc, DAY, DAY, teams=("A",)))) == 1
    assert history.rebuild(svc)["details_expired"] == 1
    with pytest.raises(SqlError, match="RETENTION_ROLE_REQUIRED"):
        details.retention(svc, apply=True)


@pytest.mark.parametrize(
    "had_jobs,has_jobs,eligible", [(True, False, 0), (False, True, 1), (True, True, 2)]
)
def test_retention_requires_current_job_record_after_correction(svc, had_jobs, has_jobs, eligible):
    history.append(svc, *_proposal(svc, work=had_jobs))
    history.append(svc, *_proposal(svc, work=has_jobs, correction="VERIFY"))
    preview = details.retention(_role(svc, "retention"), as_of=svc.clock.now() + timedelta(days=91))
    assert preview["eligible"] == eligible


def test_scope_before_drilldown_and_writes(svc):
    e = history.append(svc, *_proposal(svc)).evaluation
    reader = _role(svc, "web")
    assert history.evidence(reader, e)["team"] == "A"
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        history.append(reader, *_proposal(svc))
    other = replace(svc, settings=replace(svc.settings, scope_key=svc.settings.scope_key + " "))
    assert history.rows(other) == history.revisions(other, e.team) == ()
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        history.evidence(other, e)
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        history.append(other, *_proposal(svc))


def test_rebuild_restores_missing_projection_and_job_rows_from_sealed_evidence(svc):
    e = history.append(svc, *_proposal(svc)).evaluation
    store = svc.repositories.plans.store
    with store.transaction("history:" + svc.settings.scope_key) as doc:
        doc["shifts"] = {}
        doc["jobs"] = {}
    result = history.rebuild(svc)
    assert result["inserted"] == result["jobs_inserted"] == 1
    assert history.rebuild(svc)["unchanged"] == 1
    assert history.rows(svc)[0].evaluation == e
    assert len(tuple(history.jobs(svc, DAY, DAY))) == 1


def test_shift_stream_validates_each_projection_as_it_is_read(svc):
    for team in ("A", "B"):
        history.append(svc, *_proposal(svc, team))
    store = svc.repositories.plans.store
    with store.transaction("history:" + svc.settings.scope_key) as doc:
        damaged = next(r for r in doc["shifts"].values() if r["team"] == "B")
        damaged["components_b64"] = "e30="
    stream = history.iter_rows(svc, DAY, DAY)
    assert next(stream).team == "A"
    with pytest.raises(SqlError, match="ROW_EVALUATION_MISMATCH"):
        next(stream)
