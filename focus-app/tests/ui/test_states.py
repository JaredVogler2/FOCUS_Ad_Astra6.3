"""A69. Exercise every FOCUS view through browser navigation and its actual renderer.

The matrix controls the primary read, including its latency. Supporting reads
return independent ready envelopes so they cannot mask a missing primary banner.
The real-repository content and authorization tests live with the role views.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from focus.web.views import SUPPLEMENTARY, VIEWS
from tests.ui.test_shell import (
    AS_OF,
    LAYOUTS,
    PLAN,
    _action,
    _context,
    _fleet,
    _lead,
    _reply,
    address,
    browser,
    page,
)
from tests.ui.test_shift_performance import SHIFT, _evaluation

__all__ = ("address", "browser", "page")

# Each value is the view's primary endpoint, independent of optional panels.
ENDPOINT = {
    "team-lead": "team-lead",
    "mechanic": "myday",
    "myday": "myday",
    "supply": "shortages",
    "gantt": "gantt",
    "shiftbook": "shiftbook",
    "management": "fleet",
    "staffing": "workforce",
    "scenario": "scenarios",
    "project": "aircraft/1301",
    "budget": "budget",
    "commitments": "commitments",
    "economics": "economics",
    "capacity": "capacity",
    "performance": "performance",
    "ie": "standards",
    "development": "development",
    "quality": "quality",
    "inbox": "support-inbox",
    "twin": "twin",
    "arena": "arena",
    "turnover": "turnover",
    "history": "history",
    "rollups": "performance/rollup",
    "objective": "objective",
}

DAY = "2026-10-26"
TEAM = "PROD-A"
UNAVAILABLE = "Evidence <b>requires review</b>."
NEXT = "Inspect the source cut."
REQUEST_ID = "a" * 32
STATUSES = ("ready", "stale", "unknown", "empty", "blocked", "error")


def _catalog(persona):
    body = _context(persona)
    body["data"].update(
        site="DEMO",
        shift={"now": AS_OF, "current_shift_id": SHIFT},
        capabilities={"economics": persona == "manager"},
        choices={
            "lines": [1301],
            "teams": [TEAM],
            "obligation_dates": [DAY],
            "default_date": DAY,
            "default_team": TEAM,
            "default_shift": 1,
        },
    )
    return body


def _payloads():
    """Only facts needed to distinguish populated content from a heading or skeleton."""
    shift = {"date": DAY, "team": TEAM, "shift_id": SHIFT, "shift": 1}
    pool = {
        **shift,
        "n_executable": 6,
        "activated": 3,
        "cap": 5,
        "cap_executable": 5,
        "skill_demand": [],
    }
    evaluation = _evaluation()["data"]
    revision = {"revision_stamp": "f" * 24, "team_shifts": 1}
    item = _action(1)
    return {
        "team-lead": _lead()["data"],
        "myday": {
            **shift,
            "person": "DEMO-A1-05",
            "duties": [],
            "certifications": [],
            "totals_minutes": {"work": 90},
        },
        "shortages": {"shortages": [], "total": 0, "by_status": {}},
        "gantt": {
            **shift,
            "people": [
                {
                    "person_id": "DEMO-A1-05",
                    "rows": [{"kind": "WORK", "start": AS_OF, "end": item["end"]}],
                }
            ],
            "shifts": [{"start": AS_OF, "end": item["end"], "protected": []}],
        },
        "shiftbook": {**shift, "assignments": [item], "crew_count": 2},
        "fleet": _fleet()["data"],
        "workforce": {"pools": [pool]},
        "capacity": {"pools": [pool]},
        "scenarios": {"scenarios": [], "inputs": {}},
        "aircraft/1301": {"line": 1301, "model": "9", "customer": "Airline A", "jobs": []},
        "budget": {"team_shifts": [pool], "jobs": [], "lines": [1301]},
        "commitments": {"delivery": [], "tasks": []},
        "economics": {"plans": {"EXECUTABLE": {"known_total_cents": 2000}}, "lines": []},
        "performance": evaluation,
        "disruption-claims": {"goals": []},
        "standards": {"durations": [], "review_queue": []},
        "ie-reviews": {"reviews": []},
        "development": {"skill_gaps": [], "proposals": [], "progression": {"teams": []}},
        "support-inbox": {
            "date": DAY,
            "shift": None,
            "line": None,
            "reports": [],
            "report_total": 0,
            "overruns": None,
        },
        "quality": {"holds": [], "competition": [], "counts": {"total": 0}},
        "twin": {
            "built_at": AS_OF,
            "reconciliation": {"ok": True, "checks": [{"code": "planned_equals_b0", "ok": True}]},
            "cells": [],
            "totals": {},
        },
        "arena": {"standings": [{"team": TEAM, "score": "87.1", "status": "demonstration"}]},
        "progression": {"teams": []},
        "recognition": {"events": []},
        "turnover": {**shift, "open_units": [], "open_work": [], "pending_claims": []},
        "history": {
            "plans": [
                {"plan_id": PLAN, "head_version": 1, "purpose": "EXECUTABLE", "accepted_at": AS_OF}
            ]
        },
        "performance/rollup": {
            **revision,
            "level": "business_unit",
            "period": {"start": DAY, "end": DAY},
            "official": evaluation["pooled"],
            "unscored": 0,
            "diagnostics": evaluation["diagnostics"],
        },
        "performance/jobs": {**revision, "jobs": [], "totals": {"groups": 0, "missed": 0}},
        "objective": {"plans": {"EXECUTABLE": {"aircraft": 2}, "FORECAST": {"aircraft": 2}}},
        "criticality": {"lines": []},
        "readiness-gaps": {"totals_by_code": []},
        "pipeline-runs": {"runs": []},
    }


def _read(route, records, expected, state):
    endpoint = urlsplit(route.request.url).path.partition("/api/v1/")[2]
    if endpoint != expected:
        return route.fulfill(json=_reply(records[endpoint]))
    if state == "error":
        return route.fulfill(
            status=503,
            json={
                "error": {
                    "request_id": REQUEST_ID,
                    "code": "REPOSITORY_UNAVAILABLE",
                    "message": "Display store unavailable.",
                }
            },
        )
    reasons = (
        []
        if state == "ready"
        else [{"code": "EVIDENCE_CHECK", "message": UNAVAILABLE, "next_action": NEXT}]
    )
    data = {} if state in ("empty", "blocked") else records[endpoint]
    return route.fulfill(json=_reply(data, status=state, reasons=reasons))


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("width", (375, 390, 820, 1280))
def test_every_view_every_state(page, address, width, layout):
    """Check seven observable states for each of 25 views, including a paused GET."""
    page.set_viewport_size({"width": width, "height": 900})
    assert set(ENDPOINT) == {view.id for view in VIEWS + SUPPLEMENTARY}
    assert len(ENDPOINT) == 25
    records = _payloads()
    current = {}
    deferred = []

    def route(read):
        endpoint = urlsplit(read.request.url).path.partition("/api/v1/")[2]
        if endpoint == "context":
            return read.fulfill(json=_catalog(current["persona"]))
        if endpoint == current["route"] and current["state"] == "ready":
            deferred.append(read)
            return None
        return _read(read, records, current["route"], current["state"])

    page.route("**/api/v1/**", route)
    for persona in ("manager", "mechanic-a05", "me"):
        response = page.request.post(
            address + "/auth/demo-login", form={"persona": persona}, max_redirects=0
        )
        assert response.status == 303
        current["persona"] = persona
        # Changing only the fragment would retain the previous persona's context.
        page.goto(address + layout + "?session=" + persona + "#more")
        expect(page.locator("[data-view='more'] h1")).to_be_visible()
        for view, endpoint in ENDPOINT.items():
            if (view == "inbox") != (persona == "me"):
                continue
            if (view in {"mechanic", "myday"}) != (persona == "mechanic-a05"):
                continue
            current["route"] = endpoint
            print(f"A69 {view} ({endpoint})")
            for status in STATUSES:
                current["state"] = status
                key = view + "?check=" + status
                if status == "ready":
                    with page.expect_request("**/api/v1/" + endpoint + "*", timeout=10000):
                        page.evaluate("key => { location.hash = key; }", key)
                    expect(page.locator("#view-host[aria-busy=true] .skeleton")).to_be_visible()
                    assert not page.locator("#view-host [data-metric]").count()
                    assert len(deferred) == 1, (view, status)
                    _read(deferred.pop(), records, endpoint, status)
                else:
                    page.evaluate("key => { location.hash = key; }", key)
                # Multiple panels may make overlapping requests. Wait for the
                # detached render for this state, never for a timed sleep.
                page.wait_for_function(
                    """([key, id, state]) => {
                    const view = document.querySelector('#view-host[aria-busy=false] > [data-view]');
                    return location.hash === '#' + key && view?.dataset.view === id &&
                      (view.dataset.state === state || !!view.querySelector('[role=alert]'));
                }""",
                    arg=[key, view, status],
                    timeout=10000,
                )
                root = page.locator(f"#view-host > [data-view='{view}']")
                assert root.locator("h1").count() == 1, (view, status)
                assert root.get_attribute("data-state") == status, (
                    view,
                    status,
                    root.inner_text()[:400],
                )
                assert not page.evaluate(
                    "document.documentElement.scrollWidth > document.documentElement.clientWidth"
                ), (view, status)
                if status == "error":
                    alert = root.get_by_role("alert").first
                    expect(alert).to_be_visible()
                    text = alert.inner_text()
                    for field in (
                        "503",
                        "REPOSITORY_UNAVAILABLE",
                        "Display store unavailable.",
                        REQUEST_ID,
                    ):
                        assert field in text, (view, field, text)
                    continue
                assert root.get_by_role("alert").count() == 0, (view, status)
                expect(root.get_by_test_id("bindings")).to_be_visible()
                if status != "ready":
                    message = root.locator(
                        f".view-state[data-state='{status}'] [data-reason='EVIDENCE_CHECK']"
                    ).first
                    expect(message).to_be_visible()
                    assert message.inner_text() == UNAVAILABLE, (view, status)
                    assert not message.locator("b").count()
                    assert NEXT in message.locator("..").inner_text(), (view, status)
                if status in {"ready", "unknown", "stale"}:
                    if view == "twin":
                        expect(root.get_by_test_id("reconciliation")).to_contain_text("Passed")
                        if status != "ready":
                            expect(root).not_to_contain_text("Latest reconciled build")
                    assert root.locator(".work-card, [data-metric], figure, table").count() > 0, (
                        view,
                        status,
                    )
