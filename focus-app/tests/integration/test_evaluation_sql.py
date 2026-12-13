"""Stage 22. Real stored projections on isolated published plans and disposable SQL."""

import os
from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction

import pytest

from focus.codec import canonical_bytes, content_sha256
from focus.contracts.evaluation import Components
from focus.data.history_store import History, JobOutcome, TeamShift
from focus.data.sql import SqlError
from focus.orchestration import Pipeline
from focus.performance import history, score
from focus.performance.registry import load_registry
from focus.pipeline_source import create_request
from tests.integration.test_pipeline_flow import progress, setup, worker
from tests.integration.test_pipeline_sql import _replica_roles
from tests.sql.test_pipeline_grants import principals  # noqa:F401


def test_evaluation_projection_fixture(tmp_path):
    ctx = setup(tmp_path, "projection-proof")
    progress(ctx, "source", "app", "stager", "signer")
    _exercise(worker(ctx, "evaluator").services)
    _retention_cases(worker(ctx, "evaluator").services, worker(ctx, "retention").services)


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_evaluation_storage_guards(_disposable, principals, tmp_path, monkeypatch):  # noqa:F811
    """X-TEST-18. A123 and A126 check the native errors and transaction boundary."""
    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "projection-proof", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for role in ("source", "app", "stager", "signer"):
        result = Pipeline(roles[role], request).run_role()
        assert result["status"] == "ok", result
    e, data, shift = _proposal(roles["evaluator"])
    store = principals["evaluator"]
    repo = History(store)
    now = e.knowledge_time_utc

    def no_writes():
        assert repo.current_evaluation(scope, e.series_key) is None
        with store.transaction() as cur:
            for table in ("Evaluation", "EvaluationHead", "TeamShiftPerformance", "JobOutcome"):
                cur.execute(
                    f"SELECT COUNT_BIG(*) FROM {store.resolve('focus.' + table)} WHERE ScopeKey=%s",
                    (scope,),
                )
                assert cur.fetchone() == (0,)
            cur.execute(
                f"SELECT COUNT_BIG(*) FROM {store.resolve('focus.EvaluationEvidence')} WHERE EvidenceSha=%s",
                (e.evidence_sha,),
            )
            assert cur.fetchone() == (0,)

    for row, expected in ((None, 51809), (replace(shift, jobs=()), 51812)):
        with pytest.raises(SqlError) as err:
            repo.append_evaluation(e, 0, data, 90, now, row)
        assert err.value.number == expected
        no_writes()
    # Separate Y12-08 guard: send the row but omit the job JSON parameter.
    from focus.data import history_store

    projection = history_store._projection
    with monkeypatch.context() as patch:
        patch.setattr(history_store, "_projection", lambda *args: (projection(*args)[0], None))
        with pytest.raises(SqlError) as err:
            repo.append_evaluation(e, 0, data, 90, now, shift)
        assert err.value.number == 51809
    no_writes()
    _exercise(roles["evaluator"])
    with store.transaction() as cur:
        cur.execute(
            f"SELECT Payload,ContentSha FROM {store.resolve('focus.Evaluation')} WHERE EvaluationId=%s",
            (e.evaluation_id,),
        )
        assert cur.fetchone() == (canonical_bytes(e), content_sha256(e))
    reader = replace(roles["evaluator"], settings=replace(roles["evaluator"].settings, role="web"))
    from focus.data.runtime_store import RuntimeRepositories

    reader = replace(reader, repositories=RuntimeRepositories(principals["reader"]))
    assert history.rows(reader, teams=(e.team,)) == history.rows(roles["evaluator"], teams=(e.team,))
    assert history.evidence(reader, e) is not None
    with pytest.raises(SqlError) as err:
        repo.append_evaluation(e, 0, data, 90, now, shift)
    assert err.value.number == 51801
    _retention_cases(roles["evaluator"], roles["retention"])


def _proposal(services):
    scope = services.settings.scope_key
    at = services.clock.now() + timedelta(hours=10)
    registry = load_registry(services, at)
    (plan,) = registry.finalized_executable
    goal = next(g for g in plan.goals if g.team == "PROD-A" and g.shift_id.endswith(":S1"))
    unit = goal.units[0]
    amount = Fraction(761, 7)
    job = JobOutcome(
        unit.job.native_id,
        unit.job.id,
        "done",
        amount,
        False,
        unit.job.line,
        unit.id,
        unit.phase.kind,
        unit.phase.ordinal,
        "planned",
        None,
        unit.tier,
    )
    day = date(2026, 10, 26)
    shift = TeamShift(
        day,
        1,
        goal.window.start,
        goal.window.end,
        "DEMO-BUILDING",
        "Super",
        "recorded",
        plan.plan_id,
        False,
        (job,),
        Fraction(1, 3),
        Fraction(8),
        {"minutes": amount, "flags": ("SPLIT",)},
    )
    data = {"shift": shift, "job_names": {job.soi: "Démonstration"}, "source_scope": scope}
    z = Fraction()
    evaluation = score.build_evaluation(
        scope_key=scope,
        series_key=history.series(services, goal.team, goal.shift_id),
        revision=1,
        supersedes=None,
        goal_id=goal.id,
        team=goal.team,
        shift_id=goal.shift_id,
        cutoff_utc=shift.window_end_utc,
        knowledge_time_utc=at,
        policy=services.policies.grading,
        goal_set_sha=content_sha256(goal),
        evidence_sha=content_sha256(data),
        components=Components(amount, amount, z, amount, amount, z, z, z, z, ()),
    )
    return evaluation, data, shift


def _exercise(svc):
    e, data, shift = _proposal(svc)
    day = shift.production_day
    first = history.append(svc, e, data, expected_version=0)
    assert first == (1, e, True)
    assert history.canonical(svc, e.team, e.shift_id) == e
    assert history.current_keys(svc, as_of=e.cutoff_utc) == ((e.team, e.shift_id),)
    assert history.current_keys(svc, as_of=e.cutoff_utc - timedelta(seconds=1)) == ()
    assert history.append(svc, e, data) == (1, e, False)
    assert history.evidence(svc, e)["job_names"] == data["job_names"]
    assert history.membership(svc, day, day, teams=(e.team,)) == ((e.team, "Super", "DEMO-BUILDING"),)
    assert history.rows(svc, day, day, teams=(e.team.lower(),)) == ()
    assert history.rows(svc, day, day, superintendent="Super ") == ()
    assert history.shift_count(svc, day, day, shift_number=1) == 1
    assert history.shift_count(svc, day, day, shift_number=2) == 0
    (item,) = history.jobs(svc, day, day, superintendent="Super", outcome="done")
    assert item.name == "Démonstration" and item.job.unit_id == shift.jobs[0].unit_id
    soi = item.job.soi
    from focus.data.performance_store import job_names

    store = svc.repositories.plans.store
    at = e.knowledge_time_utc
    job_names(store, e.scope_key, {soi: "new", soi.lower(): "alias"}, at + timedelta(hours=1))
    job_names(store, e.scope_key, {soi: "older"}, at)
    job_names(store, e.scope_key, {soi.lower(): "wrong"}, at + timedelta(hours=2))
    assert next(history.jobs(svc, day, day)).name == "new"
    assert tuple(history.jobs(svc, day, day, outcome="missed")) == ()
    (row,) = history.rows(svc, day, day, business_unit="DEMO-BUILDING")
    assert row.evaluation == e and row.shift.jobs == () and not row.details_expired
    assert row.shift.loss_by_cause["minutes"] == {"num": 761, "den": 7}
    assert row.evaluation.components.B == Fraction(761, 7)

    def freeze(member):
        agg = score.aggregate([member], svc.policies.grading)
        return history.freeze(svc, agg, score.aggregate_evidence([member]))

    original = freeze(e)
    assert original.appended and not freeze(e).appended
    new_data = {**data, "shift": replace(shift, superintendent="Replacement"), "correction": "review"}
    next_record = replace(e, evidence_sha=content_sha256(new_data))
    corrected = history.append(svc, next_record, new_data)
    assert corrected.version == 2 and corrected.evaluation.supersedes == e.evaluation_id
    assert history.rows(svc, day, day)[0].shift.superintendent == "Super"
    assert [r.is_current for r in history.revisions(svc, e.team)] == [True, False]
    assert freeze(corrected.evaluation).evaluation.supersedes == original.evaluation.evaluation_id
    assert history.shift_count(svc, day, day) == 1
    assert history.rebuild(svc, day, day)["jobs_inserted"] == 0
    assert history.rebuild(svc, day, day)["stale_skipped"] == 1

    # Y12-01. No original goal for this team, but a plan exists. Actual work
    # remains unplanned instead of being misclassified as work without a plan.
    actual = replace(shift.jobs[0], unit_id=None, outcome="unplanned", origin=None, priority_tier=None)
    # Text collation pads ASCII shop order IDs even with a binary collation.
    # Interleave two keys across lines to catch wrong group counts or labels.
    native = "X" * 39
    rows = tuple(
        replace(actual, soi=key, job_id=None, line_number=line)
        for line, key in ((1, native), (2, native + " "), (3, native))
    )
    empty = replace(shift, jobs=rows, superintendent=None)
    empty_data = {
        "shift": empty,
        "source_scope": svc.settings.scope_key,
        "job_names": {native: "É" * 500, native + " ": "alias"},
    }
    z = Fraction()
    amount = sum(job.minutes for job in rows)
    no_goal = score.build_evaluation(
        scope_key=e.scope_key,
        series_key=history.series(svc, "SPARE", e.shift_id),
        revision=1,
        supersedes=None,
        goal_id=None,
        team="SPARE",
        shift_id=e.shift_id,
        cutoff_utc=e.cutoff_utc,
        knowledge_time_utc=e.knowledge_time_utc,
        policy=svc.policies.grading,
        goal_set_sha=content_sha256(()),
        evidence_sha=content_sha256(empty_data),
        components=Components(z, z, z, z, z, amount, amount, z, z, ()),
    )
    assert history.append(svc, no_goal, empty_data).appended
    (spare,) = history.rows(svc, day, day, superintendent="UNASSIGNED")
    assert spare.team == "SPARE" and spare.shift.plan_of_record_id == shift.plan_of_record_id
    spare_jobs = tuple(history.jobs(svc, day, day, teams=("SPARE",)))
    assert [j.job.outcome for j in spare_jobs] == ["unplanned"] * 3
    assert [j.job.soi for j in spare_jobs] == [native, native, native + " "]
    assert [j.name for j in spare_jobs] == ["É" * 500, "É" * 500, None]


def _retention_cases(svc, retention):
    """P22-05 + Y12-07. Age rows on insert and exercise only the assigned retention role."""
    from datetime import UTC, datetime

    from focus.clock import FixedClock
    from focus.performance import details

    def seed(team, work, revision):
        jobs = (JobOutcome("A100", None, "no_plan", Fraction(8), False),) if work else ()
        start = datetime(2001, 1, 1, 9, tzinfo=UTC)
        end = start + timedelta(hours=8)
        at = end + timedelta(hours=revision)
        row = TeamShift(start.date(), 1, start, end, "DEMO", None, None, None, None, jobs)
        shift = "DEMO:2001-01-01:S1"
        scope = svc.settings.scope_key
        data = {"shift": row, "team": team, "scope": scope, "revision": revision}
        z = Fraction()
        evaluation = score.build_evaluation(
            scope_key=scope,
            series_key=history.series(svc, team, shift),
            revision=1,
            supersedes=None,
            goal_id=None,
            team=team,
            shift_id=shift,
            cutoff_utc=end,
            knowledge_time_utc=at,
            policy=svc.policies.grading,
            goal_set_sha=content_sha256(()),
            evidence_sha=content_sha256(data),
            components=Components(z, z, z, z, z, z, z, z, z, ()),
            coverage_reasons=("NO_OBLIGATION_PLAN",),
        )
        saved = history.append(replace(svc, clock=FixedClock(at)), evaluation, data)
        assert saved.appended and saved.version == revision
        return saved.evaluation

    prior = details.retention(retention, key="baseline")
    retain = [seed("VOID", True, 1), seed("VOID", False, 2), seed("LATE", False, 1)]
    remove = [seed("LATE", True, 2), seed("BOTH", True, 1), seed("BOTH", True, 2)]
    preview = details.retention(retention, key="preview")
    assert preview["eligible"] == prior["eligible"] + len(remove)
    assert preview["kept"]["without_job_outcomes"] == prior["kept"]["without_job_outcomes"] + len(
        retain
    )
    assert all(history.evidence(svc, e) for e in retain + remove)
    saved = details.retention(retention, apply=True, key="purge-proof")
    assert saved["deleted"] == preview["eligible"]
    assert saved == details.retention(retention, apply=True, key="purge-proof")
    assert all(history.evidence(svc, e) for e in retain)
    assert all(history.evidence(svc, e) is None for e in remove)
    assert all(history.revisions(svc, e.team, e.shift_id) for e in remove)
    assert history.shift_count(svc, date(2001, 1, 1), date(2001, 1, 1)) == 3
