"""Offline end-to-end checks for the standalone joint scoring demonstration."""

import json
import shutil
import sys
from hashlib import sha256
from itertools import product
from pathlib import Path

from playwright.sync_api import sync_playwright

from .preview import render

ROOT = Path(__file__).resolve().parent
VIEW = ROOT / "joint.html"
WIDTHS = (320, 375, 430, 768, 960, 1280, 1600)


def check():
    if not __debug__:
        raise ValueError("Assertions required")
    inputs = json.loads((ROOT / "joint.json").read_bytes())
    assert render(inputs).encode() == VIEW.read_bytes()
    failures = []
    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        for width in WIDTHS:
            page = browser.new_page(offline=True, viewport={"width": width, "height": 900})
            page.on("pageerror", lambda exc: failures.append(str(exc)))
            page.on("request", lambda r: failures.append("unexpected request"))
            page.set_default_timeout(3000)
            page.set_content(VIEW.read_text(encoding="utf-8"))
            assert page.locator("#team1").input_value() == "AC"
            assert page.locator("#team2").input_value() == "E"
            if len(sys.argv) == 2 and width in (375, 1280):
                page.screenshot(path=Path(sys.argv[1]) / f"joint-{width}.png", full_page=True)
            for a, b in product(inputs["teams"]["T1"], inputs["teams"]["T2"]):
                page.select_option("#team1", value=a)
                page.select_option("#team2", value=b)
                result = page.evaluate("""() => {
                  const get = id => document.getElementById(id).textContent;
                  return [get("score"), get("loss"), get("separate"), get("points1"), get("points2"),
                          [...document.querySelectorAll("#shares b")].map(n => n.textContent),
                          document.documentElement.scrollWidth <= window.innerWidth];
                }""")
                row = inputs["outcomes"][a + b]
                expected = [row["display"], "$" + row["loss_usd"], "$" + row["separate_usd"]]
                for team in ("T1", "T2"):
                    status = row["teams"][team]
                    expected.append("Withheld" if status["review"] else status["display"] + " / 100")
                expected.extend([[row["job_points"][k] + " pts" for k in a + b], True])
                assert expected == result, (width, a, b, result, expected)
            for button in page.locator(".presets button").all():
                button.click()
                assert button.get_attribute("aria-pressed") == "true"
                assert page.locator("#team1").input_value() == button.get_attribute("data-first")
                assert page.locator("#team2").input_value() == button.get_attribute("data-second")
            page.locator("summary").click()
            assert page.locator("#stats").is_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not failures, failures
            page.close()
        receipt = {
            "chromium": browser.version,
            "widths": WIDTHS,
            "choices_per_width": len(inputs["outcomes"]),
            "sha256": sha256(VIEW.read_bytes()).hexdigest(),
            "offline": True,
        }
        browser.close()
        return receipt


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
