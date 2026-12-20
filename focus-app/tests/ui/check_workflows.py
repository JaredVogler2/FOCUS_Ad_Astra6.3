"""Audit the real authenticated workspace against the local manufacturing demo."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import expect

from focus.commands import demo_clock
from focus.config import load_settings
from focus.runtime import build_services
from focus.web.app import create_app
from focus.web.security import DEMO_PERSONAS, public_identity, public_scope
from focus.web.views import SUPPLEMENTARY, VIEWS
from tests.ui.test_shell import _loaded, _serve, browser

AUDIT = Path(__file__).with_name("audit.js").read_text()
LAYOUTS = {"ios": "/dashboard", "classic": "/dashboard/classic"}
VIEWS_27 = tuple(v.id for v in VIEWS + SUPPLEMENTARY if v.id != "inbox")
EXTRA = {"team-lead", "myday", "management", "performance", "gantt", "objective"}
LEAD = (
    "team-lead",
    "supply",
    "gantt",
    "shiftbook",
    "turnover",
    "performance",
    "rollups",
    "quality",
    "history",
    "arena",
    "ie",
    "myday",
)


# The catalog lists destinations. Independently exercise each persona's
# workflows and the withheld economics view under its real session.
WORKFLOWS = {
    "manager": VIEWS_27,
    "me": ("inbox", "economics"),
    "fulfillment": ("inbox", "economics"),
    "lead-prod-a": (*LEAD, "management", "economics"),
    "lead-prod-b": (*LEAD, "management", "economics"),
    "mechanic-a05": ("mechanic", "myday", "economics"),
    "supply": ("inbox", "supply", "economics"),
    "quality": ("inbox", "quality", "economics"),
    "ie": ("inbox", "ie", "development", "economics"),
    "excusal": ("performance", "rollups", "turnover", "economics"),
    "operator": ("team-lead", "management", "budget", "scenario", "objective", "economics"),
}
INBOX = {"ie", "me", "quality", "fulfillment", "supply"}
MONEY = {"manager", "excusal", "operator"}


def verify_identity(ctx, persona):
    identity = DEMO_PERSONAS[persona]
    assert ctx["identity"] == public_identity(identity)
    assert ctx["scope"] == public_scope(identity)


def verify_scope(ctx, persona):
    verify_identity(ctx, persona)
    assert ctx["capabilities"]["economics"] is (persona in MONEY)
    assert sum(v["group"] == "Gridiron" for v in ctx["views"]) == 8
    visible = {v["id"] for v in ctx["views"] if v["group"] != "Gridiron"}
    assert visible == set(VIEWS_27) | ({"inbox"} if persona in INBOX else set())
    economics = next(v for v in ctx["views"] if v["id"] == "economics")
    assert economics.get("withheld", False) is (persona not in MONEY)


def matrix_receipt(report):
    """Limit optional JUnit evidence to synthetic roles, screen facts and outcomes."""
    keys = ("view", "layout", "width", "sha256", "passed", "state", "overflow", "keyboard", "facts")
    rows = [
        {"persona": row.get("persona", report.get("persona")), **{k: row[k] for k in keys if k in row}}
        for row in report["checks"]
    ]
    return json.dumps(
        {"synthetic": True, "fixture": report["fixture"], "checks": rows, "failed": report["failed"]},
        sort_keys=True,
        separators=(",", ":"),
    )


def keyboard(page, surface):
    expect(surface.locator("h1")).to_be_focused()
    control = surface.locator(
        "a[href]:visible,button:enabled:visible,input:enabled:visible,select:enabled:visible,summary:visible,[tabindex='0']:visible"
    )
    if control.count() == 0:
        return "heading"
    page.keyboard.press("Tab")
    assert page.evaluate("""() => {
        const a=document.activeElement, r=a.getBoundingClientRect();
        const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
        return !!a.closest("#view-host") && a.matches(":focus-visible") &&
          (a===hit || a.contains(hit)) && getComputedStyle(a).outlineStyle!=="none";
    }"""), "First control not visibly focused"
    return "first-control"


def app_for_demo(path=None):
    settings = load_settings(
        {
            "FOCUS_ROLE": "web",
            "FOCUS_MODE": "fixture",
            "FOCUS_GRIDIRON_ENABLED": "true",
            **({"FOCUS_RUNTIME_DIR": str(path)} if path else {}),
        }
    )
    return create_app(services=build_services(settings, clock=demo_clock(settings, True)))


def login(page, address, persona):
    response = page.request.post(
        address + "/auth/demo-login", form={"persona": persona}, max_redirects=0
    )
    assert response.status == 303, response.status
    ctx = page.request.get(address + "/api/v1/context").json()["data"]
    assert ctx["capabilities"]["executable_plan"] and ctx["capabilities"]["observations"], (
        "Run demo-run first"
    )
    return ctx


def navigate(page, address, layout, key, persona="manager"):
    params = "?person=DEMO-A1-05&date=2026-10-26" if key == "myday" and persona == "manager" else ""
    page.goto(address + LAYOUTS[layout] + "#" + key + params, wait_until="domcontentloaded")
    surface = _loaded(page, key)
    settled(surface)
    return surface


def settled(surface):
    """Parity snapshots include the job page. Keep first-frame checks independent."""
    if surface.get_attribute("data-job-state") is not None:
        # The closed demo has outcomes, including shifts with unknown coverage.
        # A failed, stale or rejected job page must never count as parity.
        expect(surface.get_by_test_id("performance-jobs")).to_be_visible()
        assert surface.get_attribute("data-job-state") in {"ready", "unknown"}


def audit(browser, address, widths, layouts, out=None, *, include_lead=True):
    checks, colors, snapshots = [], {}, {}
    profiles = WORKFLOWS if include_lead else {"manager": VIEWS_27, "me": ("inbox",)}
    for persona, catalog in profiles.items():
        page = browser.new_page(reduced_motion="reduce", service_workers="block")
        errors = []
        endpoints = []

        def intercept(route, errors=errors, endpoints=endpoints):
            request = urlsplit(route.request.url)
            if request.scheme + "://" + request.netloc != address:
                errors.append("External request")
                return route.abort()
            endpoints.append(request.path)
            return route.continue_()

        page.route("**/*", intercept)
        page.on("pageerror", lambda e, errors=errors: errors.append(str(e)[:120]))
        page.on(
            "console",
            lambda m, errors=errors: errors.append(m.text[:120]) if m.type == "error" else None,
        )
        ctx = login(page, address, persona)
        verify_scope(ctx, persona)
        for width in widths:
            page.set_viewport_size({"width": width, "height": 900})
            for layout in layouts:
                for view in catalog:
                    errors.clear()
                    endpoints.clear()
                    record = {"persona": persona, "width": width, "layout": layout, "view": view}
                    begin = perf_counter()
                    try:
                        surface = navigate(page, address, layout, view, persona)
                        elapsed = round(1000 * (perf_counter() - begin))
                        data = page.evaluate(AUDIT)
                        if view == "economics" and persona not in MONEY:
                            expect(surface).to_have_attribute("data-state", "blocked")
                            expect(surface).to_contain_text("withheld for your grants")
                            assert "/api/v1/economics" not in endpoints
                            assert "$" not in surface.inner_text()
                        if view == "inbox":
                            assert persona in INBOX and "/api/v1/support-inbox" in endpoints
                        record.update(
                            elapsed_ms=elapsed, state=data["status"], overflow=data["overflow"]
                        )
                        if data["overflow"] > 0 or data["headings"] != 1 or data.get("error"):
                            errors.append(str((data["overflow"], data["headings"], data.get("error"))))
                        for failure in data["failures"]:
                            errors.append(str(failure))
                        for pair, item in data["contrast"].items():
                            row = colors.setdefault(pair, {"ratio": item["ratio"], "nodes": 0})
                            row["nodes"] += item["nodes"]
                        key = (persona, width, view)
                        digest = hashlib.sha256(json.dumps(data["facts"]).encode()).hexdigest()
                        record.update(facts=len(data["facts"]), sha256=digest)
                        if snapshots.setdefault(key, digest) != digest:
                            errors.append("Layout facts differ")
                        if (
                            out
                            and (width in (390, 1280) or view in EXTRA)
                            and (persona == "manager" or view == "mechanic")
                        ):
                            name = f"{persona}-{view}-{layout}-{width}.png"
                            page.screenshot(path=out / "screenshots" / name, animations="disabled")
                            record["screenshot"] = "screenshots/" + name
                        record["keyboard"] = keyboard(page, surface)
                    except (BrowserError, AssertionError) as exc:
                        errors.append(str(exc)[:200])
                    record.update(passed=not errors, reasons=errors.copy())
                    checks.append(record)
                    if errors:
                        print("FAIL", persona, width, layout, view, errors[:3], flush=True)
                print(persona, width, layout, "checked", len(checks), flush=True)
        page.close()
    report = {
        "fixture": "manufacturing_demo",
        "as_of": "2026-10-26T20:00:00Z",
        "views": [*VIEWS_27, "inbox"],
        "checks": checks,
        "failed": sum(not c["passed"] for c in checks),
    }
    if out:
        out.mkdir(parents=True, exist_ok=True)
        (out / "check_workflows.json").write_text(json.dumps(report, indent=2) + "\n")
        (out / "contrast.json").write_text(json.dumps(colors, indent=2, sort_keys=True) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--views", choices=["focus", "gridiron"], default="focus")
    parser.add_argument("--league-persona", choices=["gr-player", "gr-lead"], default="gr-player")
    parser.add_argument("--widths", default="375,390,820,1280")
    parser.add_argument("--layouts", default="ios,classic")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    if args.views == "gridiron":
        from tests.gridiron_demo import demo_app
        from tests.ui.gridiron_matrix import league_matrix

        application = demo_app(
            os.environ.get("FOCUS_TEST_LEAGUE_DIR") or os.environ["FOCUS_RUNTIME_DIR"]
        )
        matrix = league_matrix
    else:
        application = app_for_demo(os.environ.get("FOCUS_RUNTIME_DIR"))
        matrix = audit
    with (
        contextmanager(_serve)(application) as address,
        contextmanager(browser.__wrapped__)() as instance,
    ):
        result = matrix(
            instance,
            address,
            tuple(map(int, args.widths.split(","))),
            args.layouts.split(","),
            args.out,
            **({"persona": args.league_persona} if args.views == "gridiron" else {}),
        )
        print(len(result["checks"]), "cases with", result["failed"], "failures")
        return int(result["failed"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
