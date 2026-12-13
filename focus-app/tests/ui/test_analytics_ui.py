"""End-to-end interactions with stored, authorized analytic projections, without route mocks."""

import pytest
from playwright.sync_api import expect

from tests.analytics_demo import cli
from tests.integration.test_analytics_views import analytic_site, analytics_publication, drain
from tests.ui.check_workflows import login
from tests.ui.test_shell import _loaded, _serve

__all__ = ("analytic_site", "analytics_publication")


@pytest.fixture
def running(analytic_site):
    web, info, path = analytic_site
    host = _serve(web)
    try:
        yield next(host), web, info, path
    finally:
        host.close()


def _open(page, address, route, layout=""):
    page.goto(address + "/dashboard" + layout + "#" + route)
    return _loaded(page, route.split("?")[0])


def _result(page, site, endpoint):
    response = page.request.get(site + "/api/v1/" + endpoint)
    assert response.status == 200, response.json()
    return response.json()["data"]


def _dispatch(page, host, button, endpoint, web):
    with page.expect_response(
        lambda r: r.url.endswith("/api/v1/" + endpoint) and r.request.method == "POST"
    ) as submission:
        host.get_by_role("button", name=button, exact=True).click()
    assert submission.value.status == 202, submission.value.json()
    run = submission.value.json()["data"]
    assert run["status"] == "queued"
    return drain(web, run["run_id"])


def test_authorized_twin_filters_and_retained_revision(page, running):
    site, _, info, path = running
    cli(path, "twin", "--build")
    login(page, site, "lead-prod-a")
    for width, layout in ((375, ""), (1280, "/classic")):
        page.set_viewport_size({"width": width, "height": 880})
        twin = _open(page, site, "twin", layout)
        expect(twin).to_have_attribute("data-state", "ready")
        expect(twin).not_to_contain_text("PROD-B")
        expect(twin).to_contain_text("Conditional forecast")
        expect(twin).to_contain_text("Virtual duty")
        expect(twin).to_contain_text("FROZEN AT PUBLICATION")
        expect(twin.get_by_test_id("reconciliation")).to_contain_text("Passed")
        expect(twin.get_by_test_id("layer-PLANNED")).to_contain_text(info["team"])
        expect(twin.get_by_test_id("behind-station")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        twin.get_by_role("link", name="Pin this revision").click()
        expect(twin.get_by_role("link", name="Return to latest")).to_be_visible()
        key = _result(page, site, "twin")["twin_key"]
        assert key in page.url
        twin.get_by_label("Shift date").fill("2026-10-26")
        expect(twin).to_contain_text("Display date · 2026-10-26")
        twin.get_by_label("Shift", exact=True).select_option("1")
        expect(twin.get_by_label("Shift", exact=True)).to_have_value("1")
        expect(twin.get_by_test_id("layer-PLANNED")).to_contain_text(info["shift_id"])
        assert key in page.url


def test_explanation_followthrough(page, running):
    site, web, info, _ = running
    login(page, site, "lead-prod-a")
    view = _open(page, site, "team-lead?team=PROD-A&date=2026-10-26&shift=1")
    before = view.get_by_test_id("ranked-actions").locator("tbody tr").all_text_contents()
    receipt = _dispatch(page, view, "Why this order?", "explanations", web)
    data = _result(page, site, "explanations/" + receipt["explanation_id"])
    expect(view.get_by_test_id("explanation-items")).to_be_visible(timeout=10000)
    expect(view.locator(".shift-explanation")).to_contain_text("Deterministic")
    assert data["team"] == info["team"]
    assert view.get_by_test_id("explanation-items").locator("td[data-field='summary']").count() == len(
        data["items"]
    )
    expect(view.get_by_test_id("explanation-items")).to_contain_text(data["items"][0]["summary"])
    view.get_by_test_id("explanation-items").locator("summary").first.click()
    expect(view.get_by_test_id("explanation-items")).to_contain_text(
        data["items"][0]["claims"][0]["evidence_id"]
    )
    view.get_by_text("Audit hashes", exact=True).click()
    expect(view.locator(".shift-explanation")).to_contain_text(data["audit"]["request_sha"])
    assert view.get_by_test_id("ranked-actions").locator("tbody tr").all_text_contents() == before


def test_scenario_completion_and_price_mask(page, running):
    site, web, _, _ = running
    initial = login(page, site, "manager")
    scenario = _open(page, site, "scenario")
    scenario.locator("select[name=type]").select_option("travel_minutes")
    scenario.locator("input[name=changed_aircraft_minutes]").fill("15")
    scenario.locator("input[name=budget_seconds]").fill("120")
    receipt = _dispatch(page, scenario, "Run scenario", "scenarios", web)
    identifier = receipt["scenario_id"]
    expect(scenario.get_by_test_id("scenario-result")).to_be_visible(timeout=12000)
    assert identifier in page.url
    expect(scenario.locator('[data-metric="status"]')).to_have_text("Completed")
    expect(scenario.locator('[data-metric="baseline_valid"]')).to_have_text("Yes")
    expect(scenario.locator('[data-metric="scenario_valid"]')).to_have_text("Yes")
    expect(scenario).to_contain_text("Validation receipts")
    expect(scenario.get_by_test_id("scenario-result")).to_contain_text("Cost change")
    expect(scenario.get_by_test_id("scenario-result")).to_contain_text("$")
    expect(scenario).to_contain_text("SCENARIO ONLY")
    assert initial["plans"] == _result(page, site, "context")["plans"]
    login(page, site, "supply")
    view = _open(page, site, "scenario?scenario_id=" + identifier, "/classic")
    expect(view.get_by_test_id("scenario-result")).to_contain_text("Withheld")
    expect(view.get_by_test_id("scenario-result")).not_to_contain_text("$")
    expect(view.get_by_role("button", name="Run scenario")).to_have_count(0)
