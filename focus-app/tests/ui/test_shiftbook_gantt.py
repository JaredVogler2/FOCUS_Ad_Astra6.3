"""Browser parity for the signed shift book, scoped crew, time zone and duty charts."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import expect

from tests.ui.test_shell import (
    LAYOUTS,
    _action,
    _context,
    _loaded,
    _login,
    _reply,
    address,
    browser,
    page,
    publication,
)

__all__ = ("address", "browser", "page", "publication")
SITE = ZoneInfo("America/New_York")
FIRST = datetime.fromisoformat("2026-10-26T10:00:00Z")


def _download(view, page):
    with page.expect_download() as clicked:
        view.get_by_role("button", name="Export CSV").click()
    file = clicked.value
    assert file.suggested_filename.startswith("shiftbook-PROD-A-")
    assert file.suggested_filename.endswith(".csv")
    with file.path().open(encoding="utf-8", newline="") as fd:
        return list(csv.reader(fd))


@pytest.mark.parametrize("layout", LAYOUTS)
def test_shiftbook_export(page, publication, layout):
    """Use real HTTP with a scoped persona and a signed fixture, without API interception."""
    url, _ = publication
    _login(page, url)
    page.goto(url + layout + "#shiftbook?team=PROD-A&date=2026-10-26&shift=1")
    view = _loaded(page, "shiftbook")
    data = page.request.get(url + "/api/v1/shiftbook?team=PROD-A&date=2026-10-26&shift=1").json()[
        "data"
    ]
    expect(view.locator("[data-metric=b0]")).to_have_text("550 min")
    expect(view.locator("[data-metric=people]")).to_have_text("5")
    body = view.get_by_test_id("shiftbook").locator("tbody tr")
    csv_rows = _download(view, page)
    assert csv_rows[0] == ["Line", "Job", "Phase", "Start", "End", "Crew"]
    assert len(data["assignments"]) == len(csv_rows) - 1 == body.count() == 4
    for index, (a, row) in enumerate(zip(data["assignments"], csv_rows[1:], strict=True)):
        element = body.nth(index)
        assert element.get_attribute("data-assignment-id") == a["assignment_id"]
        assert row == element.evaluate("""tr => Array.from(tr.cells,
            td => td.querySelector("time")?.dataset.iso || td.innerText)""")
        assert row[0:2] == [str(a["line"]), a["soi"]]
        assert row[3:5] == [
            datetime.fromisoformat(a[k]).astimezone(SITE).isoformat() for k in ("start", "end")
        ]
        assert row[5] == ", ".join(m["display_name"] for m in a["crew"])
    assert [r[3] for r in csv_rows[1:]] == sorted(r[3] for r in csv_rows[1:])
    expect(view.get_by_role("heading", name="Canonical evaluation of this goal")).to_be_visible()
    page.goto(url + layout + "#gantt?team=PROD-A&date=2026-10-26")
    view = _loaded(page, "gantt")
    source = page.request.get(url + "/api/v1/gantt?team=PROD-A&date=2026-10-26").json()["data"]
    expected = sum(len(p["rows"]) for p in source["people"])
    assert expected > 0
    expect(view.locator(".gantt-bar")).to_have_count(expected)
    expect(view.locator(".gantt-shift")).to_have_count(len(source["shifts"]))
    expect(view.locator(".gantt-protected")).to_have_count(
        sum(len(s["protected"]) for s in source["shifts"])
    )


def _mock(page, address, route, data):
    _login(page, address)
    page.route("**/api/v1/context", lambda r: r.fulfill(json=_context()))
    page.route("**/api/v1/" + route + "**", lambda r: r.fulfill(json=_reply(data)))


def test_csv_protects_cells_and_preserves_civil_offset(page, address):
    sample = dict(
        _action(1), soi='=X("crew")', start="2026-11-01T05:15:00Z", end="2026-11-01T06:15:00Z"
    )
    sample["crew"][0]["display_name"] = 'Méchanic, "One"'
    data = {
        "team": "PROD-A",
        "date": "2026-11-01",
        "shift": 1,
        "shift_id": "DEMO:2026-11-01:S1",
        "assignments": [sample],
        "crew_count": None,
        "goal": None,
        "evaluation": {"status": "neutral"},
    }
    _mock(page, address, "shiftbook", data)
    page.goto(address + "/dashboard#shiftbook")
    view = _loaded(page, "shiftbook")
    expect(view.locator("[data-metric=people]")).to_have_text("unknown")
    expect(view).to_contain_text("no score — neutral (no plan or all excused)")
    _, row = _download(view, page)
    assert row[1] == "'" + sample["soi"]
    assert row[3:5] == ["2026-11-01T01:15:00-04:00", "2026-11-01T01:15:00-05:00"]
    assert row[5] == 'Méchanic, "One", Withheld'


def _gantt():
    def at(minutes):
        return (FIRST + timedelta(minutes=minutes)).isoformat()

    duties = [
        ("CARRY_IN", 0, 15, None),
        ("WORK", 15, 45, 1301),
        ("TRAVEL", 45, 50, 1302),
        ("WORK", 50, 70, 1302),
        ("TRAVEL", 70, 75, 1301),
        ("WORK", 75, 135, 1301),
        ("WAIT", 135, 145, 1301),
        ("TOOL", 145, 150, 1301),
        ("OTHER", 150, 160, 1301),
    ]
    rows = [
        {
            "kind": k,
            "start": at(start),
            "end": at(end),
            "line": line,
            "phase_kind": "FINAL_QA" if start == 75 else None,
            "ot": 10 if start == 150 else 0,
            "soi": "A1" if k == "WORK" else None,
        }
        for k, start, end, line in duties
    ]
    return {
        "date": "2026-10-26",
        "team": "PROD-A",
        "purpose": "EXECUTABLE",
        "people": [{"person_id": p, "rows": rows} for p in ("Worker 1", "Worker 2")],
        "shifts": [{"start": at(0), "end": at(480), "protected": [[at(0), at(15), "PRE"]]}],
    }


@pytest.mark.parametrize("layout", LAYOUTS)
def test_gantt_view(page, address, layout):
    model = _gantt()
    _mock(page, address, "gantt", model)
    page.goto(address + layout + "#gantt")
    view = _loaded(page, "gantt")
    expect(view.locator(".gantt-tick")).to_have_text(["06:00", "09:00", "12:00"])
    expect(view.locator(".gantt-hatch")).to_have_count(2)
    expect(view.locator(".gantt-ot")).to_have_count(2)
    expect(view.locator(".gantt-protected")).to_have_count(1)
    for p in model["people"]:
        bars = view.locator('.gantt-bar[data-person-id="' + p["person_id"] + '"]')
        assert bars.count() == len(p["rows"])
        assert bars.evaluate_all("bars => bars.filter(b => b.dataset.kind === 'TRAVEL').length") == 2
        assert "WORK 06:15–06:45 line 1301 job A1" in bars.nth(1).get_attribute("aria-label")
    for width in (375, 390, 820, 1280):
        page.set_viewport_size({"width": width, "height": 830})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    toggle = view.get_by_role("button", name="Show as list")
    toggle.press("Enter")
    expect(view.locator(".gantt-graphic")).to_be_hidden()
    values = view.locator(".chart-values")
    expect(values.locator("summary")).to_have_text("Values (18)")
    assert values.locator("tbody tr").evaluate_all(
        "rs => rs.map(r => [r.cells[0].textContent,r.cells[1].textContent])"
    ) == [[p["person_id"], r["kind"]] for p in model["people"] for r in p["rows"]]
    page.keyboard.press("Tab")
    expect(values.locator("summary")).to_be_focused()


@pytest.mark.parametrize("kind", ["barChart", "stackedBars", "lineChart", "heatmap"])
def test_chart_alternatives(page, address, kind):
    _mock(page, address, "gantt", _gantt())
    page.goto(address + "/dashboard#gantt")
    _loaded(page, "gantt")
    page.evaluate(
        """async kind => {
        const charts = await import("/static/js/charts.js?v=1");
        const labels = ["A", "B", "C"];
        const series = [{label:"Regular",values:[10,0,null]},{label:"Travel",values:[2,3,4]}];
        const node = charts[kind]({title:"Minutes by shift",labels,series,xLabel:"Shift",yLabel:"Minutes"});
        document.getElementById("view-host").replaceChildren(node);
    }""",
        kind,
    )
    chart = page.locator(".focus-chart")
    expect(chart.locator("svg[role=img] > title")).to_have_text("Minutes by shift")
    expect(chart.locator("svg[role=img] > desc")).to_contain_text("Minutes")
    expect(chart.locator(".chart-axis")).to_have_text(["Shift", "Minutes"])
    expect(chart.locator("summary")).to_have_text("Values (6)")
    chart.locator("summary").press("Enter")
    expect(chart.locator("tbody tr")).to_have_count(6)
    expect(chart.locator("tbody tr td:last-child")).to_have_text(["10", "2", "0", "3", "unknown", "4"])
    if kind == "heatmap":
        expect(chart.locator(".chart-cell")).to_have_text(["10", "2", "0", "3", "unknown", "4"])


def test_keyboard_table_sort(page, address):
    samples = [dict(_action(i), line=100 - i) for i in range(1, 52)]
    data = {
        "team": "PROD-A",
        "date": "2026-10-26",
        "shift": 1,
        "shift_id": "DEMO:2026-10-26:S1",
        "assignments": samples,
        "crew_count": None,
        "goal": None,
        "evaluation": None,
    }
    _mock(page, address, "shiftbook", data)
    page.goto(address + "/dashboard#shiftbook")
    view = _loaded(page, "shiftbook")
    grid = view.get_by_test_id("shiftbook")
    column = grid.locator("th[data-field=line]")
    assert column.evaluate("th => getComputedStyle(th).position") == "sticky"
    toggle = column.get_by_role("button", name="Line")
    first = grid.locator("tbody tr").first.locator("td[data-field=line]")
    expect(first).to_have_text("99")
    expect(grid.locator("tbody tr")).to_have_count(50)
    toggle.press("Enter")
    expect(column).to_have_attribute("aria-sort", "ascending")
    expect(first).to_have_text("49")
    expect(toggle).to_be_focused()
    exported = _download(view, page)
    assert [int(row[0]) for row in exported[1:]] == list(range(49, 100))
    toggle.click()
    expect(column).to_have_attribute("aria-sort", "descending")
    expect(first).to_have_text("99")
    toggle.press("Enter")
    expect(grid.locator("th[aria-sort]")).to_have_count(0)
    toggle.press("ArrowUp")
    expect(first).to_have_text("49")
    toggle.press("ArrowDown")
    expect(first).to_have_text("99")
    toggle.press("Escape")
    expect(grid.locator("th[aria-sort]")).to_have_count(0)
    page.set_viewport_size({"width": 375, "height": 842})
    expect(toggle).to_be_hidden()
    view.locator(".mobile-table-sort").select_option("line:1")
    expect(first).to_have_text("49")
    view.get_by_role("button", name="Show 1 more").click()
    expect(grid.locator("tbody tr")).to_have_count(51)
    expect(grid.locator("tbody tr").last).to_be_focused()
