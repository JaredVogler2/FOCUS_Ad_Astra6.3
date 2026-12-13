"""A synthetic display receipt requires a real manager view of the signed fleet."""

import json
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.config import load_settings
from focus.data.sql_store import SqlStore
from focus.web.app import create_app
from focus.web.read_model_guard import bind_plan
from focus.web.security import DEMO_PERSONAS, RequestContext
from tests.integration.test_no_artifact_decode import published_web
from tools import benchmark_display as display

__all__ = ("published_web",)


@pytest.fixture(scope="module")
def inputs(published_web):
    web, _ = published_web
    ctx = RequestContext(DEMO_PERSONAS["manager"], web.settings, web, "bench-display")
    active = bind_plan(ctx)
    forecast = bind_plan(ctx, "FORECAST")
    assert active.status == forecast.status == "ready"
    report = {
        "scope": ctx.scope_key,
        "source_run_id": active.source_run_id,
        "executable_plan_id": active.plan_id,
        "forecast_plan_id": forecast.plan_id,
        "manifest_sha": active.manifest_sha,
    }
    return web, report


def test_manager_browser_verifies_table_and_signed_binding(inputs):
    web, report = inputs
    receipt = display._observe(web, report, 6)
    assert json.loads(json.dumps(receipt)) == {
        "observed_utc": web.clock.now().isoformat(),
        "plan_id": report["executable_plan_id"],
        "manifest_sha": report["manifest_sha"],
        "rows": 6,
        "synthetic": True,
    }


def test_display_rejects_wrong_receipts_before_reporting_success(inputs):
    web, report = inputs
    client = create_app(services=web).test_client()
    assert client.post("/auth/demo-login", data={"persona": "manager"}).status_code == 303
    context = client.get("/api/v1/context").json["data"]
    fleet = client.get("/api/v1/fleet").json
    assert len(display._verify_binding(context, fleet, report, 6)) == 6
    for field in ("source_run_id", "executable_plan_id", "forecast_plan_id", "manifest_sha", "scope"):
        with pytest.raises(ValueError):
            display._verify_binding(context, fleet, {**report, field: "x" * 64}, 6)
    with pytest.raises(ValueError, match="DISPLAY_NOT_VERIFIED"):
        display._verify_binding(context, {**fleet, "status": "stale"}, report, 6)
    with pytest.raises(ValueError, match="FLEET_INCOMPLETE"):
        display._verify_binding(context, fleet, report, 50)
    planes = fleet["data"]["aircraft"]
    planes[0]["line"] = planes[1]["line"]
    with pytest.raises(ValueError, match="FLEET_INCOMPLETE"):
        display._verify_binding(context, fleet, report, 6)
    with pytest.raises(ValueError, match="DISPLAY_INCOMPLETE"):
        display._verify_rows(planes, [])
    with pytest.raises(ValueError, match="DISPLAY_ROW_MISMATCH"):
        display._verify_rows(planes, [{}] * 6)


def test_benchmark_refuses_fixture_fallback_or_elevated_sql_reader(tmp_path):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "web"})
    with pytest.raises(ValueError, match="DISPOSABLE_READER_REQUIRED"):
        display.verify_display(None, cfg, None, None, {}, 50)
    store = Mock(spec=SqlStore)
    store.factory = SimpleNamespace(settings=cfg)
    store.resolve.return_value = "[focus].[CandidatePlan]"
    with pytest.raises(ValueError, match="DISPOSABLE_READER_REQUIRED"):
        display._verify_reader(store, cfg)
    store.transaction.assert_not_called()
    store.factory.settings = replace(cfg, sql_host="127.0.0.1")
    cursor = Mock()
    store.transaction.return_value = nullcontext(cursor)
    for permissions in ((None, 0, 0, 0), (0, 0, 0, 0), (1, 1, 0, 0), (1, 0, 1, 0), (1, 0, 0, 1)):
        cursor.fetchone.return_value = permissions
        with pytest.raises(ValueError, match="RESTRICTED_APP_READER_REQUIRED"):
            display._verify_reader(store, cfg)
    cursor.fetchone.return_value = (1, 0, 0, 0)
    display._verify_reader(store, cfg)


def test_render_checks_preserve_unknowns_and_decimal_rounding():
    assert display._money(None) == "unknown"
    assert display._money("0.00") == "$0.00"
    assert display._money("1056600.50") == "$10,566.00"
    assert display._money("1056601.50") == "$10,566.02"
