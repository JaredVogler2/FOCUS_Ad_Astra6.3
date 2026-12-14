"""Use the real worker queue, signed history and scoped observations in one disposable site."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus import workers
from focus.clock import FixedClock
from focus.codec import strict_loads
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.performance import commands
from focus.performance.context import plan_inputs, registry_with_history
from focus.performance.lifecycle import credit_completions, unit_facts
from focus.web.api import _view
from focus.web.security import DEMO_PERSONAS, _header_identity
from tests.integration.test_api_commands import _as, _manual_review, manual_published, manual_web
from tests.integration.test_pipeline_flow import progress, setup

__all__ = ("manual_published", "manual_web")


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    ctx = setup(tmp_path_factory.mktemp("observations"))
    progress(ctx, "source", "app", "stager", "signer")
    svc = ctx[0]
    return replace(svc, settings=replace(svc.settings, role="evaluator"))


@pytest.fixture
def site(published, tmp_path):
    # Copy the signed fixture. Each test starts with no appended evidence.
    from shutil import copytree

    from focus.runtime import build_services

    copytree(published.settings.runtime_dir, tmp_path, dirs_exist_ok=True)
    svc = build_services(replace(published.settings, runtime_dir=tmp_path), clock=published.clock)
    svc.repositories.worker_runs.clock = svc.clock
    return _with_goal(svc)


def _with_goal(svc):
    registry, _ = registry_with_history(svc, svc.clock.now())
    goal = next(
        g for g in registry.goals.values() if g.team == "PROD-A" and g.window.contains(svc.clock.now())
    )
    return svc, goal


def _run(svc, command, persona, body, *, error=None):
    app = replace(svc, settings=replace(svc.settings, role="app"))
    queued, replay = command(app, DEMO_PERSONAS[persona], body)
    assert not replay and queued.status == "queued"
    final = workers.run_once(svc, "evaluator")
    assert final.run_id == queued.run_id and final.error_code == error
    assert final.status == ("failed" if error else "completed")
    again, replay = command(app, DEMO_PERSONAS[persona], body)
    assert replay and again == final
    return strict_loads(final.result_receipt)


def _report(svc, unit, key, **kwargs):
    return {
        "job_id": unit.job.id,
        "phase_id": unit.phase.id,
        "kind": "COMPLETED",
        "effective_at": svc.clock.now().isoformat(),
        "notes": "Checked on the floor.",
        "idempotency_key": key,
        **kwargs,
    }


def _claim(goal, key, **kwargs):
    return {
        "goal_id": goal.id,
        "unit_ids": [goal.units[0].id],
        "cause": "DURATION_OVERRUN",
        "notes": "The fit required an extra inspection.",
        "evidence_ids": [],
        "idempotency_key": key,
        **kwargs,
    }


def _decision(goal, claim, key, **kwargs):
    return {
        "claim_ids": [claim],
        "unit_ids": [goal.units[0].id],
        "decision": "APPROVED",
        "expected_version": 0,
        "notes": "Independent review supports an exception.",
        "idempotency_key": key,
        **kwargs,
    }


def _predecessors(svc, goal):
    _, snap = plan_inputs(svc, goal.plan_id)
    target = goal.units[0].job
    jobs = list(snap.census.by_id.values())
    same = next(
        j.key.id for j in jobs if j.key != target and j.key.line == target.line and j.team == goal.team
    )
    other = next(j.key.id for j in jobs if j.key.line != target.line)
    return same, other


def test_reported_completion_is_a_claim_never_credit(site):
    svc, goal = site
    report = _report(svc, goal.units[0], "complete-1")
    receipt = _run(svc, commands.report_observation, "mechanic-a05", report)
    registry, history = registry_with_history(svc, svc.clock.now())
    (event,) = history.events
    assert receipt["event_id"] == event.id and not receipt["verified"]
    assert event.kind == "REPORTED_COMPLETION" and event.origin == "REPORTED" and not event.verified
    assert event.person.native_id == "DEMO-A1-05" and event.work == goal.units[0].phase
    credits = credit_completions(registry, history.events, as_of=svc.clock.now())
    assert all(f.status == "PENDING" for f in unit_facts(registry, goal, credits))
    assert not history.claims and not history.decisions and registry.goals[goal.id] == goal
    _run(
        svc,
        commands.report_observation,
        "lead-prod-b",
        {**report, "idempotency_key": "off-team"},
        error="JOB_NOT_FOUND",
    )


def test_mechanic_blockers_need_same_aircraft_and_route_to_correct_owners(site):
    svc, goal = site
    same, other = _predecessors(svc, goal)
    blocked = _report(svc, goal.units[0], "predecessor", kind="BLOCKED", reason="PREDECESSOR")
    app = replace(svc, settings=replace(svc.settings, role="app"))
    for invalid in ({}, {"predecessor_job_id": "typo"}, {"predecessor_soi": "number-only"}):
        with pytest.raises(workers.WorkerError, match="PREDECESSOR_REQUIRED"):
            commands.report_observation(app, DEMO_PERSONAS["mechanic-a05"], blocked | invalid)
    _run(
        svc,
        commands.report_observation,
        "mechanic-a05",
        {**blocked, "predecessor_job_id": other},
        error="PREDECESSOR_NOT_ON_AIRCRAFT",
    )
    _run(
        svc,
        commands.report_observation,
        "mechanic-a05",
        {**blocked, "idempotency_key": "self-pre", "predecessor_job_id": goal.units[0].job.id},
        error="PREDECESSOR_NOT_ON_AIRCRAFT",
    )
    _run(
        svc,
        commands.report_observation,
        "mechanic-a05",
        {**blocked, "idempotency_key": "same-pre", "predecessor_job_id": same},
    )
    routes = {
        "MISSING_TOOL": ["LSCC"],
        "MISSING_PART": ["LSCC", "supply_chain"],
        "MISSING_KIT": ["LSCC", "supply_chain"],
        "LATE_PART": ["LSCC", "supply_chain"],
        "QA": ["QA"],
        "LIAISON": ["liaison_engineering"],
    }
    for label, owners in routes.items():
        ticket = {
            **blocked,
            "reason": label,
            "item_ref": "TOOL-023",
            "idempotency_key": "request-" + label,
        }
        receipt = _run(svc, commands.report_observation, "mechanic-a05", ticket)
        assert receipt["routes"] == owners
    queue = commands.review_queue(svc, svc.settings.scope_key)
    assert queue["counts"] == {"claims": 0, "blockers": 7} and not queue["truncated"]
    assert not commands.review_queue(
        svc, svc.settings.scope_key, svc.clock.now() - timedelta(seconds=1)
    )["blockers"]
    assert len(commands.review_queue(svc, svc.settings.scope_key, limit=2)["blockers"]) == 2
    indexed = {b["reason"]: b for b in queue["blockers"]}
    assert indexed["PREDECESSOR"]["routes"] == ["ME", "IE"]
    assert indexed["PREDECESSOR"]["predecessor_job_id"] == same
    assert all("notes" not in b and "nominally_excusable" not in b for b in queue["blockers"])
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        commands.review_queue(svc, "other")
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        commands.review_queue(app, svc.settings.scope_key)


def test_automatic_relief_blocks_manual_queue_and_previously_queued_decisions(site):
    svc, goal = site
    claim = _run(svc, commands.submit_claim, "lead-prod-a", _claim(goal, "report-time"))["claim_id"]
    late_part = _claim(goal, "report-parts", cause="LATE_PART", evidence_ids=["a" * 64])
    parts = _run(svc, commands.submit_claim, "lead-prod-a", late_part)["claim_id"]
    queue = commands.review_queue(svc, svc.settings.scope_key)
    assert queue["claims"] == [] and queue["counts"]["claims"] == 0
    body = _decision(goal, claim, "legacy-decision")
    app = replace(svc, settings=replace(svc.settings, role="app"))
    with pytest.raises(workers.WorkerError, match="MANUAL_REVIEW_DISABLED"):
        commands.decide_excusal(app, DEMO_PERSONAS["excusal"], body)
    queued, replay = commands.decide_excusal(_manual_review(app), DEMO_PERSONAS["excusal"], body)
    assert not replay
    failed = workers.run_once(svc, "evaluator")
    assert failed.run_id == queued.run_id and failed.error_code == "MANUAL_REVIEW_DISABLED"
    _, evidence = registry_with_history(svc, svc.clock.now())
    assert {c.id for c in evidence.claims} == {claim, parts} and not evidence.decisions


@pytest.fixture
def manual_site(manual_web):
    return _with_goal(_as(manual_web, "evaluator"))


def test_authorized_submission_conflicts_review_and_appeal(manual_site):
    svc, goal = manual_site
    body = _claim(goal, "submit-claim")
    claim = _run(svc, commands.submit_claim, "lead-prod-a", body)["claim_id"]
    app = replace(svc, settings=replace(svc.settings, role="app"))
    with pytest.raises(workers.WorkerError, match="IDEMPOTENCY_CONFLICT"):
        commands.submit_claim(app, DEMO_PERSONAS["lead-prod-a"], {**body, "notes": "Changed content."})
    with pytest.raises(workers.WorkerError, match="IDEMPOTENCY_CONFLICT"):
        commands.submit_claim(app, DEMO_PERSONAS["manager"], body)
    with pytest.raises(workers.WorkerError, match="FORBIDDEN"):
        commands.submit_claim(app, DEMO_PERSONAS["mechanic-a05"], body)
    _run(svc, commands.submit_claim, "lead-prod-b", _claim(goal, "other-team"), error="GOAL_NOT_FOUND")
    pending = commands.review_queue(svc, svc.settings.scope_key)["claims"]
    assert (
        len(pending) == 1 and not pending[0]["nominally_excusable"] and pending[0]["claim_id"] == claim
    )
    decision = _decision(goal, claim, "approve-1")
    with pytest.raises(workers.WorkerError, match="FORBIDDEN"):
        commands.decide_excusal(app, DEMO_PERSONAS["manager"], decision)
    with pytest.raises(workers.WorkerError, match="INVALID_BODY"):
        commands.decide_excusal(
            app, DEMO_PERSONAS["excusal"], {**decision, "authority_role": "excusal_decider"}
        )
    approved = _run(svc, commands.decide_excusal, "excusal", decision)
    assert approved["is_exception"] and not commands.review_queue(svc, svc.settings.scope_key)["claims"]
    _run(
        svc,
        commands.decide_excusal,
        "excusal",
        _decision(goal, claim, "stale-approval"),
        error="STALE_VERSION",
    )
    appeal = _decision(
        goal,
        claim,
        "appeal-01",
        supersedes=approved["decision_id"],
        decision="PENDING",
        unit_ids=[],
        expected_version=1,
    )
    _run(svc, commands.decide_excusal, "excusal", appeal)
    assert commands.review_queue(svc, svc.settings.scope_key)["claims"] == pending
    registry, history = registry_with_history(svc, svc.clock.now())
    assert len(history.claims) == 1 and len(history.decisions) == 2 and registry.goals[goal.id] == goal
    assert history.claims[0].reported_by == "demo:lead-prod-a"
    assert all(
        d.authority == "demo:excusal" and d.authority_role == "excusal_decider"
        for d in history.decisions
    )


def test_no_self_review_and_no_cross_aircraft_predecessor_claim(manual_site):
    svc, goal = manual_site
    same, other = _predecessors(svc, goal)
    _run(
        svc,
        commands.submit_claim,
        "manager",
        _claim(goal, "wrong-pre", cause="SAME_TEAM_PREDECESSOR", predecessor_job_id=other),
        error="PREDECESSOR_NOT_ON_AIRCRAFT",
    )
    claim = _run(
        svc,
        commands.submit_claim,
        "excusal",
        _claim(goal, "actual-pre", cause="SAME_TEAM_PREDECESSOR", predecessor_job_id=same),
    )["claim_id"]
    _run(
        svc,
        commands.decide_excusal,
        "excusal",
        _decision(goal, claim, "self-review"),
        error="SELF_REVIEW",
    )
    _, history = registry_with_history(svc, svc.clock.now())
    assert history.claims[0].evidence == ("PREDECESSOR:" + same,) and not history.decisions


def test_claim_notes_without_explicit_predecessor_and_missing_evidence(site):
    svc, goal = site
    body = _claim(goal, "notes-claim", cause="SAME_TEAM_PREDECESSOR")
    _run(svc, commands.submit_claim, "lead-prod-a", body)
    _run(
        svc,
        commands.submit_claim,
        "lead-prod-a",
        _claim(goal, "late-part", cause="LATE_PART"),
        error="EVIDENCE_REQUIRED",
    )
    _run(
        svc,
        commands.submit_claim,
        "lead-prod-a",
        _claim(
            goal,
            "late-evidence",
            cause="LATE_PART",
            evidence_ids=[digest_id("EVT", "not-in-this-scope")],
        ),
        error="EVIDENCE_NOT_FOUND",
    )


def test_manual_review_rechecks_group_grants_and_private_identity(manual_site):
    from focus.web.security import reviewer_authorized

    svc, goal = manual_site
    claim = _run(svc, commands.submit_claim, "lead-prod-a", _claim(goal, "map-claim"))["claim_id"]
    grants = {
        "default": ["reader"],
        "groups": {"reviewers": ["excusal_decider"]},
        "subjects": {},
        "scopes": {},
    }
    cfg = replace(svc.settings, identity_provider="trusted_header", grants_json=grants)
    identity = _header_identity(cfg, "independent", ("reviewers",))
    app = replace(svc, settings=replace(cfg, role="web"))
    row, _ = commands.decide_excusal(app, identity, _decision(goal, claim, "mapped-01"))
    assert strict_loads(row.request_payload)["_server"]["groups"] == ["reviewers"]
    assert "reviewers" not in str(_view(row))
    changed = replace(cfg, grants_json={**grants, "groups": {}})
    failed = workers.run_once(replace(svc, settings=changed), "evaluator")
    assert failed.error_code == "FORBIDDEN"
    granted = replace(svc, settings=cfg)
    commands.decide_excusal(app, identity, _decision(goal, claim, "mapped-02"))
    assert workers.run_once(granted, "evaluator").status == "completed"
    # OD-17 is still open in this bundle, so explicit groups alone cannot
    # authorize a live decision. No live store, credential or endpoint is used.
    assert not reviewer_authorized(
        identity, replace(cfg, mode="live"), replace(svc.policies.grading, mode="live")
    )
    defaults = replace(cfg, grants_json={**grants, "default": ["excusal_decider"]})
    unassigned = _header_identity(defaults, "unassigned", ())
    assert not reviewer_authorized(unassigned, defaults, svc.policies.grading)


def test_committed_review_survives_worker_crash_before_completion(manual_site, monkeypatch):
    class Crash(BaseException):
        pass

    svc, goal = manual_site
    claim = _run(svc, commands.submit_claim, "lead-prod-a", _claim(goal, "crash-claim"))["claim_id"]
    app = replace(svc, settings=replace(svc.settings, role="app"))
    body = _decision(goal, claim, "crash-review")
    queued, _ = commands.decide_excusal(app, DEMO_PERSONAS["excusal"], body)
    repo = svc.repositories.worker_runs
    with monkeypatch.context() as m:

        def crash(*args, **kwargs):
            raise Crash

        m.setattr(repo, "finish", crash)
        with pytest.raises(Crash):
            workers.run_once(svc, "evaluator")
    _, history = registry_with_history(svc, svc.clock.now())
    (decision,) = history.decisions
    repo.clock = FixedClock(svc.clock.now() + timedelta(days=1))
    retried = workers.run_once(replace(svc, clock=repo.clock), "evaluator")
    assert retried.run_id == queued.run_id and retried.status == "completed" and retried.attempts == 2
    assert strict_loads(retried.result_receipt)["decision_id"] == decision.id
    assert registry_with_history(svc, repo.clock.now())[1].decisions == (decision,)


def test_amendment_worker_rechecks_against_current_source_preserving_frozen_units(tmp_path):
    from tests.integration.test_dispatch_accepted import _accepted, _as
    from tests.unit.test_amendments import _new_jobs, _phase

    app, plan_id, actions = _accepted(tmp_path)
    app = replace(app, clock=FixedClock(actions[0].start))
    app.repositories.worker_runs.clock = app.clock
    _new_jobs(tmp_path / "new", app)
    svc = _as(app, "evaluator")
    registry, _ = registry_with_history(svc, svc.clock.now())
    goal = registry.goal_of_record(actions[0].pool.team, actions[0].shift_id)

    def body(key, soi):
        return {
            "idempotency_key": key,
            "plan_id": plan_id,
            "reason": "New work at the station",
            "expected_version": 0,
            "change": {
                "kind": "ADD_EMERGENCY_WORK",
                "team": goal.team,
                "shift_id": goal.shift_id,
                "phase_id": _phase(soi).id,
            },
        }

    with pytest.raises(workers.WorkerError, match="OUT_OF_SCOPE"):
        commands.amend_goal(app, DEMO_PERSONAS["lead-prod-b"], body("team-check", "EXTRA"))
    _run(
        svc,
        commands.amend_goal,
        "manager",
        body("add-blocked", "BLOCKED"),
        error="PREDECESSOR_INCOMPLETE",
    )
    result = _run(svc, commands.propose_amendment, "manager", body("add-extra", "EXTRA"))
    assert result["unit_id"] == digest_id("UNIT", (goal.id, _phase("EXTRA").id, "AMENDMENT"))
    _run(svc, commands.amend_goal, "manager", body("add-stale", "NEXT"), error="STALE_VERSION")
    registry, history = registry_with_history(svc, svc.clock.now())
    (fact,) = history.amendments
    assert fact.unit.id == result["unit_id"] and fact.authority == "demo:manager"
    assert fact.crew and fact.start < fact.end <= goal.window.end
    assert registry.goals[goal.id] == goal and registry.units_for(goal) == goal.units + (fact.unit,)

    # EXTRA was absent from the signed plan. Only the approved, newer source
    # admits the job. The report remains unverified after this fallback.
    _run(svc, commands.report_observation, "lead-prod-a", _report(svc, fact.unit, "extra-report"))
    registry, history = registry_with_history(svc, svc.clock.now())
    assert history.events[0].work == fact.work and not history.events[0].verified
    assert registry.goals[goal.id] == goal


def test_report_lookup_checks_sealed_projections_and_never_reschedules(site, monkeypatch):
    svc, goal = site
    from focus.data.command_lookup import work_refs

    def forbidden(*args, **kwargs):
        pytest.fail("report lookup rebuilt plan inputs")

    monkeypatch.setattr(commands, "plan_inputs", forbidden)
    unit = goal.units[0]
    body = _report(svc, unit, "valid-reference")
    _run(svc, commands.report_observation, "lead-prod-a", body)
    refs = work_refs(svc, goal.plan_id, (unit.job.id,), unit.phase.id, "DEMO-A1-05")
    assert refs.jobs[unit.job.id] == (unit.job, goal.team) and refs.person.native_id == "DEMO-A1-05"
    store = svc.repositories.plans.store
    sid = registry_with_history(svc, svc.clock.now())[0].plans[goal.plan_id].snapshot_id
    with store.transaction("artifact:" + sid) as data:
        next(row for row in data["rows"]["focus.SnapshotJob"] if row["JobId"] == unit.job.id)[
            "Team"
        ] = "PROD-B"
    _run(
        svc,
        commands.report_observation,
        "lead-prod-b",
        _report(svc, unit, "tamper-reference"),
        error="PROJECTION_READBACK_MISMATCH",
    )
    assert len(registry_with_history(svc, svc.clock.now())[1].events) == 1
