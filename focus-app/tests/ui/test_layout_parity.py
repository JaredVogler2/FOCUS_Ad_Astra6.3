"""Read all marked facts in both modes, on the same immutable demo cut."""

import pytest

from tests.ui.check_workflows import LAYOUTS, VIEWS_27, login, navigate
from tests.ui.test_pooled import pooled_host, svc, test_pooled_score_matches_shift_and_rollup

__all__ = ("pooled_host", "svc", "test_pooled_score_matches_shift_and_rollup")


def test_layout_parity(page, dashboard_demo):
    login(page, dashboard_demo, "manager")
    for view in VIEWS_27:
        readings = []
        for layout in LAYOUTS:
            surface = navigate(page, dashboard_demo, layout, view)
            readings.append(
                surface.locator("[data-metric],td[data-value],.focus-chart td").all_text_contents()
            )
        assert readings[0] == readings[1], view


@pytest.mark.parametrize("width", (375, 390, 820, 1280))
def test_delayed_rows_match_after_both_summaries(page, pooled_host, width):
    """Hold each real job response across the first usable frame."""
    from playwright.sync_api import expect

    from tests.ui.check_workflows import settled
    from tests.ui.test_shell import _loaded

    assert (
        page.request.post(
            pooled_host + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
        ).status
        == 303
    )
    page.set_viewport_size({"width": width, "height": 900})
    pending = []
    page.route("**/api/v1/performance/jobs?*", lambda route: pending.append(route))
    rows = []
    for layout in LAYOUTS.values():
        with page.expect_request("**/api/v1/performance/jobs?*"):
            page.goto(
                pooled_host
                + layout
                + "#rollups?level=business_unit&period=shift&date=2026-10-26&shift=1"
            )
        view = _loaded(page, "rollups")
        expect(view).to_have_attribute("data-job-state", "loading")
        expect(view.locator(".period-value")).to_have_text("60.0")
        jobs = view.get_by_test_id("performance-jobs")
        expect(jobs).to_have_count(0)
        assert len(pending) == 1
        pending.pop().continue_()
        settled(view)
        rows.append(jobs.locator("tbody tr").all_text_contents())
        assert rows[-1]
    assert rows[0] == rows[1]
