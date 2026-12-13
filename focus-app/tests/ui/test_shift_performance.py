"""Shift Performance uses stored evaluations and server-only diagnostic results."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from tests.ui.test_shell import (
    LAYOUTS,
    _context,
    _loaded,
    _login,
    _reply,
    address,
    browser,
    evaluated,
    page,
    publication,
)

# Share the same loopback fixture definitions used by the stage 26 browser checks.
__all__ = ("address", "browser", "evaluated", "page", "publication")

SHIFT = "DEMO:2026-10-26:S1"


def _fraction(num, den=1):
    return {"num": num, "den": den}


def _evaluation(value="87.1", grade="B"):
    components = {
        "b0": _fraction(2000),
        "b": _fraction(2000),
        "e": _fraction(0),
        "d": _fraction(2000),
        "cp": _fraction(1422),
        "u": _fraction(400),
        "uc": _fraction(400),
        "o": _fraction(0),
        "attainment_a": _fraction(911, 1000),
        "adherence_h": _fraction(711, 1000),
        "base": _fraction(871, 10),
        "final": _fraction(871, 10),
    }
    score = {
        "status": "demonstration",
        "score": value,
        "grade": grade,
        "components": components,
        "reasons": [],
    }
    unit = {
        "unit_id": "UNIT-" + "8" * 64,
        "job": "JOB-" + "2" * 64,
        "soi": "WORK-1302",
        "line": 1302,
        "phase_kind": "WORK",
        "minutes": _fraction(120),
        "origin": "planned",
        "tier": "MUST",
        "tier_reason": "GATING",
        "outcome": "missed",
        "causes": ["NO_REASON_ON_RECORD"],
        "verified_at": None,
    }
    work = {"job": {"native_id": "WORK-1303", "line": 1303}, "kind": "WORK"}
    goal = dict(
        **score,
        goal_id="GOAL-" + "9" * 64,
        team="PROD-A",
        units=[unit],
        offplan=[
            {
                "phase": work,
                "standard_person_minutes": _fraction(400),
                "credited": True,
                "reasons": [],
                "effective_at": "2026-10-26T14:00:00Z",
            }
        ],
        oos=[
            {
                "work": work,
                "affected_spm": _fraction(40),
                "classification": "DISCRETIONARY",
                "charged_once": True,
                "effective_at": "2026-10-26T13:00:00Z",
            }
        ],
    )
    return _reply(
        {
            "team": "PROD-A",
            "shift_id": SHIFT,
            "goals": [goal],
            "pooled": score,
            "policy": {"attainment_weight": _fraction(4, 5), "adherence_weight": _fraction(1, 5)},
            "diagnostics": {
                "swap": {
                    "possible_swap": {"exact": "120", "display": "120.0000"},
                    "swap_share_of_unplanned": {"exact": "3/10", "display": "0.3000"},
                    "swap_share_of_expected": {"exact": "3/50", "display": "0.0600"},
                    "flags": ["SWAP_WATCH"],
                },
                "executability": {"adherence_pooled": {"exact": "711/1000", "display": "0.7110"}},
            },
        }
    )


def _mock(browser_page, url, body):
    _login(browser_page, url)
    data = _context()
    data["data"].update(site="DEMO")
    data["data"]["choices"].update(default_date="2026-10-26", default_shift=1)
    browser_page.route("**/api/v1/context", lambda route: route.fulfill(json=data))
    browser_page.route("**/api/v1/performance?*", lambda route: route.fulfill(json=body))
    browser_page.route(
        "**/api/v1/disruption-claims?*", lambda route: route.fulfill(json=_reply({"goals": []}))
    )


def test_performance_view(page, address):
    body = _evaluation()
    _mock(page, address, body)
    for value, grade in [("96.0", "A"), ("100.0", "A"), ("80.0", "B"), ("87.1", "B")]:
        # Keep the component values fixed. The client must use the stored score,
        # even when recalculating from the components would give a different answer.
        for item in [body["data"]["pooled"], body["data"]["goals"][0]]:
            item.update(score=value, grade=grade)
        page.goto(address + "/dashboard#performance")
        page.reload()
        view = _loaded(page, "performance")
        expect(view.get_by_test_id("period-result")).to_contain_text(value)
        goal = view.get_by_test_id("shift-goal")
        expect(goal.locator("[data-metric=score]")).to_contain_text(value)
        expect(goal.locator("[data-metric=grade]")).to_have_text(grade)
    goal.get_by_text("How the canonical score is formed").click()
    expect(goal.get_by_test_id("score-components")).to_contain_text("871/10")
    expect(goal.locator(".shift-formula")).to_contain_text("D-27")
    goal.get_by_text("Off-plan output and sequence evidence").click()
    expect(goal.get_by_test_id("offplan")).to_contain_text("Credited at 80%")
    expect(goal.get_by_test_id("sequence")).to_contain_text("Charged once")
    expect(view.get_by_test_id("goal-units")).to_contain_text("MUST")
    expect(view.get_by_test_id("goal-units")).to_contain_text("Gating")


def test_swap_shown_beside_score(page, address):
    _mock(page, address, _evaluation())
    page.goto(address + "/dashboard#performance")
    view = _loaded(page, "performance")
    swap = view.get_by_test_id("swap-watch")
    expect(swap).to_contain_text("SWAP_WATCH")
    expect(swap.locator("[data-metric=possible_swap]")).to_have_text("120 min")
    expect(swap.locator("[data-metric=swap_share_of_unplanned]")).to_have_text("30%")
    swap.locator("summary").click()
    expect(swap.get_by_test_id("silent-units")).to_contain_text("WORK-1302")
    expect(view.get_by_test_id("plan-executability")).to_contain_text("71.1%")
    expect(view.get_by_test_id("period-result")).to_contain_text("87.1")
    expect(view.locator("[data-field=rank], [data-rank], [data-field=ordinal]")).to_have_count(0)


@pytest.mark.parametrize("status", ["neutral", "unknown"])
def test_missing_score_and_expired_detail(page, address, status):
    body = _evaluation(None, None)
    for item in [body["data"]["pooled"], body["data"]["goals"][0]]:
        item.update(status=status, reasons=["NO_MEMBERS"])
    body["data"]["goals"][0].update(units=None, offplan=None, oos=None, details="DETAILS_EXPIRED")
    _mock(page, address, body)
    page.goto(address + "/dashboard#performance")
    view = _loaded(page, "performance")
    expected = "neutral (no plan or all excused)" if status == "neutral" else "unknown (No members)"
    expect(view.get_by_test_id("period-result")).to_contain_text("no score — " + expected)
    expect(view.locator("[data-reason=DETAILS_EXPIRED]")).to_contain_text("90 days")
    expect(view.get_by_test_id("goal-units")).to_have_count(0)


def test_shift_performance_evaluated_fixture(page, evaluated):
    assert (
        page.request.post(
            evaluated + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
        ).status
        == 303
    )
    rows = page.request.get(evaluated + "/api/v1/performance", params={"shift_id": SHIFT}).json()[
        "data"
    ]
    previous = None
    for layout in LAYOUTS:
        page.goto(evaluated + layout + "#performance")
        view = _loaded(page, "performance")
        expect(view).to_contain_text("Factory (pooled)")
        expect(view.get_by_test_id("period-result")).to_contain_text("no score — unknown")
        goals = view.get_by_test_id("shift-goal")
        expect(goals).to_have_count(len(rows["goals"]))
        for goal in rows["goals"]:
            target = view.locator(f"[data-goal-id='{goal['goal_id']}'][data-testid='shift-goal']")
            units = target.get_by_test_id("goal-units").locator("tbody tr")
            expect(units).to_have_count(len(goal["units"]))
            for i, unit in enumerate(goal["units"]):
                row = units.nth(i)
                assert row.get_attribute("data-unit-id") == unit["unit_id"]
                expect(row).to_contain_text(unit.get("soi") or unit["job"])
                if unit.get("tier"):
                    expect(row.locator("[data-field=tier]")).to_contain_text(unit["tier"])
        facts = view.locator("[data-metric], td[data-value]").all_text_contents()
        assert previous is None or previous == facts
        previous = facts
        for width in [375, 390, 820, 1280]:
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        with page.expect_request("**/api/v1/performance?*") as request:
            view.get_by_label("Scope", exact=True).select_option("PROD-A")
        assert parse_qs(urlsplit(request.value.url).query) == {"shift_id": [SHIFT], "team": ["PROD-A"]}
        expect(view.get_by_test_id("period-result")).to_contain_text("49.0")
        expect(view.get_by_test_id("goal-units")).to_contain_text("Late part")
        view.get_by_role("link", name="Compare periods").click()
        expect(_loaded(page, "rollups").get_by_test_id("period-result")).to_contain_text("49.0")


def test_explanation_queues_visible_work_with_trackable_run(page, publication):
    from focus.workers import run_requested

    url, worker = publication
    _login(page, url)
    page.goto(url + "/dashboard#team-lead?team=PROD-A&date=2026-10-26&shift=1")
    view = _loaded(page, "team-lead")
    visible = (
        view.get_by_test_id("ranked-actions")
        .locator("tbody tr")
        .evaluate_all("rows => rows.slice(0, 5).map(row => row.dataset.assignmentId)")
    )
    assert visible
    with page.expect_response("**/api/v1/explanations") as posted:
        view.get_by_role("button", name="Why this order?").click()
    response = posted.value
    assert response.status == 202
    assert response.request.post_data_json["candidate_ids"] == visible
    run = response.json()["data"]
    assert run["kind"] == "explanation" and run["status"] == "queued"
    expect(view.locator(".shift-explanation")).to_contain_text("not a result yet")
    link = view.get_by_role("link", name="Track explanation run")
    assert "run_id=" + run["run_id"] in link.get_attribute("href")
    with page.expect_request("**/api/v1/runs/" + run["run_id"]):
        link.click()
    expect(view.locator(".shift-explanation")).to_contain_text(run["run_id"])
    # The shared browser publication also serves IE and dispatch tests. Finish
    # this exact tracked request instead of leaving work for another test.
    finished = run_requested(worker, "app", run["run_id"], kind="explanation")
    assert finished.status == "completed" and finished.result_receipt


def test_amendment_requires_feasible_work_and_version(page, address):
    from tests.ui.test_shell import PLAN, RUN, _lead

    _login(page, address)
    data = _lead()
    phase = "PHS-" + "1" * 64
    data["data"].update(
        shift_id=SHIFT,
        goal={"plan_id": PLAN, "versions": {"amendments": 3}},
        proposals=[
            {
                "phase": phase,
                "job": "JOB-" + "2" * 64,
                "soi": "DEMO-1302",
                "feasible": True,
                "reasons": [],
            }
        ],
        proposal_reasons=[{"code": "SHIFT_ENDED", "message": "This shift has ended."}],
    )
    page.route("**/api/v1/context", lambda route: route.fulfill(json=_context()))
    page.route("**/api/v1/team-lead?*", lambda route: route.fulfill(json=data))
    page.goto(address + "/dashboard#team-lead")
    view = _loaded(page, "team-lead")
    expect(view.get_by_text("Propose", exact=True)).to_have_count(0)
    data["data"]["proposal_reasons"] = []
    page.reload()
    view = _loaded(page, "team-lead")
    view.get_by_text("Propose", exact=True).click()
    page.route(
        "**/api/v1/amendments",
        lambda route: route.fulfill(status=202, json=_reply({"run_id": RUN, "status": "queued"})),
    )
    view.get_by_label("Reason for emergency work").fill("Recover urgent repair at this station")
    with page.expect_request("**/api/v1/amendments") as request:
        view.get_by_role("button", name="Submit amendment").click()
    body = request.value.post_data_json
    assert body["idempotency_key"] and body["plan_id"] == PLAN
    assert body["expected_version"] == 3
    assert body["change"] == {
        "kind": "ADD_EMERGENCY_WORK",
        "team": "PROD-A",
        "phase_id": phase,
        "shift_id": SHIFT,
    }
    expect(view.locator(".shift-amendment [role=status]")).to_contain_text("not a result yet")
