"""Scoped report through worker and refreshed views under both grading policies."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from playwright.sync_api import expect

from focus.clock import FixedClock
from focus.data.plan_reads import PlanReads
from focus.performance import score
from focus.performance.collection import collect_observations
from focus.web.app import create_app
from focus.web.read_model_guard import bind_plan
from focus.web.security import DEMO_PERSONAS, RequestContext
from tests.integration.test_api_commands import (
    _as,
    _drain,
    _metadata,
    manual_published,
    manual_web,
    published,
    site,
)
from tests.ui.test_shell import _loaded, _login, _reply, _serve, address, browser, page

__all__ = ("address", "browser", "manual_published", "manual_web", "page", "published", "site")


def _submit(page, endpoint, caption, web):
    form = page.get_by_test_id(endpoint)
    action = form.get_by_role("button", name=caption, exact=True)
    with page.expect_response("**/api/v1/" + endpoint) as posted:
        action.click()
    assert posted.value.status == 202, posted.value.json()
    ack = posted.value.json()["data"]
    assert ack["status"] == "queued"
    expect(form.get_by_role("status")).to_contain_text(ack["run_id"])
    expect(action).to_be_disabled()
    receipt = _drain(_as(web, "evaluator"), ack["run_id"])
    return posted.value.request.post_data_json, receipt


def _worker(site, c):
    ctx = RequestContext(DEMO_PERSONAS["manager"], site.settings, site, "report-assignment")
    with PlanReads(site.repositories.plans.store, ctx.scope_key, bind_plan(ctx), None) as reader:
        crew = reader.crews(c.actions)[c.assignment]
    person = next(p["display_name"] for p in crew if not p["synthetic"])
    grants = {
        "subjects": {"worker": ["mechanic", "reader"]},
        "groups": {},
        "default": [],
        "scopes": {"worker": {"teams": [c.team], "person": person}},
    }
    settings = replace(site.settings, identity_provider="trusted_header", grants_json=grants)
    return replace(site, settings=settings), person


@pytest.fixture
def mechanic(site):
    c = _metadata(site)
    web, person = _worker(site, c)
    now = datetime(2026, 10, 26, 20, tzinfo=UTC)
    web = replace(web, clock=FixedClock(now))
    web.repositories.worker_runs.clock = web.clock
    evaluator = _as(web, "evaluator")
    collect_observations(evaluator, now)
    baseline = score.evaluate_shift(c.team, c.shift, now, evaluator)
    for url in _serve(create_app(services=web)):
        yield url, web, person, c, baseline


def test_mechanic_view(page, mechanic):
    address, web, person, c, baseline = mechanic
    page.set_viewport_size({"width": 375, "height": 812})
    page.set_extra_http_headers({web.settings.trusted_user_header: "worker"})
    page.goto(address + "/dashboard#mechanic?date=2026-10-26&person=another-person")
    view = _loaded(page, "mechanic")
    expect(view.locator("[data-metric=person]")).to_have_text(person)
    expect(view).to_contain_text("A report is recorded as a claim. It never earns credit.")
    form = view.get_by_test_id("reported-observations")
    expect(form).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert form.locator("textarea").get_attribute("maxlength") == "400"
    form.get_by_label("Notes").fill("Reported complete after the final fit.")
    reason = form.get_by_label("Completion or blocker")
    reason.select_option("PREDECESSOR")
    form.get_by_role("button", name="Send report").click()
    expect(form.get_by_label("Predecessor job ID")).to_be_focused()
    reason.select_option("COMPLETED")
    payload, receipt = _submit(page, "reported-observations", "Send report", web)
    assert payload["phase_id"].startswith("PHS-") and payload["job_id"].startswith("JOB-")
    assert "predecessor_job_id" not in payload and "reason" not in payload
    assert datetime.fromisoformat(payload["effective_at"]) == web.clock.now()
    assert receipt["kind"] == "REPORTED_COMPLETION" and receipt["verified"] is False
    expect(form.locator("textarea")).to_have_value("", timeout=15000)
    after = score.evaluate_shift(c.team, c.shift, web.clock.now(), _as(web, "evaluator"))
    assert baseline.score is not None
    assert (after.score, after.grade, after.components) == (
        baseline.score,
        baseline.grade,
        baseline.components,
    )
    reason.select_option("MISSING_KIT")
    form.get_by_label("Part, kit or tool number").fill("KIT-1301")
    form.get_by_label("Notes").fill("Kit missing at the rack.")
    payload, receipt = _submit(page, "reported-observations", "Send report", web)
    assert payload["item_ref"] == "KIT-1301" and payload["reason"] == "MISSING_KIT"
    assert receipt["routes"] == ["LSCC", "supply_chain"] and receipt["verified"] is False


@pytest.fixture
def claims_site(request):
    site = request.getfixturevalue(getattr(request, "param", "site"))
    for url in _serve(create_app(services=site)):
        yield url, site, _metadata(site)


def _claim(page, web, c, *, late_part=False, manual=True):
    claims = page.get_by_test_id("claims")
    claims.get_by_role("button", name="New claim" if manual else "New report").click()
    form = claims.get_by_test_id("disruption-claims")
    form.get_by_label("Affected work").select_option(c.unit)
    cause = form.get_by_label("Disruption cause")
    cause.select_option("SAME_TEAM_PREDECESSOR")
    expect(form.get_by_label("Predecessor job ID")).to_be_visible()
    cause.select_option("DURATION_OVERRUN")
    notes = form.get_by_label("Claim notes" if manual else "Report notes")
    submit = "Submit claim" if manual else "Submit report"
    notes.fill("Short")
    form.get_by_role("button", name=submit).click()
    expect(notes).to_be_focused()
    if late_part:
        cause.select_option("LATE_PART")
        if not manual:
            expect(form).to_contain_text("verified correction of an eTRAC hold on the wrong job")
        notes.fill("")
        form.get_by_label("Evidence ID").fill("b" * 64)
    else:
        if not manual:
            expect(form).to_contain_text("Industrial Engineering")
        notes.fill("A second fit check took longer than expected.")
    payload, receipt = _submit(page, "disruption-claims", submit, web)
    assert payload["goal_id"] == c.goal and payload["unit_ids"] == [c.unit]
    assert "predecessor_job_id" not in payload
    if late_part:
        assert receipt["routes"] == ["LSCC", "supply_chain"] and payload["evidence_ids"] == ["b" * 64]
    else:
        assert receipt["routes"] == ["IE"]
    expect(claims.locator(f'tr[data-claim-id="{receipt["claim_id"]}"]')).to_be_visible(timeout=15000)
    return receipt["claim_id"]


def test_disruption_reports_have_no_review_actions_with_automatic_relief(page, claims_site):
    address, web, c = claims_site
    _login(page, address)
    page.goto(address + "/dashboard#performance?team=" + c.team + "&shift_id=" + c.shift)
    claims = _loaded(page, "performance").get_by_test_id("claims")
    expect(claims).to_contain_text("Only verified evidence can excuse missed work automatically.")
    duration = _claim(page, web, c, manual=False)
    _claim(page, web, c, manual=False, late_part=True)
    expect(claims).to_contain_text("Your report")
    expect(claims).not_to_contain_text("independent review")
    expect(claims).not_to_contain_text("Nominally excusable")
    login = page.request.post(
        address + "/auth/demo-login", form={"persona": "excusal"}, max_redirects=0
    )
    assert login.status == 303
    page.reload()
    expect(claims.locator(f'tr[data-claim-id="{duration}"]')).to_contain_text("Reported manually")
    expect(claims.get_by_role("button", name="Review", exact=True)).to_have_count(0)
    expect(claims.get_by_test_id("excusal-decisions-list")).to_have_count(0)
    expect(claims).not_to_contain_text("Review status")


def test_imported_claims_and_detections_show_sources_without_approval(page, dashboard_demo):
    _login(page, dashboard_demo)
    page.goto(dashboard_demo + "/dashboard#performance?team=PROD-A&shift_id=DEMO:2026-10-26:S1")
    panel = _loaded(page, "performance").get_by_test_id("claims")
    rows = panel.get_by_test_id("disruption-claims-list").locator("tbody tr")
    expect(rows.filter(has_text="Skill shortage")).to_contain_text(["Detected automatically"])
    expect(rows.filter(has_text="Late part")).to_contain_text(["Reported manually"])
    expect(panel.get_by_test_id("excusal-decisions-list")).to_have_count(0)
    expect(panel).not_to_contain_text("Nominally excusable")


@pytest.mark.parametrize("claims_site", ["manual_web"], indirect=True)
def test_claim_then_review_workflow(page, claims_site):
    address, web, c = claims_site
    path = "/dashboard/classic#performance?team=" + c.team + "&shift_id=" + c.shift
    _login(page, address)
    page.goto(address + path)
    view = _loaded(page, "performance")
    claim_id = _claim(page, web, c)
    part_id = _claim(page, web, c, late_part=True)
    expect(view.locator("tbody").get_by_role("button", name="Review", exact=True)).to_have_count(0)
    expect(view).to_contain_text("Your claim")
    login = page.request.post(
        address + "/auth/demo-login", form={"persona": "excusal"}, max_redirects=0
    )
    assert login.status == 303
    page.reload()
    view = _loaded(page, "performance")
    page.set_viewport_size({"width": 390, "height": 820})
    view.locator(f'tr[data-claim-id="{claim_id}"]').get_by_role("button", name="Review").click()
    view.get_by_label("Decision notes").fill("Independent review confirms the fit exception.")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    payload, receipt = _submit(page, "excusal-decisions", "Approve", web)
    assert payload["claim_ids"] == [claim_id] and payload["decision"] == "APPROVED"
    assert payload["unit_ids"] == [c.unit] and payload["expected_version"] == 0
    assert receipt["is_exception"] is True
    expect(view.get_by_test_id("excusal-decisions-list")).to_contain_text("Approved", timeout=15000)
    view.locator(f'tr[data-claim-id="{part_id}"]').get_by_role("button", name="Review").click()
    view.get_by_label("Decision notes").fill("The shipment was recorded against a different kit.")
    payload, _ = _submit(page, "excusal-decisions", "Reject", web)
    assert payload["claim_ids"] == [part_id] and payload["decision"] == "REJECTED"
    assert payload["unit_ids"] == [] and payload["expected_version"] == 1
    expect(view.get_by_test_id("excusal-decisions-list")).to_contain_text("Rejected", timeout=15000)
    _claim(page, web, c)
    expect(view).to_contain_text("Your claim")
    expect(view.locator("tbody").get_by_role("button", name="Review", exact=True)).to_have_count(0)


def test_site_time_retry_and_certification_readiness(page, address):
    """Browser-only edge cases. No server-side times, grades or worker results are inferred."""
    signed_in = page.request.post(
        address + "/auth/demo-login", form={"persona": "mechanic-a05"}, max_redirects=0
    )
    assert signed_in.status == 303
    predecessor = "JOB-" + "b" * 64
    duty = {
        "seq": 1,
        "kind": "WORK",
        "soi": "F-001",
        "line": 1301,
        "phase_kind": "WORK",
        "phase_id": "PHS-" + "c" * 64,
        "assignment": "ASG-" + "a" * 64,
        "job": "JOB-" + "c" * 64,
        "start": "2026-10-26T12:00:00Z",
        "end": "2026-10-26T14:00:00Z",
        "predecessors": [{"line": 1301, "job_id": predecessor, "soi": "F-000"}],
    }
    day = _reply(
        {
            "person": "DEMO-A1-05",
            "date": "2026-10-26",
            "duties": [duty],
            "certifications": [
                {"cert_code": "C-" + str(i), "readiness": state, "status": "ACTIVE"}
                for i, state in enumerate(["VALID", "EXPIRING", "EXPIRED", "UNKNOWN"])
            ],
        }
    )
    page.route("**/api/v1/myday?*", lambda route: route.fulfill(json=day))
    requests = []

    def unavailable(route):
        requests.append(route.request.post_data_json)
        route.fulfill(status=503, json={"error": {"code": "TEST_RETRY", "message": "Try again."}})

    page.route("**/api/v1/reported-observations", unavailable)
    page.goto(address + "/dashboard/classic#mechanic")
    view = _loaded(page, "mechanic")
    expect(view.get_by_test_id("certificates").locator("tbody [data-field=readiness]")).to_have_text(
        ["Valid", "Expiring", "Expired", "Unknown"]
    )
    form = view.get_by_test_id("reported-observations")
    form.get_by_label("Completion or blocker").select_option("PREDECESSOR")
    expect(form.locator("datalist option")).to_have_attribute("value", predecessor)
    form.get_by_label("Predecessor job ID").fill(predecessor)
    form.get_by_label("Notes").fill("Waiting for F-000.")
    stamp = form.get_by_label("Time at site")
    stamp.fill("2026-03-08T02:30")
    submit = form.get_by_role("button", name="Send report")
    submit.click()
    expect(stamp).to_be_focused()
    assert not requests
    stamp.fill("2026-11-01T01:30")
    fold = form.get_by_label("Which occurrence?")
    expect(fold.locator("option")).to_have_count(2)
    for index in (0, 0, 1):
        fold.select_option(index=index)
        with page.expect_response("**/api/v1/reported-observations"):
            submit.click()
        expect(form.get_by_role("alert")).to_contain_text("TEST_RETRY")
    assert requests[0] == requests[1]
    assert requests[0]["idempotency_key"] != requests[2]["idempotency_key"]
    assert requests[0]["predecessor_job_id"] == predecessor
    assert requests[0]["effective_at"] == "2026-11-01T05:30:00.000Z"
    assert requests[2]["effective_at"] == "2026-11-01T06:30:00.000Z"
