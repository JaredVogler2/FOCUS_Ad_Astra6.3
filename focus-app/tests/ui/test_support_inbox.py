"""Exercise the real report intake, evaluation, scoped UI and review handoff."""

from dataclasses import replace

from playwright.sync_api import expect

from focus.clock import FixedClock
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from tests.integration.test_publication_service import role
from tests.integration.test_shift_evaluation import AT
from tests.integration.test_support_inbox import _add_reports
from tests.ui.test_shell import browser, page, publication
from tests.ui.test_support_views import _open

__all__ = ("browser", "page", "publication")


def test_review_from_inbox_is_explicit_and_limited_to_ie(page, publication):
    address, worker = publication
    _add_reports(role(worker, "web"))
    evaluator = replace(role(worker, "evaluator"), clock=FixedClock(AT))
    evaluate_cut(evaluator, AT, run=collect_observations(evaluator, AT))
    submitted = []
    page.on(
        "request",
        lambda r: submitted.append(r) if r.method == "POST" and r.url.endswith("/ie-reviews") else None,
    )
    page.set_viewport_size({"width": 390, "height": 900})
    view = _open(page, address, "ie", "inbox")
    reports = view.get_by_test_id("support-reports")
    expect(reports.locator("tbody tr")).to_have_count(5)
    expect(reports).to_contain_text("<b>at station</b>")
    expect(reports.locator("b")).to_have_count(0)
    dependency = reports.locator("tbody tr").filter(has_text="Incorrect dependency")
    expect(dependency.locator("[data-field=issue] a")).to_have_count(1)
    unknown = reports.locator("tbody tr").filter(has_text="Unidentified predecessor")
    expect(unknown.locator("[data-field=issue] a")).to_have_count(0)
    dependency.get_by_role("button", name="Propose review").click()
    form = view.get_by_test_id("ie-proposal")
    expect(form.get_by_label("Proposal kind")).to_have_value("PRECEDENCE")
    form.get_by_role("button", name="Cancel").click()
    timing = view.get_by_test_id("support-overruns")
    expect(timing).to_contain_text("DEMO-1301-A1")
    expect(timing.locator("[data-field=elapsed]").last).to_contain_text("124 min")
    expect(timing.locator("[data-field=elapsed]").last).to_contain_text("Over by 4 min")
    timing.get_by_role("button", name="Propose review").click()
    expect(form.get_by_label("Proposal kind")).to_have_value("DURATION")
    expect(form.get_by_label("Reason")).to_have_value("")
    assert not submitted
    view.get_by_label("Shift", exact=True).select_option("2")
    expect(view).to_contain_text("No matching reports")
    expect(view.get_by_test_id("support-overruns")).to_have_count(0)
    view = _open(page, address, "me", "inbox")
    expect(view.get_by_test_id("support-reports").locator("tbody tr")).to_have_count(5)
    expect(view.get_by_role("button", name="Propose review")).to_have_count(0)
    expect(view.get_by_test_id("support-overruns")).to_have_count(0)
