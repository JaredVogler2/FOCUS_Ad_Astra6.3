"""Exercise web side of the SQL pipeline with the installed reader and command grants."""

import os
from dataclasses import replace
from datetime import timedelta

import pytest

from focus.clock import FixedClock
from focus.data.runtime_store import Pipelines, RuntimeRepositories
from focus.orchestration import Pipeline
from focus.performance import history
from focus.pipeline_source import create_request
from focus.publication.dispatch import _dispatch, dispatch_max_age
from focus.web.app import create_app
from focus.web.operations import REGISTRY
from tests.integration.test_api_commands import assert_sql_commands
from tests.integration.test_api_scope import assert_restricted_reads
from tests.integration.test_evaluation_sql import _proposal
from tests.integration.test_no_artifact_decode import get
from tests.integration.test_pipeline_sql import _replica_roles
from tests.integration.test_supply_flow import assert_supply_flow
from tests.sql.test_pipeline_grants import principals  # noqa: F401


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_web_replica_sql(_disposable, principals, tmp_path):  # noqa: F811
    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "web-shift", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    pid = request.pipeline_id
    for name in ("source", "app", "stager", "signer", "app", "stager", "signer", "app"):
        if name != "source":
            request = Pipelines(principals[name]).request(scope, pid)
        result = Pipeline(roles[name], request).run_role()
        assert result["status"] == "ok", (name, result)
    reader = principals["reader"]
    svc = replace(
        roles["app"],
        settings=replace(roles["app"].settings, role="web"),
        repositories=RuntimeRepositories(reader),
    )
    client = create_app(services=svc).test_client()
    assert client.post("/auth/demo-login", data={"persona": "manager"}).status_code == 303
    current = client.get("/api/v1/context").get_json()["data"]
    assert current["plans"]["EXECUTABLE"]["manifest_ok"]
    ids = {
        "pipeline_id": pid,
        "plan_id": current["plans"]["EXECUTABLE"]["plan_id"],
        "source_run_id": current["source"]["run_id"],
    }
    ids["job_id"] = client.get("/api/v1/jobs?team=PROD-A&limit=1").json["data"]["jobs"][0]["job_id"]
    errors = []
    reads = [op for op in REGISTRY if op.read_only]
    for op in reads:
        reply = get(client, op, ids=ids)
        expected = (
            404 if op.name in {"get_scenario", "get_explanation", "get_run", "get_performance"} else 200
        )
        if op.name == "get_support_inbox":
            expected = 403
        if reply.status_code != expected:
            errors.append((op.name, reply.status_code, reply.json.get("error")))
    print("WEB_REPLICA", len(reads), errors)
    assert not errors
    assert_restricted_reads(svc)
    assert_supply_flow(svc)
    assert_replica_pages(client, roles["evaluator"])
    assert_replica_dispatch(client, svc, roles["app"])
    with _disposable.transaction() as cur:
        cur.execute(f"ALTER ROLE [focus_app_command] ADD MEMBER [{reader.user}]")
    try:
        assert_sql_commands(svc, roles["evaluator"], roles["app"])
    finally:
        with _disposable.transaction() as cur:
            cur.execute(f"ALTER ROLE [focus_app_command] DROP MEMBER [{reader.user}]")
    # The preceding command suite submitted a real same-aircraft dependency
    # report. Only the restricted reader grant remains on this connection.
    assert client.post("/auth/demo-login", data={"persona": "ie"}).status_code == 303
    inbox = client.get("/api/v1/support-inbox")
    assert inbox.status_code == 200, inbox.json
    (dependency,) = inbox.json["data"]["reports"]
    assert dependency["reason"] == "MISSING_PREDECESSOR"
    assert dependency["predecessor_soi"] and dependency["predecessor_job_id"]
    assert dependency["routes"] == ["ME", "IE"]


def assert_replica_pages(client, evaluator):
    def page(**params):
        result = client.get("/api/v1/jobs", query_string={"limit": 3, **params})
        assert result.status_code == 200, result.json
        return result.json

    first = page()
    next_page = page(cursor=first["next_cursor"])
    assert {r["job_id"] for r in first["data"]["jobs"]}.isdisjoint(
        r["job_id"] for r in next_page["data"]["jobs"]
    )
    evaluation, evidence, _ = _proposal(evaluator)
    assert history.append(evaluator, evaluation, evidence).appended
    stale = client.get("/api/v1/jobs", query_string={"cursor": first["next_cursor"]})
    assert stale.status_code == 409 and stale.json["error"]["code"] == "CURSOR_STALE"
    values = {"date": "2026-10-26", "level": "team", "node": "PROD-A"}
    period = client.get("/api/v1/performance/rollup", query_string=values)
    jobs = client.get("/api/v1/performance/jobs", query_string=values)
    assert period.status_code == jobs.status_code == 200, (period.json, jobs.json)
    data = period.json["data"]
    assert data["team_shifts"] == 1 and float(data["official"]["score"]) == float(evaluation.score)
    assert data["revision_stamp"] == jobs.json["data"]["revision_stamp"]
    assert jobs.json["data"]["jobs"][0]["description"] == "Démonstration"
    detail = client.get(
        "/api/v1/performance", query_string={"team": "PROD-A", "shift_id": evaluation.shift_id}
    )
    assert detail.status_code == 200, detail.json
    assert detail.json["data"]["goals"][0]["goal_id"] == evaluation.goal_id


def assert_replica_dispatch(client, svc, app):
    path = "/api/v1/team-lead?team=PROD-A&date=2026-10-26&shift=1"
    plan = client.get(path).json
    ids = [row["assignment_id"] for row in plan["data"]["actions"]]
    store = svc.repositories.plans.store
    with store.transaction() as cur:
        cur.execute(
            f"SELECT AssignmentId FROM {store.resolve('focus.PlanAssignment')} "
            "WHERE PlanId=%s AND Team='PROD-A' AND ShiftDate='20261026' AND ShiftNumber=1",
            (plan["plan_id"],),
        )
        assigned = {r[0] for r in cur}
    assert assigned and assigned == set(ids) and len(ids) == len(assigned)
    checks = _dispatch(app, plan["plan_id"], ids, {"PROD-A"})
    assert {c.assignment_id for c in checks} == assigned
    refreshed = client.get(path).json
    assert refreshed["status"] == "ready" and refreshed["data"]["goal"] == plan["data"]["goal"]
    assert {row["assignment_id"]: row["dispatchable"] for row in refreshed["data"]["actions"]} == {
        c.assignment_id: c.allowed for c in checks
    }
    print("WEB_REPLICA_DISPATCH", len(checks), "published, checked and displayed")
    after = svc.clock.now() + dispatch_max_age(svc.policies.planning) + timedelta(seconds=1)
    later = create_app(services=replace(svc, clock=FixedClock(after))).test_client()
    later.post("/auth/demo-login", data={"persona": "lead-prod-a"})
    expired = later.get(path).json
    assert expired["status"] == "stale"
    assert "DISPATCH_CHECK_STALE" in {r["code"] for r in expired["reasons"]}
