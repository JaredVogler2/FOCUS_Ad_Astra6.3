"""Exercise the local fixture host on port 5055."""

import json
import shutil
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright


def exercise(browser, width, height):
    page = browser.new_page(viewport={"width": width, "height": height})
    issues = []
    page.on("pageerror", lambda exc: issues.append(type(exc).__name__))
    page.on("response", lambda r: issues.append(r.status) if r.status >= 400 else None)

    def check_bounds():
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (page.url, width)

    def wait_data():
        page.locator('#context-state[data-state="unknown"]').wait_for(timeout=5000)
        check_bounds()

    page.set_default_timeout(6000)
    page.goto("http://127.0.0.1:5055/")
    wait_data()
    assert page.locator(".metric").count() == 4
    assert page.locator(".airframe").evaluate("image => image.naturalWidth > 0")
    page.screenshot(path=Path(tempfile.gettempdir()) / f"focus-{width}.png", full_page=True)
    page.locator(".layout-chooser a").last.click()
    page.select_option("#persona", "lead-prod-a")
    page.locator(".signin button").click()
    page.wait_for_url("**/dashboard/classic")
    wait_data()
    assert "PROD-A" in page.locator("#workspace-scope").inner_text()
    page.locator("#refresh").click()
    page.locator('#main[aria-busy="false"]').wait_for()
    page.locator(".layout-chooser a").first.click()
    page.wait_for_url("**/dashboard")
    wait_data()
    page.locator('form[action$="/auth/logout"] button').click()
    page.wait_for_url("http://127.0.0.1:5055/")
    assert page.locator(".signin").is_visible()
    page.goto("http://127.0.0.1:5055/api/docs")
    assert page.locator("tbody tr").count() == 3
    check_bounds()
    assert not issues, issues
    page.close()
    return {
        "width": width,
        "height": height,
        "layout_switch": True,
        "scoped_login_logout": True,
        "api_docs": True,
        "errors": issues,
    }


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        records = [exercise(browser, *s) for s in [(1390, 940), (390, 844), (768, 980), (320, 780)]]
        print(json.dumps({"browser": browser.version, "results": records}, indent=2))
        browser.close()
