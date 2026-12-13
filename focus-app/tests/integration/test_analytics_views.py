"""A167/A168. Real signed-in commands enqueue; only workers touch planning payloads."""

from contextlib import contextmanager
from dataclasses import replace
from shutil import copytree

import pytest

from focus import workers
from focus.codec import strict_loads
from focus.data import payloads, plan_store, snapshot_store, staging_snapshot
from focus.explanations import provider
from focus.publication import serializer
from focus.web.operations import REGISTRY
from tests.analytics_demo import app, cli, prepare
from tests.integration.test_api_registry import _check_output
from tests.integration.test_host import _login

ROOT = "/api/v1/"


@pytest.fixture(scope="session")
def analytics_publication(tmp_path_factory):
    path = tmp_path_factory.mktemp("analytic-publication")
    return path, prepare(path)


@pytest.fixture
def analytic_site(analytics_publication, tmp_path):
    published, info = analytics_publication
    copytree(published, tmp_path, dirs_exist_ok=True)
    return app(tmp_path), info, tmp_path


@contextmanager
def no_payloads():
    def forbidden(*args, **kwargs):
        pytest.fail("Web request opened an artifact, invoked a provider or drained a worker")

    with pytest.MonkeyPatch.context() as patch:
        for module in (payloads, plan_store, snapshot_store):
            patch.setattr(module, "decode_gzip", forbidden)
        for member in ("read_snapshot", "read_candidate", "read_stage", "read_model"):
            patch.setattr(plan_store.Plans, member, forbidden)
        for member in (
            "get",
            "get_verified",
            "get_scoped",
            "replay_verified",
            "replay_scoped",
            "replay_run",
        ):
            patch.setattr(snapshot_store.Snapshots, member, forbidden)
        patch.setattr(staging_snapshot, "load_staging_snapshot", forbidden)
        patch.setattr(serializer, "decode_plan", forbidden)
        patch.setattr(provider, "provider_for", forbidden)
        for impl in (
            provider.NoneProvider,
            provider.MockProvider,
            provider.RecordedProvider,
            provider.BcaiProvider,
        ):
            patch.setattr(impl, "respond", forbidden)
        patch.setattr(workers, "run_once", forbidden)
        yield


def drain(web, run_id):
    service = web.extensions["focus"]
    worker = replace(service, settings=replace(service.settings, role="app"))
    run = workers.run_once(worker, "app")
    assert run and run.run_id == run_id and run.status == "completed", (
        getattr(run, "status", None),
        getattr(run, "error_code", None),
    )
    return strict_loads(run.result_receipt)


def _queued(client, headers, endpoint, body):
    with no_payloads():
        post = client.post(ROOT + endpoint, headers=headers, json=body)
        assert post.status_code == 202, post.json
        ack = post.json["data"]
        assert ack["status"] == "queued" and ack["result_receipt"] is None
        assert client.get(ROOT + "runs/" + ack["run_id"]).json["data"]["attempts"] == 0
    return ack["run_id"]


def _read(client, path, name):
    with no_payloads():
        response = client.get(ROOT + path)
    assert response.status_code == 200, response.json
    body = response.json
    _check_output(REGISTRY[name].data_schema, body["data"], name)
    return body


def test_twin_served_without_full_load(analytic_site):
    web, info, path = analytic_site
    c = web.test_client()
    _login(c)
    missing = _read(c, "twin", "get_twin")
    assert missing["status"] == "unknown" and missing["reasons"][0]["code"] == "TWIN_NOT_BUILT"
    cli(path, "twin", "--build")
    built = _read(c, "twin", "get_twin")
    assert built["status"] == "ready", built.get("reasons")
    data = built["data"]
    assert built["plan_id"] == data["plan_id"] == info["executable_plan_id"]
    assert data["forecast_plan_id"] == info["forecast_plan_id"]
    assert data["source_run_id"] == info["source_run_id"]
    assert built["manifest"]["verified"] and data["reconciliation"]["ok"]
    assert data["reconciliation"]["checks"] and data["cells"]
    assert {"OBSERVED", "PLANNED", "FORECAST", "UNKNOWN"} == data["totals"].keys()
    assert data["frozen_recognition"]["label"] == "FROZEN_AT_PUBLICATION"
    assert data["behind_station"]["rows"]
    path = "twin?twin_key=" + data["twin_key"]
    history = _read(c, path, "get_twin")
    assert history["data"] == data and history["manifest"] == built["manifest"]
    assert c.get(ROOT + "twin?twin_key=" + ("a" * 64)).status_code == 404
    assert c.get(ROOT + "twin?twin_key=invalid").status_code == 400
    _login(c, "lead-prod-a")
    assert c.get(ROOT + path + "&team=PROD-B").status_code == 403
    scoped = _read(c, path + "&date=2026-10-26&shift=1", "get_twin")["data"]
    assert scoped["behind_station"]["display_date"] == "2026-10-26"
    assert scoped["cells"]
    for row in scoped["cells"] + scoped["frozen_recognition"]["by_cell"]:
        assert row["team"] == info["team"] and row["shift_id"] == info["shift_id"]
    assert "PROD-B" not in str(scoped)


def test_twin_failed_check_is_unknown(analytic_site):
    web, _, path = analytic_site
    cli(path, "twin", "--build")
    c = web.test_client()
    _login(c)
    data = _read(c, "twin", "get_twin")["data"]
    services = web.extensions["focus"]
    store = services.repositories.plans.store
    with store.transaction("twin:" + services.settings.scope_key) as document:
        cell = next(iter(document["cells"].values()))
        cell["Jobs"] += 1
    failed = _read(c, "twin?twin_key=" + data["twin_key"], "get_twin")
    assert failed["status"] == "unknown"
    assert failed["reasons"][0]["code"] == "TWIN_RECONCILIATION_FAILED"
    assert "stored_projection" in failed["reasons"][0]["message"]
    assert "cells" not in failed["data"] and "totals" not in failed["data"]


def test_explanation_command_enqueue_only(analytic_site):
    web, info, _ = analytic_site
    c = web.test_client()
    headers = _login(c, "lead-prod-a")
    body = {
        "plan_id": info["executable_plan_id"],
        "candidate_ids": info["candidate_ids"],
        "idempotency_key": "why-top-two",
    }
    run_id = _queued(c, headers, "explanations", body)
    receipt = drain(web, run_id)
    path = "explanations/" + receipt["explanation_id"]
    response = _read(c, path, "get_explanation")
    assert response["status"] == "ready" and response["plan_id"] == body["plan_id"]
    data = response["data"]
    assert data["outcome"] == "DETERMINISTIC" and data["provider"] == "none"
    assert {item["candidate_id"] for item in data["items"]} == set(info["candidate_ids"])
    assert all(item["summary"] and item["claims"] for item in data["items"])
    assert all(
        key not in str(data) for key in ("USD_cents", "line_marginal_day_cost", "PER-", "DEMO-A1")
    )
    assert data["team"] == info["team"] and data["shift_id"] == info["shift_id"]
    assert len(data["audit"]["request_sha"]) == 64
    recheck = _queued(
        c,
        headers,
        "dispatch-checks",
        {
            "plan_id": info["executable_plan_id"],
            "assignment_ids": info["candidate_ids"],
            "idempotency_key": "dispatch-reread",
        },
    )
    drain(web, recheck)
    stale = _read(c, path, "get_explanation")
    assert stale["status"] == "stale" and not stale["data"]
    assert stale["reasons"][0]["code"] == "DISPATCH_EVIDENCE_CHANGED"
    _login(c, "lead-prod-b")
    assert c.get(ROOT + path).status_code == 404


def test_scenario_read_visibility_and_enqueue_only(analytic_site):
    web, info, _ = analytic_site
    c = web.test_client()
    headers = _login(c)
    changes = [
        {"type": "daily_cost", "line": 1301, "daily_rate_cents": 9876543210},
        {"type": "travel_minutes", "changed_aircraft_minutes": 13},
    ]
    body = {
        "source_run_id": info["source_run_id"],
        "changes": changes,
        "budget_seconds": 120,
        "idempotency_key": "scenario-pricing",
    }
    run_id = _queued(c, headers, "scenarios", body)
    receipt = drain(web, run_id)
    path = "scenarios/" + receipt["scenario_id"]
    manager = _read(c, path, "get_scenario")["data"]
    assert manager["status"] == "COMPLETED" and manager["capability"] == "SCENARIO_ONLY"
    assert "9876543210" in str(manager["changes"])
    assert manager["baseline_valid"] and manager["scenario_valid"]
    assert manager["comparison"]["lines"] and manager["comparison"]["check_receipts"]
    lines = manager["comparison"]["lines"]
    assert any(item["baseline_cost_exact"] is not None for item in lines)
    for item in lines:
        for key in ("baseline", "scenario"):
            value = item[key + "_cost_exact"]
            if value is not None:
                assert set(value) == {"num", "den"} and value["den"] > 0
            else:
                assert item[key + "_cost_reasons"]
        assert "delta_cost_exact" in item
    summaries = _read(c, "scenarios", "list_scenarios")["data"]
    assert summaries["scenarios"][0]["scenario_id"] == receipt["scenario_id"]
    assert summaries["scenarios"][0]["changes_summary"]
    _login(c, "supply")
    limited = _read(c, path, "get_scenario")
    assert limited["reasons"][0]["code"] == "ECONOMICS_RESTRICTED"
    assert all(key not in str(limited) for key in ("daily_cost", "daily_rate_cents", "9876543210"))
    assert limited["data"]["changes"] == changes[1:]
    for row in limited["data"]["comparison"]["lines"]:
        assert row["baseline_cost"] is None and row["scenario_cost"] is None
        assert not any(key.endswith(("_cost_exact", "_cost_reasons")) for key in row)
    assert "9876543210" not in str(_read(c, "scenarios", "list_scenarios"))
    _login(c, "lead-prod-a")
    assert c.get(ROOT + path).status_code == 404
    assert _read(c, "scenarios", "list_scenarios")["data"]["scenarios"] == []
