"""Audit all optional views using frozen weekly results through HTTP."""

import hashlib
import json
import re
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError

from focus.web.views import GRIDIRON_VIEWS
from tests.ui.check_workflows import LAYOUTS, keyboard, verify_identity
from tests.ui.test_gridiron_contrast import rendered_report, static_report
from tests.ui.test_shell import _loaded


def target(view):
    if view in (
        "gridiron-league",
        "gridiron-team",
        "gridiron-game",
        "gridiron-player",
        "gridiron-standings",
    ):
        return view + "?week=8"
    return view


def game_login(page, address, persona="gr-player"):
    res = page.request.post(address + "/auth/demo-login", form={"persona": persona}, max_redirects=0)
    assert res.status == 303
    session = page.request.get(address + "/api/v1/context").json()
    verify_identity(session["data"], persona)
    ctx = page.request.get(address + "/api/v1/gridiron/context").json()
    assert ctx["status"] == "ready"
    return ctx["data"]


def check_page(surface):
    info = surface.evaluate("""root=>({
        state:root.dataset.state, headings:document.querySelectorAll("h1").length,
        footer:root.querySelector("footer.gr-governance")?.innerText,
        echo:[...root.querySelectorAll("*")].flatMap(el=>[el.getAttribute("aria-label"),el.title,el.alt]).filter(Boolean).join(" "),
        facts:root.textContent, overflow:document.documentElement.scrollWidth-document.documentElement.clientWidth
    })""")
    errors = []
    if info["overflow"] > 0 or info["headings"] != 1 or info.get("state") == "error":
        errors.append("Error, overflow or heading count invalid")
    if not info.get("footer") or "not an employment evaluation" not in info["footer"]:
        errors.append("Missing governance footer")
    if re.search(
        r"\$\{|(?<![a-z])(score|grade)(?![a-z])", info["facts"] + " " + info["echo"], re.IGNORECASE
    ):
        errors.append("Unexpected vocabulary or unexpanded template")
    return info, errors


def league_matrix(browser, address, widths, layouts, out=None, *, persona="gr-player"):
    page = browser.new_page(reduced_motion="reduce", service_workers="block")
    external, errors, requests = [], [], []

    def intercept(route):
        url = urlsplit(route.request.url)
        if url.scheme + "://" + url.netloc != address:
            external.append(url.scheme + "://" + url.netloc)
            route.abort()
        else:
            requests.append(url.path.partition("/api/v1/gridiron/")[0] or "gridiron")
            route.continue_()

    page.route("**/*", intercept)
    page.on("console", lambda msg: errors.append(msg.text[:160]) if msg.type == "error" else None)
    page.on("pageerror", lambda exc: errors.append(str(exc)[:160]))
    ctx = game_login(page, address, persona)
    static = static_report(ctx["franchises"])
    views = [item.id for item in GRIDIRON_VIEWS]
    checks, samples, prior = [], {}, {}
    for layout in layouts:
        for width in widths:
            page.set_viewport_size({"width": width, "height": 900})
            for view in views:
                errors.clear()
                page.goto(address + LAYOUTS[layout] + "#" + target(view))
                surface = _loaded(page, view)
                name = f"{view}-{layout}-{width}"
                case = {"layout": layout, "view": view, "width": width}
                failures = []
                try:
                    info, failures = check_page(surface)
                    sample = rendered_report(page)
                    samples[name] = sample
                    failures.extend(sample["failures"])
                    digest = hashlib.sha256(info["facts"].encode()).hexdigest()
                    if prior.setdefault((view, width), digest) != digest:
                        failures.append("Layout mismatch")
                    case.update(state=info.get("state"), overflow=info["overflow"], sha256=digest)
                    if view == "gridiron-game" and not surface.locator(".gr-pitch svg").count():
                        failures.append("Replay not shown")
                    if view == "gridiron-player":
                        rating = surface.locator(".gr-player-rating")
                        link = surface.get_by_role("link", name="Open team roster")
                        if persona == "gr-player" and not rating.is_visible():
                            failures.append("Player not shown")
                        if persona == "gr-lead" and (rating.count() or not link.is_visible()):
                            failures.append("Lead should start at the roster link")
                    case["keyboard"] = keyboard(page, surface)
                    if view == "gridiron-leaders" and info.get("state") != "blocked":
                        failures.append("Expected individual ranking gate")
                    if out and (width in (390, 1280) or view in ("gridiron-game", "gridiron-team")):
                        shot = "screenshots/" + name + ".png"
                        page.screenshot(path=out / shot, animations="disabled")
                        case["screenshot"] = shot
                except (BrowserError, AssertionError) as error:
                    failures.append(str(error)[:180])
                failures.extend(errors)
                case.update(passed=not failures, reasons=failures)
                if failures:
                    print(name, failures[:3], flush=True)
                checks.append(case)
            print(persona, layout, width, len(checks), flush=True)
    page.close()
    network = {"request_count": len(requests), "external": sorted(set(external))}
    result = {
        "persona": persona,
        "fixture": "gridiron_demo",
        "network": network,
        "views": views,
        "checks": checks,
        "failed": sum(not c["passed"] for c in checks) + len(external) + len(static["failures"]),
    }
    if out:
        out.mkdir(parents=True, exist_ok=True)
        files = {
            "check_workflows": result,
            "network": network,
            "contrast_static": static,
            "contrast_rendered": samples,
        }
        for name, data in files.items():
            (out / (name + ".json")).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    return result
