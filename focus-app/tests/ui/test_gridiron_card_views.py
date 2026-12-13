"""Scoped game cards, receipts, revision navigation and privacy on authenticated pages."""

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from tests.ui.test_shell import LAYOUTS, _loaded, _reply, address

__all__ = ("address",)
TEAM = "GFR-" + "1" * 64
PLAYER = "GPL-" + "2" * 64


def _login(page, site, persona="gr-lead"):
    response = page.request.post(site + "/auth/demo-login", form={"persona": persona}, max_redirects=0)
    assert response.status == 303


def _game(*, revision=2, state="ready", reason=None, **payload):
    reasons = []
    if reason:
        reasons.append(
            {"code": reason, "message": "Review league policy.", "next_action": "Open the team card."}
        )
    return _reply(
        {
            "authority": "GAME_ONLY",
            "official_employment_grade": False,
            "league_mode": "FIXTURE",
            "policy_status": "DEMONSTRATION",
            "week": {
                "number": 8,
                "iso_week": "2026-W08",
                "phase": "REGULAR",
                "state": "CLOSED",
                "rating_revision": revision,
            },
            **payload,
        },
        status=state,
        reasons=reasons,
    )


def _context():
    return _game(
        gates={"player_cards": True, "individual_leaderboard": False},
        default_franchise_id=TEAM,
        franchises=[
            {"id": TEAM, "name": "Riveters", "short_name": "RIV", "color": "#FF6900", "ink": "#000000"}
        ],
        weeks=[{"number": i, "iso_week": f"2026-W{i:02}"} for i in (7, 8, 9)],
    )


def _team(revision):
    current = "86.8" if revision == 2 else "84.0"
    return _game(
        revision=revision,
        summary={
            "overall": current,
            "offense": "81.7",
            "defense": "87.0",
            "status": "READY",
            "canonical_status": "demonstration",
        },
        attributes=[
            {
                "code": "PLAYBOOK",
                "name": "Playbook",
                "status": "READY",
                "prior": "84.0",
                "rating": current,
                "delta": "2.8" if revision == 2 else "0.0",
                "weight": "0.30000",
                "raw": "0.870000",
                "sample": "30000",
                "sample_unit": "spm",
            }
        ],
        history=[
            {"week": 7, "overall": None, "offense": None, "defense": None, "status": "UNKNOWN"},
            {"week": 8, "overall": current, "offense": "81.7", "defense": "87.0", "status": "READY"},
        ],
        roster=[{"alias": "Craft", "position": "QB", "kind": "SYNTHETIC_PERSON", "player_id": PLAYER}],
        lineup=[
            {
                "side": "OFFENSE",
                "position": "QB",
                "alias": "Craft",
                "jersey": 15,
                "kind": "AVATAR",
                "two_way": False,
            }
        ],
        receipts_ref=f"/api/v1/gridiron/franchises/{TEAM}/receipts?week=8&revision={revision}",
        revisions=[{"revision": r, "rating_run_id": "GRR-" + str(r) * 64} for r in [1, 2]],
    )


def _receipts(revision):
    return _game(
        revision=revision,
        measures=[
            {
                "attribute": "PLAYBOOK",
                "measure": "PLAN_ADHERENCE",
                "status": "READY",
                "numerator_label": "Completed",
                "numerator": "26100",
                "denominator_label": "Expected",
                "denominator": "30000",
                "raw": "0.870000",
                "sample": "30000",
                "sample_unit": "spm",
                "unit": "spm",
                "source_object": "TeamShift",
                "source_rows": 12,
                "digest": "f" * 64,
            }
        ],
        feeds=[
            {
                "feed": "DEFECT_EVIDENCE",
                "coverage": "COVERED",
                "rows": 9,
                "covered_through": "2026-02-22T05:00:00Z",
                "digest": "c" * 64,
                "issue": None,
            }
        ],
        reconciliation={"sha": str(revision) * 64, "checks": [{"id": "R1", "passed": True}]},
    )


@pytest.mark.parametrize("layout", LAYOUTS)
def test_revision_specific_receipts(page, address, layout):
    _login(page, address)
    calls = []

    def serve(route):
        info = urlsplit(route.request.url)
        path = info.path.removeprefix("/api/v1/gridiron/")
        calls.append((path, parse_qs(info.query)))
        revision = int(calls[-1][1].get("revision", [2])[0])
        response = {
            "context": _context,
            f"franchises/{TEAM}": lambda: _team(revision),
            f"franchises/{TEAM}/receipts": lambda: _receipts(revision),
        }[path]
        route.fulfill(json=response())

    page.route("**/api/v1/gridiron/**", serve)
    page.set_viewport_size({"width": 375, "height": 812})
    page.goto(address + layout + "#gridiron-team?week=8&franchise=" + TEAM)
    view = _loaded(page, "gridiron-team")
    expect(view.get_by_test_id("gr-team-summary")).to_contain_text("86.8")
    expect(view.get_by_test_id("gr-measures")).to_contain_text("Completed = 26100")
    expect(view.get_by_test_id("gr-measures")).to_contain_text("87%")
    expect(view.get_by_test_id("gr-feeds")).to_contain_text("DEFECT_EVIDENCE")
    expect(view.get_by_test_id("gr-attributes")).to_contain_text("+2.8")
    expect(view.get_by_test_id("gr-lineup")).to_contain_text("Craft")
    expect(view.get_by_test_id("gr-roster").get_by_role("link", name="Craft")).to_have_attribute(
        "href", "#gridiron-player?player=" + PLAYER + "&week=8"
    )
    view.get_by_text("Reconciliation checks").click()
    expect(view.locator(".gr-checks")).to_contain_text("R1")
    expect(view.locator(".gr-provenance")).to_contain_text("2" * 64)
    view.locator(".chart-values summary").click()
    expect(view.locator(".chart-values [aria-label='unknown']")).to_have_count(3)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    view.get_by_role("link", name="revised from revision 1").click()
    expect(view.get_by_test_id("gr-team-summary")).to_contain_text("84.0")
    expect(view.locator(".gr-provenance")).to_contain_text("1" * 64)
    assert [p["revision"] for path, p in calls if path.endswith("/receipts")] == [["2"], ["1"]]
    view.get_by_text("Rating revisions").click()
    view.get_by_role("link", name="Revision 2", exact=True).click()
    expect(view.get_by_test_id("gr-team-summary")).to_contain_text("86.8")


def test_out_of_scope_summary_and_gate_fail_closed(page, address):
    _login(page, address)
    calls = []
    restricted = _team(2)
    restricted["reasons"] = _game(reason="DETAIL_OUT_OF_SCOPE")["reasons"]
    fixtures = {
        "context": _context(),
        f"franchises/{TEAM}": restricted,
        "me": _game(state="blocked", reason="NOT_ENROLLED", player_id=PLAYER),
        "leaders": _game(
            state="blocked",
            reason="INDIVIDUAL_LEADERBOARD_DISABLED",
            rows=[{"alias": "Hidden Player", "mvp_points": "198"}],
        ),
    }

    def serve(route):
        key = urlsplit(route.request.url).path.removeprefix("/api/v1/gridiron/")
        calls.append(key)
        route.fulfill(json=fixtures[key])

    page.route("**/api/v1/gridiron/**", serve)
    root = address + "/dashboard#gridiron-"
    page.goto(root + "team")
    view = _loaded(page, "gridiron-team")
    expect(view).to_contain_text("DETAIL_OUT_OF_SCOPE")
    expect(view.get_by_test_id("gr-team-summary")).to_contain_text("86.8")
    expect(view.get_by_test_id("gr-attributes")).to_have_count(0)
    expect(view.get_by_test_id("gr-roster").locator("a")).to_have_count(0)
    expect(view.get_by_test_id("gr-receipts")).to_have_count(0)
    assert not any(p.endswith("/receipts") for p in calls)
    page.goto(root + "player")
    view = _loaded(page, "gridiron-player")
    expect(view).to_contain_text("NOT_ENROLLED")
    assert not any(p.startswith("players/") for p in calls)
    page.goto(root + "leaders")
    view = _loaded(page, "gridiron-leaders")
    expect(view).to_contain_text("INDIVIDUAL_LEADERBOARD_DISABLED")
    expect(view).not_to_contain_text("Hidden Player")
    expect(view.locator(".gr-governance")).to_contain_text("not an employment evaluation")


def _league(page, gridiron_site):
    data = page.request.get(gridiron_site + "/api/v1/gridiron/context").json()["data"]
    return {f["code"]: f["id"] for f in data["franchises"]}


def test_real_team_history_scope_and_receipts(page, gridiron_site):
    _login(page, gridiron_site)
    league = _league(page, gridiron_site)
    team_url = gridiron_site + "/dashboard#gridiron-team?franchise="
    page.goto(team_url + league["RIV"] + "&week=8")
    team = _loaded(page, "gridiron-team")
    expect(team.get_by_test_id("gr-attributes").locator("[data-attribute]")).to_have_count(8)
    team.get_by_role("button", name="Receipts", exact=True).click()
    expect(team.get_by_test_id("gr-receipts")).to_be_focused()
    expect(team.get_by_test_id("gr-measures")).to_contain_text("PLAN_ADHERENCE")
    expect(team.get_by_test_id("gr-feeds")).to_contain_text("DEFECT_EVIDENCE")
    team.get_by_text("Reconciliation checks").click()
    expect(team.locator(".gr-checks li")).to_have_count(6)
    expect(team.get_by_test_id("gr-lineup-table")).to_be_visible()
    expect(team.get_by_test_id("gr-roster-table")).to_contain_text("Drift Fox")
    team.get_by_role("link", name="revised from revision 1").click()
    expect(
        team.locator(".gr-provenance dt")
        .get_by_text("Rating revision", exact=True)
        .locator("..")
        .locator("dd")
    ).to_have_text("1")
    team.get_by_label("Week", exact=True).select_option("5")
    expect(team.get_by_test_id("gr-team-summary")).to_contain_text("Week 5")
    expect(team.locator(".gr-history")).to_contain_text("Through week 5")
    assert "revision=" not in page.url
    page.goto(team_url + league["VLT"] + "&week=6")
    team = _loaded(page, "gridiron-team")
    expect(team.get_by_test_id("gr-team-summary").locator('[aria-label="unknown"]')).to_have_count(3)
    expect(team).to_contain_text("DETAIL_OUT_OF_SCOPE")
    expect(team.get_by_test_id("gr-receipts")).to_have_count(0)
    expect(team.get_by_test_id("gr-attributes")).to_have_count(0)
    page.goto(team_url + league["TRQ"] + "&week=4")
    expect(_loaded(page, "gridiron-team")).to_contain_text(
        "No planned work this week — ratings carried forward"
    )


def test_real_private_player_and_catalog(page, gridiron_site):
    _login(page, gridiron_site, "gr-player")
    page.set_viewport_size({"width": 390, "height": 844})
    path = gridiron_site + "/dashboard/classic#gridiron-"
    page.goto(path + "player?week=5")
    player = _loaded(page, "gridiron-player")
    expect(player).to_contain_text("visible only to you and your team lead")
    expect(player.get_by_test_id("gr-player-summary")).to_contain_text("Drift Fox")
    expect(player.get_by_test_id("gr-player-fits")).to_be_visible()
    player.locator(".chart-values summary").click()
    assert player.locator(".chart-values tbody tr td:first-child").all_text_contents() == [
        "W1",
        "W2",
        "W3",
        "W4",
        "W5",
    ]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(path + "leaders")
    leaders = _loaded(page, "gridiron-leaders")
    expect(leaders).to_contain_text("INDIVIDUAL_LEADERBOARD_DISABLED")
    expect(leaders.locator("table")).to_have_count(0)
    page.goto(path + "about")
    about = _loaded(page, "gridiron-about")
    rows = about.get_by_test_id("gr-catalog-table").locator("tbody tr")
    expect(rows).to_have_count(8)
    expect(rows.first).to_contain_text("PLAN_ADHERENCE")
    expect(rows.first).to_contain_text("30%")
    expect(about.get_by_test_id("gr-legend")).to_contain_text("Unavailable")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
