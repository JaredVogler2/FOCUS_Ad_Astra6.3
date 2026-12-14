"""Exercise every recorded crew assignment in an offline browser."""

import json
import shutil
import sys
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from playwright.sync_api import sync_playwright

from .crew_view import render
from .joint_study import dollars

HERE = Path(__file__).parent
WIDTHS = (320, 375, 430, 768, 960, 1280, 1600)


def check():
    if not __debug__:
        raise ValueError("ASSERTIONS_REQUIRED")
    page_source = (HERE / "crew.html").read_text()
    assert page_source == render()
    inputs = json.loads((HERE / "loan.json").read_bytes())
    expected = {str(e["transfer_minutes"]): e["outcomes"] for e in inputs["experiments"]}
    counts = []
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        for width in WIDTHS:
            page = browser.new_page(offline=True, viewport={"width": width, "height": 900})
            page.on("pageerror", lambda exc: failures.append(str(exc)))
            page.on("request", lambda r: failures.append("unexpected request"))
            page.set_default_timeout(3000)
            page.set_content(page_source)
            assert page.locator("#walk").input_value() == "5"
            assert page.locator("#loss").inner_text() == "$7,916.47"
            page.locator("#best").click()
            assert page.locator("#done").input_value() == "ABCE"
            assert page.locator("#score").inner_text() == "100.0"
            if len(sys.argv) == 2 and width in (375, 1280):
                page.screenshot(path=str(Path(sys.argv[1]) / f"crew-{width}.png"), full_page=True)
            page.locator("#fixed").click()
            assert page.locator("#done").input_value() == "ACD"
            # Use the same form controls as the user. A change event must refresh the view.
            samples = page.evaluate("""() => {
                const el = k => document.getElementById(k);
                const change = (k,v) => {
                  el(k).value = v;
                  el(k).dispatchEvent(new Event('change',{bubbles:true}));
                };
                const out = [];
                for(const mode of el('walk').options) {
                  change('walk',mode.value);
                  for(const job of el('done').options) {
                    change('done',job.value);
                    for(const staff of el('staff').options){
                      change('staff',staff.value);
                      const lines = [...document.querySelectorAll('.lane')];
                      out.push([mode.value,job.value,+staff.value,el('score').textContent,
                        el('loss').textContent,
                        lines.map(s=>[...s.querySelectorAll('.piece')].map(el=>el.textContent).join('')),
                        [...document.querySelectorAll('.share')].map(r=>r.lastChild.textContent),
                        document.documentElement.scrollWidth - innerWidth,
                        [...document.querySelectorAll('button, strong, .piece, select')]
                          .some(e=>e.scrollWidth>e.clientWidth+1)
                      ]);
                    }
                  }
                }
                return out;
            }""")
            seen = set()
            for m, k, n, score, loss, lanes, shares, excess, overflow in samples:
                row = expected[m][k]
                assert score == row["display"] and loss == "$" + dollars(Fraction(row["extra_cents"]))
                assert sum(map(Fraction, shares)) == Fraction(score)
                assert lanes == [row["choices"][n][p] for p in ("M1", "M2")]
                assert not overflow and excess == 0, (width, m, k, n, excess, overflow)
                seen.add((m, k, n))
            assert len(samples) == len(seen) == 189
            counts.append(len(seen))
            page.close()
        assert not failures, failures
        receipt = {
            "chromium": browser.version,
            "widths": WIDTHS,
            "synthetic": True,
            "offline": True,
            "html_sha256": sha256(page_source.encode()).hexdigest(),
            "assignments_per_width": counts,
            "failures": failures,
        }
        browser.close()
    return receipt


if __name__ == "__main__":
    print(json.dumps(check(), sort_keys=True, indent=2))
