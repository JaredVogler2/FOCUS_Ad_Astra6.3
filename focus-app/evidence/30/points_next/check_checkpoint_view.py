"""Verify every saved checkpoint choice through the offline Chromium controls."""

import json
import shutil
import sys
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from playwright.sync_api import sync_playwright

from .checkpoint_view import render
from .joint_study import dollars, tenths

HERE = Path(__file__).parent
WIDTHS = (1280, 375, 320, 430, 768, 960, 1600)


def check():
    if not __debug__:
        raise ValueError("ASSERTIONS_REQUIRED")
    html = (HERE / "checkpoints.html").read_text()
    assert html == render()
    study = json.loads((HERE / "checkpoints.json").read_bytes())
    rows = study["rows"]
    source = json.loads((HERE / "slots.json").read_bytes())
    expected = {tuple(r["verified"]): r for r in rows}
    assert len(expected) == len(rows) == 145
    frozen = expected[tuple(study["goal"])]["slots"]
    counts = []
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        for width in WIDTHS:
            page = browser.new_page(offline=True, viewport={"width": width, "height": 940})
            page.set_default_timeout(3000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("request", lambda r: errors.append("unexpected request"))
            page.set_content(html)
            if len(sys.argv) == 2 and width in (375, 1280):
                page.screenshot(
                    path=str(Path(sys.argv[1]) / f"checkpoints-{width}.png"), full_page=True
                )
            for key, score in (
                ("plan", "100.0"),
                ("costlier", "68.7"),
                ("cheaper", "69.6"),
                ("clear", "0.0"),
            ):
                page.locator("#" + key).click()
                assert page.locator("#score").inner_text() == score
            for job, minutes in (("A", 20), ("D", 60), ("B", 20)):
                page.locator(
                    f'button[aria-label^="Job {job},"][aria-label$=", {minutes} standard minutes"]'
                ).click()
            assert page.locator("#cheaper").get_attribute("aria-pressed") == "true"
            assert page.locator("#loss").inner_text() == "$16,233.11"
            page.locator("#lines button").nth(49).click()
            assert "Line 1250" in page.locator("#detail").inner_text()
            page.locator("#prev").click()
            samples = page.evaluate("""()=>{
              const result=[];
              const txt=id=>document.getElementById(id).textContent;
              const all=query=>[...document.querySelectorAll(query)];
              for(let j=0;j<145;j++){
                document.getElementById('next').click();
                const cells=all('#lines button');
                cells[j%50].click();
                result.push({
                    v:all('.pick [aria-pressed=true]').map(b=>+b.textContent),
                    disabled:all('.pick button').map(b=>b.disabled),
                    score:txt('score'),loss:txt('loss'),used:txt('used'),
                    points:all('.points').map(b=>b.textContent),
                    starts:cells.map(b=>[b.className,b.title]),
                    moved:txt('moved'),selected:txt('detail')===cells[j%50].title,
                    overflow:document.documentElement.scrollWidth-innerWidth,
                    clipped:all('button,.points,.job').some(e=>e.scrollWidth>e.clientWidth+1)
                })
              }
              return result
            }""")
            seen = set()
            for sample in samples:
                v = tuple(sample["v"])
                seen.add(v)
                r = expected[v]
                assert sample["selected"] and not sample["overflow"] and not sample["clipped"], (
                    width,
                    v,
                    sample["overflow"],
                    sample["clipped"],
                )
                assert sample["score"] == r["display"]
                assert sample["loss"] == "$" + dollars(Fraction(r["extra_cents"]))
                assert sample["used"] == f"{sum(v)} / 100 min"
                assert sample["disabled"] == [
                    sum(v) - v[i] + m > 100 for i, opts in enumerate(study["steps"]) for m in [0, *opts]
                ]
                shares = tenths(
                    {k: SimpleNamespace(points=Fraction(q)) for k, q in r["shares"].items()},
                    Fraction(r["display"]),
                )
                assert sample["points"] == [shares.get(k, "—") for k in "ABCDEF"]
                assert sum(map(Fraction, shares.values())) == Fraction(sample["score"])
                moved = 0
                for i, (slot, base, (klass, title)) in enumerate(
                    zip(r["slots"], frozen, sample["starts"], strict=True)
                ):
                    a, b = source["qa_starts"][base], source["qa_starts"][slot]
                    assert klass == ("same" if a == b else "early" if b < a else "late")
                    assert title.startswith(f"Line {source['lines'][i]['line']} · ")
                    assert f"Frozen {a} → Selected {b} · " in title
                    moved += a != b
                assert sample["moved"] == f"Inspection changes · {moved} of 50"
            assert seen == set(expected)
            counts.append({"width": width, "outcomes": len(seen), "line_comparisons": 50 * len(seen)})
            page.close()
        version = browser.version
        browser.close()
    assert not errors, errors
    return {
        "browser": version,
        "offline": True,
        "sha256": sha256(html.encode()).hexdigest(),
        "checks": counts,
        "errors": errors,
    }


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
