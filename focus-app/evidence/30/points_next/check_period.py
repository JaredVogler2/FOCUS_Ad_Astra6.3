"""Exercise every feasible two-shift combination and both explanations in Chromium."""

import json
import shutil
import sys
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from playwright.sync_api import sync_playwright

from .period_view import render

HERE = Path(__file__).parent
WIDTHS = (320, 375, 430, 768, 960, 1280, 1600)


def check():
    if not __debug__:
        raise ValueError("ASSERTIONS_REQUIRED")
    html = (HERE / "period.html").read_text()
    assert html == render()
    rows = json.loads((HERE / "credit.json").read_bytes())["histories"]
    expected = {(r["first"], r["second"]): r for r in rows}
    counts = []
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        for width in WIDTHS:
            page = browser.new_page(offline=True, viewport={"width": width, "height": 940})
            page.set_default_timeout(3000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda r: errors.append("unexpected request"))
            page.set_content(html)
            for key, value in (("plan", "100.0"), ("carry", "69.0"), ("trade", "39.5")):
                page.locator("#" + key).click()
                assert page.locator("#score").inner_text() == value
            page.locator("#gate").click()
            assert page.locator("#second").input_value() == "DE"
            page.locator("#plan").click()
            if len(sys.argv) == 2 and width in (375, 1280):
                page.screenshot(path=str(Path(sys.argv[1]) / f"period-{width}.png"), full_page=True)
            samples = page.evaluate("""()=>{
            const result=[];
            for(const a of first.options){
              first.value=a.value;first.dispatchEvent(new Event('change'));
              for(const b of second.options){
                second.value=b.value;second.dispatchEvent(new Event('change'));
                for(const id of ['share','order']){
                  el(id).click();
                  result.push([a.value,b.value,id,el('score').textContent,el('loss').textContent,
                      [...document.querySelectorAll('#bars b')].map(e=>e.textContent),el('total').textContent,
                      document.documentElement.scrollWidth-innerWidth,
                      [...document.querySelectorAll('button,strong,select,li')].some(e=>e.scrollWidth>e.clientWidth+1)]);
                }
              }
            }
            return result;
            }""")
            seen = set()
            for a, b, mode, score, loss, parts, total, excess, clipped in samples:
                r = expected[a, b]
                assert score == r["period"] == total and loss == "$" + r["loss"]
                shares = r["shared" if mode == "share" else "ordered"]["display"]
                assert parts == [shares[k] for k in a + b] and sum(map(Fraction, parts)) == Fraction(
                    total
                )
                assert excess == 0 and not clipped, (width, a, b, mode, excess, clipped)
                seen.add((a, b, mode))
            assert len(seen) == len(samples) == 2 * len(expected) == 114
            counts.append(len(seen))
            page.close()
        assert not errors
        result = {
            "widths": WIDTHS,
            "checks_per_width": counts,
            "chromium": browser.version,
            "offline": True,
            "html_sha256": sha256(html.encode()).hexdigest(),
            "errors": errors,
        }
        browser.close()
    return result


if __name__ == "__main__":
    print(json.dumps(check(), indent=2, sort_keys=True))
