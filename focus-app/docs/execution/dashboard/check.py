"""Exercise the standalone FOCUS design in installed Chromium without a server."""

import argparse
import json
import shutil
import statistics
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
SOURCE = (HERE / "index.html").read_text(encoding="utf-8")
WEEK = ["86.0%", "99,540 min", "85,575 min", "13,965 min"]


def check_layout(page, screenshots):
    roles = page.locator("#chooser option").evaluate_all("items=>items.map(x=>x.value)")
    assert len(set(roles)) == len(roles) == 14
    checked = 0
    for w, h in [
        (1440, 950),
        (1280, 900),
        (1060, 820),
        (820, 1000),
        (390, 844),
        (320, 740),
        (375, 812),
    ]:
        page.set_viewport_size({"width": w, "height": h})
        for role in roles:
            page.locator("#chooser").select_option(role)
            expect(page.locator("h1")).to_be_visible()
            if role in ("director", "super", "manager", "senior"):
                expect(page.locator("#trend circle").first).to_be_attached()
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert overflow <= 0, (w, role, overflow)
            checked += 1
            if screenshots and (w, role) in {
                (1440, "director"),
                (1280, "director"),
                (390, "director"),
                (1280, "mechanic"),
                (1280, "supply"),
                (320, "supply"),
                (390, "quality"),
            }:
                page.screenshot(path=screenshots / f"{role}-{w}.png", full_page=True)
    return checked


def click(page, action, value=""):
    page.locator(f'[data-act="{action}"][data-val="{value}"]:visible').last.click()


def check_history(page):
    page.locator("#chooser").select_option("director")
    expect(page.locator(".value")).to_have_text(WEEK)
    page.locator("summary").click()
    expect(page.locator("details tbody tr")).to_have_count(7)
    click(page, "compare")
    expect(page.locator("dialog tbody tr")).to_have_count(2)
    page.keyboard.press("Escape")
    click(page, "definition")
    expect(page.locator("dialog")).to_contain_text("98,235")
    click(page, "loss", "all")
    expect(page.locator("dialog tbody tr")).to_have_count(20)
    page.keyboard.press("Escape")
    click(page, "loss", 0)
    expect(page.locator("dialog")).to_contain_text("4,030")
    for label in page.locator("dialog tbody tr td:nth-child(4)").all_text_contents():
        assert label == "Late parts & kits"
    page.keyboard.press("Escape")
    click(page, "scope", "p2")
    expect(page.locator(".table-card tbody tr")).to_have_count(2)
    click(page, "scope", "t4")
    click(page, "period", "shift")
    expect(page.locator("#shift")).to_have_value("1")
    expect(page.locator(".value")).to_have_text(["92.9%", "630 min", "585 min", "45 min"])
    expect(page.locator("#trend rect")).to_have_count(2)
    click(page, "period", "day")
    expect(page.locator("#shift")).to_have_value("all")
    page.locator("#scope").select_option("all")
    for period, size in [
        ("day", 24),
        ("week", 168),
        ("month", 30 * 24),
        ("quarter", 92 * 24),
        ("year", 365 * 24),
    ]:
        click(page, "period", period)
        expect(page.locator(".metrics")).to_contain_text(f"{size:,} team-shifts")
    click(page, "period", "custom")
    page.locator("#date-from").fill("2026-10-25")
    page.locator("#date-to").fill("2026-10-01")
    page.locator("dialog button.primary").click()
    expect(page.locator("#date-error")).to_contain_text("in order")
    page.locator("#date-from").fill("2025-01-01")
    page.locator("#date-to").fill("2026-10-25")
    page.locator("dialog button.primary").click()
    expect(page.locator(".metrics")).to_contain_text("15,912 team-shifts")
    expect(page.locator("details tbody tr")).to_have_count(14)
    click(page, "compare")
    expect(page.locator("dialog")).to_contain_text("beyond")
    page.keyboard.press("Escape")
    page.locator("#shift").select_option("3")
    expect(page.locator(".metrics")).to_contain_text("5,304 team-shifts")
    page.locator("#shift").select_option("all")
    # Reconcile every day, shift and team independently of the UI's aggregation code.
    data = page.evaluate("""() => {
        const expected = {original:0,planned:0,done:0,miss:0,n:0,count:0,loss:Array(6).fill(0)};
        for (let team=0;team<8;team++) for (let sh=1;sh<=3;sh++) for(let d=first;d<=last;d++){
            const row=exampleDay(d,team,sh);
            expected.original+=row.original;
            expected.planned+=row.planned;
            expected.done+=row.done;
            expected.miss+=row.planned-row.done;
            expected.n++;
            expected.count+=Number(row.done<row.planned);
            expected.loss[row.cause]+=row.planned-row.done;
        }
        const actual=summarize();
        return {expected,...actual}
    }""")
    expected = data["expected"]
    assert expected == data["total"]
    for key in ("planned", "original", "done", "miss", "n", "count"):
        assert sum(row[key] for row in data["trend"]) == expected[key]
        assert sum(row[key] for row in data["groups"].values()) == expected[key]
    assert expected["miss"] == sum(expected["loss"])
    # Warm in-page aggregation only. This excludes retrieval, rendering, and grading.
    timings = page.evaluate("""() => Array.from({length:32},()=>{
        const start=performance.now();const count=summarize().total.n;
        if(count!==15912)throw Error("Incomplete scope");
        return performance.now()-start;
    })""")[2:]
    page.locator("footer button").click()
    return {
        "team_shifts": expected["n"],
        "trials": len(timings),
        "median_ms": round(statistics.median(timings), 2),
        "p95_ms": round(sorted(timings)[28], 2),
    }


def check_priority(page):
    page.set_viewport_size({"width": 320, "height": 740})

    def choose(persona):
        page.locator("#chooser").select_option(persona)

    choose("supply")
    expect(page.locator("#queue-filter")).to_have_count(0)
    expect(page.locator("#mobile-nav option")).to_have_count(1)
    titles = page.locator(".issue-title")
    expect(titles).to_have_text(["Kit K4", "Part P17", "Kit K8"])
    cards = page.locator(".event")
    expect(cards.nth(0)).to_contain_text("20 min late")
    expect(cards.nth(0)).to_contain_text("Also blocked by Tag T9")
    expect(cards.nth(0)).to_contain_text("$1,500 lower")
    expect(cards.nth(1)).to_contain_text("$500 higher")
    expect(cards.nth(2)).to_contain_text("Downstream unknown")
    click(page, "incident", "I-101")
    dlg = page.locator("dialog")
    expect(dlg).to_contain_text("Clearing this report alone may release no work")
    expect(dlg).to_contain_text("1309")
    expect(dlg).to_contain_text("45 min")
    expect(dlg).to_contain_text("Synthetic what-if")
    expect(dlg).not_to_contain_text("$72,000")
    expect(dlg).not_to_contain_text("$48,000")
    assert dlg.evaluate("el=>el.scrollWidth<=el.clientWidth")
    page.keyboard.press("Escape")
    page.locator("#sort-mode").select_option("time")
    expect(titles).to_have_text(["Kit K8", "Kit K4", "Part P17"])
    page.locator("#priority-filter").select_option("unknown")
    expect(titles).to_have_text(["Kit K8"])
    page.locator("#position-filter").select_option("2")
    expect(page.locator("#view")).to_contain_text("No reports match")
    page.locator("#priority-filter").select_option("shared")
    expect(titles).to_have_text(["Kit K4"])
    choose("liaison")
    expect(titles).to_have_text(["Tag T9", "Tag T14", "Tag T18"])
    expect(cards.nth(0)).to_contain_text("$1,500 lower")
    expect(cards.nth(1)).to_contain_text("$625 lower")
    page.locator("#priority-filter").select_option("urgent")
    expect(titles).to_have_count(2)
    choose("lscc")
    expect(titles).to_have_count(4)
    page.locator("#sort-mode").select_option("flow")
    expect(titles).to_have_text(["Kit K4", "Part P17", "Tool LT6", "Kit K8"])
    choose("director")
    page.locator("#mobile-nav").select_option("queue")
    expect(page.locator("#view")).to_contain_text("8 of 8 reports · 7 distinct jobs")
    click(page, "incident", "I-101")
    expect(dlg).to_contain_text("−$2,000")
    expect(dlg).to_contain_text("+$500")
    expect(dlg).to_contain_text("$1,500 lower")
    page.keyboard.press("Escape")
    choose("mechanic")
    click(page, "report", 1)
    page.locator("#cause").select_option("3")
    page.locator("#reference").fill("Tool LT7")
    page.locator("dialog button.primary").click()
    choose("supply")
    expect(cards.filter(has_text="Kit K4")).not_to_contain_text("$1,500 lower")
    expect(page.locator("#view")).not_to_contain_text("Tool LT7")
    expect(cards.filter(has_text="Kit K4").locator(".impact")).to_contain_text("Unknown")
    page.locator("footer button").click()
    page.set_viewport_size({"width": 375, "height": 812})


def check_workflows(page):
    def choose(role):
        page.locator("#chooser").select_option(role)

    def send(cause, ref):
        click(page, "report", 2)
        page.locator("#cause").select_option(str(cause))
        page.locator("#reference").fill(ref)
        page.locator("dialog button.primary").click()

    choose("mechanic")
    click(page, "task", 0)
    click(page, "report", 0)
    expect(page.locator("#reference option")).to_have_count(3)
    page.locator("dialog button.primary").click()
    expect(page.locator("dialog")).to_be_visible()
    page.locator("#reference").evaluate("e=>e.add(new Option('Cross-line','1303/A19',true,true))")
    page.locator("dialog button.primary").click()
    expect(page.locator("#report-error")).to_contain_text("this aircraft")
    page.locator("#reference").select_option("1301/A19")
    page.locator("dialog button.primary").click()
    expect(page.locator("#status")).to_contain_text("Industrial Engineering + Team lead")
    send(0, "Kit 43")
    expect(page.locator("#status")).to_contain_text("LSCC + Supply Chain")
    send(0, "kit 43")
    expect(page.locator("#status")).to_contain_text("Already recorded")
    send(3, "Tool 14")
    expect(page.locator("#status")).to_contain_text("Tool 14 → LSCC")
    send(4, "Tag 34")
    expect(page.locator("#status")).to_contain_text("Liaison Engineering + QA")
    send(2, "Inspection 6")
    expect(page.locator("#status")).to_contain_text("Inspection 6 → QA")
    choose("ie")
    expect(page.locator(".event")).to_have_count(2)
    click(page, "incident", "I-109")
    expect(page.locator("dialog")).to_contain_text("A19")
    expect(page.locator("dialog")).to_contain_text("Withheld")
    click(page, "ack", "I-109|ie")
    expect(page.locator(".event").filter(has=page.get_by_role("heading", name="A19"))).to_contain_text(
        "1/2 acknowledged"
    )
    choose("lscc")
    expect(page.locator(".event-list")).to_contain_text("Tool 14")
    click(page, "incident", "I-110")
    click(page, "ack", "I-110|lscc")
    choose("supply")
    expect(page.locator(".event-list")).not_to_contain_text("Tool 14")
    expect(page.locator(".event").filter(has_text="Kit 43")).to_contain_text("1/2 acknowledged")
    click(page, "incident", "I-110")
    click(page, "ack", "I-110|supply")
    expect(page.locator(".event").filter(has_text="Kit 43")).to_contain_text("2/2 acknowledged")
    choose("liaison")
    expect(page.locator(".event-list")).to_contain_text("Tag 34")
    choose("quality")
    for status, n in [("Ready", 2), ("Projected", 2), ("On hold", 1), ("All", 5)]:
        click(page, "qa", status)
        expect(page.locator(".event")).to_have_count(n)
    page.locator("#mobile-nav").select_option("queue")
    expect(page.locator(".event-list")).to_contain_text("Inspection 6")
    choose("director")
    expect(page.locator(".value")).to_have_text(WEEK)
    page.locator("#mobile-nav").select_option("queue")
    expect(page.locator(".event")).to_have_count(13)
    click(page, "incident", "I-101")
    expect(page.locator("dialog")).to_contain_text("Tag T9")
    expect(page.locator("dialog")).to_contain_text("$72,000")
    expect(page.locator("dialog [data-act=ack]")).to_have_count(0)
    page.keyboard.press("Escape")
    page.locator("footer button").click()
    expect(page.locator(".value")).to_have_text(WEEK)
    page.locator("#mobile-nav").select_option("queue")
    expect(page.locator(".event")).to_have_count(8)


def check_fleet(page, screenshots):
    page.locator("#chooser").select_option("director")
    page.locator("#mobile-nav").select_option("fleet", force=True)
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 950})
        expect(page.locator("h1")).to_have_text("Fleet delivery")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        expect(page.locator("[data-act=fleet-line]")).to_have_count(50)
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"fleet-{width}.png")
    page.locator("#fleet-filter").select_option("est")
    expect(page.locator("[data-act=fleet-line]")).to_have_count(10)
    page.locator("#fleet-filter").select_option("exact")
    expect(page.locator("[data-act=fleet-line]")).to_have_count(40)
    page.locator("#fleet-filter").select_option("late")
    expect(page.locator("[data-act=fleet-line]")).to_have_count(1)
    page.locator("#fleet-model").select_option("9")
    expect(page.locator("[data-act=fleet-line]")).to_have_count(0)
    page.locator("#fleet-model").select_option("10")
    page.locator("[data-act=fleet-line]").click()
    dialog = page.locator("dialog")
    for text in ("1301", "Qatar Airways", "520", "$23,266.77", "787-10 average", "Nov 13"):
        expect(dialog).to_contain_text(text)
    assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
    page.keyboard.press("Escape")
    page.locator("[data-act=fleet-runs]").click()
    for text in ("44.269 s", "112.025 s", "Retention"):
        expect(dialog).to_contain_text(text)
    page.keyboard.press("Escape")
    for role in ("mechanic", "quality", "lscc", "manager"):
        page.locator("#chooser").select_option(role)
        expect(page.locator("#mobile-nav option[value=fleet]")).to_have_count(0)
    page.locator("#chooser").select_option("planner")
    page.locator("#mobile-nav").select_option("fleet")
    expect(page.locator("[data-act=fleet-line]")).to_have_count(50)


def run(*, screenshots=None):
    if screenshots:
        screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        page = browser.new_page(reduced_motion="reduce")
        page.set_default_timeout(3000)
        errors = []
        remote = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.on("request", lambda req: remote.append(req.url))
        page.set_content(SOURCE)
        expect(page.get_by_role("heading", level=1)).to_have_text("Building performance")
        checked = check_layout(page, screenshots)
        timings = check_history(page)
        check_priority(page)
        check_workflows(page)
        check_fleet(page, screenshots)
        assert not errors, errors
        assert not remote, remote
        print(
            json.dumps(
                {
                    "chromium": browser.version,
                    "layout_checks": checked,
                    "history": timings,
                    "requests": len(remote),
                }
            )
        )
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots", type=Path)
    run(**vars(parser.parse_args()))
