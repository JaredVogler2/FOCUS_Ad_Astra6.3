"""Exercise a real stored demonstration score and its scoped MUST drilldown."""

import json
import logging
import shutil
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from focus.web.app import create_app
from tests.ui.test_pooled import _priority_case, svc
from tests.ui.test_shell import LAYOUTS, _loaded, _serve

HERE = Path(__file__).parent
AUDIT = (HERE.parents[2] / "tests/ui/audit.js").read_text()
SELECTION = "level=team&node=PROD-A&period=shift&date=2026-10-26&shift=1&by=shift"


def inspect(browser, url):
    errors, checks = [], []
    page = browser.new_page(reduced_motion="reduce")
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    assert (
        page.request.post(url + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0).status
        == 303
    )
    for layout in LAYOUTS:
        page.goto(url + layout + "#rollups?" + SELECTION)
        view = _loaded(page, "rollups")
        expect(view.get_by_test_id("priority-review")).to_contain_text("100 standard min")
        with page.expect_response("**/api/v1/performance/jobs?*") as result:
            view.get_by_role("link", name="Review unexplained MUST misses").click()
        selected = result.value.json()["data"]["jobs"]
        assert [j["soi"] for j in selected] == ["W-002"]
        expect(view.get_by_label("Job outcome", exact=True)).to_have_value("unexplained_must")
        expect(view.locator(".period-value")).to_have_text("90.0")
        for width in (390, 820, 1280):
            page.set_viewport_size({"width": width, "height": 940})
            page.evaluate("window.scrollTo(0,0)")
            metrics = page.evaluate(AUDIT)
            assert not metrics["error"] and not metrics["overflow"] and not metrics["failures"], (
                metrics["failures"]
            )
            checks.append(
                {
                    "layout": layout,
                    "width": width,
                    "grade": "90.0",
                    "selection": selected[0]["soi"],
                    "facts_sha": sha256(json.dumps(metrics["facts"]).encode()).hexdigest(),
                }
            )
            if layout == "/dashboard" and width != 820:
                page.screenshot(
                    path=HERE / f"review-{width}.png", full_page=width == 1280, animations="disabled"
                )
    page.close()
    assert not errors and len({r["facts_sha"] for r in checks}) == 1
    return {"browser": browser.version, "checks": checks, "synthetic": True, "errors": errors}


def run():
    if not __debug__:
        raise RuntimeError("ASSERTIONS_REQUIRED")
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp:
        services = svc.__wrapped__(Path(tmp))
        _priority_case(services)
        web = replace(services, settings=replace(services.settings, role="web"))
        with contextmanager(_serve)(create_app(services=web)) as url, sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, executable_path=shutil.which("chromium")
            )
            try:
                return inspect(browser, url)
            finally:
                browser.close()


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
