"""Exercise the standalone FOCUS design in installed Chromium without a server."""

import argparse
import json
import re
import shutil
import statistics
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
HTML = HERE / "index.html"
OBSERVATION = HERE.parents[2] / "evidence/21/observation.json"
WEEK = ["86.0%", "99,540 min", "85,575 min", "13,965 min"]


def observation_archive():
    """This archived example has no pending or unknown units at the cutoff."""
    record = json.loads(OBSERVATION.read_text(encoding="utf-8"))
    assert record["as_of"] == "2026-10-26T20:00:00Z"
    assert record["shift"] == "DEMO:2026-10-26:S1"
    assert record["feeds"] == 8
    assert record["rows"] == record["admitted"] + record["quarantined"]
    assert record["admitted"] == record["new_rows"] + record["duplicates"]
    assert [r["team"] for r in record["teams"]] == ["PROD-A", "PROD-B", "QA"]
    for row in record["teams"]:
        assert row["pending_units"] == 0
        assert row["original_units"] + row["added_units"] == row["earned_units"] + row["missed_units"]
        assert row["excused_units"] <= row["missed_units"]
        assert (
            row["excused_minutes"] + row["earned_minutes"]
            <= row["original_minutes"] + row["added_minutes"]
        )
    # Retain only aggregate routing. No subject, goal or claim identifiers.
    review = json.loads(OBSERVATION.with_name("review.json").read_text(encoding="utf-8"))
    assert review["status"] == "ok" and not review["truncated"]
    assert review["scope"] == "SITE=DEMO;PROGRAM=787"
    assert len(review["claims"]) == review["counts"]["claims"] == 6
    counts = Counter()
    for claim in review["claims"]:
        assert claim["team"] in {"PROD-A", "PROD-B", "QA"}
        route = {"CROSS_TEAM_PREDECESSOR": "IE", "SKILL_SHORTAGE": "manager"}[claim["cause"]]
        assert claim["routes"] == [route]
        counts[claim["team"], claim["cause"], route] += 1
    return {
        **record,
        "review": [
            {"team": team, "cause": cause, "route": route, "claims": n}
            for (team, cause, route), n in sorted(counts.items())
        ],
    }


def embed_observation():
    """Refresh only the inert copy. Escape markup even inside the JSON script."""
    if not __debug__:
        raise ValueError("Evidence checks require assertions")
    current = HTML.read_bytes()
    marker = b'<script type="application/json" id="observation-data">'
    assert current.count(marker) == 1
    prefix, body = current.split(marker)
    old, suffix = body.split(b"</script>", 1)
    json.loads(old)
    data = json.dumps(observation_archive(), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    safe = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    updated = prefix + marker + safe.encode("ascii") + b"</script>" + suffix
    if updated != current:
        if HTML.read_bytes() != current:
            raise ValueError("Dashboard changed during generation. Retry on the latest file.")
        HTML.write_bytes(updated)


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


def check_dated(page, screenshots):
    click(page, "fleet-trial", "dated")
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 950})
        expect(page.locator("h1")).to_have_text("Fleet delivery")
        expect(page.locator("[data-act=dated-line]")).to_have_count(50)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        for text in ("3,040", "2,299", "485", "6,703", "$4,614,845.50"):
            expect(page.locator("#view")).to_contain_text(text)
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"dated-{width}.png")
        click(page, "trial-time")
        clock = page.locator("dialog")
        for text in ("316.949 s", "262.425 s", "265.120 s", "1,074", "92 shift goals"):
            expect(clock).to_contain_text(text)
        assert clock.evaluate("el=>el.scrollWidth<=el.clientWidth")
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"trial-{width}.png")
        click(page, "trial-sample", "sql")
        for text in ("288.217 s", "343.077 s", "307.940 s"):
            expect(clock).to_contain_text(text)
        assert clock.evaluate("el=>el.scrollWidth<=el.clientWidth")
        click(page, "trial-sample", "native")
        for text in ("196.006 s", "201.173 s", "239.011 s", "verified inputs"):
            expect(clock).to_contain_text(text)
        assert clock.evaluate("el=>el.scrollWidth<=el.clientWidth")
        click(page, "trial-sample", "repeat")
        expect(clock).to_contain_text("265.120 s")
        click(page, "show-board", "control")
        expect(clock).to_contain_text("39 assignments")
        page.keyboard.press("Escape")
    page.locator("#dated-filter").select_option("late")
    expect(page.locator("[data-act=dated-line]")).to_have_count(23)
    page.locator("#dated-filter").select_option("ontime")
    expect(page.locator("[data-act=dated-line]")).to_have_count(27)
    page.locator("#dated-filter").select_option("all")
    page.locator("#dated-sort").select_option("line")
    first = page.locator("[data-act=dated-line]").first
    expect(first).to_have_text("1201")
    first.click()
    dialog = page.locator("dialog")
    expect(dialog).to_contain_text("5,875 min late")
    assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
    page.keyboard.press("Escape")
    click(page, "dated-trace")
    for text in ("KIT-0-3-01", "2026-10-29", "B-10-00051", "B-10-00062", "Nov 5"):
        expect(dialog).to_contain_text(text)
    assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
    page.keyboard.press("Escape")
    click(page, "fleet-trial", "sql")
    expect(page.locator("[data-act=fleet-line]")).to_have_count(50)


def check_full(page, screenshots):
    """Check the full-density study when available, leaving the SQL rehearsal selected."""
    receipt = HERE.parents[2] / "evidence/30/dated/50/native.json"
    tab = page.locator('[data-act="fleet-trial"][data-val="full"]')
    if not receipt.exists() and not tab.is_visible():
        return None
    expect(tab).to_be_visible()
    data = json.loads(page.locator("#trial-data").text_content())["full"]
    if receipt.exists():
        if __package__:
            from . import full_data
        else:
            import full_data

        expected = full_data.payload(receipt)
        assert {k: data[k] for k in expected} == expected
    rows = data["rows"]
    assert sorted(r["line"] for r in rows) == list(range(1201, 1251))
    assert all(len(r["stations"]) == 4 for r in rows)
    stations = [station for r in rows for station in r["stations"]]
    assert data["baseline"] == sum(b for _, _, b, _ in stations) == 189000
    assert data["rework"] == sum(w for _, _, _, w in stations) == 25697
    assert data["waiting"] == sum(b + w for _, day, b, w in stations if day > "2026-10-26")
    assert data["jobs"] == data["baseline"] + data["rework"]
    held = sum(data["reasons"].values())
    assert data["scheduled"] + held == data["jobs"]
    assert data["late"] == sum(r["delay"] > 0 for r in rows)
    tab.click()
    expect(tab).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".heading")).to_contain_text("Full job volume")
    expect(page.locator("[data-act=dated-trace]")).to_have_count(0)
    view = page.locator(".fleet-layout")
    expect(view.locator(".value")).to_have_text(
        [f"{data['jobs']:,}", f"{50 - data['late']} / 50", f"{data['crew']:,}", data["cost"]]
    )
    expect(view.locator(".metrics")).to_contain_text(f"{data['late']} projected late")
    expect(view.locator(".pair")).to_contain_text(f"{held:,} held")
    expect(view.locator(".pair b")).to_have_text(
        [f"{data['scheduled']:,}"]
        + [
            f"{data['reasons'].get(k, 0):,}"
            for k in ("PART_NOT_RECEIVED", "PREDECESSOR_NOT_EXECUTABLE")
        ]
    )
    expect(view.locator(".pair strong")).to_have_text(
        [f"{data[k]:,}" for k in ("baseline", "rework", "links", "waiting")]
    )
    lines = view.locator("[data-act=dated-line]")
    by_cost = sorted(rows, key=lambda r: (-r["cents"], r["line"]))
    expect(lines).to_have_text([str(r["line"]) for r in by_cost])
    expect(view.locator("tbody td:last-child")).to_have_text([r["cost"] for r in by_cost])
    expect(view.locator("tbody .badge")).to_have_text(
        [f"{r['delay']:,} min late" if r["delay"] else "On time" for r in by_cost]
    )
    dialog = page.locator("dialog")
    widths = (1440, 1200, 1060, 820, 790, 390, 320)
    assert float(data["elapsed"]) > float(data["input"]) > 900
    for width in widths:
        page.set_viewport_size({"width": width, "height": 950})
        page.mouse.move(1, 1)
        page.evaluate("document.activeElement.blur();window.scrollTo(0, 0)")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"full-{width}.png")
        click(page, "trial-time")
        expect(dialog).to_contain_text("Past 15 minutes")
        expect(dialog).to_contain_text("3 cold runs reached the 15-minute limit")
        expect(dialog.locator("td:last-child")).to_have_text(
            [data[key] + " s" for key in ("input", "executableTime", "forecastTime", "elapsed")]
            + [f"{data['peak']:,} MiB"]
        )
        expect(dialog).to_contain_text("SQL publication and authenticated display are outside")
        assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth"), width
        page.keyboard.press("Escape")
    page.locator("#dated-sort").select_option("delay")
    by_delay = sorted(rows, key=lambda r: (-r["delay"], r["line"]))
    for status in ("late", "ontime", "all"):
        page.locator("#dated-filter").select_option(status)
        subset = [r for r in by_delay if status == "all" or bool(r["delay"]) == (status == "late")]
        expect(lines).to_have_text([str(r["line"]) for r in subset])
    page.locator("#dated-sort").select_option("line")
    expect(lines).to_have_text([str(i) for i in range(1201, 1251)])
    for estimate in (True, False):
        r = next(r for r in rows if r["estimated"] is estimate)
        click(page, "dated-line", r["line"])
        expect(dialog.locator("h2")).to_contain_text(str(r["line"]))
        expect(dialog.locator("h3")).to_have_text(f"787-{r['model']} · CS744 unload {r['unload']}")
        expect(dialog).to_contain_text("Model average" if estimate else "Matched rate")
        expect(dialog.locator(".detail-grid strong")).to_have_text([r["rate"], r["cost"]])
        for i, field in enumerate(("due", "finish")):
            dt = datetime.fromisoformat(r[field])
            stamp = re.compile(rf"{dt:%b} {dt.day}\D+{dt:%H:%M}")
            expect(dialog.locator("table").first.locator("td:last-child").nth(i)).to_have_text(stamp)
        expect(dialog.locator("table").last.locator("td")).to_have_text(
            [v for code, day, b, w in r["stations"] for v in (str(code), day, f"{b:,}", f"{w:,}")]
        )
        expect(dialog).to_contain_text("cannot authorize a mechanic to start")
        assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
        page.keyboard.press("Escape")
    click(page, "fleet-trial", "sql")
    expect(page.locator("[data-act=fleet-line]")).to_have_count(50)
    return {
        "lines": len(rows),
        "jobs": data["jobs"],
        "widths": len(widths),
        "receipt": receipt.exists(),
    }


def check_risk(page, screenshots):
    click(page, "fleet-trial", "risk")
    view = page.locator(".risk-view")
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 1100})
        page.locator("#risk-share").select_option("80")
        page.locator("#risk-case").select_option("damage")
        panel = view.locator(".coverage-study .risk-panel")
        for index, count in enumerate((50, 31, 50, 32, 46, 35)):
            click(page, "risk-cut", str(index))
            expect(panel).to_contain_text(
                "All finishes known" if count == 50 else f"{50 - count} unknown"
            )
            expect(panel).to_contain_text("$141,980.60" if count == 50 else "Unknown")
        click(page, "risk-cut", "1")
        expect(panel).to_contain_text("218")
        expect(panel).to_contain_text("651 open jobs")
        click(page, "risk-days", "14")
        for text in ("33,600", "42,300", "204,675", "6,825", "275", "495 minutes"):
            expect(view).to_contain_text(text)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert view.evaluate(
            "el=>[...el.querySelectorAll('.metric,.value')].every(x=>x.scrollWidth<=x.clientWidth+1)"
        )
        if screenshots and width in (1440, 390):
            page.evaluate("document.activeElement.blur();window.scrollTo(0, 0)")
            page.screenshot(path=screenshots / f"risk-{width}.png", full_page=True)
        click(page, "show-board", "cs722")
        modal = page.locator("dialog")
        expect(modal).to_contain_text("Shift readiness")
        for label in ("80% of lifetime rework", "149.998 s", "197.255 s", "14 ready", "22 waiting"):
            expect(modal).to_contain_text(label)
        expect(modal).to_contain_text("3 of 3 on time")
        assert modal.evaluate("el=>el.scrollWidth<=el.clientWidth")
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"readiness-{width}.png")
        click(page, "board-study", "control")
        for label in ("136.725 s", "217.307 s", "39 assignments", "13 ready", "26 waiting", "1,074"):
            expect(modal).to_contain_text(label)
        assert modal.evaluate("el=>el.scrollWidth<=el.clientWidth")
        click(page, "board-study", "cs722")
        expect(modal.locator("[aria-pressed=true]")).to_be_focused()
        page.keyboard.press("Escape")
        expect(modal).not_to_be_visible()
        click(page, "risk-days", "21")
        expect(view).to_contain_text("51,000")
        page.locator("#risk-share").select_option("90")
        expect(view).to_contain_text("57,377")
        click(page, "risk-days", "7")
        expect(view).to_contain_text("18,564")
        for key, text in (
            ("control", "2,897"),
            ("kit", "Twenty phases"),
            ("duration", "1,168"),
            ("combined", "$4,367,523.08"),
        ):
            page.locator("#risk-case").select_option(key)
            expect(view).to_contain_text(text)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def check_fleet(page, screenshots, *, hosted=False):
    page.locator("#chooser").select_option("director")
    page.locator("#mobile-nav").select_option("fleet", force=True)
    expect(page.locator(".heading")).to_contain_text("Full job volume")
    click(page, "fleet-trial", "sql")
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 950})
        expect(page.locator("h1")).to_have_text("Fleet delivery")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        expect(page.locator("[data-act=fleet-line]")).to_have_count(50)
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"fleet-{width}.png")
    check_risk(page, screenshots)
    check_dated(page, screenshots)
    full = check_full(page, screenshots)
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
    for text in (
        "1301",
        "Carrier 01" if hosted else "Qatar Airways",
        "520",
        "$23,266.77",
        "787-10 average",
        "Nov 13",
    ):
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
    expect(page.locator("[data-act=dated-line]")).to_have_count(50)
    expect(page.locator(".heading")).to_contain_text("Full job volume")
    return full


def check_observation(page, screenshots):
    data = observation_archive()
    assert json.loads(page.locator("#observation-data").text_content()) == data
    page.locator("#chooser").select_option("director")
    page.locator("#mobile-nav").select_option("observation", force=True)
    expect(page.locator("h1")).to_have_text("Shift evidence")
    expect(page.locator(".heading")).to_contain_text(data["shift"])
    expect(page.locator(".heading")).to_contain_text("20:00 UTC")
    expect(page.locator(".heading")).to_contain_text("No final grades")
    expect(page.locator(".value")).to_have_text(["1,068 min", "180 min", "242 min", "240 min"])
    expect(page.locator(".obs-review strong")).to_have_text(["15", "1", "0", "7", "2", "1"])
    expect(page.locator("[data-act=observation-causes]")).to_have_text("6 awaiting review")
    expect(page.locator(".obs-collection strong")).to_have_text(["14", "9", "1", "1"])
    expect(page.locator(".obs-collection")).to_contain_text("5 new")
    expect(page.locator(".obs-chart")).to_contain_text("Standard person-minutes")
    assert "%" not in page.locator("#view").inner_text()
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 950})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"observation-{width}.png", full_page=True)
    click(page, "observation-causes")
    routes = {
        "PROD-A": ["Skill shortage", "Manager", "1"],
        "PROD-B": ["Cross-team predecessor", "Industrial Engineering", "2"],
        "QA": ["Cross-team predecessor", "Industrial Engineering", "3"],
    }
    dialog = page.locator("dialog")
    expect(dialog.locator("td")).to_have_text([s for team, row in routes.items() for s in (team, *row)])
    assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
    page.keyboard.press("Escape")
    for basis in ("minutes", "units"):
        click(page, "observation-measure", basis)
        for idx, row in enumerate(data["teams"]):
            item = page.locator(".obs-team").nth(idx)
            expect(item.locator("button")).to_have_text(row["team"])
            expected = [
                row[f"original_{basis}"] + row[f"added_{basis}"],
                row[f"earned_{basis}"],
                row[f"excused_{basis}"],
            ]
            expect(item.locator("b")).to_have_text([f"{v:,}" for v in expected])
            assert all(item.locator(".track").evaluate_all("el=>el.map(e=>e.clientWidth>0)"))
    for row in data["teams"]:
        click(page, "observation-team", row["team"])
        dialog = page.locator("dialog")
        expect(dialog.locator("h2")).to_contain_text(row["team"])
        cause, owner, count = routes[row["team"]]
        expect(dialog.locator(".obs-routing")).to_contain_text(cause)
        expect(dialog.locator(".obs-routing")).to_contain_text(owner)
        expect(dialog.locator(".obs-routing .badge")).to_have_text(count)
        expect(dialog.locator(".between strong")).to_have_text(
            [str(row[k]) for k in ("pending_units", "submitted_claims", "proposed_claims")]
        )
        for column, kind in ((2, "units"), (3, "minutes")):
            plan = row[f"original_{kind}"] + row[f"added_{kind}"]
            values = [
                row[f"original_{kind}"],
                row[f"added_{kind}"],
                plan,
                row[f"earned_{kind}"],
                plan - row[f"earned_{kind}"],
                row[f"excused_{kind}"],
            ]
            expect(dialog.locator(f"td:nth-child({column})")).to_have_text([f"{v:,}" for v in values])
        assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
        page.keyboard.press("Escape")
    page.locator("#mobile-nav").select_option("performance")
    expect(page.locator(".value")).to_have_text(WEEK)
    for role in ("mechanic", "manager", "super", "supply", "quality"):
        page.locator("#chooser").select_option(role)
        expect(page.locator("#mobile-nav option[value=observation]")).to_have_count(0)
    page.locator("#chooser").select_option("planner")
    page.locator("#mobile-nav").select_option("observation")
    expect(page.locator("[aria-pressed=true]")).to_have_text("Minutes")
    return len(data["teams"])


def check_points(page, screenshots):
    data = json.loads(page.locator("#points-data").text_content())
    assert data["synthetic"] and not data["approved"] and len(data["cases"]) == 9
    dialog = page.locator("dialog")
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 900})
        click(page, "points-lab")
        expect(dialog).to_contain_text("Team points lab")
        scores = dialog.locator(".lane b")
        expect(scores).to_have_text(["95.0", "82.5"])
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"points-{width}.png")
        for item in data["cases"]:
            dialog.locator("#points-case").select_option(item["id"])
            expect(scores).to_have_text([item[k] or "Withheld" for k in ("score", "shadow")])
            expect(dialog).to_contain_text(item["note"])
            assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
        for handle in dialog.locator("summary").all():
            handle.click()
        assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
        page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()


def check_choice(page, screenshots):
    data = json.loads(page.locator("#choice-data").text_content())
    assert data["synthetic"] and data["approved"] is False
    assert data["plan"] == "ABCF" and data["goal"] == data["capacity"] == 100
    assert data["lines"] == 50 and len(data["jobs"]) == 6
    rows = {row["key"]: row for row in data["rows"]}
    assert len(rows) == len(data["rows"]) == 40
    assert [rows[k]["score"] for k in ("AB", "ACF", "CDF", "ABCF", "")] == [
        "72.4",
        "70.2",
        "61.8",
        "100.0",
        "0.0",
    ]
    assert rows["AB"]["planned"] == rows["ACF"]["planned"] == 60
    assert Decimal(rows["ACF"]["loss"].replace(",", "")) - Decimal(
        rows["AB"]["loss"].replace(",", "")
    ) == Decimal("1425.12")
    dialog = page.locator("dialog")
    picker = dialog.locator("#choice-set")
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 900})
        click(page, "points-lab")
        click(page, "choice-lab")
        expect(dialog.locator("h2")).to_have_text("Fleet points lab")
        expect(picker).to_have_value("AB")
        expect(picker.locator("option")).to_have_count(40)
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"choice-{width}.png")
        for k in ("ACF", "CDF", "ABCF", "AB"):
            dialog.locator(f'.fleet-presets button[value="{k}"]').click()
            expect(picker).to_have_value(k)
            expect(dialog.locator(".fleet-score")).to_have_text(rows[k]["score"] + " / 100")
        jobs = dialog.locator(".fleet-jobs")
        expect(jobs.locator('[value="D"]')).to_be_disabled()
        jobs.locator('[value="B"]').click()
        expect(picker).to_have_value("A")
        jobs.locator('[value="D"]').click()
        expect(picker).to_have_value("AD")
        for k, row in rows.items():
            picker.select_option(value=k)
            expect(dialog.locator(".fleet-score")).to_have_text(row["score"] + " / 100")
            expect(dialog.locator(".fleet-loss")).to_have_text("$" + row["loss"])
            expected = {c["key"]: c["points"] + " pts" for c in row["credit"]}
            assert sum(Decimal(c["points"]) for c in row["credit"]) == Decimal(row["score"])
            assert set(k) == set(expected)
            actual = jobs.locator("button").evaluate_all("""bs=>bs.map(b=>[b.value,
              b.getAttribute("aria-pressed"),b.disabled,b.querySelector(".job-credit").textContent])""")
            assert len(actual) == 6
            for job, pressed, disabled, credit in actual:
                assert pressed == str(job in k).lower()
                assert disabled == (job not in k and "".join(sorted(k + job)) not in rows)
                assert credit == expected.get(job, "No room" if disabled else "Add +")
            assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
        dialog.locator("summary").click()
        expect(dialog).to_contain_text("no approval for labor grading")
        assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
        click(page, "points-lab")
        expect(dialog.locator("h2")).to_have_text("Team points lab")
        page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()


def check_results(page, screenshots):
    if __package__:
        from .performance_data import archives
    else:
        from performance_data import archives
    data = archives()
    assert json.loads(page.locator("#results-data").text_content()) == data
    roles = page.locator("#chooser option").evaluate_all("items=>items.map(x=>x.value)")
    for role in roles:
        page.locator("#chooser").select_option(role)
        allowed = role in {"director", "planner"}
        expect(page.locator("#mobile-nav option[value=results]")).to_have_count(int(allowed))
        if not allowed:
            page.evaluate(
                "() => {view='results';render();resultsTeam('PROD-B');resultsHelp();pointsLab();choiceLab()}"
            )
            expect(page.locator("dialog")).not_to_be_visible()
            expect(page.locator("h1")).not_to_have_text("Shift results")
    page.locator("#chooser").select_option("director")
    page.locator("#mobile-nav").select_option("results", force=True)
    expect(page.locator("h1")).to_have_text("Shift results")
    check_points(page, screenshots)
    check_choice(page, screenshots)
    view = page.locator("#view")
    expect(view).to_contain_text("Missed work")
    expect(view).to_contain_text("no owner approval")
    expect(view).to_contain_text("out-of-sequence")
    expect(view).to_contain_text("458 missed minutes")
    expect(page.locator(".value")).to_have_text(["1,068 min", "1,008 min", "242 min", "Withheld"])
    expect(page.locator(".result-key strong")).to_have_text(["242", "240", "766", "0", "0"])
    rows = data[0]["cohorts"][0]["teams"]
    dialog = page.locator("dialog")
    columns = ("b0", "added", "e", "d", "cp", "missed", "pending_claims")
    detail = ("b0", "added", "b", "e", "d", "cp", "missed", "pending", "unknown", "u", "uc", "o")
    for index, row in enumerate(rows):
        expected = [row["team"], *(f"{row[k]:,}" for k in columns), row["score"] or "Withheld"]
        expect(view.locator("tbody tr").nth(index).locator("td")).to_have_text(expected)
    checks = 0
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 950})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if screenshots and width in (1440, 390):
            page.screenshot(path=screenshots / f"results-{width}.png", full_page=True)
        for row in rows:
            click(page, "result-team", row["team"])
            expect(dialog.locator("h2")).to_contain_text(row["team"])
            expect(dialog).to_contain_text("20:00 UTC")
            expect(dialog).to_contain_text("Demo score · " + (row["score"] or "Withheld"))
            expect(dialog).to_contain_text(str(row["pending_claims"]) + " awaiting review")
            values = ["Unknown" if row[k] is None else f"{row[k]:,}" for k in detail]
            expect(dialog.locator(".results-detail b")).to_have_text(values)
            assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
            if row["team"] == "PROD-B":
                expect(dialog).to_contain_text("Cross-team predecessor")
                expect(dialog).to_contain_text("Same-team predecessor")
                expect(dialog).to_contain_text("out-of-sequence")
                if screenshots and width == 1440:
                    page.screenshot(path=screenshots / "results-team-1440.png")
            page.keyboard.press("Escape")
        click(page, "result-help")
        for text in ("80%", "20%", "10%", "no owner approval", "combined score is withheld"):
            expect(dialog).to_contain_text(text)
        page.keyboard.press("Escape")
        click(page, "result-sample", "1")
        expect(view).to_contain_text("Only PROD-B has an evaluation here")
        expect(page.locator(".value")).to_have_text(["1,248 min", "1,248 min", "1,248 min", "100.0"])
        expect(view.locator("tbody tr")).to_have_count(1)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if screenshots and width == 1440:
            page.screenshot(path=screenshots / "results-fleet-1440.png", full_page=True)
        click(page, "result-team", "PROD-B")
        expect(dialog).to_contain_text("14 of 14 units credited")
        expect(dialog).to_contain_text("No active claims")
        page.keyboard.press("Escape")
        click(page, "result-sample", "0")
        page.evaluate("window.scrollTo(0,0)")
        checks += 2
    click(page, "result-sample", "1")
    page.locator("#chooser").select_option("planner")
    page.locator("#mobile-nav").select_option("results")
    expect(view).to_contain_text("Evidence review")
    expect(view).to_contain_text("Check the missing evidence")
    expect(view.locator("tbody tr")).to_have_count(3)
    return {
        "sample_width_checks": checks,
        "roles": len(roles),
        "team_shifts": sum(len(c["teams"]) for d in data for c in d["cohorts"]),
    }


def check_recognition(page, screenshots):
    if __package__:
        from .recognition_data import archive
    else:
        from recognition_data import archive

    data = archive()
    assert json.loads(page.locator("#recognition-data").text_content()) == data
    roles = page.locator("#chooser option").evaluate_all("items=>items.map(x=>x.value)")
    for role in roles:
        page.locator("#chooser").select_option(role)
        allowed = role in ("director", "planner")
        expect(page.locator("#mobile-nav option[value=recognition]")).to_have_count(int(allowed))
        if not allowed:
            page.evaluate("() => {view='recognition';render();xpDetails(0);xpHelp()}")
            expect(page.locator("dialog")).not_to_be_visible()
            expect(page.locator("h1")).not_to_have_text("Team recognition")
    page.locator("#chooser").select_option("director")
    page.locator("#mobile-nav").select_option("recognition", force=True)
    view = page.locator("#view")
    dialog = page.locator("dialog")
    expect(view.locator("h1")).to_have_text("Team recognition")
    expect(view).to_contain_text(data["week"])
    expect(view).to_contain_text("XP is never certification")
    expect(view).to_contain_text("no owner approval")
    expect(view).to_contain_text("shift score is withheld")
    checks = 0
    for width in (1440, 1200, 1060, 820, 790, 390, 320):
        page.set_viewport_size({"width": width, "height": 950})
        for i, sample in enumerate(data["samples"]):
            click(page, "xp-fleet", str(i))
            page.evaluate("window.scrollTo(0,0)")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            expect(view.locator(".value")).to_have_text([r["xp"] + " XP" for r in sample["teams"]])
            expect(view.locator(".xp-team .track")).to_have_count(len(sample["teams"]))
            expect(view.locator("tbody tr")).to_have_count(len(sample["events"]))
            expect(view.locator("tbody tr td:nth-child(5)")).to_have_text(
                [e["xp"] + " XP" for e in sample["events"]]
            )
            if screenshots and width in (1440, 390):
                page.screenshot(
                    path=screenshots / f"recognition-{sample['aircraft']}-{width}.png", full_page=True
                )
            click(page, "xp-detail", 0)
            expect(dialog).to_contain_text("Station gate")
            expect(dialog).to_contain_text("26 Oct 2026")
            expect(dialog).to_contain_text("no recovery bonus")
            expect(dialog).to_contain_text("29 Oct 2026" if i else "28 Oct 2026")
            assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
            click(page, "xp-result", sample["events"][0]["team"])
            expect(dialog).to_contain_text("100.0" if i else "49.0")
            page.keyboard.press("Escape")
            page.locator("#xp-kind").select_option("dependency_unlocked")
            expect(view.locator("tbody tr")).to_have_count(12 if i else 1)
            if not i:
                click(page, "xp-detail", 1)
                expect(dialog).to_contain_text("last mandatory predecessor")
                expect(dialog).to_contain_text("0 XP")
                page.keyboard.press("Escape")
                page.locator("#xp-team").select_option("PROD-B")
                expect(view).to_contain_text("No events match")
                page.locator("#xp-kind").select_option("all")
                expect(view.locator("tbody tr")).to_have_count(1)
                click(page, "xp-detail", 3)
                expect(dialog).to_contain_text("0.4 XP")
                click(page, "xp-result", "PROD-B")
                expect(dialog).to_contain_text("Withheld")
                page.keyboard.press("Escape")
                page.locator("#xp-team").select_option("all")
                click(page, "xp-detail", 2)
                expect(dialog).to_contain_text("relief")
                page.keyboard.press("Escape")
            checks += 1
    click(page, "xp-help")
    expect(dialog).to_contain_text("no effect on assignments")
    expect(dialog).to_contain_text("leaves XP unchanged")
    page.keyboard.press("Escape")
    click(page, "view", "results")
    expect(view).to_contain_text("Only PROD-B has an evaluation here")
    click(page, "view", "recognition")
    expect(view).to_contain_text("249.6 XP")
    page.locator("#chooser").select_option("planner")
    page.locator("#mobile-nav").select_option("recognition")
    expect(view.locator("tbody tr")).to_have_count(4)
    return {
        "sample_width_checks": checks,
        "roles": len(roles),
        "events": sum(len(s["events"]) for s in data["samples"]),
    }


def check_game(page, screenshots):
    if __package__:
        from .game_data import archive
    else:
        from game_data import archive

    data = archive()
    assert json.loads(page.locator("#game-data").text_content()) == data
    view = page.locator("#view")
    side = view.locator(".game-right")
    dialog = page.locator("dialog")
    roles = page.locator("#chooser option").evaluate_all("items=>items.map(x=>x.value)")
    for role in roles:
        page.locator("#chooser").select_option(role)
        allowed = role in ("director", "planner")
        expect(view.locator(".game-shell")).to_have_count(0)
        expect(page.locator("#mobile-nav option[value=game]")).to_have_count(0)
        if allowed:
            page.locator("#mobile-nav").select_option("recognition", force=True)
            expect(view.locator("h1")).to_have_text("Team recognition")
            click(page, "game-open")
            expect(view.locator("h1")).to_have_text("Team game")
            click(page, "game-close")
        else:
            page.evaluate("()=>{gameAction('game-open','');gameEvidence();gameGuide()}")
            expect(dialog).not_to_be_visible()
        assert page.evaluate("game===null")

    page.locator("#chooser").select_option("director")
    page.locator("#mobile-nav").select_option("recognition", force=True)
    page.locator("#xp-team").select_option("PROD-B")
    click(page, "game-open")
    expect(view).to_contain_text("Game only")
    expect(view).to_contain_text("No effect on production")
    expect(view.locator(".game-weeks button")).to_have_count(8)
    widths = (1440, 1200, 1060, 820, 790, 390, 320)
    visits = 0
    for width in widths:
        page.set_viewport_size({"width": width, "height": 950})
        for record in data["weeks"]:
            week = record["week"]
            click(page, "game-week", week)
            if week == 8:
                click(page, "game-revision", record["revision"])
            expect(side).to_contain_text(record["iso_week"])
            expect(side).to_contain_text("Revision " + str(record["revision"]))
            expect(view.locator("button.game-row strong")).to_have_text(
                [r["overall"] or "—" for r in record["teams"].values()]
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                week,
                width,
            )
            if week == 4:
                expect(side).to_contain_text("No planned work")
                expect(side).to_contain_text("84.6")
            if week == 6:
                expect(side).to_contain_text("One of ten team shifts")
            if week == 7:
                expect(side).to_contain_text("R1 failed")
            if week in (4, 6, 7):
                expect(side.locator(".game-fill")).to_have_count(0)
            if week == 8:
                expect(side).to_contain_text("29,790 → 29,850")
                expect(side).to_contain_text("98.2 → 98.3")
                expect(side).to_contain_text(
                    "4 / 139 jobs" if record["revision"] == 1 else "4 / 140 jobs"
                )
            if screenshots and week == 8 and record["revision"] == 2 and width in (1440, 390):
                page.evaluate("window.scrollTo(0,0)")
                page.mouse.move(2, 500)
                page.screenshot(path=screenshots / f"game-{width}.png", full_page=True)
            if week in (4, 6, 7, 8):
                click(page, "game-evidence")
                expect(dialog).to_contain_text("Input checks")
                expect(dialog.locator("code")).to_have_count(5)
                expect(dialog).to_contain_text("Goal units")
                assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
                if week == 7:
                    expect(dialog).to_contain_text("Failed")
                if week == 6:
                    expect(dialog).to_contain_text("Input unknown")
                if week == 8:
                    expect(dialog).to_contain_text("30,720")
                    expect(dialog.locator(".updated")).to_contain_text("Credited to plan")
                    m = record["teams"]["RIV"]["measures"]["PLAN_ADHERENCE"]
                    dialog.locator(".game-receipt summary").first.click()
                    expect(dialog.locator("code").first).to_have_text(m["digest"])
                    assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
                page.keyboard.press("Escape")
            visits += 1
        for code, row in data["weeks"][-1]["teams"].items():
            click(page, "game-team", code)
            expect(side.locator("h2")).to_have_text(row["name"] + " · Week 8")
            if width <= 870:
                expect(side).to_be_focused()
                click(page, "game-top")
                expect(view.locator(".game-row[aria-pressed=true]")).to_be_focused()
    click(page, "game-help")
    expect(dialog).to_contain_text("separate league")
    page.keyboard.press("Escape")
    click(page, "game-close")
    expect(view.locator("#xp-team")).to_have_value("PROD-B")
    expect(view.locator("tbody tr")).to_have_count(1)
    click(page, "game-open")
    page.locator("#chooser").select_option("mechanic")
    assert page.evaluate("game===null")
    return {
        "roles": len(roles),
        "teams": 6,
        "weeks": 8,
        "revisions": 9,
        "revision_width_checks": visits,
    }


def run(*, screenshots=None, hosted=None):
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
        page.set_content((hosted or HTML).read_text(encoding="utf-8"))
        expect(page.get_by_role("heading", level=1)).to_have_text("Building performance")
        checked = check_layout(page, screenshots)
        timings = check_history(page)
        check_priority(page)
        check_workflows(page)
        full = check_fleet(page, screenshots, hosted=hosted is not None)
        observation_teams = check_observation(page, screenshots)
        results = check_results(page, screenshots)
        recognition = check_recognition(page, screenshots)
        game = check_game(page, screenshots)
        assert not errors, errors
        assert not remote, remote
        print(
            json.dumps(
                {
                    "chromium": browser.version,
                    "layout_checks": checked,
                    "readiness": {"widths": 7, "profiles": 2, "runs": 6},
                    "cs722": {"widths": 7, "scenarios": 5, "successive_shifts": 6},
                    **({"full_fleet": full} if full else {}),
                    "observation_teams": observation_teams,
                    "shift_results": results,
                    "points": {"widths": 7, "scenarios": 9},
                    "choice": {"widths": 7, "combinations": 40},
                    "recognition": recognition,
                    "game": game,
                    "history": timings,
                    "requests": len(remote),
                }
            )
        )
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--hosted", type=Path, help="Test a sanitized HTML export")
    parser.add_argument(
        "--embed-observation",
        action="store_true",
        help="Refresh the embedded observation archive and exit",
    )
    args = parser.parse_args()
    if args.embed_observation:
        embed_observation()
    else:
        run(screenshots=args.screenshots, hosted=args.hosted)
