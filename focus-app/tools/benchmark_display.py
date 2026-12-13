"""Observe a published synthetic fleet from the isolated SQL reader benchmark process.

The caller starts this process with only the disposable reader login. Chromium
gets no database environment and talks to an ephemeral loopback HTTP server.
This module never opens an operator's interactive browser.
"""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from dataclasses import replace
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from threading import Thread

from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql_store import SqlStore
from focus.runtime import Services
from focus.timebase import as_utc

_ORIGIN = "127.0.0.1"
_VIEWPORT = {"width": 1440, "height": 960}
_ROWS = """rs => rs.map(r => {
  const cell = key => r.querySelector('[data-field=' + key + ']');
  const link = cell('line').querySelector('a');
  return {
    line: Number(r.dataset.line), label: link.innerText, href: link.hash,
    model: cell('model').querySelector('strong').innerText,
    customer: cell('model').querySelector('.subtle').innerText,
    jobs: cell('jobs').innerText,
    finish: cell('forecast').querySelector('time')?.dateTime ?? null,
    due: cell('due').querySelector('time')?.dateTime ?? null,
    amount: cell('amount').querySelector('strong').innerText
  };
})"""


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _verify_reader(reader, cfg):
    _require(
        isinstance(reader, SqlStore)
        and cfg.mode == "fixture"
        and cfg.identity_provider == "fixture"
        and reader.factory.settings.mode == "fixture"
        and reader.factory.settings.sql_host == _ORIGIN,
        "DISPOSABLE_READER_REQUIRED",
    )
    with reader.transaction() as cur:
        cur.execute(
            "SELECT IS_ROLEMEMBER('focus_app_reader'), IS_SRVROLEMEMBER('sysadmin'), "
            "IS_MEMBER('db_owner'), HAS_PERMS_BY_NAME(%s,'OBJECT','SELECT','PayloadGzip','COLUMN')",
            (reader.resolve("focus.CandidatePlan"),),
        )
        _require(cur.fetchone() == (1, 0, 0, 0), "RESTRICTED_APP_READER_REQUIRED")


@contextmanager
def _server(services):
    from werkzeug.serving import WSGIRequestHandler, make_server

    from focus.web.app import create_app

    class Quiet(WSGIRequestHandler):
        def log_request(self, *args, **kwargs):
            # Preserve the benchmark driver's single JSON output.
            pass

    with make_server(
        _ORIGIN, 0, create_app(services=services), threaded=True, request_handler=Quiet
    ) as http:
        thread = Thread(target=http.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://{_ORIGIN}:{http.server_port}"
        finally:
            http.shutdown()
            thread.join(5)


def _money(cents):
    if cents is None:
        return "unknown"
    amount = (Decimal(str(cents)) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    return ("-$" if amount < 0 else "$") + f"{abs(amount):,.2f}"


def _verify_binding(context, fleet, report, size):
    identity = context["identity"]
    _require(
        context["mode"] == "fixture"
        and context["scope_key"] == report["scope"]
        and identity["authenticated"] is True
        and identity["persona"] == "manager"
        and "manager" in identity["grants"]
        and context["scope"]["all_teams"] is True,
        "MANAGER_REQUIRED",
    )
    for purpose in ("EXECUTABLE", "FORECAST"):
        bound = context["plans"][purpose]
        key = purpose.lower() + "_plan_id"
        _require(
            bound
            and bound["manifest_ok"] is True
            and bound["plan_id"] == report[key]
            and fleet["data"].get(key) == report[key],
            "PLAN_BINDING_MISMATCH",
        )
    manifest = fleet["manifest"]
    _require(
        fleet["status"] == "ready"
        and fleet["purpose"] == "EXECUTABLE"
        and fleet["plan_id"] == report["executable_plan_id"]
        and fleet["source_run_id"] == report["source_run_id"] == context["source"]["run_id"]
        and manifest
        and manifest["verified"] is True
        and manifest["plan_projection_manifest_sha"] == report["manifest_sha"]
        and re.fullmatch("[a-f0-9]{64}", report["manifest_sha"]),
        "DISPLAY_NOT_VERIFIED",
    )
    data = fleet["data"]
    _require(
        data["economics_visible"] is True
        and data["outcome_purpose"] == "FORECAST"
        and data["totals"]["aircraft"] == len(data["aircraft"]) == size
        and len({a["line"] for a in data["aircraft"]}) == size,
        "FLEET_INCOMPLETE",
    )
    return data["aircraft"]


def _verify_rows(aircraft, rendered):
    _require(len(rendered) == len(aircraft), "DISPLAY_INCOMPLETE")
    for a, row in zip(aircraft, rendered, strict=True):
        line = a["line"]
        _require(
            row
            == {
                "line": line,
                "label": str(line),
                "href": f"#project?line={line}",
                "model": str(a["model"]) if a["model"] is not None else "unknown",
                "customer": a["customer"] if a["customer"] is not None else "unknown",
                "jobs": f"{a['open_jobs']:,}",
                "finish": a["finish_utc"],
                "due": a["due_utc"],
                "amount": _money(a["controllable_cost_cents"]),
            },
            "DISPLAY_ROW_MISMATCH",
        )


def _observe(services, report, size):
    from playwright.sync_api import sync_playwright

    _require(
        type(size) is int and size > 0 and report["scope"] == services.settings.scope_key,
        "DISPLAY_SCOPE_MISMATCH",
    )
    with _server(services) as origin, TemporaryDirectory() as home, sync_playwright() as pw:
        browser = pw.chromium
        executable = None if Path(browser.executable_path).is_file() else which("chromium")
        with browser.launch(
            headless=True,
            executable_path=executable,
            env={"HOME": home, "LANG": "C.UTF-8", "PATH": os.environ["PATH"]},
        ) as chrome:
            page = chrome.new_page(viewport=_VIEWPORT, reduced_motion="reduce")
            page.set_default_timeout(60_000)
            api = origin + "/api/v1/"
            _require(page.request.get(api + "fleet").status == 401, "ANONYMOUS_ACCESS")
            login = page.request.post(
                origin + "/auth/demo-login",
                form={"persona": "manager"},
                max_redirects=0,
            )
            _require(login.status == 303, "MANAGER_SIGNIN_FAILED")
            with (
                page.expect_response(api + "context") as context,
                page.expect_response(api + "fleet") as fleet,
            ):
                page.goto(origin + "/dashboard#management")
            _require(context.value.ok and fleet.value.ok, "DISPLAY_READ_FAILED")
            data = _verify_binding(context.value.json()["data"], fleet.value.json(), report, size)
            view = page.locator("main#main[aria-busy=false] [data-view=management]")
            table = view.get_by_test_id("fleet")
            rows = table.locator("tbody tr[data-line]")
            rows.first.wait_for(state="visible")
            _require(
                view.get_by_test_id("bindings").get_attribute("data-plan-id")
                == report["executable_plan_id"]
                and view.locator("[data-metric=aircraft]").inner_text() == f"{size:,}",
                "DISPLAY_BINDING_MISMATCH",
            )
            # The dashboard initially paints at most 50 rows. Exercise its
            # normal progressive disclosure for larger opted-in benchmarks.
            for _ in range((size - 1) // 50):
                table.locator("xpath=../..").get_by_role(
                    "button", name=re.compile("^Show .* more$")
                ).click()
            page.evaluate(
                "() => new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(() => ok())))"
            )
            rendered = rows.evaluate_all(_ROWS)
            _verify_rows(data, rendered)
            observed = as_utc(services.clock.now()).isoformat()
            return {
                "observed_utc": observed,
                "plan_id": report["executable_plan_id"],
                "manifest_sha": report["manifest_sha"],
                "rows": len(rendered),
                "synthetic": True,
            }


def verify_display(reader, cfg, policies, clock, report, size) -> dict:
    """An actual manager session is required. No fixture or privileged SQL fallback."""
    _verify_reader(reader, cfg)
    web = replace(
        cfg,
        role="web",
        inprocess_worker=False,
        sign_key_ref=None,
        sign_key_id=None,
        sql_user=reader.factory.settings.sql_user,
        sql_password=reader.factory.settings.sql_password,
    )
    services = Services(web, clock, RuntimeRepositories(reader), policies)
    return _observe(services, report, size)
