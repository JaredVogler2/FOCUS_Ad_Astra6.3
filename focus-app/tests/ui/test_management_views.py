"""Fleet decisions, delivery history and objective transparency in both shells (A166)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from focus.economics.evaluator import _steering
from tests.ui.test_shell import LAYOUTS, _loaded, browser, evaluated, page, publication

__all__ = ("browser", "evaluated", "page", "publication")


def _login(page, url, name="manager"):
    response = page.request.post(url + "/auth/demo-login", form={"persona": name}, max_redirects=0)
    assert response.status == 303


def _api(page, url, path):
    reply = page.request.get(url + "/api/v1/" + path)
    assert reply.ok, reply.status
    return reply.json()["data"]


def _open(page, url, layout, key, params=""):
    page.goto(url + layout + "#" + key + params)
    view = _loaded(page, key)
    expect(view.get_by_role("alert")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    return view


def _metric_values(view):
    return view.locator("[data-metric]").evaluate_all(
        "items => Object.fromEntries(items.map(i => [i.dataset.metric, i.textContent]))"
    )


def _expect_projection_scope(view, *, economics=True):
    note = view.get_by_test_id("projection-scope")
    expect(note).to_be_visible()
    effects = "finish dates and late delivery costs" if economics else "finish dates"
    expect(note).to_have_text(
        "Projections cover only work released by the plan cutoff. "
        f"Later releases or rework can change {effects}."
    )


def test_management_view(page, evaluated):
    _login(page, evaluated)
    fleet = _api(page, evaluated, "fleet")
    period = _api(page, evaluated, "performance/rollup?level=business_unit&period=day")
    diagnostics = period["diagnostics"]["executability"]
    page.set_viewport_size({"width": 375, "height": 900})
    for layout in LAYOUTS:
        view = _open(page, evaluated, layout, "management")
        _expect_projection_scope(view)
        values = _metric_values(view)
        assert values["completion_unknown"] == str(fleet["totals"]["completion_unknown"])
        for key in ("adherence_pooled", "unexcused_shortfall_share", "excused_share"):
            assert values[key] == diagnostics[key]["display"]
        for group in ("excused_share_by_cause", "excused_share_by_causing_team"):
            for reason, amount in diagnostics[group].items():
                assert values[group + "." + reason] == amount["display"]
        assert values["jobs_without_release"] == str(fleet["jobs_without_release"])
        expect(view.locator("figure[data-chart=lineChart]")).to_be_visible()
        view.get_by_test_id("fleet").get_by_role("link", name="1306", exact=True).click()
        project = _loaded(page, "project")
        expect(project.get_by_label("Aircraft line")).to_have_value("1306")
        expect(project.locator("[data-metric=cost]")).to_have_text("unknown")
        expect(project).to_contain_text("COMPLETION_UNKNOWN")


def test_management_drilldown_keeps_diagnostic_day(page, evaluated):
    """Only change the plan picker default. Both performance reads use the real service."""
    _login(page, evaluated)
    ctx = page.request.get(evaluated + "/api/v1/context").json()
    ctx["data"]["choices"]["default_date"] = "2026-11-02"
    page.route("**/api/v1/context", lambda route: route.fulfill(json=ctx))
    for layout in LAYOUTS:
        with page.expect_response("**/api/v1/performance/rollup?*") as response:
            view = _open(page, evaluated, layout, "management")
        body = response.value.json()
        date = body["data"]["period"]["start"]
        assert body["status"] == "unknown" and date == "2026-10-26"
        expect(view).to_contain_text("Business unit · Production day " + date)
        expect(view).to_contain_text("frozen shift goals and approved changes")
        expect(view).to_contain_text("Changes in delivery priority do not alter past grades.")
        with (
            page.expect_request("**/api/v1/performance/rollup?*") as rollup,
            page.expect_request("**/api/v1/performance/jobs?*") as jobs,
        ):
            view.get_by_role("link", name="Performance over time", exact=True).click()
        for request in (rollup.value, jobs.value):
            query = parse_qs(urlsplit(request.url).query)
            assert query["level"] == ["business_unit"]
            assert query["period"] == ["day"] and query["date"] == [date]
            assert "node" not in query and "shift" not in query
        result = _loaded(page, "rollups").get_by_test_id("period-result")
        expect(result).to_contain_text(date)
        expect(result).to_contain_text("No score — unknown")


@pytest.mark.parametrize("case", ["missing", "invalid", "range", "blocked"])
def test_unconfirmed_management_day_never_opens_another_period(page, evaluated, case):
    _login(page, evaluated)
    reply = page.request.get(
        evaluated + "/api/v1/performance/rollup?level=business_unit&period=day"
    ).json()
    data = reply["data"]
    if case == "blocked":
        reply.update(status="blocked", data={}, reasons=[{"message": "Restricted scope."}])
    elif case == "missing":
        data.pop("period")
    elif case == "invalid":
        data["period"].update(start="2026-02-30", end="2026-02-30")
    else:
        data["period"]["end"] = "2026-10-27"
    page.route("**/api/v1/performance/rollup?*", lambda route: route.fulfill(json=reply))
    view = _open(page, evaluated, LAYOUTS[0], "management")
    expect(view.get_by_role("link", name="Performance over time", exact=True)).to_have_count(0)
    expect(view.locator("[data-metric=adherence_pooled]")).to_have_count(0)
    expect(view).to_contain_text("Business unit · Production day unknown")
    expect(view).to_contain_text("Restricted scope." if case == "blocked" else "could not be confirmed")


def test_gap_drilldown(page, evaluated):
    _login(page, evaluated)
    view = _open(page, evaluated, LAYOUTS[0], "management")
    gap = view.get_by_test_id("readiness-gaps").get_by_role("link").first
    code = gap.text_content()
    with page.expect_request("**/api/v1/readiness-gaps?*") as sent:
        gap.click()
    panel = _loaded(page, "objective")
    assert parse_qs(urlsplit(sent.value.url).query)["code"] == [code]
    assert panel.get_by_test_id("readiness-gaps").locator("tbody tr").count() == 1
    expect(panel.get_by_test_id("readiness-gaps")).to_contain_text(code)
    with page.expect_request("**/api/v1/readiness-gaps"):
        panel.get_by_role("link", name="Clear filter").click()
    expect(
        _loaded(page, "objective").get_by_test_id("readiness-gaps").locator("tbody tr").nth(1)
    ).to_be_visible()


def test_objective_panel_matches_api(page, evaluated):
    _login(page, evaluated)
    objective = _api(page, evaluated, "objective")
    criticality = _api(page, evaluated, "criticality")
    gaps = _api(page, evaluated, "readiness-gaps")
    expected = {}
    for purpose, plan in objective["plans"].items():
        assert plan["cost_steering"] == "partial" and plan["rate_known"] == 6
        assert 1306 in plan["aircraft_without_finish"]
        for field in (
            "aircraft",
            "cost_known",
            "rate_known",
            "due_date_known",
            "finish_known",
            "finish_conditional",
            "finish_unknown",
            "unplanned_open_jobs",
        ):
            expected[f"plans.{purpose}.{field}"] = str(plan[field])
        for field in ("cost_unknown_by_reason", "unplanned_open_jobs_by_reason"):
            for reason, n in plan[field].items():
                expected[f"plans.{purpose}.{field}.{reason}"] = str(n)
    for field in ("aircraft", "known", "unknown"):
        expected["criticality." + field] = str(criticality[field])
    expected["criticality.highest_cost_per_day_usd"] = "$" + criticality["highest_cost_per_day_usd"]
    for state, count in criticality["states"].items():
        expected["criticality.states." + state] = str(count)
    expected.update({"gaps." + g["code"]: str(g["count"]) for g in gaps["totals_by_code"]})
    for field in ("minutes_used", "budget_minutes"):
        expected["window." + field] = str(objective["window"][field])
    for layout in LAYOUTS:
        view = _open(page, evaluated, layout, "objective")
        _expect_projection_scope(view)
        assert _metric_values(view) == expected
        for purpose, plan in objective["plans"].items():
            section = view.locator(f'[data-purpose="{purpose}"]')
            expect(section).to_contain_text(plan["message"])
            assert section.locator("a.fleet-link").all_text_contents() == [
                str(line) for line in plan["aircraft_without_finish"]
            ]
            fields = section.locator('[data-metric*="unplanned_open_jobs_by_reason."]')
            assert list(map(int, fields.all_text_contents())) == sorted(
                plan["unplanned_open_jobs_by_reason"].values(), reverse=True
            )
        for item in gaps["totals_by_code"]:
            tr = view.get_by_test_id("readiness-gaps").locator(f'tr[data-code="{item["code"]}"]')
            expect(tr).to_contain_text(item["effect"].replace("_", " ").capitalize())
        expect(view.get_by_test_id("window-history")).to_be_visible()


@pytest.fixture
def unpriced_forecast(page, evaluated):
    """A166 display-only alternative. The accepted synthetic plans stay unchanged."""
    _login(page, evaluated)
    response = page.request.get(evaluated + "/api/v1/objective").json()
    plan = response["data"]["plans"]["FORECAST"]
    steering, message = _steering(plan["aircraft"], 0)
    plan.update(
        cost_steering=steering,
        message=message,
        cost_known=0,
        rate_known=0,
        aircraft_without_rate=_api(page, evaluated, "context")["choices"]["lines"],
        cost_unknown_by_reason={"MISSING_RATE": plan["aircraft"]},
    )
    page.route("**/api/v1/objective", lambda route: route.fulfill(json=response))
    return plan


def test_unpriced_forecast_notice(page, evaluated, unpriced_forecast):
    for layout in LAYOUTS:
        view = _open(page, evaluated, layout, "objective")
        forecast = view.locator('[data-purpose="FORECAST"]')
        expect(forecast.locator("[data-steering=none]")).to_have_text("None")
        expect(forecast).to_contain_text(unpriced_forecast["message"])
        expect(forecast.locator('[data-metric="plans.FORECAST.rate_known"]')).to_have_text("0")


def test_economics_view(page, evaluated):
    _login(page, evaluated)
    view = _open(page, evaluated, LAYOUTS[0], "economics")
    _expect_projection_scope(view)
    expect(view.locator('[data-purpose="FORECAST"]')).to_contain_text("Incomplete fleet")
    unknown = view.get_by_test_id("economics").locator('tr[data-line="1306"]')
    expect(unknown).to_contain_text("COMPLETION_UNKNOWN")
    expect(unknown.locator('td[data-field="controllable"]')).to_have_text("unknown")
    expect(view.get_by_test_id("criticality")).to_contain_text("Finish unknown")
    _login(page, evaluated, "lead-prod-a")
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    denied = _open(page, evaluated, LAYOUTS[1], "economics")
    expect(denied).to_contain_text("Economics are withheld for your grants")
    expect(denied.get_by_test_id("projection-scope")).to_have_count(0)
    assert not any(url.endswith("/api/v1/economics") for url in requests)
    fleet = _open(page, evaluated, LAYOUTS[1], "management")
    _expect_projection_scope(fleet, economics=False)
    assert not any("/api/v1/performance/rollup" in url for url in requests)
    expect(fleet.get_by_role("link", name="Performance over time", exact=True)).to_have_count(0)
    expect(fleet.get_by_test_id("fleet")).to_contain_text("Withheld")
    expect(fleet).not_to_contain_text("$0")
    objective = _open(page, evaluated, LAYOUTS[1], "objective")
    _expect_projection_scope(objective, economics=False)
    project = _open(page, evaluated, LAYOUTS[1], "project", "?line=1301")
    _expect_projection_scope(project, economics=False)
    expect(project.locator("[data-metric=cost]")).to_have_text("Withheld")


def test_project_view(page, evaluated):
    _login(page, evaluated)
    forecast = _api(page, evaluated, "fleet")
    line = next(r["line"] for r in forecast["aircraft"] if r["finish_state"] == "CONDITIONAL")
    path = f"aircraft/{line}"
    data = page.request.get(evaluated + "/api/v1/" + path).json()
    assert any(row["conditional"] for row in data["data"]["timeline"])
    assert all("station" in row for row in data["data"]["timeline"])
    assert "gaps" in data["data"]["calendar"]
    data["data"]["calendar"]["gaps"] = [{"code": "CALENDAR_ENDS_BEFORE_DUE", "effect": "INFO"}]
    page.route("**/api/v1/" + path, lambda route: route.fulfill(json=data))
    job = data["data"]["jobs"][0]
    project = _open(page, evaluated, LAYOUTS[0], "project", f"?line={line}&job={job['job_id']}")
    _expect_projection_scope(project)
    expect(project.locator("tr[aria-current=true]")).to_contain_text(job["soi"])
    expect(project).to_contain_text("Conditional")
    expect(project).to_contain_text("CALENDAR_ENDS_BEFORE_DUE")
    expect(project.locator(".gantt-hatch").first).to_be_visible()
    expect(project.get_by_test_id("completion-history")).to_be_visible()


def test_station_loads_at_the_accepted_cutoff(page, evaluated):
    _login(page, evaluated, "lead-prod-a")
    detail = _api(page, evaluated, "aircraft/1301")
    cutoff = detail["cutoff"]
    assert cutoff == _api(page, evaluated, "fleet")["cutoff"]
    page.set_viewport_size({"width": 375, "height": 900})
    for layout in LAYOUTS:
        project = _open(page, evaluated, layout, "project", "?line=1301")
        grid = project.get_by_test_id("station-loads")
        expect(grid.locator("td[data-field=station]")).to_have_text("0744")
        expect(grid.locator("td[data-field=jobs]")).to_have_text(str(detail["visible_jobs"]))
        expect(grid.locator("td[data-field=state]")).to_have_text("Load reached")
        expect(grid.locator("td[data-field=load] time")).to_have_attribute(
            "datetime", detail["station_loads"][0]["earliest_utc"]
        )
        expect(project.locator(f'time[datetime="{cutoff}"]').first).to_be_visible()
        expect(project).to_contain_text("Dispatch checks still apply.")


def test_project_distinguishes_future_and_missing_loads(page, evaluated):
    _login(page, evaluated)
    path = "aircraft/1301"
    reply = page.request.get(evaluated + "/api/v1/" + path).json()
    # Both release counts come from the accepted cut, even with a later API clock.
    reply["as_of_utc"] = "2026-11-26T10:00:00Z"
    reply["data"]["station_loads"] = [
        {
            "station": "0740",
            "released_jobs": 1,
            "earliest_utc": None,
            "state": "LOAD_UNKNOWN",
        },
        {
            "station": "0741",
            "released_jobs": 3,
            "earliest_utc": "2026-10-27T04:00:00Z",
            "state": "AWAITING_LOAD",
        },
    ]
    page.route("**/api/v1/" + path, lambda route: route.fulfill(json=reply))
    project = _open(page, evaluated, LAYOUTS[0], "project", "?line=1301")
    grid = project.get_by_test_id("station-loads")
    expect(grid.locator("td[data-field=jobs]")).to_have_text(["1", "3"])
    expect(grid.locator("td[data-field=state]")).to_have_text(["Load unknown", "Awaiting load"])
    expect(grid.locator("td[data-field=load]").first).to_have_text("unknown")
    expect(grid.locator("td[data-field=load] time")).to_have_attribute(
        "datetime", "2026-10-27T04:00:00Z"
    )


def test_commitments_view(page, evaluated):
    _login(page, evaluated)
    data = page.request.get(evaluated + "/api/v1/commitments").json()
    record = data["data"]["delivery"][0]
    assert record["changes"] and not record["changes_truncated"]
    record.update(last_decision="BAD_NEWS", safety_alert="Raw projection moved", changes_truncated=True)
    record["changes"] = [
        {
            "observed_at": data["as_of_utc"],
            "plan_id": data["plan_id"],
            "decision": "HOLD",
            "raw_projection": record["original_date"],
            "delta_days": 1,
            "from_version": 3,
        }
    ]
    outcomes = [
        "KEPT",
        "CREW_CHANGED",
        "MOVED",
        "DEFERRED",
        "UNSAFE",
        "OUT_OF_HORIZON",
        "COMPLETED",
        "PERFORMED",
        "MERGED",
    ]
    data["data"]["task_outcomes"] = dict.fromkeys(outcomes, 1)
    data["data"]["tasks"] = [
        {
            "line": record["line"],
            "day_offset": 0,
            "job": "J1",
            "outcome": state,
            "plan_id": data["plan_id"],
            "attempt1": "Exact",
            "attempt2": "Unneeded",
            "reason": "Test reason",
        }
        for state in outcomes
    ]
    page.route("**/api/v1/commitments", lambda route: route.fulfill(json=data))
    view = _open(page, evaluated, LAYOUTS[1], "commitments")
    expect(view.get_by_test_id("delivery")).to_contain_text("Bad news")
    view.get_by_text("Changes for line " + str(record["line"]), exact=True).click()
    expect(view.get_by_test_id("changes-" + str(record["line"]))).to_contain_text("Hold")
    expect(view).to_contain_text("Showing recent decisions only.")
    for outcome in outcomes:
        expect(view.get_by_test_id("task-commitments")).to_contain_text(
            outcome.replace("_", " ").capitalize()
        )


def test_project_paged_jobs_and_link_outside_preview(page, evaluated):
    _login(page, evaluated)
    path = "aircraft/1301"
    reply = page.request.get(evaluated + "/api/v1/" + path).json()
    first, *outside = reply["data"]["jobs"]
    target = outside[-1]
    # Simulate a shorter aircraft preview. Read the detail and list from the server.
    reply["data"].update(jobs=[first], jobs_truncated=True)
    page.route("**/api/v1/" + path, lambda route: route.fulfill(json=reply))
    with page.expect_response("**/api/v1/jobs/" + target["job_id"]) as detail:
        project = _open(page, evaluated, LAYOUTS[0], "project", "?line=1301&job=" + target["job_id"])
    assert detail.value.json()["data"]["job"]["job_id"] == target["job_id"]
    expect(project.locator(".fleet-facts")).not_to_have_count(0)
    expect(project.get_by_text(target["soi"], exact=True).first).to_be_visible()
    expect(project.get_by_test_id("project-jobs").locator("tbody tr")).to_have_count(1)
    with page.expect_response("**/api/v1/jobs?*") as listing:
        project.get_by_role("link", name="Browse all jobs").click()
    assert parse_qs(urlsplit(listing.value.url).query) == {"line": ["1301"], "limit": ["50"]}
    jobs = listing.value.json()["data"]["jobs"]
    project = _loaded(page, "project")
    expect(project.get_by_test_id("project-jobs").locator("tbody tr")).to_have_count(len(jobs))
    expect(project.get_by_role("link", name="Return to preview")).to_be_visible()
