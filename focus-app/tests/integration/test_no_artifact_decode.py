"""A87. Every registered GET, with known roles and no access to sealed planning bytes."""

from collections import Counter
from dataclasses import replace

import pytest

from focus.data.fixture_store import FixtureStore
from focus.web.app import create_app
from focus.web.operations import REGISTRY
from focus.web.security import DEMO_PERSONAS
from tests.integration.test_pipeline_flow import progress, setup
from tests.integration.test_publication_web import _FORBIDDEN, _monitor


def read_params(op, persona="manager", *, ids=None):
    keys = {
        "line": "1301",
        "job_id": "JOB-" + "f" * 64,
        "run_id": "WRK-" + "f" * 64,
        "source_run_id": "RUN-" + "f" * 64,
        "pipeline_id": "PIP-" + "f" * 64,
        "plan_id": "PLN-" + "f" * 64,
        "scenario_id": "SCN-" + "f" * 64,
        "explanation_id": "XPL-" + "f" * 64,
        **(ids or {}),
    }
    path = {k: keys[k] for k in op.path_schema["properties"]}
    query = {}
    props = op.query_schema["properties"]
    identity = DEMO_PERSONAS[persona]
    team = next(iter(identity.scope.teams), "PROD-A")
    if "team" in props:
        query["team"] = team
    if "person" in props:
        query["person"] = identity.scope.person or "DEMO-A1-05"
    if "shift_id" in props:
        query["shift_id"] = "DEMO:2026-10-26:S1"
    if "level" in props:
        query.update(level="team", node=team)
    if "limit" in props:
        query["limit"] = 5
    return path, query


def get(client, op, persona="manager", ids=None):
    path, query = read_params(op, persona, ids=ids)
    return client.get("/api/v1" + op.path.format(**path), query_string=query)


@pytest.fixture(scope="module")
def published_web(tmp_path_factory):
    svc, request = setup(tmp_path_factory.mktemp("web-26"))
    progress((svc, request), "source", "app", "stager", "signer", "app", "stager", "signer", "app")
    return replace(svc, settings=replace(svc.settings, role="web")), request.pipeline_id


def test_no_request_decodes_an_artifact(published_web, monkeypatch):
    svc, pid = published_web
    client = create_app(services=svc).test_client()
    client.post("/auth/demo-login", data={"persona": "manager"})
    current = client.get("/api/v1/context").get_json()["data"]
    assert current["plans"]["EXECUTABLE"]["manifest_ok"]
    ids = {
        "pipeline_id": pid,
        "plan_id": current["plans"]["EXECUTABLE"]["plan_id"],
        "source_run_id": current["source"]["run_id"],
    }
    ids["job_id"] = client.get("/api/v1/jobs?team=PROD-A&limit=1").json["data"]["jobs"][0]["job_id"]
    original = FixtureStore.get

    def only_projections(store, key):
        if key.startswith(("artifact:", "capture:", "publication:", "source:")):
            pytest.fail("Web tried to load a planning artifact through a journal")
        return original(store, key)

    monkeypatch.setattr(FixtureStore, "get", only_projections)
    counts = Counter()
    reads = [op for op in REGISTRY if op.read_only]
    with _monitor({}) as calls:
        for name, person in DEMO_PERSONAS.items():
            assert client.post("/auth/demo-login", data={"persona": name}).status_code == 303
            for op in reads:
                reply = get(client, op, name, ids)
                codes = {200}
                if (
                    op.grants
                    and op.grants.isdisjoint(person.grants)
                    or op.path.startswith("/sim/")
                    and not person.scope.all_teams
                ):
                    codes = {403}
                elif op.name in {"get_scenario", "get_explanation", "get_run", "get_performance"}:
                    codes = {404}
                elif op.name == "get_myday" and not person.scope.all_teams and not person.scope.person:
                    codes = {403}
                elif op.name in ("get_job", "get_myday", "get_aircraft"):
                    codes = {200, 404}
                assert reply.status_code in codes, (
                    name,
                    op.name,
                    reply.status_code,
                    reply.json.get("error"),
                )
                counts[reply.status_code] += 1
    assert sum(counts.values()) == len(reads) * len(DEMO_PERSONAS)
    assert not {fn.__qualname__ for fn in _FORBIDDEN if calls[fn.__qualname__]}
    print("WEB_ARTIFACT_GUARD", len(reads), len(DEMO_PERSONAS), dict(counts), "forbidden calls 0")
