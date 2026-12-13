"""Read-only, responsive synthetic floor dashboard outside the production view registry."""

import pytest
from playwright.sync_api import expect

from tests.integration.test_sim_api import VIEWS, app_for_study, seed_study
from tests.ui.test_shell import _serve


@pytest.fixture
def study(tmp_path):
    seed_study(tmp_path / "fleet.db")
    yield from _serve(app_for_study(tmp_path))


def _manager(page, address):
    assert (
        page.request.post(
            address + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
        ).status
        == 303
    )


@pytest.mark.parametrize(("path", "width"), [("/simulation", 1280), ("/simulation/ios", 390)])
def test_simulation_all_operations(page, study, path, width):
    _manager(page, study)
    page.set_viewport_size({"width": width, "height": 860})
    calls = []
    page.on("request", lambda r: calls.append(r.url) if "/api/v1/" in r.url else None)
    page.goto(study + path)
    expect(page.get_by_role("heading", name="Floor simulation")).to_be_visible()
    expect(page.locator(".simulation .eyebrow")).to_contain_text("DEMONSTRATION")
    for name in ["overview", *sorted(VIEWS - {"overview"})]:
        page.locator(f'#sim-sections a[href="#{name}"]').click()
        expect(page.get_by_test_id("sim-" + name)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if name == "performance":
            expect(page.get_by_test_id("sim-performance")).to_contain_text("No score")
            expect(page.get_by_test_id("sim-performance")).to_contain_text("72.5")
            scores = page.locator(".sim-scores")
            expect(scores.get_by_role("meter")).to_have_count(1)
            expect(scores.get_by_role("meter")).to_have_attribute("value", "72.5")
            expect(scores.get_by_text("No score")).to_be_visible()
            expect(scores.get_by_role("link", name="PROD-01")).to_have_attribute(
                "href", "#dispatch?shift_id=DEMO%3A2026-10-26%3AS1&team=PROD-01"
            )
        if name == "gantt":
            expect(page.locator("#sim-view figure")).to_be_visible()
        if name == "profile":
            expect(page.locator("#sim-view")).to_contain_text("0.15")
    assert calls and all("/api/v1/sim/" in url for url in calls)
    page.locator('#sim-sections a[href="#capacity"]').click()
    page.get_by_label("Team", exact=True).select_option("PROD-02")
    expect(page.get_by_test_id("sim-capacity")).not_to_contain_text("PROD-01")
    page.locator("#sim-layout").click()
    expect(page.get_by_label("Team", exact=True)).to_have_value("PROD-02")


def test_not_run_and_outdated_pages(page, tmp_path):
    for address in _serve(app_for_study(tmp_path)):
        _manager(page, address)
        page.goto(address + "/simulation")
        expect(page.locator('[data-reason="SIMULATION_NOT_RUN"]')).to_be_visible()
        expect(page.locator(".sim-command")).to_contain_text("python -m focus.sim.runner")
        (tmp_path / "fleet.db").write_text("outdated")
        page.get_by_role("button", name="Check again").click()
        expect(page.locator('[data-reason="SIMULATION_SCHEMA_OUTDATED"]')).to_be_visible()
