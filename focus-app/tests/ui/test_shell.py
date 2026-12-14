"""Exercise both shells in Chromium against an isolated, loopback-only Flask host.

The routing and edge-case tests supply small API envelopes to isolate presentation.
The publication test uses a staged and accepted fixture and no intercepted requests.
"""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from focus.config import SUPPORT_GRANTS, load_settings
from focus.web.app import create_app
from focus.web.security import DEMO_PERSONAS, public_identity, public_scope
from focus.web.views import MOBILE_TABS, SUPPLEMENTARY, VIEWS, view_registry

PLAN = "PLN-" + "1" * 64
SOURCE = "RUN-" + "2" * 64
RUN = "WRK-" + "3" * 64
AS_OF = "2026-10-26T12:00:00Z"
LAYOUTS = ["/dashboard", "/dashboard/classic"]


def _settings(path):
    return load_settings({"FOCUS_RUNTIME_DIR": str(path), "FOCUS_ROLE": "web"})


def _serve(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


@pytest.fixture(scope="module")
def address(tmp_path_factory):
    yield from _serve(create_app(_settings(tmp_path_factory.mktemp("shell"))))


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        executable = pw.chromium.executable_path
        system = None if Path(executable).exists() else shutil.which("chromium")
        instance = pw.chromium.launch(headless=True, executable_path=system)
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture
def page(browser):
    page = browser.new_page(reduced_motion="reduce", viewport={"width": 1280, "height": 860})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        yield page
    finally:
        page.close()
        assert not errors


def _login(page, address):
    response = page.request.post(
        address + "/auth/demo-login", form={"persona": "lead-prod-a"}, max_redirects=0
    )
    assert response.status == 303


def _reply(data, *, status="ready", reasons=None):
    return {
        "schema_version": 1,
        "status": status,
        "source_run_id": SOURCE,
        "policy_id": "POL-" + "c" * 64,
        "plan_id": PLAN,
        "manifest": {"verified": True, "plan_projection_manifest_sha": "a" * 64},
        "as_of_utc": AS_OF,
        "purpose": "EXECUTABLE",
        "data": data,
        "reasons": reasons or [],
    }


def _context(persona="lead-prod-a"):
    user = DEMO_PERSONAS[persona]
    return _reply(
        {
            "identity": public_identity(user),
            "scope": public_scope(user),
            "csrf_token": "4" * 64,
            "views": [
                view
                for view in view_registry(load_settings({}))
                if view["id"] != "inbox" or user.grants & SUPPORT_GRANTS
            ],
            "source": {"run_id": SOURCE},
            "plans": {"EXECUTABLE": {"plan_id": PLAN}},
            "choices": {"teams": ["PROD-A"], "default_team": "PROD-A"},
        }
    )


def _action(rank):
    return {
        "rank": rank,
        "line": 1300 + rank,
        "assignment_id": f"ASN-{rank:064d}",
        "job": f"JOB-{rank:064d}",
        "soi": f"AA-{rank:04d}",
        "description": "Verify panel fit and alignment",
        "phase_kind": "PRODUCTION",
        "start": AS_OF,
        "end": "2026-10-26T13:30:00Z",
        "crew": [{"person_id": "PER-" + "f" * 64, "display_name": "DEMO-A1-04", "role": "mechanic"}],
        "crew_count": 2,
        "checked_at": AS_OF,
        "dispatchable": rank == 1,
        "reasons": [] if rank == 1 else ["PREDECESSOR_INCOMPLETE"],
        "criticality": "ON_TIME",
        "commitment_outcome": "HELD",
    }


def _lead():
    return _reply(
        {
            "team": "PROD-A",
            "date": "2026-10-26",
            "shift": 1,
            "shift_id": "demo-1",
            "assessed_at": AS_OF,
            "counts": {"actions": 3, "dispatchable": 1, "blocked": 2},
            "actions": [_action(i) for i in range(1, 4)],
            "goal": {"b0": {"num": 701, "den": 2}},
        }
    )


def _fleet():
    return _reply(
        {
            "aircraft": [
                {
                    "line": 1301 + i,
                    "model": "9",
                    "customer": "Airline A",
                    "open_jobs": 108 + i,
                    "finish_state": "KNOWN" if i == 0 else "UNKNOWN",
                    "finish_utc": AS_OF if i == 0 else None,
                    "due_utc": AS_OF,
                    "minutes_late": 0 if i == 0 else None,
                    "cost_state": "UNKNOWN",
                    "controllable_cost_cents": None,
                    "criticality_state": "ON_TIME" if i == 0 else "FINISH_UNKNOWN",
                }
                for i in range(2)
            ],
            "totals": {
                "aircraft": 2,
                "jobs": 217,
                "verified_complete": 0,
                "completion_known": 1,
                "completion_conditional": 0,
                "completion_unknown": 1,
            },
            "cutoff": AS_OF,
            "economics_visible": False,
        }
    )


def _mock(page, address):
    _login(page, address)
    page.route("**/api/v1/context", lambda route: route.fulfill(json=_context()))
    page.route("**/api/v1/team-lead**", lambda route: route.fulfill(json=_lead()))
    page.route("**/api/v1/fleet", lambda route: route.fulfill(json=_fleet()))


def _loaded(page, key):
    selector = "main#main[aria-busy='false'] #view-host[aria-busy='false']"
    view = page.locator(selector + f" [data-view='{key}']")
    expect(view.locator("h1")).to_be_visible()
    return view


def test_catalog():
    settings = load_settings({})
    views = view_registry(replace(settings, gridiron_enabled=False))
    assert len(VIEWS) == 17 and len(SUPPLEMENTARY) == 8
    assert len({row["id"] for row in views}) == len(views) == 25
    extra = view_registry(replace(settings, gridiron_enabled=True))[len(views) :]
    assert len(extra) == 8 and all(row["id"].startswith("gridiron-") for row in extra)
    quick = sorted((row for row in views if row["mobile_label"]), key=lambda row: row["mobile_order"])
    assert tuple(row["id"] for row in quick) + ("more",) == MOBILE_TABS


@pytest.mark.parametrize("layout", LAYOUTS)
def test_shell_routing(page, address, layout):
    _mock(page, address)
    page.goto(address + layout)
    view = _loaded(page, "team-lead")
    expect(view.locator("h1")).to_be_focused()
    expect(view.get_by_test_id("bindings")).to_have_attribute("data-plan-id", PLAN)
    expect(page.locator("#side-nav [aria-current]")).to_have_attribute("href", "#team-lead")
    assert page.locator(".side-list a").count() == len(_context()["data"]["views"])
    assert urlsplit(page.url).fragment == "team-lead"
    page.evaluate("location.hash = 'unknown?team=PROD-B'")
    page.wait_for_function("location.hash === '#team-lead'")
    _loaded(page, "team-lead")
    delayed = []
    page.route("**/api/v1/fleet", lambda route: delayed.append(route))
    with page.expect_request("**/api/v1/fleet"):
        page.evaluate("location.hash = 'management'")
    expect(page.locator("#main")).to_have_attribute("aria-busy", "true")
    expect(page.locator(".skeleton")).to_be_visible()
    page.evaluate("location.hash = 'history'")
    expect(_loaded(page, "history").locator("h1")).to_have_text("History")
    delayed[0].fulfill(json=_fleet())
    expect(page.locator("#side-nav [aria-current]")).to_have_attribute("href", "#history")
    expect(page.locator(".view-chip[aria-selected=true]")).to_have_attribute("id", "tab-history")
    page.evaluate("location.hash = 'more'")
    expect(_loaded(page, "more").locator(".more-link")).to_have_count(len(_context()["data"]["views"]))
    expect(page.locator("h1")).to_be_focused()
    page.locator(".more-link[href='#team-lead']").click()
    _loaded(page, "team-lead")
    expect(page.locator(".switch-layout a[aria-current]")).to_have_attribute(
        "href", layout + "#team-lead"
    )


@pytest.mark.parametrize("width", [375, 390, 820, 1280])
def test_layout_facts_and_navigation(page, address, width):
    _mock(page, address)
    console_errors = []
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.set_viewport_size({"width": width, "height": 860})
    previous = None
    for layout in LAYOUTS:
        page.goto(address + layout)
        view = _loaded(page, "team-lead")
        table = view.get_by_test_id("ranked-actions")
        expect(table.locator("tbody tr")).to_have_count(3)
        expect(table.locator("tbody tr").first).to_have_attribute("data-line", "1301")
        expect(table.locator("tbody tr").first).to_contain_text("DEMO-A1-04")
        expect(table.locator("tbody tr").first).to_contain_text("08:00 EDT")
        expect(table.locator("tbody tr").last).to_contain_text("Waiting for predecessor")
        expect(table.locator("tbody tr").last.locator("[data-reason]")).to_have_attribute(
            "title", "PREDECESSOR_INCOMPLETE"
        )
        expect(table.locator("tbody tr").last).to_contain_text("Total crew · 2")
        assert view.locator("[data-metric=b0]").text_content() == "350.5 min"
        facts = view.locator("[data-metric], td[data-value]").all_text_contents()
        assert previous is None or previous == facts
        previous = facts
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if width <= 860:
            menu = page.get_by_role("button", name="Toggle navigation")
            menu.click()
            expect(page.get_by_role("dialog")).to_be_visible()
            page.keyboard.press("Escape")
            expect(menu).to_be_focused()
            if width <= 760:
                page.locator(".bottom-nav a[href='#management']").click()
            else:
                menu.click()
                page.locator("#side-nav a[href='#management']").click()
        else:
            page.locator("#side-nav a[href='#management']").click()
        fleet = _loaded(page, "management").get_by_test_id("fleet")
        expect(fleet.locator("tbody tr")).to_have_count(2)
        expect(fleet).to_contain_text("Withheld")
        expect(fleet).not_to_contain_text("$0")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not console_errors


def test_picker_scope_and_lifecycle(page, address):
    _mock(page, address)
    lead = _lead()
    lead["status"] = "stale"
    lead["reasons"].append(
        {"code": "DISPATCH_CHECK_STALE", "message": "Old checks.", "next_action": "Recheck."}
    )
    page.route("**/api/v1/team-lead**", lambda route: route.fulfill(json=lead))
    page.goto(address + "/dashboard")
    view = _loaded(page, "team-lead")
    expect(view.locator(".view-state [data-reason]")).to_have_attribute("title", "DISPATCH_CHECK_STALE")
    with page.expect_request("**/api/v1/team-lead**") as request:
        page.get_by_label("Shift", exact=True).select_option("2")
    assert parse_qs(urlsplit(request.value.url).query) == {
        "team": ["PROD-A"],
        "date": ["2026-10-26"],
        "shift": ["2"],
    }
    _loaded(page, "team-lead")
    posted = []
    run = {"status": "queued", "run_id": RUN}

    def dispatch(route):
        posted.append(route.request.post_data_json)
        assert route.request.headers["x-csrf-token"] == _context()["data"]["csrf_token"]
        route.fulfill(status=202, json=_reply(run))

    page.route("**/api/v1/dispatch-checks", dispatch)
    page.route(
        "**/api/v1/runs/*", lambda route: route.fulfill(json=_reply({**run, "status": "completed"}))
    )
    page.get_by_role("button", name="Recheck now").click()
    expect(page.locator(".command-state")).to_contain_text("not a result yet")
    assert posted[0]["assignment_ids"] == [row["assignment_id"] for row in lead["data"]["actions"]]
    assert posted[0]["plan_id"] == PLAN and posted[0]["idempotency_key"]
    lead.update(status="unknown", reasons=[{"code": "NO_DISPATCH_CHECK"}])
    expect(page.locator(".view-state")).to_contain_text("NO_DISPATCH_CHECK")
    expect(_loaded(page, "team-lead").get_by_test_id("ranked-actions")).to_be_visible()


def test_unknown_exact_formatters(page, address):
    _mock(page, address)
    page.goto(address + "/dashboard")
    _loaded(page, "team-lead")
    values = page.evaluate("""async () => {
        const f = await import('/static/js/views/common.js?v=1');
        return [f.fmtRational({num: 5, den: 4}, 1), f.fmtRational({num: -27, den: 20}, 1),
          f.fmtRational({num: 1, den: 0}), f.fmtMoneyOrUnknown(null), f.fmtMoneyOrUnknown(123456),
          f.fmtMoneyOrUnknown("1234.7"), f.fmtMinutes(430), f.fmtMinutes({num: 0, den: 2})];
    }""")
    assert values == ["1.2", "-1.4", "unknown", "unknown", "$1,234.56", "$12.35", "430 min", "0 min"]


@pytest.fixture(scope="module")
def publication(tmp_path_factory):
    from tests.integration.test_pipeline_flow import progress, setup

    services, request = setup(tmp_path_factory.mktemp("shell-publication"))
    progress(
        (services, request),
        "source",
        "app",
        "stager",
        "signer",
        "app",
        "stager",
        "signer",
        "app",
    )
    services.repositories.worker_runs.clock = services.clock
    web = replace(services, settings=replace(services.settings, role="web"))
    worker = replace(services, settings=replace(services.settings, role="app"))
    for url in _serve(create_app(services=web)):
        yield url, worker


def test_published_shift_crew_and_dispatch(page, publication):
    """Start with the accepted interpretation. Run dispatch outside the web process."""
    from focus.workers import run_once

    address, worker = publication
    request = page.request
    assert (
        request.post(address + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0).status
        == 303
    )
    context = request.get(address + "/api/v1/context").json()["data"]
    assert context["plans"]["EXECUTABLE"]["manifest_ok"]
    assert context["plans"]["FORECAST"]["manifest_ok"]
    endpoint = address + "/api/v1/team-lead?team=PROD-A&date=2026-10-26&shift=1"
    lead = request.get(endpoint).json()
    assert lead["plan_id"] == context["plans"]["EXECUTABLE"]["plan_id"]
    assert lead["manifest"]["verified"]
    page.goto(address + "/dashboard#team-lead?team=PROD-A&date=2026-10-26&shift=1")
    view = _loaded(page, "team-lead")
    expect(view.get_by_test_id("bindings")).to_have_attribute("data-plan-id", lead["plan_id"])
    rows = view.get_by_test_id("ranked-actions").locator("tbody tr")
    actions = lead["data"]["actions"]
    assert len(actions) == lead["data"]["counts"]["actions"] == 4
    expect(rows).to_have_count(len(actions))
    for index, action in enumerate(actions):
        row = rows.nth(index)
        assert row.get_attribute("data-assignment-id") == action["assignment_id"]
        assert row.get_attribute("data-line") == str(action["line"])
        assert row.get_attribute("data-job-id") == action["job"]
        assert row.locator("time").first.get_attribute("datetime") == action["start"]
        for member in action["crew"]:
            name = row.locator(f"a[data-person-id='{member['person_id']}']")
            assert name.text_content() == member["display_name"]
    expect(view.locator("[data-metric=dispatchable]")).to_have_text("unknown")
    with page.expect_response("**/api/v1/dispatch-checks") as posted:
        view.get_by_role("button", name="Recheck now").click()
    assert posted.value.status == 202
    receipt = posted.value.json()["data"]
    assert receipt["status"] == "queued"
    expect(page.locator(".command-state")).to_contain_text(receipt["run_id"])
    run = run_once(worker, "app")
    assert run.run_id == receipt["run_id"] and run.status == "completed"
    after = request.get(endpoint).json()
    assert after["data"]["counts"]["unchecked"] == 0
    assert after["plan_id"] == lead["plan_id"]
    expect(view.locator("[data-metric=dispatchable]")).to_have_text(
        str(after["data"]["counts"]["dispatchable"]), timeout=15000
    )
    for index, action in enumerate(after["data"]["actions"]):
        row = rows.nth(index)
        assert row.get_attribute("data-assignment-id") == action["assignment_id"]
        expect(row).to_contain_text("Dispatchable" if action["dispatchable"] else "Waiting")
        for code in action["reasons"]:
            expect(row.locator(f"[data-reason='{code}']")).to_be_visible()
    person = rows.first.locator("a[data-person-id]").first
    native_id = person.text_content()
    person_id = person.get_attribute("data-person-id")
    person.click()
    duties = _loaded(page, "myday")
    query = parse_qs(urlsplit(page.url).fragment.partition("?")[2])
    assert query == {"person": [native_id], "date": ["2026-10-26"]}
    assert duties.get_attribute("data-person-id") == person_id
    expected = request.get(
        address + "/api/v1/myday", params={"person": native_id, "date": "2026-10-26"}
    )
    records = expected.json()["data"]["duties"]
    assert records and any(
        d["assignment"] == after["data"]["actions"][0]["assignment_id"] for d in records
    )
    duty_rows = duties.get_by_test_id("duties").locator("tbody tr")
    assert duty_rows.evaluate_all("rows => rows.map(r => r.dataset.dutyId)") == [
        d["duty_id"] for d in records
    ]
    page.goto(address + "/dashboard/classic#management")
    shown = _loaded(page, "management")
    fleet = request.get(address + "/api/v1/fleet").json()["data"]
    assert fleet["totals"]["aircraft"] == 6
    plane_rows = shown.get_by_test_id("fleet").locator("tbody tr")
    expect(plane_rows).to_have_count(fleet["totals"]["aircraft"])
    assert plane_rows.evaluate_all("rows => rows.map(r => r.dataset.line)") == [
        str(plane["line"]) for plane in fleet["aircraft"]
    ]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_mechanic_own_day_only(page, publication):
    address, _ = publication
    assert (
        page.request.post(
            address + "/auth/demo-login", form={"persona": "mechanic-a05"}, max_redirects=0
        ).status
        == 303
    )
    with page.expect_request("**/api/v1/myday?*") as day:
        page.goto(address + "/dashboard#mechanic?person=DEMO-A1-06")
    assert parse_qs(urlsplit(day.value.url).query)["person"] == ["DEMO-A1-05"]
    personal = _loaded(page, "mechanic")
    expect(personal.locator("[data-metric=person]")).to_have_text("DEMO-A1-05")
    expect(personal).not_to_contain_text("DEMO-A1-06")
    page.goto(address + "/dashboard#myday?person=DEMO-A1-06")
    expect(_loaded(page, "myday").get_by_role("alert")).to_contain_text("OUT_OF_SCOPE")


def test_mixed_performance_revisions_are_never_combined(page, address):
    _mock(page, address)

    def reply(stamp):
        return _reply({"revision_stamp": stamp * 24, "team_shifts": 1})

    page.route("**/api/v1/performance/rollup?*", lambda route: route.fulfill(json=reply("1")))
    page.route("**/api/v1/performance/jobs?*", lambda route: route.fulfill(json=reply("2")))
    page.goto(address + "/dashboard#rollups")
    view = _loaded(page, "rollups")
    expect(view.locator("[data-state='stale']")).to_contain_text("CURSOR_STALE")
    expect(view.get_by_role("button", name="Refresh")).to_be_visible()
    expect(view.locator("[data-metric]")).to_have_count(0)
    expect(view.get_by_test_id("performance-jobs")).to_have_count(0)


@pytest.fixture(scope="module")
def evaluated(publication, tmp_path_factory):
    """Score an isolated copy so assignment and dispatch tests remain independent."""
    from datetime import UTC, datetime

    from focus.clock import FixedClock
    from focus.performance import score
    from focus.performance.collection import collect_observations
    from focus.runtime import build_services

    _, worker = publication
    root = tmp_path_factory.mktemp("shell-period") / "runtime"
    shutil.copytree(worker.settings.runtime_dir, root)
    now = datetime(2026, 10, 26, 20, tzinfo=UTC)
    service = build_services(
        replace(worker.settings, runtime_dir=root, role="evaluator"), clock=FixedClock(now)
    )
    collect_observations(service, now)
    for team in ("PROD-A", "PROD-B", "QA"):
        score.evaluate_shift(team, "DEMO:2026-10-26:S1", now, service)
    web = replace(service, settings=replace(service.settings, role="web"))
    yield from _serve(create_app(services=web))


def test_performance_drilldown(page, evaluated):
    response = page.request.post(
        evaluated + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
    )
    assert response.status == 303
    page.goto(evaluated + "/dashboard#rollups")
    group = _loaded(page, "rollups")
    assert len(group.get_attribute("data-revision-stamp")) == 24
    expect(group.get_by_test_id("partial")).to_be_hidden()
    expect(group.get_by_test_id("partial")).to_contain_text("Partial score · 40.0")
    expect(group.locator(".period-value, .period-grade")).to_have_count(0)
    expect(group.get_by_test_id("period-result")).to_contain_text("No score")
    expect(group.get_by_test_id("period-result")).to_contain_text("1 unscored")
    teams = group.get_by_test_id("performance-teams")
    expect(teams).to_be_hidden()
    group.get_by_text("Compare teams and periods", exact=True).click()
    expect(teams.locator("tbody tr")).to_have_count(3)
    expect(teams.locator("meter")).to_have_count(2)
    expect(group.get_by_test_id("performance-groups")).to_be_visible()
    teams.get_by_role("link", name="PROD-A").click()
    expect(group.get_by_test_id("period-result")).to_contain_text("Demonstration score · 49.0")
    expect(group.get_by_test_id("partial")).to_have_count(0)
    expect(group.get_by_test_id("period-result")).to_contain_text("Grade F")
    expect(group.locator("[data-metric=expected]")).to_have_text("490 min")
    expect(group.locator("[data-metric=open]")).to_have_text("0 min")
    group.get_by_text("Excused minutes and shift ownership", exact=True).click()
    # The job retains both reports. Only verified loss of the required
    # qualification grants relief for these 240 standard minutes.
    expect(group.get_by_test_id("excused-cause")).to_contain_text("Skill shortage")
    expect(group.get_by_test_id("excused-cause")).not_to_contain_text("Late part")
    expect(group.get_by_test_id("excused-causing_team")).to_contain_text("Unattributed")
    for key in ("excused-cause", "excused-causing_team"):
        expect(group.get_by_test_id(key).locator("td[data-field=amount]")).to_have_text("240 min")
    for metric, amount in {"planned": 730, "done": 240, "missed": 250, "excused": 240}.items():
        expect(group.locator(f"[data-metric='{metric}']")).to_have_text(f"{amount} min")
    expect(group.get_by_test_id("performance-jobs").locator("tbody tr")).to_have_count(5)
    expect(group.get_by_test_id("performance-jobs")).to_contain_text("Late part")
    expect(group.get_by_test_id("performance-jobs")).to_contain_text("Skill shortage")
    group.get_by_label("Period", exact=True).select_option("custom")
    group.get_by_label("From", exact=True).fill("2026-10-01")
    group.get_by_label("To", exact=True).fill("2026-12-31")
    group.get_by_label("Shift", exact=True).select_option("1")
    group.get_by_label("Breakdown", exact=True).select_option("shift")
    with page.expect_request("**/api/v1/performance/rollup?*") as request:
        group.get_by_role("button", name="Apply").click()
    assert parse_qs(urlsplit(request.value.url).query) == {
        "level": ["team"],
        "node": ["PROD-A"],
        "period": ["custom"],
        "from": ["2026-10-01"],
        "to": ["2026-12-31"],
        "shift": ["1"],
        "by": ["shift"],
    }
    expect(group.get_by_test_id("period-result")).to_contain_text("2026-10-01 – 2026-12-31")
    expect(group.get_by_test_id("performance-series")).to_contain_text("2026-10-26 · Shift 1")
    group.get_by_label("Job outcome", exact=True).select_option("excused")
    expect(group.get_by_test_id("performance-jobs").locator("tbody tr")).to_have_count(1)
    expect(group.get_by_test_id("performance-jobs")).to_contain_text("Late part")
    expect(group.get_by_test_id("performance-jobs")).to_contain_text("Skill shortage")
    expect(group.get_by_test_id("period-result")).to_contain_text("49.0")
    expect(group.locator("[data-metric=expected]")).to_have_text("490 min")
    expect(group.locator("[data-metric=missed]")).to_have_text("0 min")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_lead_performance_mobile(page, evaluated):
    _login(page, evaluated)
    page.set_viewport_size({"width": 375, "height": 850})
    previous = None
    for layout in LAYOUTS:
        page.goto(evaluated + layout + "#performance")
        view = _loaded(page, "performance")
        expect(view.get_by_label("Scope", exact=True).locator("option")).to_have_text(["Team · PROD-A"])
        expect(view.get_by_test_id("period-result")).to_contain_text("49.0")
        expect(view.get_by_test_id("goal-units")).to_contain_text("Skill shortage")
        facts = view.locator("[data-metric], td[data-value]").all_text_contents()
        assert previous is None or previous == facts
        previous = facts
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(evaluated + "/dashboard#rollups?level=team&node=PROD-B")
    denied = _loaded(page, "rollups")
    expect(denied.get_by_role("alert")).to_contain_text("OUT_OF_SCOPE")
    expect(denied.locator("[data-metric]")).to_have_count(0)
    expect(denied.locator(".period-card")).to_have_count(0)
    expect(denied.get_by_label("Scope", exact=True)).not_to_contain_text("PROD-B")
    page.goto(evaluated + "/dashboard#rollups?level=team&period=day&date=2026-10-27")
    empty = _loaded(page, "rollups")
    expect(empty.locator("[data-state='empty']")).to_contain_text("No matching records")
    expect(empty.locator("[data-metric]")).to_have_count(0)


def test_open_shift_has_no_period_grade(page, publication):
    """No evaluated rows at shift start. The frozen goal alone cannot supply a grade."""
    url, _ = publication
    _login(page, url)
    page.goto(url + "/dashboard#rollups?level=team&node=PROD-A&period=shift&date=2026-10-26&shift=1")
    view = _loaded(page, "rollups")
    expect(view.locator("[data-state='empty']")).to_contain_text("open for credit remain pending")
    expect(view.get_by_test_id("period-result")).to_have_count(0)
    expect(view.locator("[data-metric], .period-grade, .period-value")).to_have_count(0)


@pytest.mark.parametrize(
    "persona,label,layout",
    [
        ("me", "Manufacturing engineering", "/dashboard"),
        ("fulfillment", "Fulfillment", "/dashboard/classic"),
    ],
)
def test_support_roles_open_their_inbox_on_sign_in(page, dashboard_demo, persona, label, layout):
    page.goto(dashboard_demo + layout)
    choices = page.get_by_label("Demo persona")
    assert choices.select_option(label=label) == [persona]
    with page.expect_response("**/api/v1/support-inbox*") as response:
        page.locator(".signin button").click()
    assert response.value.status == 200
    view = _loaded(page, "inbox")
    assert view.get_attribute("data-state") in {"ready", "empty", "unknown", "stale"}
    assert urlsplit(page.url).path == layout and urlsplit(page.url).fragment == "inbox"
    expect(page.locator("#side-nav [aria-current]")).to_have_text("Support inbox")
    expect(page.locator(".switch-layout a[aria-current]")).to_have_attribute("href", layout + "#inbox")


def test_inbox_fragment_without_grant_never_triggers_a_read(page, address):
    login = page.request.post(
        address + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
    )
    assert login.status == 303
    requests = []
    page.on("request", lambda request: requests.append(urlsplit(request.url).path))
    page.goto(address + "/dashboard#inbox")
    _loaded(page, "team-lead")
    assert urlsplit(page.url).fragment == "team-lead"
    assert "/api/v1/support-inbox" not in requests
    expect(page.locator("[href='#inbox']")).to_have_count(0)
