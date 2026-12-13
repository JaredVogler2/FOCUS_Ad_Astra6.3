"""Planning filters, published facts and isolated scenario commands in Chromium."""

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from focus.workers import run_once
from tests.ui import test_shell as shell

address = shell.address
browser = shell.browser
page = shell.page
publication = shell.publication


def _login(tab, root, persona="manager"):
    response = tab.request.post(root + "/auth/demo-login", form={"persona": persona}, max_redirects=0)
    assert response.status == 303


def _read(tab, root, path):
    result = tab.request.get(root + "/api/v1/" + path)
    assert result.status == 200
    return result.json()


def _open(tab, root, view, layout="/dashboard"):
    tab.goto(root + layout + "#" + view)
    target = shell._loaded(tab, view.partition("?")[0])
    expect(target.locator("[role='alert']")).to_have_count(0)
    assert tab.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    return target


def test_staffing_view(page, address):
    _login(page, address, "lead-prod-a")
    pools = [
        {
            "team": "POOL-" + str(n),
            "date": "2026-10-26",
            "shift": 1,
            "n_executable": n,
            "n_forecast": 10,
            "cap_executable": cap,
            "cap_forecast": 8,
            "activated": 0,
            "present": n,
            "absent": 1,
            "unknown_attendance": None,
            "virtual_count": 10 - n,
            "skill_demand": [{"cert": "QA", "demanded": 2, "qualified": None}],
        }
        for n, cap in ((0, 0), (1, 0), (2, 1), (10, 8))
    ]
    for endpoint in ("workforce", "capacity"):
        page.route(
            "**/api/v1/" + endpoint + "*",
            lambda route: route.fulfill(json=shell._reply({"pools": pools, "date": "2026-10-26"})),
        )
    view = _open(page, address, "staffing?shift=1")
    grid = view.get_by_test_id("staffing")
    expect(grid.locator("td[data-field=n_executable]")).to_have_text(
        ["0 / 0", "1 / 0", "2 / 1", "10 / 8"]
    )
    expect(grid.locator(".plan-virtual")).to_have_count(3)
    expect(grid.locator(".plan-virtual").first).to_have_text("VIRTUAL — FORECAST ONLY")
    expect(grid.locator("td[data-field=unknown]").first).to_have_text("unknown")
    expect(view.get_by_test_id("staffing-skills")).to_contain_text("unknown")


@pytest.mark.parametrize("layout,width", [("/dashboard", 375), ("/dashboard/classic", 1280)])
def test_budget_view(page, publication, layout, width):
    root, _ = publication
    _login(page, root)
    page.set_viewport_size({"width": width, "height": 900})
    data = _read(page, root, "budget?line=1301&limit=1")
    view = _open(page, root, "budget?line=1301&limit=1", layout)
    expect(view.get_by_test_id("job-budget")).to_contain_text(data["data"]["jobs"][0]["soi"])
    expect(view.get_by_test_id("team-budget")).to_contain_text("min")
    expect(view.locator("figure svg[role=img]").first).to_be_visible()
    for row in data["data"]["team_shifts"]:
        assert row["max_person_ot_minutes"] <= 60
        assert row["planned_duty_minutes"] == (
            row["regular_non_nva_minutes"] + row["regular_nva_minutes"] + row["ot_minutes"]
        )
    before = view.get_by_test_id("job-budget").locator("tbody").inner_text()
    view.get_by_role("link", name="Next jobs").click()
    expect(view.get_by_role("link", name="First page")).to_be_visible()
    assert "cursor=" in page.url
    assert before != view.get_by_test_id("job-budget").locator("tbody").inner_text()
    view.get_by_label("Job line", exact=True).select_option("1302")
    page.wait_for_function("location.hash.includes('line=1302') && !location.hash.includes('cursor=')")
    expect(view.get_by_test_id("job-budget").locator("td[data-field=line]").first).to_have_text("1302")


def test_development_view(page, publication):
    root, _ = publication
    _login(page, root, "lead-prod-a")
    data = _read(page, root, "development")["data"]
    view = _open(page, root, "development")
    expect(view).to_contain_text("XP is never certification")
    expect(view).to_contain_text("IE proposals")
    expect(view.get_by_test_id("skill-gaps").locator("td[data-field=qualified]")).to_have_text(
        [str(g["qualified_people"]) for g in data["skill_gaps"]]
    )


def test_capacity_what_if_workflow(page, publication):
    """P27-01 proves an actual queued run, linkage and cancellation. Results belong to stage 29."""
    root, worker = publication
    _login(page, root)
    initial = _read(page, root, "context")["data"]["plans"]
    page.set_viewport_size({"width": 390, "height": 900})
    view = _open(page, root, "capacity?purpose=EXECUTABLE")
    expect(view.get_by_test_id("capacity")).to_contain_text("%")
    expect(view.locator("figure svg[role=img]").first).to_be_visible()
    view.get_by_label("Team and shift", exact=True).select_option(label="PROD-A · Shift 1")
    with page.expect_response(
        lambda response: (
            response.url.endswith("/api/v1/scenarios") and response.request.method == "POST"
        )
    ) as sent:
        view.get_by_role("button", name="+1 virtual person").click()
    assert sent.value.status == 202
    assert sent.value.request.post_data_json["changes"] == [
        {"type": "virtual_staffing", "team": "PROD-A", "shift": 1, "date": "2026-10-26", "add": 1}
    ]
    run = sent.value.json()["data"]
    assert run["status"] == "queued"
    tracker = shell._loaded(page, "scenario")
    assert parse_qs(urlsplit(page.url).fragment.split("?")[1]) == {"run_id": [run["run_id"]]}
    expect(tracker).to_contain_text("SCENARIO ONLY — NOT A PLAN")
    expect(tracker).to_contain_text("Queued")
    expect(tracker).to_contain_text(run["run_id"])
    tracker.get_by_role("button", name="Cancel run").click()
    expect(tracker).to_contain_text("Cancellation requested")
    cancelled = run_once(worker, "app")
    assert cancelled.run_id == run["run_id"] and cancelled.status == "cancelled"
    expect(tracker).to_contain_text("Cancelled")
    assert _read(page, root, "runs/" + run["run_id"])["data"]["status"] == "cancelled"
    assert _read(page, root, "context")["data"]["plans"] == initial


def test_scenario_view(page, publication):
    root, _ = publication
    _login(page, root)
    view = _open(page, root, "scenario")
    options = view.locator("select[name=type] option")
    assert {item.get_attribute("value") for item in options.all()} == {
        "virtual_staffing",
        "daily_cost",
        "eta_forecast",
        "duration_statistic",
        "calendar_day",
        "travel_minutes",
        "task_priority",
    }
    # Two travel policies in one scenario are rejected by the server.
    view.get_by_role("button", name="Add change").click()
    for element in view.locator("select[name=type]").all():
        element.select_option("travel_minutes")
    view.get_by_role("button", name="Run scenario").click()
    expect(view.get_by_role("alert")).to_contain_text("422")
    expect(view.get_by_role("alert")).to_contain_text("UNSUPPORTED_CHANGE")
    expect(view.get_by_role("alert")).to_contain_text("Check the types and values")
    view.get_by_role("button", name="Remove change 2").click()
    _login(page, root, "lead-prod-a")
    view = _open(page, root, "scenario", "/dashboard/classic")
    expect(view).to_contain_text("needs the scenario planner or manager grant")
    expect(view.get_by_role("button", name="Run scenario")).to_have_count(0)


def test_scenario_result_shape(page, publication):
    """Presentation fixture only. A real result requires the stage 29 worker."""
    root, _ = publication
    _login(page, root)
    scenario = "SCN-" + "5" * 64
    data = {
        "status": "completed",
        "capability": "SCENARIO_ONLY",
        "baseline_valid": True,
        "scenario_valid": None,
        "notes": ["No baseline rate"],
        "changes": [{"type": "travel_minutes", "changed_aircraft_minutes": 7}],
        "comparison": {
            "lines": [
                {
                    "line": 1301,
                    "baseline_finish": "2026-10-26T14:35:00Z",
                    "scenario_finish": "2026-10-26T14:32:00Z",
                    "delta_minutes": -3,
                    "baseline_cost": None,
                    "scenario_cost": {"num": 245, "den": 2},
                }
            ],
            "travel": 10,
            "ot": 0,
            "commitments": [],
            "check_receipts": [],
        },
    }
    page.route(
        "**/api/v1/scenarios/" + scenario,
        lambda route: route.fulfill(json=shell._reply(data)),
    )
    view = _open(page, root, "scenario?scenario_id=" + scenario)
    expect(view).to_contain_text("No baseline rate")
    expect(view.locator('[data-metric="scenario_valid"]')).to_have_text("unknown")
    table = view.get_by_test_id("scenario-result")
    expect(table.locator("td[data-field=baseline_cost]")).to_have_text("unknown")
    expect(table.locator("td[data-field=scenario_cost]")).to_have_text("$1.22")
    expect(table.locator("td[data-field=delta]")).to_have_text("-3 min")
