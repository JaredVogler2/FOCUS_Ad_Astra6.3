"""Capture authorized grade views through the real demo HTTP endpoints."""

import json
import logging
import shutil
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from playwright.sync_api import expect, sync_playwright

from tests.ui.test_shell import LAYOUTS, _loaded, evaluated, publication

HERE = Path(__file__).parent
AUDIT = (HERE.parents[2] / "tests/ui/audit.js").read_text()
QUERY = "period=custom&from=2026-10-01&to=2026-12-31&by=shift&shift=1"
WIDTHS = (375, 390, 820, 1280)


def capture(browser, url):
    errors = []
    page = browser.new_page(reduced_motion="reduce")
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    login = page.request.post(url + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0)
    assert login.status == 303
    records = []
    for scope in ("team&node=PROD-A", "business_unit"):
        previous = None
        for layout in LAYOUTS:
            with page.expect_response("**/api/v1/performance/rollup?*") as response:
                page.goto(url + layout + "#rollups?level=" + scope + "&" + QUERY)
            source = response.value.json()["data"]
            view = _loaded(page, "rollups")
            headline = view.get_by_test_id("period-result")
            result = source["official"]
            expect(headline).to_contain_text("2026-10-01 – 2026-12-31")
            if scope == "business_unit":
                assert result["score"] is None and source["unscored"] == 1
                expect(headline).to_contain_text("No score")
                expect(view.get_by_test_id("partial")).to_be_hidden()
                expect(view.locator(".period-grade")).to_have_count(0)
            else:
                assert result["score"] == "49.0" and result["grade"] == "F"
                expect(headline.locator(".period-value")).to_have_text(result["score"])
                expect(headline.locator(".period-grade")).to_have_text("Grade " + result["grade"])
                view.get_by_text("Excused minutes and shift ownership", exact=True).click()
                expect(view.get_by_test_id("excused-cause")).to_contain_text("Late part")
            expect(view.locator(".score-cell:visible")).to_have_count(0)
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 990 if width == 390 else 900})
                page.evaluate("window.scrollTo(0,0)")
                data = page.evaluate(AUDIT)
                assert not data["failures"] and not data["overflow"] and not data["error"], data
                facts = sha256(json.dumps(data["facts"]).encode()).hexdigest()
                assert previous in (None, facts)
                previous = facts
                item = {
                    "scope": scope,
                    "layout": layout,
                    "width": width,
                    "facts_sha256": facts,
                    "status": result["status"],
                    "score": result["score"],
                    "unscored": source["unscored"],
                    "overflow": data["overflow"],
                    "contrast_errors": len(data["failures"]),
                }
                if layout == LAYOUTS[0] and (
                    width == 1280 or width == 390 and scope != "business_unit"
                ):
                    filename = ("withheld" if scope == "business_unit" else "team") + f"-{width}.png"
                    page.screenshot(
                        path=HERE / filename, animations="disabled", full_page=width == 1280
                    )
                    item["screenshot"] = filename
                records.append(item)
    page.close()
    assert not errors, errors
    return {
        "synthetic": True,
        "browser": browser.version,
        "query": QUERY,
        "checks": records,
        "errors": errors,
    }


def run():
    if not __debug__:
        raise RuntimeError("ASSERTIONS_REQUIRED")
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as folder:

        def make(name):
            path = Path(folder) / name
            path.mkdir()
            return path

        factory = SimpleNamespace(mktemp=make)
        with (
            contextmanager(publication.__wrapped__)(factory) as published,
            contextmanager(evaluated.__wrapped__)(published, factory) as url,
            sync_playwright() as p,
        ):
            browser = p.chromium.launch(headless=True, executable_path=shutil.which("chromium"))
            try:
                return capture(browser, url)
            finally:
                browser.close()


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
