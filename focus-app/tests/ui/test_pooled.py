"""A59 UI parity using stored synthetic evaluations and both live HTTP surfaces."""

from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from focus.web.app import create_app
from tests.integration.test_performance_rollup import DAY, SHIFT, _save, svc
from tests.ui.test_shell import LAYOUTS, _loaded, _serve, browser, page

__all__ = ("browser", "page", "svc")


@pytest.fixture
def pooled_host(svc):
    _save(svc, "PROD-A", b=400, done=200)
    _save(svc, "PROD-B", b=100, done=100)
    # An unscored second shift exposes a leaked day/week filter.
    _save(svc, "PROD-A", number=2, gap=True)
    web = replace(svc, settings=replace(svc.settings, role="web"))
    yield from _serve(create_app(services=web))


def test_pooled_score_matches_shift_and_rollup(page, pooled_host):
    login = page.request.post(
        pooled_host + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
    )
    assert login.status == 303
    params = f"level=business_unit&period=shift&date={DAY.isoformat()}&shift=1&by=shift"
    previous = None
    for layout in LAYOUTS:
        with page.expect_response("**/api/v1/performance?*") as response:
            page.goto(pooled_host + layout + "#performance?shift_id=" + SHIFT)
        detail = _loaded(page, "performance")
        shift = response.value.json()["data"]
        assert shift["shift_id"] == SHIFT and shift["team"] is None
        assert {row["team"]: row["score"] for row in shift["goals"]} == {
            "PROD-A": "50.0",
            "PROD-B": "100.0",
        }
        pooled = shift["pooled"]
        assert pooled["score"] == "60.0"
        assert pooled["components"]["d"] == {"num": 500, "den": 1}
        assert pooled["components"]["cp"] == {"num": 300, "den": 1}
        headline = detail.locator("[data-metric=pooled-score]")
        expect(headline).to_contain_text(pooled["score"])
        expect(headline).not_to_contain_text("75.0")
        metrics = detail.locator("[data-metric]").all_text_contents()
        with page.expect_response("**/api/v1/performance/rollup?*") as response:
            page.goto(pooled_host + layout + "#rollups?" + params)
        rollup = _loaded(page, "rollups")
        assert parse_qs(urlsplit(response.value.url).query) == parse_qs(params)
        history = response.value.json()["data"]
        assert history["team_shifts"] == 2
        assert history["official"] == pooled
        headline = rollup.get_by_test_id("period-result")
        expect(headline).to_contain_text(pooled["score"])
        expect(headline).not_to_contain_text("75.0")
        metrics.extend(rollup.locator("[data-metric]").all_text_contents())
        assert previous is None or metrics == previous
        previous = metrics
