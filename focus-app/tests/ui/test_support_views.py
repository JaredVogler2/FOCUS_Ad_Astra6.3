"""Support queues in Chromium backed by published fixture projections and an app worker."""

import re
from datetime import timedelta

from playwright.sync_api import expect

from focus.workers import run_once
from tests.ui.test_shell import (
    LAYOUTS,
    _loaded,
    _reply,
    browser,  # noqa: F401
    page,  # noqa: F401
    publication,  # noqa: F401
)


def _open(page, address, persona, key, layout=LAYOUTS[0]):  # noqa: F811
    assert (
        page.request.post(
            address + "/auth/demo-login",
            form={"persona": persona},
            max_redirects=0,
        ).status
        == 303
    )
    page.goto(address + layout + "#" + key)
    view = _loaded(page, key)
    expect(view.locator('[role="alert"]')).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    return view


def test_supply_view(page, publication):  # noqa: F811
    address, _ = publication
    view = _open(page, address, "supply", "supply")
    row = view.get_by_test_id("shortages").locator("tbody tr").first
    expect(row).to_contain_text("3 blocked")
    expect(row).to_contain_text("1 blocked downstream")
    expect(row).to_contain_text("Withheld")
    expect(row).to_contain_text("2026-10-27")
    expect(row.locator("[data-field=floor] time")).to_have_attribute("datetime", "2026-10-28T04:00:00Z")
    row.get_by_text("Affected jobs · 3").click()
    expect(row.locator("[data-reason=PREDECESSOR_NOT_EXECUTABLE]")).to_be_visible()
    expect(row.get_by_role("link", name="DEMO-1305-NEXT5")).to_have_attribute(
        "href", re.compile(r"^#project\?line=1305&job=JOB-")
    )
    page.set_viewport_size({"width": 375, "height": 900})
    view = _open(page, address, "manager", "supply", LAYOUTS[1])
    expect(view.locator("td[data-field=outcome]")).not_to_contain_text("Withheld")


def test_supply_missing_and_overdue(page, publication):  # noqa: F811
    address, _ = publication
    rows = [
        {"line": 19, "record_id": "A", "ecd": None, "receipt_status": "UNKNOWN", "used_on": None},
        {
            "line": 21,
            "record_id": "B",
            "ecd": "2026-09-01",
            "ecd_passed": True,
            "receipt_status": "ETA_CONDITIONAL",
        },
    ]
    page.route(
        "**/api/v1/shortages**", lambda r: r.fulfill(json=_reply({"shortages": rows, "total": 2}))
    )
    view = _open(page, address, "manager", "supply")
    first = view.locator("[data-record=A]")
    expect(first.locator("[data-field=receipt]")).to_contain_text("ECD · unknown")
    expect(first.locator("[data-field=flow]")).to_contain_text("unknown")
    expect(first.locator("[data-field=outcome]")).not_to_contain_text("$0")
    expect(view.locator("[data-record=B]")).to_contain_text("ECD passed — no receipt")


def test_quality_view(page, publication):  # noqa: F811
    address, _ = publication
    view = _open(page, address, "quality", "quality")
    expect(view.locator("[data-metric=total]")).to_have_text("5")
    expect(view.locator("[data-metric=scheduled]")).to_have_text("5")
    expect(view.locator(".support-call")).to_have_count(8)
    expect(view.locator(".support-call").first).to_contain_text("Projected")
    expect(
        view.get_by_test_id("inspector-competition").locator("td[data-field=qualified]")
    ).to_have_text(["2", "2"])
    expect(view.get_by_test_id("inspector-competition").locator("td[data-field=cap]")).to_have_text(
        ["2", "1"]
    )
    view.get_by_label("Call board shift").select_option("DEMO:2026-10-27:S3")
    expect(page.locator(".support-call").first).to_contain_text("DEMO:2026-10-27:S3")
    page.set_viewport_size({"width": 390, "height": 900})
    restricted = _open(page, address, "lead-prod-a", "quality", LAYOUTS[1])
    expect(restricted.locator("[data-metric=scheduled]")).to_have_text("unknown")
    expect(restricted.locator(".support-call")).to_have_count(0)


def test_ie_view(page, publication):  # noqa: F811
    address, worker = publication
    page.set_viewport_size({"width": 390, "height": 900})
    view = _open(page, address, "ie", "ie")
    expect(view.get_by_test_id("duration-standards").locator("tbody tr")).to_have_count(19)
    expect(view.get_by_test_id("team-authority")).to_contain_text(
        re.compile("effective assignment", re.IGNORECASE)
    )
    requirements = (
        view.get_by_test_id("requirements").locator("tbody tr").filter(has_text="DEMO-1306-TST6B")
    )
    expect(requirements.locator("[data-field=state]")).to_contain_text("Unknown")
    expect(requirements.locator("[data-field=groups]")).not_to_contain_text("None required")
    view.get_by_test_id("review-queue").get_by_role("button", name="Propose review").first.click()
    form = view.get_by_test_id("ie-proposal")
    form.get_by_label("Standard revision").fill("R27")
    form.get_by_label("Proposal kind").select_option("CERT_REQUIREMENT")
    form.get_by_label("Proposed correction").fill(
        "Recover the certificate requirement from the shop instruction."
    )
    form.get_by_label("Reason").fill("The current cut has no usable certificate requirement.")
    with page.expect_response(
        lambda r: r.url.endswith("/ie-reviews") and r.request.method == "POST"
    ) as reply:
        form.get_by_role("button", name="Submit review").click()
    assert reply.value.status == 202
    receipt = reply.value.json()["data"]
    expect(view.locator(".command-state")).to_contain_text(receipt["run_id"])
    run = run_once(worker, "app")
    assert run.run_id == receipt["run_id"] and run.status == "completed"
    expect(page.get_by_test_id("ie-reviews")).to_contain_text("R27", timeout=15000)
    expect(page.get_by_test_id("ie-reviews").locator("[data-field=issued]").last).to_have_text("No")
    view = _open(page, address, "manager", "ie", LAYOUTS[1])
    expect(view.get_by_role("button", name="Propose review")).to_have_count(0)


def test_ie_repeat_miss_requires_explicit_submission(page, publication):  # noqa: F811
    from tests.integration.test_performance_rollup import DAY, _save
    from tests.integration.test_publication_service import role

    address, worker = publication
    evaluator = role(worker, "evaluator")
    evaluator.repositories.sources.register(evaluator.policies.grading)
    for age in (1, 2, 3):
        _save(evaluator, day=DAY - timedelta(days=age), soi="DEMO-1305-NEXT5")
    posts = []
    page.on(
        "request",
        lambda r: posts.append(r) if r.method == "POST" and r.url.endswith("/ie-reviews") else None,
    )
    view = _open(page, address, "ie", "ie")
    repeat = view.get_by_test_id("repeat-misses")
    expect(repeat).to_contain_text("DEMO-1305-NEXT5")
    repeat.get_by_role("button", name="Propose review").click()
    expect(page.get_by_test_id("ie-proposal")).to_be_visible()
    expect(page.get_by_test_id("duration-standards").locator("tbody tr")).to_have_count(1)
    expect(page.get_by_test_id("duration-standards")).to_contain_text("DEMO-1305-NEXT5")
    assert posts == []
    page.get_by_role("button", name="Cancel").click()
    expect(page.get_by_test_id("ie-proposal")).not_to_be_visible()
    assert posts == []


def test_quality_unknown_hold_location(page, publication):  # noqa: F811
    address, _ = publication
    data = {
        "holds": [
            {
                "job": "JOB-" + "a" * 64,
                "phase_kind": "IP_QA",
                "line": 1303,
                "location_known": False,
                "scheduled": False,
                "calls": [],
                "blocked_reasons": ["IP_HOLD_UNKNOWN_LOCATION"],
            }
        ],
        "counts": {"total": 1, "scheduled": 0, "blocked": 1},
    }
    page.route("**/api/v1/quality", lambda r: r.fulfill(json=_reply(data)))
    view = _open(page, address, "quality", "quality")
    expect(view.get_by_test_id("inspection-holds")).to_contain_text("IP_HOLD_UNKNOWN_LOCATION")
    expect(view.locator("[data-metric=blocked]")).to_have_text("1")
    expect(view.locator(".support-call")).to_have_count(0)
