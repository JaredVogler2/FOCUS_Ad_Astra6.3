"""A mechanic can report a missing dependency even if no predecessor is suggested."""

from playwright.sync_api import expect

from tests.integration.test_floor_feedback import _aircraft, _saved
from tests.ui.test_reports_claims import (
    _loaded,
    _submit,
    browser,
    mechanic,
    page,
    published,
    site,
)

__all__ = ("browser", "mechanic", "page", "published", "site")


def test_mechanic_reports_predecessors_and_wrong_hold(page, mechanic):
    address, web, _, c, _ = mechanic
    _, same, _ = _aircraft(web, c.job)
    page.set_viewport_size({"width": 375, "height": 812})
    page.set_extra_http_headers({web.settings.trusted_user_header: "worker"})
    with page.expect_response("**/api/v1/myday?*") as response:
        page.goto(address + "/dashboard#mechanic?date=2026-10-26")
    form = _loaded(page, "mechanic").get_by_test_id("reported-observations")
    work = [
        d
        for d in response.value.json()["data"]["duties"]
        if d["kind"] == "WORK" and d["job"] and d["assignment"]
    ]
    choice = str(next(i for i, d in enumerate(work) if d["job"] == c.job))
    reason = form.get_by_label("Completion or blocker")
    notes = form.get_by_label("Notes")
    pred = form.get_by_label("Predecessor job ID")
    duty = form.get_by_label("Job and phase")
    send = form.get_by_role("button", name="Send report")
    for code, key, value in (
        ("MISSING_PREDECESSOR", "predecessor_soi", same["Soi"]),
        ("WRONG_PREDECESSOR", "predecessor_job_id", same["JobId"]),
    ):
        duty.select_option(choice)
        reason.select_option(code)
        expect(form).to_contain_text("ME and IE")
        notes.fill("Check the ordering of these tasks.")
        send.click()
        expect(pred).to_be_focused()
        pred.fill(value)
        payload, receipt = _submit(page, "reported-observations", "Send report", web)
        assert payload["reason"] == code and payload[key] == value
        assert receipt["routes"] == ["ME", "IE"] and receipt["verified"] is False
        assert _saved(web)[code]["predecessor_soi"] == same["Soi"]
        expect(notes).to_have_value("", timeout=15000)

    reason.select_option("UNKNOWN_PREDECESSOR")
    expect(pred).to_be_hidden()
    expect(form).to_contain_text("Describe the unfinished work")
    for code in ("LOST_PART", "SEARCHING_FOR_PARTS"):
        reason.select_option(code)
        expect(form.get_by_label("Part, kit or tool number")).to_be_visible()
    reason.select_option("MECHANIC_DAMAGE")
    expect(form.get_by_label("Part, kit or tool number")).to_be_hidden()
    expect(form).to_contain_text("QA, ME and IE")
    reason.select_option("WRONG_ETRAC_JOB")
    notes.fill("X" * 400)
    field = form.get_by_label("eTRAC reference")
    send.click()
    expect(field).to_be_focused()
    field.fill("E-2201")
    send.click()
    expect(notes).to_be_focused()
    notes.fill("The shortage belongs to another job.")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    payload, receipt = _submit(page, "reported-observations", "Send report", web)
    assert payload["item_ref"] == "E-2201" and "E-2201" in payload["notes"]
    assert "predecessor_job_id" not in payload and "predecessor_soi" not in payload
    assert receipt["routes"] == ["fulfillment", "LSCC", "supply_chain", "ME", "IE"]
    assert receipt["verified"] is False
