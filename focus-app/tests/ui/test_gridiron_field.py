"""Exercise the real shell and replay renderer with a short, deterministic two-page game."""

from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from focus.config import load_settings
from focus.web.views import view_registry
from tests.ui.test_shell import LAYOUTS, _context, _loaded, _login, _reply, address

__all__ = ("address",)

GAME = "GFX-" + "a" * 64
HOME = "GFR-" + "b" * 64
AWAY = "GFR-" + "c" * 64
TEAMS = [
    {"id": HOME, "name": "Flight", "short_name": "FLT", "color": "#0652FF", "ink": "#FFFFFF"},
    {"id": AWAY, "name": "Wing", "short_name": "WNG", "color": "#A547FF", "ink": "#000000"},
]
SEED = "3643610477029687211"


def _slot(team, position, slot):
    return {
        "player_id": team + position + str(slot),
        "alias": team + "-" + position + str(slot),
        "slot": slot,
        "position": position,
        "jersey": 20 + slot,
        "kind": "AVATAR",
        "side": "DEFENSE" if position in {"DL", "LB", "DB"} else "OFFENSE",
        "two_way": False,
    }


def _lineup(team):
    formation = {"QB": 1, "RB": 1, "WR": 3, "OL": 5, "TE": 1, "DL": 4, "LB": 3, "DB": 4}
    return [
        _slot(team, position, number)
        for position, count in formation.items()
        for number in range(1, count + 1)
    ]


def _play(number, possession, spot, kind="PASS"):
    side = "FLT" if possession == HOME else "WNG"
    return {
        "number": number,
        "quarter": 1,
        "clock": 910 - number * 10,
        "possession": possession,
        "yard_line": spot,
        "end_yard_line": min(spot + 5, 100),
        "down": 2 if kind == "PASS" else None,
        "distance": 10 if kind == "PASS" else None,
        "play_type": kind,
        "actor": side + "QB1",
        "target": side + "WR2",
        "defender": None,
        "home_points_after": 6,
        "away_points_after": 0,
        "description": "Retained play " + str(number),
    }


PLAYS = [
    _play(1, HOME, 25),
    _play(2, AWAY, 25),
    _play(3, HOME, 98, "TWO_POINT"),
    _play(4, AWAY, 98, "TWO_POINT"),
]


def _open(page, address, *, layout="/dashboard", play=1, corrupt=False):
    _login(page, address)
    context = _context()
    context["data"]["views"] = view_registry(replace(load_settings({}), gridiron_enabled=True))
    page.route("**/api/v1/context", lambda r: r.fulfill(json=context))
    requests = []
    game = {
        "result": {
            "fixture_id": GAME,
            "outcome": "SIMULATED",
            "home": HOME,
            "away": AWAY,
            "winner": HOME,
            "home_points": 6,
            "away_points": 0,
            "play_count": 4,
            "revision": 2,
            "previous_revision": 1,
            "went_to_overtime": True,
            "tiebreak_rule": "HIGHER_SEED",
        },
        "revisions": [{"revision": 1}, {"revision": 2}],
        "lineups": {"home": _lineup("FLT"), "away": _lineup("WNG")},
        "box": [
            {
                "alias": "Zulu",
                "franchise_id": HOME,
                "stats": {"pass_yds": 45, "tackles": 1},
                "display_order": 1,
            },
            {
                "alias": "Alpha",
                "franchise_id": AWAY,
                "stats": {"rush_att": 10, "punts": 3},
                "display_order": 2,
            },
        ],
        "provenance": {
            "seed": SEED,
            "engine_version": "test",
            "play_log_sha": "b" * 64,
            "lineup_sha": "c" * 64,
            "box_sha": "f" * 64,
            "rating_run_id": "fixture",
            "rating_revision": 2,
        },
    }

    def serve(route):
        request = route.request
        url = urlsplit(request.url)
        query = parse_qs(url.query)
        requests.append((request.method, url.path, query))
        data = {
            "authority": "GAME_ONLY",
            "official_employment_grade": False,
            "policy_status": "TEST",
            "league_mode": "FIXTURE",
            "week": {"number": 8},
        }
        cursor = None
        if url.path.endswith("/context"):
            data.update(franchises=TEAMS)
        elif url.path.endswith("/games/" + GAME):
            data.update(game)
        elif url.path.endswith("/games/" + GAME + "/plays"):
            second = query.get("cursor") == ["continue"]
            if not second:
                cursor = "continue"
            data.update(
                plays=PLAYS[2:] if second else PLAYS[:2],
                play_count=4,
                revision=3 if corrupt and second else 2,
            )
        else:
            raise AssertionError(request.url)
        route.fulfill(json={**_reply(data), "next_cursor": cursor})

    page.route("**/api/v1/gridiron/**", serve)
    page.goto(address + layout + f"#gridiron-game?fixture={GAME}&play={play}")
    view = _loaded(page, "gridiron-game")
    assert all(method == "GET" for method, _, _ in requests)
    assert [query.get("revision") for _, path, query in requests if path.endswith("/plays")] == [
        ["2"],
        ["2"],
    ]
    return view


@pytest.mark.parametrize("layout", LAYOUTS)
def test_field_orientation_and_aria(page, address, layout):
    view = _open(page, address, layout=layout)
    field = view.locator(".gr-pitch svg")
    expect(field).to_have_attribute("viewBox", "0 0 1000 525")
    expect(field).to_have_attribute("role", "img")
    expect(field).to_have_attribute(
        "aria-label", "Offense: FLT, defense: WNG, down 2, distance 10 yards, ball spot 25"
    )
    expect(field.locator("g[role=img][aria-label]")).to_have_count(22)
    actor = field.get_by_role("img", name="FLT-QB1, QB, FLT")
    expect(actor.locator("circle[stroke]")).to_have_attribute("r", "19")
    expect(actor.locator("text")).to_have_attribute("fill", "#FFFFFF")
    expect(field.locator(".gr-los")).to_have_attribute("x1", "300")
    expect(field.locator(".gr-first")).to_have_attribute("x1", "380")
    page.keyboard.press("ArrowRight")
    expect(field.locator(".gr-los")).to_have_attribute("x1", "700")
    expect(field.locator(".gr-first")).to_have_attribute("x1", "620")
    expect(field.locator("[data-position=QB] text")).to_have_attribute("fill", "#000000")
    expect(field.locator(".gr-flight")).to_have_attribute("d", "M700 262 Q680 144 660 262")
    for x in ("880", "120"):
        page.keyboard.press("ArrowRight")
        expect(field.locator(".gr-los")).to_have_attribute("x1", x)
        expect(field.locator(".gr-first")).to_have_count(0)
    for width in (375, 390, 820, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_replay_keyboard_and_reduced_motion(page, address):
    page.clock.install()
    view = _open(page, address, play=2)
    caption = view.locator(".gr-caption")
    live = view.locator(".gr-description[aria-live=polite]")
    expect(caption).to_have_text("Play 2 of 4 · Q1 · 14:50")
    page.keyboard.press("ArrowLeft")
    expect(live).to_have_text("Retained play 1")
    page.keyboard.press("Space")
    expect(live).to_have_text("Autoplay is off (reduced motion)")
    expect(view.get_by_role("button", name="Next play")).to_be_focused()
    page.keyboard.press("Space")
    page.clock.fast_forward(3000)
    expect(caption).to_contain_text("Play 1 of 4")
    view.locator("[data-play='3']").press("Enter")
    expect(live).to_have_text("Retained play 3")
    page.keyboard.press("Home")
    expect(live).to_have_text("Retained play 1")
    view.get_by_role("button", name="Text replay").click()
    expect(view.locator(".gr-pitch svg")).to_be_hidden()
    expect(view.locator(".gr-plays li")).to_have_count(4)
    expect(view.locator(".gr-plays li").last).to_contain_text("FLT 6 · WNG 0")
    view.get_by_role("button", name="Text replay").click()
    expect(view.locator(".gr-pitch svg")).to_be_visible()


def test_autoplay_pause_end_and_preference_change(page, address):
    page.clock.install()
    page.emulate_media(reduced_motion="no-preference")
    view = _open(page, address)
    caption = view.locator(".gr-caption")
    page.keyboard.press("Space")
    expect(view.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.clock.fast_forward(750)
    expect(caption).to_contain_text("Play 2 of 4")
    page.keyboard.press("Space")
    page.clock.fast_forward(1500)
    expect(caption).to_contain_text("Play 2 of 4")
    page.keyboard.press("Space")
    page.emulate_media(reduced_motion="reduce")
    expect(view.locator(".gr-description")).to_have_text("Autoplay is off (reduced motion)")
    page.clock.fast_forward(1500)
    expect(caption).to_contain_text("Play 2 of 4")
    page.emulate_media(reduced_motion="no-preference")
    view.get_by_role("button", name="Play", exact=True).click()
    page.clock.run_for(1700)
    expect(caption).to_contain_text("Play 4 of 4")
    expect(view.get_by_role("button", name="Play", exact=True)).to_be_visible()


def test_box_statistics_revisions_and_provenance(page, address):
    view = _open(page, address)
    expect(view.locator(".gr-match")).to_contain_text("Overtime")
    expect(view.locator(".gr-revised")).to_have_attribute(
        "href", "#gridiron-game?fixture=" + GAME + "&revision=1"
    )
    expect(view.locator(".gr-provenance")).to_contain_text(SEED)
    box = view.get_by_test_id("gridiron-box")
    expect(box.locator("td[data-field=alias]")).to_have_text(["Zulu", "Alpha"])
    view.get_by_role("tab", name="Offense").press("ArrowRight")
    expect(box).to_contain_text("Tackles 1")
    view.get_by_role("tab", name="Special").click()
    expect(box).to_contain_text("Punts 3")
    view.locator("summary").first.click()
    expect(view.get_by_test_id("gridiron-lineup-home")).to_contain_text("Avatar")


def test_replay_fails_closed_on_mixed_revisions(page, address):
    view = _open(page, address, corrupt=True)
    expect(view).to_have_attribute("data-state", "error")
    expect(view.locator(".gr-replay")).to_have_count(0)


def test_replay_frozen_season_and_revision_history(page, gridiron_site):
    """Verify a complete season replay via authenticated endpoints with no interception."""
    response = page.request.post(
        gridiron_site + "/auth/demo-login", form={"persona": "gr-lead"}, max_redirects=0
    )
    assert response.status == 303
    path = gridiron_site + "/api/v1/gridiron/"
    schedule = page.request.get(path + "schedule?week=8").json()["data"]
    fixture = schedule["default_fixture_id"]
    result = page.request.get(path + "games/" + fixture).json()["data"]
    page.goto(gridiron_site + "/dashboard#gridiron-game?fixture=" + fixture + "&play=42")
    view = _loaded(page, "gridiron-game")
    assert view.get_attribute("data-state") == "ready", view.inner_text()[:500]
    expect(view.locator(".gr-caption")).to_contain_text("Play 42 of ")
    expect(view.locator(".gr-plays li")).to_have_count(result["result"]["play_count"])
    expect(view.locator(".gr-provenance")).to_contain_text(result["provenance"]["seed"])
    expect(view.locator(".gr-provenance")).to_contain_text(result["provenance"]["play_log_sha"])
    expect(view.locator(".gr-pitch svg g[role=img]")).to_have_count(22)
    expect(view.locator("[data-play='42']")).to_be_in_viewport()
    view.get_by_role("link", name="revised from revision 1").click()
    expect(view.locator(".gr-match h2")).to_contain_text("Week 8 · Revision 1")
    before = page.request.get(path + "games/" + fixture + "?revision=1").json()["data"]
    expect(view.locator(".gr-provenance")).to_contain_text(before["provenance"]["play_log_sha"])
    expect(view.locator(".gr-plays li")).to_have_count(before["result"]["play_count"])
    withheld = next(
        item
        for week in schedule["weeks"]
        for item in week["fixtures"]
        if item["outcome"] == "RATING_UNKNOWN"
    )
    page.goto(gridiron_site + "/dashboard#gridiron-game?fixture=" + withheld["fixture_id"])
    expect(view.locator(".gr-withheld")).to_contain_text("Not played — ratings withheld for")
    expect(view.locator(".gr-replay")).to_have_count(0)
    expect(view.locator(".gr-final [aria-label=unknown]")).to_have_count(2)
