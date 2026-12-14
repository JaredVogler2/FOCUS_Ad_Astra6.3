"""Reference 11 §§6–8. Regenerate the catalog from the specification with
python -m tests.integration.test_api_registry
"""

import json
import re
from pathlib import Path

import pytest

from focus.config import SUPPORT_GRANTS, load_settings
from focus.mcp.catalog import catalog
from focus.web.app import create_app
from focus.web.envelope import ApiError
from focus.web.operations import REGISTRY, WORKER_KINDS, validate_body, validate_parameters

_APP = Path(__file__).resolve().parents[2]
_REFERENCE = _APP.parent / "docs/reference/11_UI_AND_API.md"
_FIXTURE = _APP / "tests/fixtures/api_operations.json"
_READERS = sorted(
    [
        "reader",
        "team_lead",
        "mechanic",
        "IE",
        "ME",
        "fulfillment",
        "supply_chain",
        "QA",
        "excusal_decider",
        "scenario_planner",
        "manager",
        "source_worker",
        "signer",
    ]
)


def _grants(field, previous):
    if field == "same":
        return previous
    if field == "public":
        return None
    if field.startswith("requester or "):
        # Authenticated route. The repository checks row ownership.
        return []
    if field.startswith("ALL") or field == "all readers":
        return _READERS
    return sorted(field.split(", "))


def _parse_reference():
    text = _REFERENCE.read_text(encoding="utf-8")
    operations = []
    grants = None
    section = text.split("## 6. Commands\n")[1].split("### 7.7 ")[0]
    for row in section.splitlines():
        if row.startswith("| POST |"):
            method, path, name, grant, *_ = row.strip("| ").split(" | ")
        elif row.startswith("| `/"):
            cells = row.strip("| ").split(" | ")
            path, name = cells[:2]
            method = "GET"
            if len(cells) == 6:
                grant = cells[2]
            else:
                assert len(cells) == 5
                # The IE read's grant list is in parentheses beside the operation.
                name, _, special = name.partition(" (")
                grant = special.removesuffix(")") or "ALL"
        else:
            continue
        grants = _grants(grant, grants)
        operations.append(
            {
                "method": method,
                "path": path.strip("`"),
                "name": name.strip("`"),
                "grants": grants,
                "success_status": 202 if method == "POST" and "cancel" not in name else 200,
            }
        )
    # §7.7 lists the eleven stage 30 synthetic reads in prose.
    simulation = text.split("11 read operations: ", 1)[1].split(") belong", 1)[0]
    for name in simulation.split(","):
        view = name.strip()
        operations.append(
            {
                "method": "GET",
                "path": f"/sim/{view}",
                "name": f"get_sim_{view}",
                "grants": _READERS,
                "success_status": 200,
            }
        )
    return sorted(operations, key=lambda op: op["name"])


if __name__ == "__main__":
    _FIXTURE.parent.mkdir(exist_ok=True)
    _FIXTURE.write_text(json.dumps(_parse_reference(), indent=2) + "\n", encoding="utf-8")


def test_registry_matches_reference():
    expected = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    if _REFERENCE.exists():  # The application is also tested as a standalone root.
        assert _parse_reference() == expected
    assert len(expected) == len(REGISTRY) == 64
    assert REGISTRY["get_support_inbox"].grants == SUPPORT_GRANTS
    assert expected == [
        {
            "method": op.method,
            "path": op.path,
            "name": op.name,
            "grants": sorted(op.grants) if op.grants is not None else None,
            "success_status": op.success_status,
        }
        for op in sorted(REGISTRY, key=lambda op: op.name)
    ]
    assert {op.name for op in REGISTRY if op.success_status == 202} == WORKER_KINDS.keys() - {
        "test_enqueue"
    }
    for op in REGISTRY:
        assert op.read_models and len(set(op.read_models)) == len(op.read_models)
        assert op.data_schema["type"] == "object" and op.data_schema["properties"]
        if not op.read_only:
            assert op.body_schema["additionalProperties"] is False


def test_mcp_catalog_complete():
    listing = catalog(REGISTRY)
    tools = {v["name"]: v for v in listing["tools"]}
    assert len(tools) == 54
    assert tools.keys() == {op.name for op in REGISTRY if op.read_only}
    assert {r["uri"] for r in listing["resources"]} == {
        "focus://context",
        "focus://fleet",
        "focus://performance",
        "focus://twin",
        "focus://objective",
    }
    assert {r["uriTemplate"] for r in listing["resourceTemplates"]} == {
        "focus://aircraft/{line}",
        "focus://jobs/{job_id}",
        "focus://plans/{plan_id}",
        "focus://runs/{run_id}",
        "focus://scenarios/{scenario_id}",
        "focus://explanations/{explanation_id}",
    }
    for name, tool in tools.items():
        op = REGISTRY[name]
        schema = tool["inputSchema"]
        assert schema["properties"] == op.path_schema["properties"] | op.query_schema["properties"]
        assert schema["required"] == op.path_schema["required"] + op.query_schema["required"]
        assert schema["additionalProperties"] is False
        assert tool["annotations"]["readOnlyHint"]
        schema["properties"].clear()  # Clients cannot mutate registry metadata through discovery.
        assert set(op.path_schema["properties"]) == set(re.findall(r"\{(\w+)\}", op.path))


def test_pagination_matches_documented_queries():
    assert {op.name for op in REGISTRY if "cursor" in op.query_schema["properties"]} == {
        "list_pipeline_runs",
        "list_source_runs",
        "list_readiness_gaps",
        "list_jobs",
        "get_standards",
        "get_shortages",
        "get_budget",
        "get_history",
        "get_support_inbox",
        *{op.name for op in REGISTRY if op.path.startswith("/sim/")},
    }
    for op in REGISTRY:
        if "cursor" in op.query_schema["properties"]:
            assert validate_parameters(op, {}, {"limit": "500"}) == {"limit": 500}
            for invalid in ({"cursor": "x" * 2049}, {"limit": "501"}, {"limit": "0"}):
                with pytest.raises(ApiError, match="INVALID_PARAMETER"):
                    validate_parameters(op, {}, invalid)
    assert validate_parameters(REGISTRY["get_performance_jobs"], {}, {"limit": "25"}) == {"limit": 25}
    with pytest.raises(ApiError, match="INVALID_PARAMETER"):
        validate_parameters(REGISTRY["get_performance_jobs"], {}, {"cursor": "ignored"})


@pytest.mark.parametrize(
    "name, path, params",
    [
        ("get_aircraft", {"line": "0"}, {}),
        ("get_aircraft", {"line": "0001"}, {}),
        ("get_aircraft", {"line": "1000000"}, {}),
        ("list_jobs", {}, {"line": "-1"}),
        ("get_performance_rollup", {}, {"from": "2026-02-29"}),
        ("get_performance_rollup", {}, {"date": "20261201"}),
        ("get_team_lead", {}, {"shift": "4"}),
        ("get_support_inbox", {}, {"shift": "0"}),
        ("get_support_inbox", {}, {"date": "2026-02-29"}),
        ("get_support_inbox", {}, {"line": "0"}),
        ("get_criticality", {}, {"purpose": "SCENARIO"}),
        ("list_readiness_gaps", {}, {"scope": "*"}),
        ("get_fleet", {}, {"scope": "TEAM"}),
        ("get_job", {"job_id": "ASG-" + "e" * 64}, {}),
    ],
)
def test_invalid_parameters(name, path, params):
    with pytest.raises(ApiError, match="INVALID_PARAMETER"):
        validate_parameters(REGISTRY[name], path, params)


def test_dates_and_nested_schemas():
    op = REGISTRY["create_scenario"]
    body = {
        "idempotency_key": "fixture-scenario:1",
        "source_run_id": "RUN-" + "e" * 64,
        "budget_seconds": 10,
        "changes": [
            {"type": "virtual_staffing", "team": "PROD-A", "shift": 1, "date": "2028-02-29", "add": 2},
            {"type": "daily_cost", "line": 12, "daily_rate_cents": 10**12},
            {"type": "duration_statistic", "statistic": "P75"},
            {"type": "calendar_day", "line": 12, "date": "2028-03-01", "status": "WORKING"},
            {"type": "travel_minutes", "changed_aircraft_minutes": 0},
            {"type": "task_priority", "job_id": "JOB-" + "e" * 64, "rank": 20},
            {
                "type": "eta_forecast",
                "release_id": "REL-" + "b" * 64,
                "forecast_at": "2028-03-01T00:00:00-05:00",
            },
        ],
    }
    assert validate_body(op, body) == body
    for invalid in (
        {"type": "not_a_change"},
        {"type": "travel_minutes", "changed_aircraft_minutes": True},
        body["changes"][0] | {"add": "3"},
        body["changes"][0] | {"add": 11},
        body["changes"][0] | {"role": "manager"},
        body["changes"][0] | {"_server": {}},
        body["changes"][1] | {"daily_rate_cents": 10**12 + 1},
        body["changes"][-1] | {"forecast_at": "2028-03-01T00:00:00"},
        body["changes"][-1] | {"forecast_at": "2028-03-01T00:00:00+00:70"},
        body["changes"][-1] | {"forecast_at": "2028-03-01T25:00:00Z"},
    ):
        with pytest.raises(ApiError, match="UNSUPPORTED_CHANGE"):
            validate_body(op, {**body, "changes": [invalid]})
    for bad in (0, True, 1.1, "250", None):
        with pytest.raises(ApiError, match="INVALID_BODY"):
            validate_body(op, body | {"budget_seconds": bad})


def test_dispatch_and_explanation_lists_are_bounded_and_unique():
    ids = [f"ASG-{n:064x}" for n in range(51)]
    body = {"idempotency_key": "dispatch:1", "plan_id": "PLN-" + "3" * 64}
    for op_name, key, limit in (
        ("create_dispatch_check", "assignment_ids", 50),
        ("create_explanation", "candidate_ids", 20),
    ):
        op = REGISTRY[op_name]
        assert validate_body(op, {**body, key: ids[:limit]})[key] == ids[:limit]
        for invalid in ([], [ids[0], ids[0]], ["x"], [False]):
            with pytest.raises(ApiError, match="INVALID_BODY"):
                validate_body(op, {**body, key: invalid})
        with pytest.raises(ApiError) as failure:
            validate_body(op, {**body, key: ids[: limit + 1]})
        assert failure.value.http_status == 422
        assert failure.value.code == (
            "TOO_MANY_CANDIDATES" if key == "candidate_ids" else "INVALID_BODY"
        )


def _check_output(schema, value, at):
    """Check the field types in actual JSON, including nested nullable measurements."""
    if "oneOf" in schema:
        for branch in schema["oneOf"]:
            try:
                _check_output(branch, value, at)
            except AssertionError:
                continue
            return
        pytest.fail(f"{at}: no matching output shape")
    kinds = {
        str: "string",
        int: "integer",
        type(None): "null",
        list: "array",
        dict: "object",
        bool: "boolean",
    }
    expected = schema["type"]
    assert kinds[type(value)] in ([expected] if isinstance(expected, str) else expected), at
    if type(value) is dict:
        assert set(schema.get("required", ())) <= value.keys(), at
        fields = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            assert value.keys() <= fields.keys(), at
        for key in fields.keys() & value.keys():
            _check_output(fields[key], value[key], f"{at}.{key}")
    elif type(value) is list and "items" in schema:
        for row in value:
            _check_output(schema["items"], row, f"{at}[]")


def _tool(client, name, params, headers):
    body = {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 1,
        "params": {"name": name, "arguments": params},
    }
    response = client.post("/mcp", json=body, headers=headers)
    assert response.status_code == 200
    return response.json


def test_tools_call_matches_rest(tmp_path):
    """Use a durable plan and observed shift, including restricted economics and missing resources."""
    from dataclasses import replace

    from focus.clock import FixedClock
    from focus.performance import score
    from focus.performance.collection import collect_observations
    from tests.integration.test_no_artifact_decode import read_params
    from tests.integration.test_performance_rollup import LATE, SHIFT
    from tests.integration.test_pipeline_flow import progress, setup
    from tests.integration.test_publication_service import role

    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager", "signer", "app", "stager", "signer", "app")
    svc = replace(role(ctx[0], "evaluator"), clock=FixedClock(LATE))
    collect_observations(svc, LATE)
    score.evaluate_shift("PROD-A", SHIFT, LATE, svc)
    settings = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_MCP_ENABLED": "true"})
    client = create_app(settings, clock=svc.clock).test_client()
    for persona in ("manager", "lead-prod-a"):
        assert client.post("/auth/demo-login", data={"persona": persona}).status_code == 303
        context = client.get("/api/v1/context").json["data"]
        headers = {"X-CSRF-Token": context["csrf_token"]}
        keys = {
            "pipeline_id": ctx[1].pipeline_id,
            "source_run_id": context["source"]["run_id"],
            "plan_id": context["plans"]["EXECUTABLE"]["plan_id"],
            "job_id": client.get("/api/v1/jobs?team=PROD-A&limit=1").json["data"]["jobs"][0]["job_id"],
        }
        for op in REGISTRY:
            if not op.mcp_tool:
                continue
            path, query = read_params(op, persona, ids=keys)
            if op.name == "get_performance" and persona == "manager":
                del query["team"]  # the manager receives the pooled shift and diagnostics
            rest = client.get("/api/v1" + op.path.format(**path), query_string=query)
            mcp = _tool(client, op.name, path | query, headers)
            assert rest.status_code in (200, 403, 404), (persona, op.name, rest.json)
            if rest.status_code != 200:
                assert mcp["error"]["data"]["error"]["code"] == rest.json["error"]["code"]
                continue
            expected = rest.json
            if op.name == "get_context":
                expected["data"]["csrf_token"] = None
                assert context["csrf_token"] not in json.dumps(mcp)
            if op.name == "get_performance":
                assert expected["data"]["team"] == (None if persona == "manager" else "PROD-A")
                assert {"swap", "executability"} <= expected["data"]["diagnostics"].keys()
            _check_output(op.data_schema, expected["data"], op.name)
            assert mcp["result"]["structuredContent"] == expected, (persona, op.name)
            assert json.loads(mcp["result"]["content"][0]["text"]) == expected
        for op in REGISTRY:
            if not op.mcp_resource:
                continue
            # A resource URI carries only the path. Check parity including permission
            # and missing-resource results for a run/scenario the caller cannot see.
            path, _ = read_params(op, persona, ids=keys)
            rest = client.get("/api/v1" + op.path.format(**path))
            body = {
                "jsonrpc": "2.0",
                "method": "resources/read",
                "id": 2,
                "params": {"uri": op.mcp_resource.format(**path)},
            }
            rpc = client.post("/mcp", json=body, headers=headers).json
            if rest.status_code == 200:
                expected = rest.json
                if op.name == "get_context":
                    expected["data"]["csrf_token"] = None
                assert json.loads(rpc["result"]["contents"][0]["text"]) == expected
            else:
                assert rest.status_code in (403, 404), (persona, op.name, rest.json)
                assert rpc["error"]["data"]["error"]["code"] == rest.json["error"]["code"]
        # A command cannot be invoked as a tool, and MCP JSON types must match its own schema.
        for name, args in (("cancel_run", {}), ("list_jobs", {"limit": "5"})):
            assert _tool(client, name, args, headers)["error"]["code"] == -32602

    # Managers and leads tested the refusal above. Exercise the separate
    # engineering and logistics grants through both authorized transports.
    op = REGISTRY["get_support_inbox"]
    filters = {"date": "2026-10-26", "shift": 1, "limit": 3}
    for persona in ("me", "ie", "quality", "fulfillment", "supply"):
        assert client.post("/auth/demo-login", data={"persona": persona}).status_code == 303
        ctx = client.get("/api/v1/context").json["data"]
        headers = {"X-CSRF-Token": ctx["csrf_token"]}
        rest = client.get("/api/v1" + op.path, query_string=filters)
        assert rest.status_code == 200, (persona, rest.json)
        mcp = _tool(client, op.name, filters, headers)
        _check_output(op.data_schema, rest.json["data"], op.name)
        assert mcp["result"]["structuredContent"] == rest.json
        assert (rest.json["data"]["overruns"] is not None) == (persona == "ie")
