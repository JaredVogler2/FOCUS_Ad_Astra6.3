"""A64–A67, A161, A167–A168. One disposable synthetic cut under the installed database roles."""

import os
from dataclasses import replace

import pytest

from focus import workers
from focus.codec import strict_loads
from focus.data.runtime_store import Pipelines, RuntimeRepositories
from focus.orchestration import Pipeline
from focus.performance import history
from focus.pipeline_source import create_request
from focus.web.app import create_app
from focus.web.operations import REGISTRY
from tests.integration.test_evaluation_sql import _proposal
from tests.integration.test_host import _login
from tests.integration.test_no_artifact_decode import get
from tests.integration.test_pipeline_sql import _replica_roles
from tests.sql.test_app_reader_denials import assert_payload_denials
from tests.sql.test_pipeline_grants import principals  # noqa: F401
from tools.benchmark_replica import _logins, _target

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(
        os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
    ),
]


def _published(roles, scope, path):
    request = create_request(
        roles["source"], "analytics29", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for role in ("source", "app", "stager", "signer", "app", "stager", "signer", "app"):
        svc = roles[role]
        if role != "source":
            request = Pipelines(svc.repositories.plans.store).request(scope, request.pipeline_id)
        result = Pipeline(svc, request).run_role()
        assert result["status"] == "ok", (role, result.get("code"))
    return request.pipeline_id


def _submit(client, endpoint, body, app, kind, persona):
    headers = _login(client, persona)
    result = client.post("/api/v1/" + endpoint, headers=headers, json=body)
    assert result.status_code == 202, result.json
    ack = result.json["data"]
    assert ack["status"] == "queued" and ack["attempts"] == 0
    final = workers.run_requested(app, "app", ack["run_id"], kind=kind)
    assert final.status == "completed", (kind, final.error_code)
    receipt = strict_loads(final.result_receipt)
    assert workers.run_requested(app, "app", ack["run_id"], kind=kind) == final
    return receipt, ack["run_id"]


def _check_twin(evaluator, client):
    _login(client)
    before = client.get("/api/v1/twin").json
    assert before["status"] == "unknown", before
    seen = []
    for _ in range(2):
        final = workers.run_once(evaluator, "evaluator")
        assert final and final.kind == "twin_build" and final.status == "completed", final
        data = strict_loads(final.result_receipt)
        assert data["ok"] and data["checks"] and data["cells"], data
        seen.append(data["twin_key"])
    assert seen[0] == seen[1]
    response = client.get("/api/v1/twin")
    assert response.status_code == 200 and response.json["status"] == "ready", response.json.get(
        "reasons"
    )
    projected = response.json["data"]
    assert projected["twin_key"] == seen[0] and projected["reconciliation"]["ok"]
    assert projected["frozen_recognition"]["label"] == "FROZEN_AT_PUBLICATION"
    print(
        "SQL_TWIN",
        len(data["checks"]),
        "checks,",
        data["cells"],
        "cells, both triggers share one build",
    )


def _check_explanation(app, client):
    _login(client, "lead-prod-a")
    data = client.get("/api/v1/team-lead?team=PROD-A&date=2026-10-26&shift=1").json["data"]
    ids = [row["assignment_id"] for row in data["actions"][:2]]
    assert len(ids) == 2
    receipt, _ = _submit(
        client,
        "explanations",
        {"idempotency_key": "sql-explain", "candidate_ids": ids, "plan_id": data["plan_id"]},
        app,
        "explanation",
        "lead-prod-a",
    )
    assert receipt["outcome"] == "DETERMINISTIC", receipt
    result = client.get("/api/v1/explanations/" + receipt["explanation_id"])
    assert result.status_code == 200 and result.json["status"] == "ready", result.json.get("reasons")
    assert "USD_cents" not in result.get_data(as_text=True)
    print("SQL_EXPLANATION", receipt["outcome"], "lead can view result without prices")
    return receipt["explanation_id"]


def _check_scenario(app, client, scope):
    heads = app.repositories.heads(scope)
    body = {
        "idempotency_key": "sql-scenario",
        "source_run_id": heads.source.run_id,
        "budget_seconds": 120,
        "changes": [
            {"type": "virtual_staffing", "team": "PROD-A", "date": "2026-10-26", "shift": 1, "add": 1}
        ],
    }
    receipt, run_id = _submit(client, "scenarios", body, app, "scenario", "manager")
    assert receipt["outcome"] == "COMPLETED", receipt
    response = client.get("/api/v1/scenarios/" + receipt["scenario_id"])
    assert response.status_code == 200 and response.json["status"] == "ready", response.json.get(
        "reasons"
    )
    result = response.json["data"]
    assert (
        result["capability"] == "SCENARIO_ONLY"
        and result["baseline_valid"]
        and result["scenario_valid"]
    )
    assert heads == app.repositories.heads(scope)
    print("SQL_SCENARIO both candidates validated, source and publication heads preserved")
    return {"run_id": run_id, "scenario_id": receipt["scenario_id"]}


def _successful_reads(reader, app, ids):
    """A161. The real login denied all four payloads must also serve every successful GET."""
    with reader.transaction() as cur:
        cur.execute(
            "SELECT IS_ROLEMEMBER('focus_app_reader'),IS_ROLEMEMBER('focus_app_command'),"
            "IS_ROLEMEMBER('focus_pipeline_worker'),IS_ROLEMEMBER('focus_signer')"
        )
        assert cur.fetchone() == (1, 0, 0, 0)
    assert_payload_denials(reader)
    restricted = replace(
        app, settings=reader.factory.settings, repositories=RuntimeRepositories(reader)
    )
    client = create_app(services=restricted).test_client()
    _login(client)
    current = client.get("/api/v1/context").json["data"]
    assert all(current["plans"][p]["manifest_ok"] for p in ("EXECUTABLE", "FORECAST"))
    required = {
        **ids,
        "plan_id": current["plans"]["EXECUTABLE"]["plan_id"],
        "source_run_id": current["source"]["run_id"],
        "job_id": client.get("/api/v1/jobs?team=PROD-A&limit=1").json["data"]["jobs"][0]["job_id"],
    }
    identities = {"get_explanation": "lead-prod-a", "get_support_inbox": "ie"}
    reads = [op for op in REGISTRY if op.read_only]
    observed = []
    for persona in ("manager", "lead-prod-a", "ie"):
        if persona != "manager":
            _login(client, persona)
        for op in reads:
            if identities.get(op.name, "manager") != persona:
                continue
            reply = get(client, op, persona, required)
            assert reply.status_code == 200 and reply.is_json, (op.name, reply.status_code)
            assert "error" not in reply.json and "data" in reply.json, op.name
            if op.name in {"get_scenario", "get_explanation", "get_performance", "get_run"}:
                assert reply.json["status"] == "ready", op.name
            observed.append(op.name)
    assert sorted(observed) == sorted(op.name for op in reads) and len(set(observed)) >= 54
    print("SQL_READER_GET", len(observed), sorted(observed))


def test_restricted_analytics_sql(_disposable, principals, tmp_path):  # noqa: F811
    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    pipeline_id = _published(roles, scope, path)
    reader = principals["reader"]
    with _disposable.transaction() as cur:
        cur.execute(f"ALTER ROLE [focus_app_command] ADD MEMBER [{reader.user}]")
    try:
        web = replace(
            roles["app"],
            settings=replace(roles["app"].settings, role="web"),
            repositories=RuntimeRepositories(reader),
        )
        client = create_app(services=web).test_client()
        for role, expected in (("signer", 0), ("app", 0), ("reader", 0), ("evaluator", 1)):
            with principals[role].transaction() as cur:
                cur.execute(
                    "SELECT HAS_PERMS_BY_NAME('focus.TwinCell','OBJECT','INSERT'), HAS_PERMS_BY_NAME('focus.TwinBuild','OBJECT','INSERT')"
                )
                assert tuple(int(v or 0) for v in cur.fetchone()) == (expected, expected), role
        _check_twin(roles["evaluator"], client)
        explanation_id = _check_explanation(roles["app"], client)
        ids = _check_scenario(roles["app"], client, scope)
    finally:
        with _disposable.transaction() as cur:
            cur.execute(f"ALTER ROLE [focus_app_command] DROP MEMBER [{reader.user}]")
    evaluation, evidence, _ = _proposal(roles["evaluator"])
    assert history.append(roles["evaluator"], evaluation, evidence).appended
    with _logins(_disposable, _target(), roles["app"].settings) as stores:
        _successful_reads(
            stores["reader"],
            roles["app"],
            {**ids, "pipeline_id": pipeline_id, "explanation_id": explanation_id},
        )
