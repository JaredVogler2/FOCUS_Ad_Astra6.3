"""Published league results in a browser, including a separate five-franchise season."""

from datetime import UTC, datetime

import pytest
from playwright.sync_api import expect

from focus.clock import FixedClock
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.gridiron_setup import save_setup
from focus.gridiron.league import build_setup
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.worker import run_closed_weeks
from focus.orchestration import weekly_services
from focus.runtime import build_services
from tests.gridiron_demo import demo_app
from tests.ui.test_shell import _loaded, _serve


@pytest.fixture(scope="session")
def gridiron_odd_league(tmp_path_factory):
    """Close one real week with one bye, so one win percentage is unknown."""
    root = tmp_path_factory.mktemp("gridiron-odd-league")
    cfg = load_settings(
        {"FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "gridiron", "FOCUS_GRIDIRON_ENABLED": "true"}
    )
    at = datetime(2026, 8, 20, 12, tzinfo=UTC)
    svc = build_services(cfg, clock=FixedClock(at))
    spec = strict_loads((cfg.app_root / "fixtures/gridiron/demo_league.json").read_bytes())
    spec["league_code"] = "gridiron_odd_league"
    spec["franchises"] = spec["franchises"][:5]
    spec["people"] = []
    setup = build_setup(spec, cfg, GridironPolicy.from_policy(svc.policies.gridiron))
    assert save_setup(svc, setup) == "created"
    weekly = weekly_services(svc, at, spec=spec)
    result = run_closed_weeks(at, weekly, "command|closed|2026-08-20T12:00:00Z", rebuild=False)
    assert [w["to_state"] for w in result["weeks"]] == ["CLOSED"], result
    yield from _serve(demo_app(root))


def _login(page, site):
    response = page.request.post(
        site + "/auth/demo-login", form={"persona": "gr-lead"}, max_redirects=0
    )
    assert response.status == 303


def _data(page, site, path):
    result = page.request.get(site + "/api/v1/gridiron/" + path).json()
    assert result["status"] == "ready", result
    return result["data"]


def _open(page, site, route):
    page.goto(site + "/dashboard#gridiron-" + route)
    view = _loaded(page, "gridiron-" + route.split("?")[0])
    expect(view).to_have_attribute("data-state", "ready")
    return view


def test_counts_derived(page, gridiron_odd_league):
    site = gridiron_odd_league
    _login(page, site)
    first = _data(page, site, "schedule?week=1")
    assert first["franchise_count"] == 5 and first["fixture_count"] == 2
    league = _open(page, site, "league?week=1")
    expect(league.locator(".gr-counts dd")).to_have_text(
        ["5", "1", "2", str(first["played_count"]), "4"]
    )
    expect(league.locator(".gr-fixture")).to_have_count(2)
    schedule = _open(page, site, "schedule")
    season = _data(page, site, "schedule")
    expect(schedule.locator(".gr-counts dd")).to_have_text(
        ["5", str(season["week_count"]), str(season["fixture_count"]), str(season["played_count"]), "4"]
    )
    expect(schedule.locator(".gr-fixture")).to_have_count(season["fixture_count"])
    standings = _open(page, site, "standings?week=1")
    expect(standings).to_contain_text("5 franchises")
    rows = standings.get_by_test_id("gr-standings").locator("tbody tr")
    expect(rows).to_have_count(5)
    bye = rows.filter(has=page.locator('td[data-field="win_pct"] [aria-label="unknown"]'))
    expect(bye).to_have_count(1)
    expect(bye.locator('td[data-field="played"]')).to_have_text("0")
    expect(bye.locator('td[data-field="win_pct"]')).to_have_text("—")


def test_unknown_neutral_notplayed_render(page, gridiron_site):
    _login(page, gridiron_site)
    league = _open(page, gridiron_site, "league?week=6")
    withheld = league.locator(".gr-fixture").filter(has=page.locator(".gr-withheld"))
    expect(withheld).to_contain_text(
        "Not played — ratings withheld for Volt (SHIFTS_NOT_SCORED: 1 of 10)"
    )
    expect(withheld).to_contain_text("Review the team's week evidence")
    expect(withheld.locator('[aria-label="unknown"]')).to_have_text(["—", "—"])
    ratings = league.get_by_test_id("gr-team-ratings")
    volt = ratings.locator("tbody tr").filter(has_text="Volt")
    expect(volt.locator('[aria-label="unknown"]')).to_have_text(["—"] * 4)
    league.get_by_role("link", name="Full standings").click()
    standings = _loaded(page, "gridiron-standings")
    expect(standings.get_by_label("Week", exact=True)).to_have_value("6")
    expect(
        standings.locator("tbody tr").filter(has_text="Volt").locator('td[data-field="not_played"]')
    ).to_have_text("1")
    league = _open(page, gridiron_site, "league?week=4")
    torque = league.get_by_test_id("gr-team-ratings").locator("tbody tr").filter(has_text="Torque")
    expect(torque).to_contain_text("No planned work this week — ratings carried forward")
    expect(torque.locator('td[data-field="overall"] [aria-label="unknown"]')).to_have_count(0)
    torque.get_by_role("link", name="Torque").click()
    expect(_loaded(page, "gridiron-team").locator(".gr-ratings")).to_contain_text(
        "No planned work this week"
    )


def test_revised_results_visible(page, gridiron_site):
    _login(page, gridiron_site)
    week = _data(page, gridiron_site, "schedule?week=8")["weeks"][-1]
    unchanged = None
    for game in week["fixtures"]:
        path = "games/" + game["fixture_id"]
        current = _data(page, gridiron_site, path)
        prior = _data(page, gridiron_site, path + "?revision=1")
        if current["provenance"]["play_log_sha"] == prior["provenance"]["play_log_sha"]:
            unchanged = game, current["provenance"]["play_log_sha"]
            break
    assert unchanged
    game, digest = unchanged
    league = _open(page, gridiron_site, "league?week=8")
    fixture = league.locator('[data-fixture="' + game["fixture_id"] + '"]')
    fixture.get_by_role("link", name="revised from revision 1").click()
    match = _loaded(page, "gridiron-game")
    expect(match.locator(".gr-match h2")).to_contain_text("Week 8 · Revision 1")
    expect(match.locator(".gr-provenance")).to_contain_text(digest)
    previous = match.locator(".gr-plays li").all_text_contents()
    assert len(previous) == game["play_count"]
    match.get_by_role("link", name="Revision 2", exact=True).click()
    expect(match.locator(".gr-match h2")).to_contain_text("Week 8 · Revision 2")
    expect(match.locator(".gr-provenance")).to_contain_text(digest)
    assert match.locator(".gr-plays li").all_text_contents() == previous


def test_server_ordering_only(page, gridiron_site):
    """Feed a permuted server projection and ensure the client never sorts or recalculates."""
    _login(page, gridiron_site)
    route = gridiron_site + "/api/v1/gridiron/standings?week=6"
    payload = page.request.get(route).json()
    data = payload["data"]
    order = (4, 1, 2, 0, 5, 3)
    for name in ("rows", "ratings"):
        data[name] = [data[name][idx] for idx in order]
    data["rows"][0].update(league_points=123, diff=-134, win_pct="0.002")
    data["ratings"][0]["overall"] = "99.8"
    page.route(route, lambda request: request.fulfill(json=payload))
    league = _open(page, gridiron_site, "league?week=6")
    for name, key in (("gr-standings", "rows"), ("gr-team-ratings", "ratings")):
        table = league.get_by_test_id(name)
        expect(table.locator('td[data-field="rank"]')).to_have_text(
            [str(row["rank"] or "—") for row in data[key]]
        )
        expect(table.locator("thead button")).to_have_count(0)
    expect(
        league.get_by_test_id("gr-team-ratings").locator('td[data-field="overall"]').first
    ).to_have_text("99.8")
    league.get_by_role("link", name="Full standings").click()
    full = _loaded(page, "gridiron-standings")
    top = full.locator("tbody tr").first
    for key, value in (("league_points", "123"), ("diff", "−134"), ("win_pct", "0.2%")):
        expect(top.locator('td[data-field="' + key + '"]')).to_have_text(value)


def test_labels_and_templates(page, gridiron_site):
    _login(page, gridiron_site)
    for route in ("league?week=8", "standings?week=8", "schedule"):
        view = _open(page, gridiron_site, route)
        assert "\x24{" not in view.inner_html()
        expect(view.locator(".gr-governance")).to_have_text(
            "Gridiron · game only · DEMONSTRATION · FIXTURE · not an employment evaluation"
        )
        if route.startswith("league"):
            expect(view.get_by_test_id("gr-team-ratings")).to_contain_text("Week team rating")
            expect(view.locator(".gr-hero")).to_contain_text(
                "Game only · built from canonical team facts · not an employment evaluation"
            )
            view.get_by_label("Week", exact=True).select_option("6")
            expect(view.locator('[data-week="6"]')).to_be_visible()
            expect(view.locator('[data-week="8"]')).to_have_count(0)
