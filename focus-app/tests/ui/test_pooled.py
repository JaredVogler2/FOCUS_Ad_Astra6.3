"""A59 UI parity using stored synthetic evaluations and both live HTTP surfaces."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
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


def test_period_grade_keeps_approved_dates_and_unknown_coverage(page, svc):
    """An inclusive custom range pools the actual shift owners and exact minutes."""

    _save(svc, "PROD-A", b=400, done=200, note="SPLIT")
    _save(svc, "PROD-B", day=DAY + timedelta(days=5), b=100, done=100)
    _save(svc, "PROD-A", day=DAY + timedelta(days=6), gap=True)
    _save(svc, "PROD-B", day=DAY + timedelta(days=7), b=0, done=0)

    web = replace(svc, settings=replace(svc.settings, role="web"))
    with contextmanager(_serve)(create_app(services=web)) as url:
        assert (
            page.request.post(
                url + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
            ).status
            == 303
        )
        prefix = url + "/dashboard#rollups?level=superintendent&node=SOUTH&period=custom&by=shift&"
        page.goto(prefix + "from=2026-10-26&to=2026-10-31")
        view = _loaded(page, "rollups")
        result = view.get_by_test_id("period-result")
        expect(result).to_contain_text("Superintendent · SOUTH")
        expect(result).to_contain_text("2026-10-26 – 2026-10-31")
        expect(result).to_contain_text("2 team-shifts · 0 unscored")
        expect(result.locator(".period-value")).to_have_text("60.0")
        expect(view.locator(".period-grade:visible")).to_have_count(1)
        expect(view.locator(".score-cell:visible")).to_have_count(0)
        view.get_by_text("Excused minutes and shift ownership", exact=True).click()
        expect(view.get_by_test_id("shift-ownership")).to_contain_text("SPLIT")
        expect(view.get_by_test_id("shift-ownership")).to_contain_text("PROD-A")
        expect(view.get_by_text("Attribution unavailable.")).to_have_count(2)
        view.get_by_label("To", exact=True).fill("2026-11-01")
        # A draft date cannot relabel the loaded result.
        expect(result).to_contain_text("2026-10-26 – 2026-10-31")
        view.get_by_role("button", name="Apply").click()
        expect(result).to_contain_text("No score — unknown")
        expect(result).to_contain_text("1 unscored")
        expect(view.locator(".period-grade,.period-value")).to_have_count(0)
        expect(view.get_by_test_id("partial")).to_be_hidden()
        view.get_by_text("Review the partial result", exact=True).click()
        expect(view.get_by_test_id("partial")).to_contain_text("Partial score · 60.0")
        page.goto(prefix + "from=2026-11-02&to=2026-11-02")
        expect(result).to_contain_text("No score — neutral")
        expect(view.locator(".period-grade,.period-value")).to_have_count(0)
        expect(view.get_by_test_id("partial")).to_have_count(0)
