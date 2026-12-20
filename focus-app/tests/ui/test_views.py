"""The real publication, observation, recognition and history reads in Chromium."""

from playwright.sync_api import expect

from tests.ui.check_workflows import VIEWS_27, WORKFLOWS, audit, login, matrix_receipt, navigate
from tests.ui.test_shell import _reply
from tests.ui.test_states import address, test_every_view_every_state

__all__ = ("address", "test_every_view_every_state")


def test_browser_matrix(browser, dashboard_demo, record_testsuite_property):
    report = audit(browser, dashboard_demo, (375, 390, 820, 1280), ("ios", "classic"))
    record_testsuite_property("focus-matrix", matrix_receipt(report))
    assert len([c for c in report["checks"] if c["persona"] == "manager"]) == 8 * len(VIEWS_27)
    assert len([c for c in report["checks"] if c["view"] == "inbox" and c["persona"] == "me"]) == 8
    assert set(WORKFLOWS) == {
        "manager",
        "lead-prod-a",
        "lead-prod-b",
        "mechanic-a05",
        "ie",
        "me",
        "fulfillment",
        "supply",
        "quality",
        "operator",
        "excusal",
    }
    expected = {
        (persona, view, width, layout)
        for persona, views in WORKFLOWS.items()
        for view in views
        for width in (375, 390, 820, 1280)
        for layout in ("ios", "classic")
    }
    assert len(report["checks"]) == len(expected)
    assert {(c["persona"], c["view"], c["width"], c["layout"]) for c in report["checks"]} == expected
    failures = [
        (c["view"], c["layout"], c["width"], c["reasons"]) for c in report["checks"] if not c["passed"]
    ]
    assert not failures, str(failures)


def test_turnover_view(page, dashboard_demo):
    login(page, dashboard_demo, "lead-prod-a")
    view = navigate(page, dashboard_demo, "ios", "turnover")
    data = page.request.get(
        dashboard_demo + "/api/v1/turnover?team=PROD-A&date=2026-10-26&shift=1"
    ).json()["data"]
    assert data["open_work"] and data["next_shift_actions"]
    assert {r["unit_id"] for r in data["open_work"]} == set(data["open_units"])
    expect(view.get_by_test_id("open-units")).to_contain_text(data["open_work"][0]["soi"])
    expect(view.get_by_test_id("next-actions")).to_contain_text(data["next_shift_actions"][0]["soi"])
    assert data["automatic_relief"] and not data["pending_claims"]
    expect(view.get_by_test_id("disruption-reports")).to_contain_text("Skill shortage")
    expect(view).not_to_contain_text("Awaiting review")
    expect(view).to_contain_text("Carry-in next shift")


def test_arena_view(page, dashboard_demo):
    login(page, dashboard_demo, "manager")
    view = navigate(page, dashboard_demo, "classic", "arena")
    expect(view.get_by_test_id("standings")).to_contain_text("49.0")
    expect(view.get_by_test_id("standings")).to_contain_text("No score — unknown")
    expect(view.get_by_test_id("recent-events")).to_contain_text("Completion credited")
    expect(view.get_by_test_id("progression")).to_contain_text("PROD-A")
    expect(view).to_contain_text("XP is never certification")
    login(page, dashboard_demo, "lead-prod-a")
    view = navigate(page, dashboard_demo, "ios", "arena")
    expect(view).not_to_contain_text("PROD-B")


def test_twin_view(page, dashboard_demo):
    login(page, dashboard_demo, "manager")
    view = navigate(page, dashboard_demo, "ios", "twin")
    expect(view.locator("[data-reason=TWIN_NOT_BUILT]")).to_be_visible()
    # The stage 29 worker is separate. Exercise the read contract with test-only envelopes.
    layers = ("OBSERVED", "PLANNED", "FORECAST", "UNKNOWN")
    data = {
        "reconciliation": {"ok": True, "checks": [{"code": "DAY_TOTAL", "ok": True}]},
        "cells": [{"line": n, "layer": k, "jobs": n} for n, k in enumerate(layers, 1)],
        "totals": {k: {"jobs": n} for n, k in enumerate(layers, 1)},
        "frozen_recognition": {
            "label": "FROZEN_AT_PUBLICATION",
            "total": {"base": 20, "bonus": 2},
            "by_cell": [
                {"line": 1, "team": "PROD-A", "base": 20, "bonus": 2, "bases": ["actual_cs_gate"]}
            ],
        },
        "inventory_by_line": [{"line": 1, "layer": "OBSERVED", "person_minutes": 34, "jobs": 7}],
        "behind_station": {
            "display_date": "2026-10-26",
            "rows": [
                {
                    "line": 1,
                    "basis": "actual_cs_gate",
                    "age_days": 3,
                    "effective_gate_date": "2026-10-23",
                    "factor": {"num": 3, "den": 2},
                }
            ],
        },
    }
    page.route("**/api/v1/twin*", lambda r: r.fulfill(json=_reply(data)))
    view = navigate(page, dashboard_demo, "classic", "twin")
    for i, layer in enumerate(layers, 1):
        expect(view.get_by_test_id("layer-" + layer).locator("tbody td[data-field=line]")).to_have_text(
            str(i)
        )
    expect(view).to_contain_text("FROZEN AT PUBLICATION")
    expect(view.get_by_test_id("twin-inventory")).to_contain_text("34 min")
    expect(view.get_by_test_id("twin-recognition")).to_contain_text("Actual cs gate")
    expect(view.get_by_test_id("behind-station")).to_contain_text("1.50")
    data["reconciliation"]["ok"] = False
    view = navigate(page, dashboard_demo, "ios", "twin")
    expect(view).to_have_attribute("data-state", "unknown")
    expect(view.locator("table")).to_have_count(0)


def test_history_view(page, dashboard_demo):
    login(page, dashboard_demo, "lead-prod-a")
    view = navigate(page, dashboard_demo, "classic", "history")
    expect(view.get_by_test_id("accepted-plans")).to_contain_text("Executable")
    expect(view.get_by_test_id("revisions")).to_contain_text("49.0")
    expect(view.get_by_test_id("revisions")).not_to_contain_text("PROD-B")
    expect(view).to_contain_text("Delivery changes")
    expect(view.locator("[data-metric=corrections]")).to_have_text("0")
