"""A68. Submit signed-in commands through HTTP against a real pre-shift publication."""

from dataclasses import replace
from datetime import timedelta
from shutil import copytree
from types import SimpleNamespace

import pytest

from focus import workers
from focus.clock import FixedClock
from focus.codec import strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.plan_reads import PlanReads
from focus.ids import digest_id
from focus.pipeline_source import create_request
from focus.policy import load_policy_set
from focus.runtime import build_services
from focus.web.app import create_app
from focus.web.command_api import goal_of_record
from focus.web.operations import REGISTRY, WORKER_KINDS
from focus.web.security import DEMO_PERSONAS, RequestContext
from tests.integration.test_host import _login
from tests.integration.test_pipeline_flow import progress, setup

_SHIFT = "DEMO:2026-10-26:S1"
_A = "PROD-A"
_LEAD = "lead-prod-a"


def _as(s, role):
    return replace(s, settings=replace(s.settings, role=role))


def _manual_review(service):
    """Select the historical grading bundle before publication."""
    settings = replace(service.settings, grading_policy_id="grading-demo-v1")
    return replace(service, settings=settings, policies=load_policy_set(settings))


@pytest.fixture(scope="module")
def manual_published(tmp_path_factory):
    source = _manual_review(setup(tmp_path_factory.mktemp("commands-v1"))[0])
    request = create_request(source, "gate", max_moves=0, solver_enabled=False)
    progress((source, request), "source", "app", "stager", "signer")
    return _as(source, "web")


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    ctx = setup(tmp_path_factory.mktemp("commands"))
    progress(ctx, "source", "app", "stager", "signer")
    return _as(ctx[0], "web")


@pytest.fixture
def site(published, tmp_path):
    return _copy_site(published, tmp_path)


@pytest.fixture
def manual_web(manual_published, tmp_path):
    return _copy_site(manual_published, tmp_path)


def _copy_site(published, tmp_path):
    copytree(published.settings.runtime_dir, tmp_path, dirs_exist_ok=True)
    web = build_services(replace(published.settings, runtime_dir=tmp_path), clock=published.clock)
    web.repositories.worker_runs.clock = web.clock
    return web


def _metadata(web):
    from focus.web.read_model_guard import bind_plan

    ctx = RequestContext(DEMO_PERSONAS["manager"], web.settings, web, "cmd-api-metadata")
    plan = bind_plan(ctx, "EXECUTABLE")
    assert plan.status == "ready", plan
    goal = goal_of_record(ctx, _A, _SHIFT)
    assert goal and goal["plan_id"] == plan.plan_id and goal["units"]
    with PlanReads(web.repositories.plans.store, ctx.scope_key, plan, None) as reader:
        actions = reader.assignments()
    first = next(
        a for a in actions if a["Team"] == _A and a["ShiftId"] == _SHIFT and a["PhaseKind"] == "WORK"
    )
    other = next(a for a in actions if a["Team"] == "PROD-B")
    return SimpleNamespace(
        plan=plan.plan_id,
        source=plan.source_run_id,
        policy=web.policies.planning.policy_id,
        job=first["JobId"],
        phase=first["PhaseId"],
        assignment=first["AssignmentId"],
        goal=goal["goal_id"],
        unit=goal["units"][0]["unit_id"],
        other=other["AssignmentId"],
        shift=_SHIFT,
        team=_A,
        actions=actions,
        window_end=goal["window_end"],
    )


def _client(web, name):
    client = create_app(services=web).test_client()
    return client, _login(client, name)


def _post(auth, path, body, status=202, error=None):
    client, headers = auth
    reply = client.post("/api/v1/" + path, headers=headers, json=body)
    assert reply.status_code == status, (path, reply.status_code, reply.json)
    if error:
        assert reply.json["error"]["code"] == error, (path, reply.json)
        return reply.json["error"]
    return reply.json["data"]


def _claim(coords, key):
    return {
        "idempotency_key": key,
        "goal_id": coords.goal,
        "unit_ids": [coords.unit],
        "cause": "DURATION_OVERRUN",
        "notes": "Synthetic fit required more time.",
        "evidence_ids": [],
    }


def _review(coords, key, claim):
    return {
        "idempotency_key": key,
        "claim_ids": [claim],
        "unit_ids": [coords.unit],
        "decision": "APPROVED",
        "expected_version": 0,
        "notes": "Independent synthetic review confirms the exception.",
    }


def _report(web, c, key, **extra):
    return {
        "idempotency_key": key,
        "job_id": c.job,
        "phase_id": c.phase,
        "effective_at": web.clock.now().isoformat(),
        "kind": "COMPLETED",
        "notes": "Reported on floor.",
        **extra,
    }


def _amendment(c, key):
    return {
        "idempotency_key": key,
        "plan_id": c.plan,
        "reason": "Emergency fit correction.",
        "expected_version": 0,
        "change": {
            "kind": "ADD_EMERGENCY_WORK",
            "team": c.team,
            "phase_id": c.phase,
            "shift_id": c.shift,
        },
    }


def _verify_queued(web, auth, path, body, change):
    op = next(op for op in REGISTRY if op.path == "/" + path and op.method == "POST")
    result = _post(auth, path, body)
    assert result["status"] == "queued" and not result["replayed"]
    assert _post(auth, path, body) == {**result, "replayed": True}
    _post(auth, path, {**body, **change}, 409, "IDEMPOTENCY_CONFLICT")
    run = web.repositories.worker_runs.get(
        result["run_id"], scope_key=web.settings.scope_key, requested_by=None
    )
    assert run and (run.kind, run.role) == WORKER_KINDS[op.name]
    assert run.requested_by and run.attempts == 0 and run.budget_seconds == body.get("budget_seconds")
    stored = strict_loads(run.request_payload)
    assert stored["body"] == body and stored["op"] == op.name
    authority = stored["_server"]
    assert authority["requested_by"] == run.requested_by and authority["grants"]
    assert authority["scope"]["all_teams"] or authority["scope"]["teams"] == [_A]
    assert "_server" not in result
    if op.name == "create_explanation":
        assert (authority["team"], authority["shift_id"]) == (_A, _SHIFT)
        assert authority["economics_visible"] is False and authority["privacy_scope"] == "TEAM"
    if op.name == "create_excusal_decision":
        assert authority["authority_role"] == "excusal_decider"
    return result["run_id"]


def _drain(evaluator, wid):
    saved = workers.run_once(evaluator, "evaluator")
    assert saved and saved.run_id == wid and saved.status == "completed", saved
    return strict_loads(saved.result_receipt)


def _proposal(c, key):
    return {
        "idempotency_key": key,
        "job_id": c.job,
        "proposal_kind": "PRECEDENCE",
        "standard_revision": "R1",
        "proposed_correction": "Check the order of the two tasks.",
        "reason": "Reported dependency.",
    }


def _suite(web, evaluator, app=None, *, guard=None, manual=False):
    c = _metadata(web)
    lead = _client(web, _LEAD)
    reviewer = _client(web, "excusal")
    manager = _client(web, "manager")
    ie = _client(web, "ie")

    def submit(*args):
        if guard is None:
            return _verify_queued(web, *args)
        with guard():
            return _verify_queued(web, *args)

    # Execute each dependent write only in the evaluator process after enqueue assertions.
    key = submit(
        lead, "disruption-claims", _claim(c, "review-target"), {"notes": "Changed description."}
    )
    claim = _drain(evaluator, key)["claim_id"]
    review = _review(c, "decision-first", claim)
    if manual:
        decision = submit(reviewer, "excusal-decisions", review, {"notes": "Changed rationale."})
        confirmed = _drain(evaluator, decision)["decision_id"]
        assert _post(reviewer, "excusal-decisions", review)["replayed"]
        _post(
            reviewer,
            "excusal-decisions",
            {**review, "idempotency_key": "now-stale"},
            409,
            "STALE_VERSION",
        )
    else:
        _post(reviewer, "excusal-decisions", review, 403, "MANUAL_REVIEW_DISABLED")
    summary = lead[0].get("/api/v1/disruption-claims", query_string={"team": _A, "shift_id": _SHIFT})
    assert summary.status_code == 200, summary.json
    assert summary.json["data"]["automatic_relief"] is (not manual)
    record = next(g for g in summary.json["data"]["goals"] if g["goal_id"] == c.goal)
    if manual:
        assert record["decision_version"] == 1 and record["decisions"][0]["decision_id"] == confirmed
        assert record["decisions"][0]["unit_ids"] == [c.unit]
    else:
        assert record["decision_version"] == 0 and not record["decisions"]
    assert record["claims"][0]["claim_id"] == claim and "reported_by" not in record["claims"][0]
    assert record["claims"][0]["own_claim"] is True
    assert "units" not in record and "notes" not in record["claims"][0]
    enriched = lead[0].get(
        "/api/v1/disruption-claims",
        query_string={"team": _A, "shift_id": _SHIFT, "include_units": "true"},
    )
    visible = [g for g in enriched.json["data"]["goals"] if g["of_record"]]
    assert [g["goal_id"] for g in visible] == [c.goal]
    assert c.unit in {u["unit_id"] for u in visible[0]["units"]}
    independent = reviewer[0].get(
        "/api/v1/disruption-claims", query_string={"team": _A, "shift_id": _SHIFT}
    )
    group = next(g for g in independent.json["data"]["goals"] if g["goal_id"] == c.goal)
    assert group["claims"][0]["own_claim"] is False
    # Exercise the same bounded native-number lookup under both projection
    # guards and the disposable SQL replica's restricted web grants.
    line = next(a["LineNumber"] for a in c.actions if a["JobId"] == c.job)
    pred = next(a for a in c.actions if a["LineNumber"] == line and a["JobId"] != c.job)
    missing = _report(
        web, c, "report-link", kind="BLOCKED", reason="MISSING_PREDECESSOR", predecessor_soi=pred["Soi"]
    )
    queued = submit(lead, "reported-observations", missing, {"notes": "Different job."})
    assert _drain(evaluator, queued)["routes"] == ["ME", "IE"]
    submit(lead, "reported-observations", _report(web, c, "report-work"), {"notes": "Changed."})
    submit(lead, "amendments", _amendment(c, "urgent-add"), {"reason": "Other emergency."})
    proposal = _proposal(c, "review-standard")
    queued = submit(ie, "ie-reviews", proposal, {"standard_revision": "R2"})
    if app:
        drained = workers.run_once(app, "app")
        assert drained and drained.run_id == queued and drained.status == "completed", drained
        receipt = strict_loads(drained.result_receipt)
        assert receipt["affects_issued_goals"] is False
        assert _post(ie, "ie-reviews", proposal)["replayed"]
        expected_id = digest_id("IER", (drained.scope_key, c.job, "R1", drained.created_at))
        assert receipt["review_id"] == expected_id
        assert _metadata(web).unit == c.unit
        for client, visible in [(ie, True), (lead, True), (_client(web, "lead-prod-b"), False)]:
            reply = client[0].get("/api/v1/ie-reviews")
            assert reply.status_code == 200, reply.json
            reviews = reply.json["data"]["reviews"]
            assert any(r["review_id"] == expected_id for r in reviews) == visible
            assert "requested_by" not in reply.get_data(as_text=True)
            assert "proposed_correction" not in reply.get_data(as_text=True)
    submit(
        manager,
        "schedule-runs",
        {
            "source_run_id": c.source,
            "policy_id": c.policy,
            "idempotency_key": "schedule-review",
            "budget_seconds": 10,
        },
        {"budget_seconds": 11},
    )
    submit(
        manager,
        "scenarios",
        {
            "source_run_id": c.source,
            "idempotency_key": "scenario-first",
            "changes": [
                {"type": "virtual_staffing", "date": "2026-10-26", "team": _A, "shift": 1, "add": 1}
            ],
            "budget_seconds": 10,
        },
        {"budget_seconds": 11},
    )
    submit(
        lead,
        "explanations",
        {"plan_id": c.plan, "candidate_ids": [c.assignment], "idempotency_key": "request-explanation"},
        {"locale": "en-US"},
    )
    dispatch = submit(
        lead,
        "dispatch-checks",
        {"plan_id": c.plan, "assignment_ids": [c.assignment], "idempotency_key": "dispatch-first"},
        {"assignment_ids": [c.other]},
    )
    cancel = _post(lead, f"runs/{dispatch}/cancel", {"reason": "Duplicate inquiry."}, 200)
    assert cancel["cancel_requested"] and cancel["status"] == "queued"


def assert_sql_commands(web_services, evaluator, app=None):
    """Run inside the disposable SQL role test, after publication and before any other commands."""
    _suite(web_services, evaluator, app)


@pytest.mark.parametrize("manual", [False, True])
def test_commands_enqueue_only(manual, request, monkeypatch):
    from contextlib import contextmanager

    from tests.integration.test_publication_web import _FORBIDDEN, _monitor

    @contextmanager
    def guard():
        original = FixtureStore.get

        def forbid(store, slot):
            if slot.startswith(("publication:", "artifact:", "source:", "capture:", "observations:")):
                pytest.fail("The web opened a protected artifact.")
            return original(store, slot)

        def forbidden(*args, **kwargs):
            pytest.fail("The web tried to run work.")

        with monkeypatch.context() as m:
            m.setattr(FixtureStore, "get", forbid)
            m.setattr(workers, "run_once", forbidden)
            m.setattr("focus.performance.commands.plan_inputs", forbidden)
            with _monitor({}) as calls:
                yield
            assert not {fn.__qualname__ for fn in _FORBIDDEN if calls[fn.__qualname__]}

    site = request.getfixturevalue("manual_web" if manual else "site")
    _suite(site, _as(site, "evaluator"), _as(site, "app"), guard=guard, manual=manual)


def test_automatic_relief_keeps_reports_but_blocks_all_manual_decisions(site):
    c = _metadata(site)
    lead = _client(site, _LEAD)
    reviewer = _client(site, "excusal")
    run = _post(lead, "disruption-claims", _claim(c, "duration-report"))
    receipt = _drain(_as(site, "evaluator"), run["run_id"])
    assert receipt["routes"] == ["IE"]
    for decision in ("APPROVED", "REJECTED", "PENDING"):
        body = _review(c, "manual-" + decision, receipt["claim_id"])
        body.update(decision=decision, unit_ids=[c.unit] if decision == "APPROVED" else [])
        _post(reviewer, "excusal-decisions", body, 403, "MANUAL_REVIEW_DISABLED")
    assert workers.run_once(_as(site, "evaluator"), "evaluator") is None
    data = (
        reviewer[0]
        .get("/api/v1/disruption-claims", query_string={"team": _A, "shift_id": _SHIFT})
        .json["data"]
    )
    assert data["automatic_relief"] is True
    group = next(g for g in data["goals"] if g["goal_id"] == c.goal)
    assert group["claims"][0]["claim_id"] == receipt["claim_id"]
    assert "nominally_excusable" not in group["claims"][0]
    assert not group["decisions"] and group["decision_version"] == 0
    handoff = (
        lead[0]
        .get("/api/v1/turnover", query_string={"team": _A, "date": "2026-10-26", "shift": "1"})
        .json["data"]
    )
    assert handoff["automatic_relief"] and not handoff["pending_claims"]
    assert handoff["disruption_reports"][0]["claim_id"] == receipt["claim_id"]


def test_expected_versions(manual_web):
    site = manual_web
    c = _metadata(site)
    lead = _client(site, _LEAD)
    _post(
        lead,
        "amendments",
        {**_amendment(c, "outdated-add"), "expected_version": 1},
        409,
        "STALE_VERSION",
    )
    _post(
        lead,
        "amendments",
        {**_amendment(c, "wrong-plan"), "plan_id": digest_id("PLN", "wrong")},
        409,
        "PLAN_NOT_OF_RECORD",
    )
    reviewer = _client(site, "excusal")
    run = _post(reviewer, "disruption-claims", _claim(c, "my-own-claim"))
    claim = _drain(_as(site, "evaluator"), run["run_id"])["claim_id"]
    _post(reviewer, "excusal-decisions", _review(c, "self-review", claim), 403, "SELF_REVIEW")
    _post(
        reviewer,
        "excusal-decisions",
        _review(c, "absent-review", digest_id("CLM", "absent")),
        404,
        "CLAIM_NOT_FOUND",
    )
    _post(
        reviewer,
        "excusal-decisions",
        {**_review(c, "tamper-authority", claim), "authority_role": "manager"},
        422,
        "INVALID_BODY",
    )
    # A shift lock ends exactly at its wall end, regardless of planned overtime.
    ended = replace(site, clock=FixedClock(c.window_end))
    _post(_client(ended, _LEAD), "amendments", _amendment(c, "ended-add"), 409, "SHIFT_ENDED")
    later = next(a for a in c.actions if a["Team"] == _A and a["ShiftId"] == "DEMO:2026-10-26:S2")
    c.shift = later["ShiftId"]
    c.phase = later["PhaseId"]
    _post(lead, "amendments", _amendment(c, "early-add"), 409, "SHIFT_NOT_STARTED")


def test_scope_and_report_routes(site, monkeypatch):
    c = _metadata(site)
    lead = _client(site, _LEAD)
    other = _client(site, "lead-prod-b")
    with monkeypatch.context() as m:
        m.setattr(
            site.repositories.worker_runs, "get", lambda *a, **k: pytest.fail("scope before fetch")
        )
        _post(other, "amendments", _amendment(c, "wrong-team"), 403, "OUT_OF_SCOPE")
    body = _report(site, c, "unscoped-job")
    _post(other, "reported-observations", body, 404, "JOB_NOT_FOUND")
    _post(
        other,
        "reported-observations",
        {**body, "job_id": digest_id("JOB", "other")},
        404,
        "JOB_NOT_FOUND",
    )
    _post(other, "disruption-claims", _claim(c, "wrong-goal"), 404, "GOAL_NOT_FOUND")
    _post(
        lead,
        "disruption-claims",
        {**_claim(c, "note-required"), "notes": "short"},
        422,
        "NOTES_REQUIRED",
    )
    _post(
        lead,
        "disruption-claims",
        {**_claim(c, "no-support"), "cause": "LATE_PART"},
        422,
        "EVIDENCE_REQUIRED",
    )
    body = _report(site, c, "predecessor-1", kind="BLOCKED", reason="PREDECESSOR")
    _post(lead, "reported-observations", body, 422, "PREDECESSOR_REQUIRED")
    target = next(a for a in c.actions if a["JobId"] == c.job)
    wrong = next(a["JobId"] for a in c.actions if a["LineNumber"] != target["LineNumber"])
    same = next(
        a["JobId"] for a in c.actions if a["LineNumber"] == target["LineNumber"] and a["JobId"] != c.job
    )
    _post(
        lead,
        "reported-observations",
        {**body, "predecessor_job_id": wrong},
        422,
        "PREDECESSOR_NOT_ON_AIRCRAFT",
    )
    for k, options, owners in [
        ("predecessor", {"predecessor_job_id": same}, ["ME", "IE"]),
        ("kit", {"reason": "MISSING_KIT", "item_ref": "KIT-DEMO"}, ["LSCC", "supply_chain"]),
        ("tool", {"reason": "MISSING_TOOL", "item_ref": "TOOL-DEMO"}, ["LSCC"]),
        ("defect", {"reason": "LIAISON"}, ["liaison_engineering"]),
        ("check", {"reason": "QA"}, ["QA"]),
    ]:
        ticket = {**body, **options, "idempotency_key": "report-" + k}
        result = _post(lead, "reported-observations", ticket)
        saved = _drain(_as(site, "evaluator"), result["run_id"])
        assert saved["routes"] == owners and saved["verified"] is False
        assert _post(lead, "reported-observations", ticket)["replayed"]


def test_budget_source_scenario_and_candidate_validation(site):
    c = _metadata(site)
    manager = _client(site, "manager")
    lead = _client(site, _LEAD)
    body = {
        "source_run_id": c.source,
        "policy_id": c.policy,
        "budget_seconds": 25,
        "idempotency_key": "precheck-1",
    }
    _post(
        manager,
        "schedule-runs",
        {**body, "policy_id": digest_id("POL", "wrong")},
        409,
        "POLICY_MISMATCH",
    )
    _post(
        manager,
        "schedule-runs",
        {**body, "source_run_id": digest_id("RUN", "absent")},
        404,
        "SOURCE_RUN_NOT_FOUND",
    )
    _post(manager, "schedule-runs", {**body, "budget_seconds": 1801}, 422, "BUDGET_TOO_LARGE")
    _post(manager, "schedule-runs", {**body, "budget_seconds": False}, 422, "INVALID_BODY")
    _post(lead, "schedule-runs", body, 403, "FORBIDDEN")
    scenario = {"source_run_id": c.source, "idempotency_key": "simulate-1", "budget_seconds": 1}
    change = {"type": "travel_minutes", "changed_aircraft_minutes": 0}
    for variants in [
        [change, change],
        [{"type": "unsupported"}],
        [{**change, "approved": True}],
        [{**change, "changed_aircraft_minutes": 241}],
    ]:
        _post(manager, "scenarios", {**scenario, "changes": variants}, 422, "UNSUPPORTED_CHANGE")
    explain = {"plan_id": c.plan, "idempotency_key": "explain-1", "candidate_ids": [c.assignment]}
    _post(
        manager,
        "explanations",
        {**explain, "candidate_ids": [c.assignment, c.other]},
        422,
        "MIXED_TEAM_SHIFT",
    )
    _post(lead, "explanations", {**explain, "candidate_ids": [c.other]}, 404, "CANDIDATE_NOT_FOUND")
    _post(
        lead,
        "explanations",
        {**explain, "candidate_ids": [digest_id("ASG", str(i)) for i in range(21)]},
        422,
        "TOO_MANY_CANDIDATES",
    )
    _post(
        lead, "explanations", {**explain, "plan_id": digest_id("PLN", "prior")}, 409, "PLAN_NOT_CURRENT"
    )
    _post(
        lead,
        "dispatch-checks",
        {"plan_id": c.plan, "idempotency_key": "dispatch-1", "assignment_ids": [c.assignment, c.other]},
        404,
        "ASSIGNMENT_NOT_FOUND",
    )
    _post(
        lead,
        "reported-observations",
        _report(
            site, c, "future-time", effective_at=(site.clock.now() + timedelta(seconds=1)).isoformat()
        ),
        422,
        "EFFECTIVE_AFTER_RECORDED",
    )


def test_emergency_work_from_new_cut_is_additive_and_replayable(tmp_path):
    from tests.integration.test_dispatch_accepted import _accepted
    from tests.unit.test_amendments import _new_jobs, _phase

    app, plan_id, actions = _accepted(tmp_path)
    first = actions[0]
    app = replace(app, clock=FixedClock(first.start))
    app.repositories.worker_runs.clock = app.clock
    web = _as(app, "web")
    manager = _client(web, "manager")
    ctx = RequestContext(DEMO_PERSONAS["manager"], web.settings, web, "emergency-addition")
    c = SimpleNamespace(
        plan=plan_id,
        phase=_phase("EXTRA").id,
        job=_phase("EXTRA").job.id,
        team=first.pool.team,
        shift=first.shift_id,
    )
    baseline = goal_of_record(ctx, c.team, c.shift)
    body = _amendment(c, "add-missing")
    _post(manager, "amendments", body, 404, "PHASE_NOT_FOUND")
    _new_jobs(tmp_path / "new", app)
    added = _post(manager, "amendments", body)
    receipt = _drain(_as(app, "evaluator"), added["run_id"])
    assert _post(manager, "amendments", body)["replayed"]
    _post(manager, "amendments", {**body, "idempotency_key": "add-stale"}, 409, "STALE_VERSION")
    current = goal_of_record(ctx, c.team, c.shift)
    assert current["b0"] == baseline["b0"] and current["versions"]["amendments"] == 1
    assert current["units"][:-1] == baseline["units"]
    assert current["units"][-1]["unit_id"] == receipt["unit_id"]
    assert current["units"][-1]["origin"] == "AMENDMENT"
    report = _post(_client(web, _LEAD), "reported-observations", _report(web, c, "report-extra"))
    assert _drain(_as(app, "evaluator"), report["run_id"])["verified"] is False


def test_mechanic_can_report_only_an_assigned_job(site):
    from focus.web.read_model_guard import bind_plan

    c = _metadata(site)
    ctx = RequestContext(DEMO_PERSONAS["manager"], site.settings, site, "assigned")
    with PlanReads(site.repositories.plans.store, ctx.scope_key, bind_plan(ctx), None) as reader:
        crews = reader.crews(c.actions)
    person = next(p["display_name"] for p in crews[c.assignment] if not p["synthetic"])
    grants = {
        "subjects": {"worker": ["mechanic", "reader"]},
        "groups": {},
        "default": [],
        "scopes": {"worker": {"teams": [_A], "person": person}},
    }
    cfg = replace(site.settings, identity_provider="trusted_header", grants_json=grants)
    web = replace(site, settings=cfg)
    client = create_app(services=web).test_client()
    headers = {cfg.trusted_user_header: "worker"}
    headers["X-CSRF-Token"] = client.get("/api/v1/context", headers=headers).json["data"]["csrf_token"]
    report = _post((client, headers), "reported-observations", _report(web, c, "report-own"))
    assert _drain(_as(web, "evaluator"), report["run_id"])["verified"] is False
    assigned_jobs = {
        a["JobId"]
        for a in c.actions
        if any(p["display_name"] == person for p in crews[a["AssignmentId"]])
    }
    other = next(a for a in c.actions if a["Team"] == _A and a["JobId"] not in assigned_jobs)
    body = _report(web, c, "not-assigned", job_id=other["JobId"], phase_id=other["PhaseId"])
    _post((client, headers), "reported-observations", body, 404, "JOB_NOT_FOUND")


def test_ie_proposal_survives_crash_and_rejects_conflicting_immutable_id(site, monkeypatch):
    class Crash(BaseException):
        pass

    c = _metadata(site)
    ie = _client(site, "ie")
    app = _as(site, "app")
    proposal = _proposal(c, "review-crash")
    for revision in [" ", "A" * 65, "🔎" * 33]:
        _post(ie, "ie-reviews", {**proposal, "standard_revision": revision}, 422, "INVALID_BODY")
    _post(_client(site, _LEAD), "ie-reviews", proposal, 403, "FORBIDDEN")
    queued = _post(ie, "ie-reviews", proposal)["run_id"]
    repo = site.repositories.worker_runs
    with monkeypatch.context() as m:

        def crash(*args, **kwargs):
            raise Crash

        m.setattr(repo, "finish", crash)
        with pytest.raises(Crash):
            workers.run_once(app, "app")
    store = site.repositories.plans.store
    slot = "ie-reviews:" + site.settings.scope_key
    saved = store.get(slot)
    assert len(saved["reviews"]) == len(saved["proposals"]) == 1
    expected_id = next(iter(saved["reviews"]))
    assert saved["proposals"][expected_id]["reason"] == proposal["reason"]
    repo.clock = FixedClock(site.clock.now() + timedelta(days=1))
    recovered = workers.run_once(replace(app, clock=repo.clock), "app")
    assert recovered.status == "completed" and recovered.attempts == 2 and recovered.run_id == queued
    assert strict_loads(recovered.result_receipt)["review_id"] == expected_id
    repo.clock = site.clock
    # A different request under the same frozen clock, job and revision has
    # the same schema identity. Never replace or silently approve a new text.
    _post(ie, "ie-reviews", {**proposal, "idempotency_key": "review-other", "reason": "Changed."})
    collided = workers.run_once(app, "app")
    assert collided.status == "failed" and collided.error_code == "IDEMPOTENCY_CONFLICT"
    assert store.get(slot) == saved


def test_ie_worker_rechecks_current_authority(site):
    c = _metadata(site)
    grants = {
        "subjects": {},
        "groups": {"engineers": ["IE"]},
        "default": ["reader"],
        "scopes": {},
    }
    cfg = replace(
        site.settings,
        identity_provider="trusted_header",
        grants_json=grants,
        trusted_groups_header="X-Focus-Groups",
    )
    web = replace(site, settings=cfg)
    client = create_app(services=web).test_client()
    headers = {cfg.trusted_user_header: "engineer", cfg.trusted_groups_header: "engineers"}
    headers["X-CSRF-Token"] = client.get("/api/v1/context", headers=headers).json["data"]["csrf_token"]
    _post((client, headers), "ie-reviews", _proposal(c, "review-denied"))
    revoked = replace(cfg, role="app", grants_json={**grants, "groups": {}})
    failed = workers.run_once(replace(web, settings=revoked), "app")
    assert failed.error_code == "FORBIDDEN"
    assert not web.repositories.plans.store.get("ie-reviews:" + cfg.scope_key)
    _post((client, headers), "ie-reviews", _proposal(c, "review-allowed"))
    assert workers.run_once(_as(web, "app"), "app").status == "completed"
