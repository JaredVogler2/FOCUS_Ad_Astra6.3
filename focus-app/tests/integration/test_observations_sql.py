"""Run the same synthetic history against files and a role-restricted SQL Server."""

import os
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

import pytest

from focus.codec import content_sha256
from focus.contracts.events import (
    ActualIntervalFact,
    AttendanceEvidenceFact,
    DefectEvidenceFact,
    DisruptionClaim,
    ExcusalDecision,
    FeedReceipt,
    GoalAmendmentFact,
    HoldingEvidenceFact,
    LifecycleEvent,
    ObservationRun,
)
from focus.contracts.sequence import SequenceViolation
from focus.data.observation_store import ObservationHistory, Observations
from focus.data.registry import observation_feeds
from focus.data.runtime_store import Pipelines
from focus.data.sql import SqlError
from focus.ids import PersonKey, digest_id
from focus.orchestration import Pipeline
from focus.performance.registry import load_registry
from focus.pipeline_source import create_request
from tests.integration.test_pipeline_flow import progress, setup, worker
from tests.integration.test_pipeline_sql import _replica_roles
from tests.sql.test_pipeline_grants import principals  # noqa: F401


def test_published_observation_history_fixture(tmp_path):
    ctx = setup(tmp_path, "observation-contract")
    progress(ctx, "source", "app", "stager", "signer")
    _exercise(worker(ctx, "evaluator").services)


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_published_observation_history_sql(_disposable, principals, tmp_path):  # noqa: F811
    _, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "observation-contract", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for role in ("source", "app", "stager", "signer"):
        result = Pipeline(roles[role], request).run_role()
        assert result["status"] == "ok", result
    _exercise(roles["evaluator"])


def _exercise(services):
    scope = services.settings.scope_key
    store = services.repositories.plans.store
    repo = Observations(store)
    registry = load_registry(services, services.clock.now() + timedelta(hours=10))
    (plan,) = registry.finalized_executable
    goal = next(g for g in plan.goals if g.team == "PROD-A" and g.shift_id.endswith(":S1"))
    # The SQL producer can make all PROD-A work fit in S1. Use a distinct
    # whole phase from this publication for a synthetic producer addition.
    extra = next(
        u
        for g in plan.goals
        if g.id != goal.id
        for u in g.units
        if u.phase not in {row.phase for row in goal.units}
    )

    original = next(u for u in goal.units if u.job.native_id.endswith("FGI"))
    phase = original.phase
    predecessor = next(u.phase for u in goal.units if u.job.line == phase.job.line and u.phase != phase)
    from focus.data.command_lookup import work_refs

    refs = work_refs(services, plan.plan_id, (phase.job.id, predecessor.job.id), phase.id, "DEMO-A1-05")
    assert refs.phase == phase and refs.jobs[phase.job.id] == (phase.job, goal.team)
    assert refs.person.native_id == "DEMO-A1-05"
    person = PersonKey("history-tester", "fixture-demo")
    at = goal.window.start + timedelta(minutes=15, microseconds=345678)
    before = at - timedelta(microseconds=1)
    after = at + timedelta(minutes=1)
    evidence = content_sha256("observation-test")
    event = LifecycleEvent(
        digest_id("EVT", (scope, "lifecycle_events:start#1")),
        "lifecycle_events",
        "SOURCE",
        "STARTED",
        phase,
        person,
        at,
        at,
        at,
        at,
        1,
        "1",
        True,
        None,
        (),
        source_key="start",
        verified_by="source",
        job=phase.job,
    )
    report = replace(
        event,
        id=digest_id("EVT", (scope, "reported_observations:report#1")),
        source_key="report",
        feed="reported_observations",
        origin="REPORTED",
        kind="REPORTED_BLOCKER",
        verified=False,
        verified_by=None,
    )
    interval = ActualIntervalFact(
        digest_id("AIV", (scope, "clock", "1")),
        "clock",
        at,
        at,
        "1",
        phase,
        person,
        before - timedelta(minutes=4),
        before,
        False,
        evidence,
    )
    defect = DefectEvidenceFact(
        digest_id("DEF", (scope, "tag")),
        "tag",
        at,
        at,
        phase.job,
        predecessor.job.native_id,
        "NC",
        "PROD-B",
        evidence,
    )
    attendance = AttendanceEvidenceFact(
        digest_id("EVT", (scope, "attendance_evidence:attendance#")),
        "attendance",
        at,
        at,
        person,
        goal.shift_id,
        False,
        "lost capacity",
        at,
        evidence,
    )
    holding = HoldingEvidenceFact(
        digest_id("EVT", (scope, "holding_evidence:qual#")),
        "qual",
        at,
        at,
        person,
        "QA",
        "REVOKED",
        before,
        evidence,
    )
    violation = SequenceViolation(
        digest_id("SQV", (scope, phase.id, "START", event.id)),
        phase,
        at,
        "START",
        "EVENT",
        event.id,
        True,
        "STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR",
        plan.snapshot_id,
        at,
        (predecessor,),
    )
    for first in (event, report, interval, defect, attendance, holding, violation):
        assert repo.append(scope, (first,)) == (1, 1, 0, ())
        later_fact = replace(
            first, **({"detected_at": after} if first == violation else {"ingested_at": after})
        )
        assert repo.append(scope, (later_fact,)) == (1, 0, 1, ())
    assert repo.history(scope, before) == repo.history(scope + " ", after) == ObservationHistory()
    assert repo.reports(scope, at) == (report,)
    assert repo.history(scope, at, after=before, areas=("attendance",)) == ObservationHistory(
        attendance=(attendance,)
    )
    assert repo.history(scope, at, after=before, areas=("holdings", "intervals")) == ObservationHistory(
        holdings=(holding,), intervals=(interval,)
    )
    assert repo.history(scope, after, after=at) == ObservationHistory()
    with pytest.raises(SqlError, match="INVALID_OBSERVATION_AREA"):
        repo.history(scope, at, areas=("bogus",))
    assert len(repo.lifecycle_events(scope, at)) == 2
    assert repo.history(scope, at) == ObservationHistory(
        events=tuple(sorted((event, report), key=lambda e: e.id)),
        intervals=(interval,),
        defects=(defect,),
        attendance=(attendance,),
        holdings=(holding,),
        violations=(violation,),
    )
    for changed in (
        replace(event, verified=False),
        replace(interval, is_voided=True),
        replace(holding, event="REINSTATED"),
        replace(defect, origin_team="OTHER"),
        replace(violation, classification="DIRECTED", is_discretionary=False),
    ):
        ((identity, old, new),) = repo.append(scope, (changed,)).conflicts
        assert changed.id == identity and old != new
    assert repo.history(scope, after).violations == (violation,)
    with pytest.raises(SqlError, match="ARTIFACT_LINEAGE_MISMATCH"):
        repo.append(scope, (replace(violation, graph_snapshot_id=digest_id("SNP", "absent")),))
    with pytest.raises(SqlError, match="VIOLATION_ID_MISMATCH"):
        repo.append(scope + " ", (violation,))

    addition = _amendment(scope, goal, extra, at, "add")
    assert not repo.append(scope, (addition,), goal=goal, expected_version=0).duplicates
    assert repo.append(scope, (addition,), goal=goal, expected_version=0).duplicates == 1
    with pytest.raises(SqlError, match="VERSION_CONFLICT"):
        repo.append(
            scope,
            (_amendment(scope, goal, extra, at, "other"),),
            goal=goal,
            expected_version=0,
        )
    empty = registry.goal_of_record("DEMO-SPARE", goal.shift_id)
    assert empty and not empty.units
    spare = _amendment(scope, empty, extra, at, "empty-goal")
    assert repo.append(scope, (spare,), goal=empty, expected_version=0).inserted == 1
    assert registry.goal_of_record(goal.team, goal.shift_id) == goal
    assert load_registry(services, after).goal_of_record(goal.team, goal.shift_id) == goal
    units = (original.id, addition.unit.id)
    claim = DisruptionClaim(
        digest_id("CLM", (scope, "part", "")),
        goal.id,
        units,
        "LATE_PART",
        "SUBMITTED",
        "MANUAL",
        None,
        goal.team,
        None,
        "reporter",
        at,
        evidence=(evidence,),
        source_key="part",
        goal_team=goal.team,
        observed_at=at,
        ingested_at=at,
    )
    assert repo.append(scope, (claim,)).inserted == 1
    assert repo.review_queue(scope) == repo.review_queue(scope, at) == (claim,)
    decision = ExcusalDecision(
        digest_id("DEC", (scope, "review", "")),
        goal.id,
        (claim.id,),
        units,
        "APPROVED",
        "STANDARD",
        "reviewer",
        "excusal_decider",
        after,
        None,
        reason="Evidence verified",
        unit_claims=tuple((u, claim.id) for u in units),
        source_key="review",
        observed_at=after,
        ingested_at=after,
    )
    with pytest.raises(SqlError, match="SELF_REVIEW"):
        repo.append(scope, (replace(decision, authority=claim.reported_by),), expected_version=0)
    assert repo.append(scope, (decision,), expected_version=0).inserted == 1
    for row, changed in (
        (claim, replace(claim, notes="changed")),
        (decision, replace(decision, reason="changed")),
        (addition, replace(addition, reason="changed")),
    ):
        assert repo.append(scope, (row,)).duplicates == 1
        assert repo.append(scope, (changed,)).conflicts[0][0] == row.id
    assert repo.review_queue(scope) == () and repo.review_queue(scope, at) == (claim,)
    final = repo.history(scope, after)
    assert final.claims == (claim,) and final.decisions == (decision,)
    assert set(final.amendments) == {addition, spare}
    assert repo.review_page(scope, at) == ((claim,), 1)
    assert repo.review_page(scope, after) == repo.review_page(scope) == ((), 0)
    second = replace(
        report,
        id=digest_id("EVT", (scope, "reported_observations:second#1")),
        source_key="second",
        ingested_at=after,
    )
    assert repo.append(scope, (second,)).inserted == 1
    assert repo.reports_page(scope, at, limit=1) == ((report,), 1)
    assert repo.reports_page(scope, after, limit=1) == ((second,), 2)
    assert repo.reports_page(scope + " ", after) == ((), 0)
    pending = tuple(
        replace(
            claim,
            id=digest_id("CLM", (scope, k, "")),
            source_key=k,
            reported_at=after,
            observed_at=after,
            ingested_at=after,
        )
        for k in ("new", "another")
    )
    assert repo.append(scope, pending).inserted == 2
    first = min(pending, key=lambda c: c.id)
    assert repo.review_page(scope, after, limit=1) == repo.review_page(scope, limit=1) == ((first,), 2)
    assert repo.review_page(scope + " ", limit=1) == ((), 0)
    with pytest.raises(SqlError, match="INVALID_LIMIT"):
        repo.reports_page(scope, after, limit=501)
    assert repo.head(scope) is None
    receipts = tuple(
        FeedReceipt(f.name, "ROWS", True, 1, 1, 0, 0, after, evidence) for f in observation_feeds()
    )
    receipt = ObservationRun(scope, after, "FIXTURE", receipts, (), plan.snapshot_id)
    with pytest.raises(SqlError, match="HEAD_MOVED"):
        repo.record_observation_run(receipt, 1, after)
    events = Pipelines(store)
    assert not any(e.topic == "observations.collected" for e in events.outbox(scope))
    assert repo.record_observation_run(receipt, 0, after) == (False, 1)
    assert repo.record_observation_run(receipt, 0, after) == (True, 1)
    assert repo.head(scope) == (1, receipt)
    assert repo.coverage(scope) == {f.feed: True for f in receipts}
    assert repo.coverage(scope + " ") == {}
    assert len([e for e in events.outbox(scope) if e.topic == "observations.collected"]) == 1


def _amendment(scope, goal, source, at, key):
    minutes = Fraction(45, 7)
    unit = replace(
        source,
        id=digest_id("UNIT", (goal.id, source.phase.id, "AMENDMENT")),
        tier="PLAN",
        tier_reason="AMENDMENT",
        standard_person_minutes=minutes,
        segment=None,
    )
    return GoalAmendmentFact(
        digest_id("AMD", (scope, key)),
        key,
        at,
        at,
        goal.team,
        goal.shift_id,
        unit.phase,
        minutes,
        "STANDARD",
        content_sha256(key),
        "approver",
        at,
        "Emergency addition",
        goal.id,
        "FEED",
        unit,
    )


def _producer_collection(services, reader=None):
    from datetime import datetime

    from focus.clock import FixedClock
    from focus.performance.collection import collect_observations

    at = datetime.fromisoformat("2026-10-26T20:00:00Z")
    evaluator = replace(services, clock=FixedClock(at))
    receipt = collect_observations(evaluator, at, reader=reader)
    repo = Observations(evaluator.repositories.plans.store)
    assert repo.head(receipt.scope) == (1, receipt)
    assert collect_observations(evaluator, at) == receipt
    history = repo.history(receipt.scope, at)
    assert len(receipt.receipts) == 8
    assert all(
        f.complete and f.status == "ROWS" and f.covered_through_utc == at for f in receipt.receipts
    ), receipt.receipts
    assert receipt.graph_snapshot_id
    return receipt, history


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_eight_landing_feeds_match_fixture_collection(_disposable, principals, tmp_path):  # noqa: F811
    from types import SimpleNamespace

    from focus.codec import canonical_bytes

    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "observation-cut", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for role in ("source", "app", "stager", "signer"):
        result = Pipeline(roles[role], request).run_role()
        assert result["status"] == "ok", result
    evaluator = principals["evaluator"]
    factory = evaluator.factory
    snapshots = []

    def reader():
        connection = factory.connect_reader()
        try:
            with connection.cursor() as cur:
                cur.execute(f"EXECUTE AS USER = '{evaluator.user}'")
                cur.execute("SELECT IS_ROLEMEMBER('focus_evaluator'), USER_NAME()")
                assert cur.fetchone() == (1, evaluator.user)
                snapshots.append("focus_evaluator")
        except BaseException:
            connection.close()
            raise
        return connection

    evaluator.factory = SimpleNamespace(
        settings=factory.settings, connect=factory.connect, connect_reader=reader
    )
    actual, sql_history = _producer_collection(roles["evaluator"])
    assert snapshots == ["focus_evaluator"]
    assert actual.scope == scope
    # The file-host default cut is S1 start. Match the SQL pre-shift cut
    # explicitly so that both schedulers freeze the same work for S1.
    source, _ = setup(tmp_path / "fixture", "observation-cut")
    ctx = (
        source,
        create_request(
            source, "observation-cut", cutoff=request.cutoff, max_moves=0, solver_enabled=False
        ),
    )
    progress(ctx, "source", "app", "stager", "signer")
    # Hold the *same* signed plan fixed while swapping readers, so differences
    # in independent schedules cannot conceal changes in ingestion or attribution.
    from shutil import copytree

    from focus.performance.actuals import SqlObservationReader
    from focus.runtime import build_services

    base = worker(ctx, "evaluator").services
    target = tmp_path / "same-plan"
    copytree(base.settings.runtime_dir, target)
    other = build_services(replace(base.settings, runtime_dir=target), clock=base.clock)
    expected, fixture_history = _producer_collection(base)
    replicated, replicated_history = _producer_collection(other, SqlObservationReader(evaluator))
    assert snapshots == ["focus_evaluator", "focus_evaluator"]
    assert replicated == expected and replicated_history == fixture_history

    # The B2 amendment duplicates work already present in both signed plans.
    def includes_b2(services):
        registry = load_registry(services, actual.as_of)
        g = registry.goal_of_record("PROD-A", "DEMO:2026-10-26:S1")
        return any(
            u.phase.kind == "WORK" and u.phase.ordinal == 0 and u.job.native_id == "DEMO-1302-B2"
            for u in g.units
        )

    sql_b2, fixture_b2 = includes_b2(roles["evaluator"]), includes_b2(base)

    def summary(receipt):
        return {
            r.feed: [r.status, r.rows_seen, r.admitted, r.duplicates, r.quarantined]
            for r in receipt.receipts
        }

    def sizes(history):
        return {k: len(getattr(history, k)) for k in ObservationHistory.__dataclass_fields__}

    print(
        "S21SQL",
        canonical_bytes(
            {
                "same_plan_exact_match": replicated == expected
                and replicated_history == fixture_history,
                "planning_cut_utc": request.cutoff,
                "observation_cut_utc": actual.as_of,
                "b2_in_published_s1": {"sql": sql_b2, "fixture": fixture_b2},
                "sql": summary(actual),
                "fixture": summary(expected),
                "sql_history": sizes(sql_history),
                "fixture_history": sizes(fixture_history),
                "sql_quarantine": [q.code for q in actual.quarantine],
                "fixture_quarantine": [q.code for q in expected.quarantine],
                "verified_reader": snapshots[0],
            }
        ).decode(),
        flush=True,
    )
    from focus.performance import history
    from focus.performance.evaluation import evaluate_cut

    def scores(service, receipt):
        svc = replace(service, clock=FixedClock(receipt.as_of))
        saved, unassigned = evaluate_cut(svc, receipt.as_of, run=receipt)
        assert saved and all(row.appended and row.version == 1 for row in saved)
        repeat, unknown = evaluate_cut(svc, receipt.as_of)
        assert not any(s.appended for s in repeat)
        assert [r.evaluation for r in repeat] == [r.evaluation for r in saved]
        assert unknown == unassigned
        rows = list(history.rows(svc))
        assert len(rows) == len(saved)
        jobs = tuple(history.jobs(svc, None, None))
        assert jobs
        return {
            r.team: (
                r.evaluation.components,
                r.evaluation.score,
                r.evaluation.status,
                r.evaluation.status_reasons,
                sorted(
                    canonical_bytes(replace(j.job, unit_id=None, job_id=None))
                    for j in jobs
                    if j.team == r.team
                ),
            )
            for r in rows
        }

    from focus.clock import FixedClock

    file_scores = scores(base, expected)
    assert file_scores == scores(other, replicated)
    sql_scores = scores(roles["evaluator"], actual)
    assert sql_scores == file_scores

    # Recognition is a separate atomic write after the verified grade. Compare
    # actual SQL and file results without conflating environment-specific ids.
    from focus.analytics.recognition_worker import reconcile
    from focus.data.recognition_store import RecognitionStore

    def recognition(service, receipt):
        svc = replace(service, clock=FixedClock(receipt.as_of))
        first = reconcile(svc, receipt.as_of)
        assert first["events_appended"] > 0
        store = RecognitionStore(svc.repositories.plans.store, role=svc.settings.role)
        result = store.snapshot(receipt.scope)
        repeated = reconcile(svc, receipt.as_of)
        assert repeated["events_appended"] == repeated["badges_appended"] == 0
        assert result == store.snapshot(receipt.scope)
        return {
            "events": sorted(
                (x.team, x.event_type, x.value, len(x.earning_unit_ids)) for x in result.events
            ),
            "xp": result.xp,
            "badges": sorted((b.team, b.badge, b.period) for b in result.badges),
        }

    recorded = recognition(base, expected)
    assert recognition(other, replicated) == recorded
    assert recognition(roles["evaluator"], actual) == recorded
    print("S23SQL", canonical_bytes(recorded).decode(), flush=True)
    print(
        "S22SQL",
        canonical_bytes(
            {
                t: {"status": v[2], "score": v[1], "components": v[0], "jobs": len(v[-1])}
                for t, v in sql_scores.items()
            }
        ).decode(),
        flush=True,
    )

    assert sql_b2 and fixture_b2
    assert actual.receipts == expected.receipts
    assert actual.quarantine == expected.quarantine
    assert sizes(sql_history) == sizes(fixture_history)
    assert sorted(q.code for q in actual.quarantine) == ["ALREADY_IN_GOAL", "REPORTED_NOT_VERIFIED"]
    assert any(
        (q.feed, q.source_key, q.code) == ("goal_amendments", "B2-EXTRA", "ALREADY_IN_GOAL")
        for q in actual.quarantine
    )


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_observation_storage_guards(_disposable, principals, tmp_path):  # noqa: F811
    """X-TEST-18. Exercise the native engine guards under the evaluator role."""
    from base64 import b64decode, b64encode
    from hashlib import sha256
    from types import SimpleNamespace

    from focus.codec import canonical_bytes, strict_loads
    from focus.data.observation_store import _event_row
    from focus.data.sql_observations import _sql_record

    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "observation-guards", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for role in ("source", "app", "stager", "signer"):
        result = Pipeline(roles[role], request).run_role()
        assert result["status"] == "ok", result
    evaluator = roles["evaluator"]
    store = principals["evaluator"]
    repo = Observations(store)
    registry = load_registry(evaluator, evaluator.clock.now() + timedelta(hours=10))
    (plan,) = registry.finalized_executable
    goal = next(g for g in plan.goals if g.team == "PROD-A" and g.shift_id.endswith(":S1"))
    first, second = goal.units[:2]
    other = next(
        u
        for g in plan.goals
        if g.id != goal.id
        for u in g.units
        if u.phase not in {row.phase for row in goal.units}
    )
    at = goal.window.start + timedelta(minutes=10)
    proof = content_sha256("évidence")
    event = LifecycleEvent(
        digest_id("EVT", (scope, "lifecycle_events:guard#1")),
        "lifecycle_events",
        "SOURCE",
        "STARTED",
        first.phase,
        None,
        at,
        at,
        at,
        at,
        1,
        "1",
        True,
        None,
        (),
        source_key="guard",
        verified_by="producer",
        detail="Démarré — début",
        job=first.job,
    )

    def claim(key, unit, cause="LATE_PART"):
        return DisruptionClaim(
            digest_id("CLM", (scope, key, "")),
            goal.id,
            (unit.id,),
            cause,
            "SUBMITTED",
            "MANUAL",
            None,
            goal.team,
            "Référence validée",
            "reporter",
            at,
            evidence=(proof,),
            source_key=key,
            goal_team=goal.team,
            observed_at=at,
            ingested_at=at,
        )

    def decision(key, subject, unit, **changes):
        record = ExcusalDecision(
            digest_id("DEC", (scope, key, "")),
            goal.id,
            (subject.id,),
            (unit.id,),
            "APPROVED",
            "STANDARD",
            "reviewer",
            "excusal_decider",
            at,
            None,
            reason="Éléments examinés",
            unit_claims=((unit.id, subject.id),),
            source_key=key,
            observed_at=at,
            ingested_at=at,
        )
        return replace(record, **changes)

    def expected_bytes(fact):
        body = strict_loads(canonical_bytes(fact))
        del body["ingested_at"]
        return canonical_bytes(body)

    def refused(code, fact, *, corrupt=False):
        # Bypass the domain checks so an application error cannot satisfy a
        # database acceptance case. Use the same procedure argument builder.
        raw = expected_bytes(fact)
        supplied = raw.decode().encode("utf-16le") if corrupt else raw
        payload = SimpleNamespace(raw=supplied, content_sha=sha256(raw).hexdigest())
        origins = {u.id: "ORIGINAL" for u in (*goal.units, other)}
        with pytest.raises(SqlError) as err, store.transaction() as cur:
            _sql_record(store, cur, scope, fact, goal, origins, payload)
        assert err.value.number == code

    late = claim("late", first)
    shortage = claim("shortage", second, "CAPACITY_SHORTAGE")
    churn = claim("churn", second, "PLAN_CHURN")
    overrun = claim("overrun", second, "DURATION_OVERRUN")
    approve = decision("approve", late, first)
    backup = decision("backup", shortage, second)
    addition = _amendment(scope, goal, other, at, "addition")

    # A122. UTF-16 of the identical JSON fails against the UTF-8 hash.
    row = _event_row(scope, "lifecycle_events:guard#1", event)
    assert b64decode(row["payload_b64"], validate=True) == expected_bytes(event)
    row["payload_b64"] = b64encode(expected_bytes(event).decode().encode("utf-16le")).decode()
    with pytest.raises(SqlError) as err:
        repo._append_event_rows(scope, [row])
    assert err.value.number == 51505
    refused(51514, late, corrupt=True)
    refused(51519, approve, corrupt=True)
    refused(51536, addition, corrupt=True)
    assert repo.history(scope, at) == ObservationHistory()
    assert repo.append(scope, (event,)).inserted == 1
    assert repo.append(scope, (addition,)).inserted == 1

    # A121. Both ordinary and non-excusable claims are on the signed goal.
    refused(51512, claim("foreign", other))
    assert repo.append(scope, (late, shortage, churn, overrun)).inserted == 4
    assert {c.id for c in repo.review_queue(scope)} == {late.id, shortage.id, churn.id, overrun.id}
    refused(51522, replace(approve, authority=late.reported_by))
    refused(51526, decision("wrong-unit", late, second))
    refused(51524, decision("wrong-track", churn, second))
    refused(51527, decision("missing-flag", overrun, second))
    assert repo.history(scope, at, areas=("decisions",)).decisions == ()

    # A125. Distinct originals on the same goal, one effective appeal per decision.
    assert repo.append(scope, (approve, backup)).inserted == 2
    assert {c.id for c in repo.review_queue(scope)} == {churn.id, overrun.id}
    appeal = decision("appeal", late, first, supersedes=approve.id)
    assert repo.append(scope, (appeal,)).inserted == 1
    refused(51529, decision("second-appeal", late, first, supersedes=approve.id))
    assert set(repo.history(scope, at, areas=("decisions",)).decisions) == {approve, backup, appeal}

    with store.transaction() as cur:
        for table, key, fact in (
            ("Event", "EventId", event),
            ("DisruptionClaim", "ClaimId", late),
            ("ExcusalDecision", "DecisionId", approve),
            ("GoalAmendment", "AmendmentId", addition),
        ):
            cur.execute(
                f"SELECT Payload,ContentSha FROM {store.resolve('focus.' + table)} WHERE {key}=%s AND ScopeKey=%s",
                (fact.id, scope),
            )
            stored, declared = cur.fetchone()
            assert stored == expected_bytes(fact)
            assert sha256(stored).hexdigest() == declared

    # A124. A partial collection cannot commit a receipt or move the head.
    receipts = tuple(
        FeedReceipt(f.name, "ROWS", True, 1, 1, 0, 0, at + timedelta(minutes=1), proof)
        for f in observation_feeds()
    )
    run = ObservationRun(scope, at, "FIXTURE", receipts, (), plan.snapshot_id)
    with pytest.raises(SqlError) as err:
        repo.record_observation_run(replace(run, receipts=receipts[:-1]), 0, at)
    assert err.value.number == 51504
    assert repo.read_run(scope, run.id) is None and repo.head(scope) is None
    assert repo.record_observation_run(run, 0, at) == (False, 1)
    assert repo.record_observation_run(run, 0, at) == (True, 1)
    prior = replace(run, as_of=at - timedelta(minutes=1))
    with pytest.raises(SqlError) as err:
        repo.record_observation_run(prior, 1, at)
    assert err.value.number == 51503
    assert repo.read_run(scope, prior.id) is None and repo.head(scope) == (1, run)
    with store.transaction() as cur:
        cur.execute(
            f"SELECT COUNT_BIG(*),SUM(CASE WHEN CoveredThroughUtc=AsOfUtc THEN 1 ELSE 0 END) FROM {store.resolve('focus.vObservationCoverage')} "
            "WHERE ScopeKey=%s AND ObservationRunId=%s",
            (scope, run.id),
        )
        assert cur.fetchone() == (8, 8)
