"""Time the unmodified dashboard. Validate both the HTTP bodies and the visible table."""

import logging
from contextlib import contextmanager
from hashlib import sha256
from math import ceil
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from focus.web.app import create_app
from tests.ui.test_shell import _serve, browser

WATCH = Path(__file__).resolve().parents[1] / "dashboard_speed/observe.js"
ROUTE = "/dashboard#rollups?level=business_unit&period=quarter&date=2026-11-01&by=day"
CASES = {"cold": 1, "repeat": 1, "next": 2, "last": 7500}


def verify(page, responses, app, study, case):
    sample = page.evaluate("() => window.sample")
    target = CASES[case]
    # Probe after the in-browser clock stops. No forced collection or CDP interception.
    session = page.context.new_cdp_session(page)
    try:
        sample["js_heap_used"] = session.send("Runtime.getHeapUsage")["usedSize"]
    finally:
        session.detach()
    sample.update(
        page.evaluate("""() => Object.fromEntries(
      performance.getEntriesByType('resource').filter(r=>r.name.includes('/api/v1/performance/'))
        .map(r => [new URL(r.name).pathname.split('/').pop() + '_ms', +r.duration.toFixed(1)]))""")
    )
    assert sample["rollup_ms"] > 0 and sample["jobs_ms"] > 0
    cache = app.extensions["focus_projections"]
    sample.update(cache_hits=cache.hits, cache_misses=cache.misses)
    if case == "cold":
        assert cache.misses >= 2
    elif case == "repeat":
        assert cache.hits >= 2
    api = {urlsplit(r.url).path.split("/")[-1]: r for r in responses}
    assert len(api) == len(responses) == sample["api_requests"] == (2 if case == "next" else 3)
    svc = app.extensions["focus"]
    scope = svc.settings.scope_key
    if case != "next":
        ctx = api["context"].json()["data"]
        assert ctx["identity"]["persona"] == "manager" and ctx["scope"]["all_teams"]
        assert ctx["scope_key"] == scope
    assert parse_qs(urlsplit(api["jobs"].url).query) == {
        "level": ["business_unit"],
        "date": ["2026-11-01"],
        "period": ["quarter"],
        "group": ["job_aircraft"],
        "outcome": ["all"],
        **({"job_page": [str(target)]} if target > 1 else {}),
    }
    a, b = api["rollup"].json(), api["jobs"].json()
    assert a["status"] == b["status"] == "ready"
    assert a["policy_id"] == b["policy_id"] == svc.policies.grading.policy_id
    summary, report = a["data"], b["data"]
    assert summary["node"] == scope and summary["level"] == "business_unit"
    assert summary["period"] == {"start": "2026-10-01", "end": "2026-12-31", "kind": "quarter"}
    assert summary["team_shifts"] == report["team_shifts"] == 250 and summary["unscored"] == 0
    assert len(summary["series"]) == 84
    assert len(summary["spread"]["teams"]) == 10
    assert summary["official"]["score"] == "81.9"
    assert summary["official"]["components"]["b"] == study.metrics(0)["planned_minutes"]
    assert report["totals"] == study.metrics(375000)
    expected = study.page_ids("job_aircraft", target)
    assert [(r["soi"], r["line"]) for r in report["jobs"]] == expected
    view = page.locator('[data-view="rollups"]')
    assert (
        view.get_attribute("data-revision-stamp")
        == summary["revision_stamp"]
        == report["revision_stamp"]
    )
    assert view.get_attribute("data-job-state") == "ready"
    assert view.locator(".period-value").inner_text() == "81.9"
    result = view.get_by_test_id("period-result").text_content()
    assert scope in result and "250 team-shifts" in result
    nav = view.get_by_role("navigation", name="Job pages").inner_text().replace(",", "")
    assert f"Page {target} of 7500" in nav, nav
    table = view.get_by_test_id("performance-jobs").locator("tbody tr")
    rows = table.evaluate_all(
        """rows => rows.map(r=>[r.querySelector("strong").textContent,Number(r.cells[1].textContent.replace(",", ""))])"""
    )
    assert [tuple(r) for r in rows] == expected
    assert sample["rows"] == len(expected) == 50 and 0 < sample["useful_ms"] <= sample["rows_ms"]
    assert sample["transfer_bytes"] > 0 and sample["api_body_bytes"] > 0
    return sample | {"cache_bytes": cache.retained}, {
        "score": summary["official"]["score"],
        "stamp": summary["revision_stamp"],
        "page": target,
        "first": rows[0],
        "last": rows[-1],
        "teams": len(summary["spread"]["teams"]),
        "days": len(summary["series"]),
        "rollup_sha": sha256(api["rollup"].body()).hexdigest(),
        "jobs_sha": sha256(api["jobs"].body()).hexdigest(),
    }


def measure(svc, study, pairs):
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app = create_app(services=svc)
    raw = {key: [] for key in CASES}
    checked = {}
    with contextmanager(_serve)(app) as site, contextmanager(browser.__wrapped__)() as chromium:
        for index in range(pairs):
            app.extensions.pop("focus_projections", None)
            ctx = chromium.new_context(reduced_motion="reduce", viewport={"width": 1280, "height": 900})
            ctx.add_init_script(path=WATCH)
            login = ctx.request.post(
                site + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
            )
            assert login.status == 303
            responses, errors = [], []

            def capture(r, responses=responses, errors=errors):
                path = urlsplit(r.url).path
                if r.status >= 400:
                    errors.append((path, r.status))
                if path.startswith("/api/v1/"):
                    responses.append(r)

            ctx.on("response", capture)
            ctx.on("weberror", lambda e, errors=errors: errors.append(str(e.error)))
            page = ctx.new_page()
            for key in CASES:
                responses.clear()
                if key == "cold":
                    page.goto(site + ROUTE)
                elif key == "repeat":
                    page.reload()
                elif key == "next":
                    page.get_by_role("link", name="Next jobs").click()
                else:
                    page.close()
                    page = ctx.new_page()
                    page.goto(site + ROUTE + "&job_page=7500")
                try:
                    sample, check = verify(page, responses, app, study, key)
                    assert checked.setdefault(key, check) == check
                    assert check["stamp"] == checked["cold"]["stamp"]
                    assert not errors, errors
                except Exception:
                    print("Failed", key, errors, page.locator("main").inner_text()[:400], flush=True)
                    raise
                raw[key].append(sample)
                print(index + 1, key, sample["useful_ms"], sample["rows_ms"], flush=True)
            ctx.close()
        version = chromium.version
    summary = {
        name: {
            k: [sorted(row[k] for row in rows)[ceil(q * pairs) - 1] for q in (0.5, 0.95)]
            for k in rows[0]
        }
        for name, rows in raw.items()
    }
    return {"chromium": version, "route": ROUTE, "checked": checked, "summary": summary, "raw": raw}
