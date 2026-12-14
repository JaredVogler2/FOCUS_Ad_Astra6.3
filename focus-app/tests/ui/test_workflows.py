"""Cross-view checks and the workflow tests required by the stage gate."""

from playwright.sync_api import expect

from tests.ui.check_workflows import VIEWS_27, login, navigate
from tests.ui.test_management_views import test_gap_drilldown, test_objective_panel_matches_api
from tests.ui.test_planning_views import test_capacity_what_if_workflow
from tests.ui.test_reports_claims import (
    claims_site,
    manual_published,
    manual_web,
    mechanic,
    published,
    site,
    test_claim_then_review_workflow,
    test_mechanic_view,
)
from tests.ui.test_shell import (
    address,
    evaluated,
    publication,
    test_performance_drilldown,
    test_unknown_exact_formatters,
)
from tests.ui.test_shift_performance import (
    test_amendment_requires_feasible_work_and_version,
    test_explanation_queues_visible_work_with_trackable_run,
)
from tests.ui.test_shiftbook_gantt import test_shiftbook_export
from tests.ui.test_support_views import test_ie_view

__all__ = (
    "address",
    "claims_site",
    "evaluated",
    "manual_published",
    "manual_web",
    "mechanic",
    "publication",
    "published",
    "site",
    "test_amendment_requires_feasible_work_and_version",
    "test_capacity_what_if_workflow",
    "test_claim_then_review_workflow",
    "test_explanation_queues_visible_work_with_trackable_run",
    "test_gap_drilldown",
    "test_ie_view",
    "test_mechanic_view",
    "test_objective_panel_matches_api",
    "test_performance_drilldown",
    "test_shiftbook_export",
    "test_unknown_exact_formatters",
)


def test_keyboard(page, dashboard_demo):
    login(page, dashboard_demo, "manager")
    for view in VIEWS_27:
        node = navigate(page, dashboard_demo, "ios", view)
        expect(node.locator("h1")).to_be_focused()
        focusable = node.locator(
            "a[href]:visible,button:enabled:visible,input:enabled:visible,select:enabled:visible,summary:visible,[tabindex='0']:visible"
        )
        if focusable.count():
            page.keyboard.press("Tab")
            assert page.evaluate("""() => {
                const a=document.activeElement, r=a.getBoundingClientRect();
                const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
                return a.closest("#view-host") && a.matches(":focus-visible") &&
                  (a===hit || a.contains(hit)) && getComputedStyle(a).outlineStyle!=="none";
            }"""), (view, page.evaluate("document.activeElement.outerHTML.slice(0,160)"))
    page.set_viewport_size({"width": 390, "height": 900})
    navigate(page, dashboard_demo, "classic", "team-lead")
    page.locator(".skip").focus()
    expect(page.locator(".skip")).to_be_focused()
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    expect(page.locator("#menu-toggle")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#menu-toggle")).to_be_focused()
    # Classic uses the drawer. iOS also has a horizontal view selector.
    navigate(page, dashboard_demo, "ios", "team-lead")
    page.locator("#menu-toggle").focus()
    for _ in range(12):
        page.keyboard.press("Tab")
        if page.locator(".view-chip:focus").count():
            break
    expect(page.locator(".view-chip:focus")).to_have_count(1)
