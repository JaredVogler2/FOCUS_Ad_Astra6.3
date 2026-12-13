"""Exercise the normal HTTP sign-in, role restrictions and rendered dashboard."""

from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from shutil import which
from subprocess import PIPE, Popen
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import content_sha256
from focus.config import load_settings
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.policy import load_policy_set
from focus.runtime import Services

from .replica import LINES, base

TEAM = "PROD-A"
LEAD = "lead-prod-a"
VIEWPORT = {"width": 1440, "height": 960}
ORIGIN = "127.0.0.1"
_ROWS = """rs => rs.map(r => ({
    id: r.dataset.assignmentId,
    job: r.dataset.jobId,
    line: Number(r.dataset.line),
    soi: r.querySelector('[data-field=job] strong').innerText,
    times: Array.from(r.querySelectorAll('[data-field=time] time'), v => v.dateTime),
    crew: Array.from(r.querySelectorAll('[data-person-id]'), v => [v.dataset.personId, v.innerText]),
    state: r.querySelector('[data-field=dispatch] .dispatch').firstElementChild.innerText.toLowerCase(),
    reasons: Array.from(r.querySelectorAll('[data-reason]'), v => v.dataset.reason),
}))"""


def server():
    from werkzeug.serving import make_server

    from focus.web.app import create_app

    params = json.load(sys.stdin)
    clock = base.TrialClock(datetime.fromisoformat(params["cut"]))
    clock.start = params["start"]
    with TemporaryDirectory() as tmp:
        cfg = load_settings(
            {
                "FOCUS_RUNTIME_DIR": tmp,
                "FOCUS_ROLE": "web",
                "FOCUS_INPROCESS_WORKER": "false",
                "FOCUS_SCOPE_KEY": params["scope"],
                "FOCUS_SQL_HOST": ORIGIN,
                "FOCUS_SQL_PORT": "16393",
                "FOCUS_SQL_DATABASE": "FOCUS_VERIFY",
                "FOCUS_SQL_USER": params["user"],
                "FOCUS_SQL_PASSWORD": params["secret"],
                "FOCUS_SQL_TRUST_SERVER_CERTIFICATE": "true",
            }
        )
        store = SqlStore(SqlConnectionFactory(cfg))
        service = Services(cfg, clock, RuntimeRepositories(store), load_policy_set(cfg))
        with make_server(ORIGIN, 0, create_app(services=service)) as http:
            print(http.server_port, flush=True)
            http.serve_forever()


@contextmanager
def _server(store, scope, clock, env):
    # Use a fresh address space. No signer configuration, parent env or other SQL logins.
    cfg = store.factory.settings
    assert cfg.sql_host == ORIGIN and int(cfg.sql_port) == 16393 and cfg.sql_database == "FOCUS_VERIFY"
    with Popen([sys.executable, "-m", __name__], stdin=PIPE, stdout=PIPE, text=True, env=env) as child:
        try:
            json.dump(
                {
                    "start": clock.start,
                    "cut": clock.cut.isoformat(),
                    "scope": scope,
                    "user": cfg.sql_user,
                    "secret": cfg.sql_password.reveal(),
                },
                child.stdin,
            )
            child.stdin.close()
            port = int(child.stdout.readline())
            yield f"http://{ORIGIN}:{port}", child.pid
        finally:
            child.terminate()
            child.wait(timeout=20)


def _open(browser, origin, persona):
    page = browser.new_page(viewport=VIEWPORT)
    page.goto(origin + "/")
    page.locator("#persona").select_option(persona)
    return page


def _ready(page, view, test_id, key):
    rows = page.locator(
        f"main#main[aria-busy=false] [data-view={view}] [data-testid={test_id}] tbody tr[{key}]"
    )
    rows.first.wait_for(state="visible")
    page.evaluate(
        "() => new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(() => ok())))"
    )
    return rows


def _verify_binding(response, report, digest):
    assert response.ok
    obj = response.json()
    assert obj["source_run_id"] == report["source_run_id"]
    assert obj["status"] == "ready", obj["reasons"]
    assert obj["plan_id"] == report["executable_plan_id"]
    assert obj["manifest"]["verified"] and obj["manifest"]["plan_projection_manifest_sha"] == digest
    return obj["data"]


def verify_rows(data, rows, model, checks):
    expected = {
        a["AssignmentId"]: a
        for a in model["PlanAssignment"]
        if a["Team"] == TEAM and a["ShiftNumber"] == 1 and str(a["ShiftDate"]) == "2026-10-26"
    }
    dispatch = {d["assignment_id"]: d for d in checks}
    assert data["team"] == TEAM and data["date"] == "2026-10-26" and data["shift"] == 1
    assert 0 < len(rows) == len(expected) == len(data["actions"]) == len(checks)
    assert {r["id"] for r in rows} == set(expected) == set(dispatch)
    names = set()
    for row, action in zip(rows, data["actions"], strict=True):
        ident = row["id"]
        a = expected[ident]
        assert ident == action["assignment_id"]
        assert row["line"] == a["LineNumber"] and row["job"] == a["JobId"] and row["soi"] == a["Soi"]
        assert row["times"] == [a["StartUtc"], a["EndUtc"]]
        crew = [c for c in model["PlanCrewMember"] if c["AssignmentId"] == ident]
        assert len(row["crew"]) == len(crew) == a["CrewSize"] > 0
        assert sorted(i for i, _ in row["crew"]) == sorted(c["PersonId"] for c in crew)
        assert row["crew"] == [[c["person_id"], c["display_name"]] for c in action["crew"]]
        assert all(name and name != ident for ident, name in row["crew"])
        names.update(n for _, n in row["crew"])
        verdict = dispatch[ident]
        assert row["state"] == ("dispatchable" if verdict["allowed"] else "waiting")
        assert row["reasons"] == list(verdict["reasons"]), (ident, row["reasons"], verdict["reasons"])
    return {
        "counts": data["counts"],
        "named_people": len(names),
        "first_visible": rows[0],
        "rendered_actions_sha": content_sha256(rows),
    }


def display(reader, clock, out, report, model, checks, digest):
    from playwright.sync_api import sync_playwright

    env = {"PATH": os.environ["PATH"], "LANG": "C.UTF-8"}
    started = perf_counter_ns()
    scope = report["scope"]
    with (
        TemporaryDirectory() as home,
        _server(reader, scope, clock, dict(env, HOME=home)) as (origin, pid),
        sync_playwright() as playwright,
        playwright.chromium.launch(
            executable_path=which("chromium"), env=dict(env, HOME=home)
        ) as browser,
    ):
        page = _open(browser, origin, LEAD)
        api = origin + "/api/v1/"
        anonymous = page.request.get(api + "team-lead?team=" + TEAM)
        assert anonymous.status == 401
        with page.expect_response(lambda res: "/api/v1/team-lead?" in res.url) as response:
            page.locator("form.signin button[type=submit]").click()
        lead = _verify_binding(response.value, report, digest)
        board = _ready(page, "team-lead", "ranked-actions", "data-assignment-id")
        assert page.locator("[data-testid=bindings]").get_attribute("data-plan-id") == lead["plan_id"]
        assert board.first.locator("[data-person-id]").first.is_visible()
        rows = board.evaluate_all(_ROWS)
        proof = verify_rows(lead, rows, model, checks)
        page.screenshot(path=out / "team-lead.png")
        proof.update(observed_utc=clock.now(), elapsed_ms=base.elapsed(started))
        base.progress("usable lead view", base.elapsed(clock.start))
        rejected = page.request.get(api + "team-lead?team=PROD-B")
        assert rejected.status == 403
        redacted = page.request.get(api + "fleet").json()["data"]
        assert redacted["economics_visible"] is False
        assert all(a.get("controllable_cost_cents") is None for a in redacted["aircraft"])
        page.close()
        manager = _open(browser, origin, "manager")
        manager.locator("form.signin button[type=submit]").click()
        manager.wait_for_url("**/dashboard*")
        with manager.expect_response(lambda res: res.url.endswith("/api/v1/fleet")) as response:
            manager.goto(origin + "/dashboard#management")
        fleet = _verify_binding(response.value, report, digest)
        assert fleet["forecast_plan_id"] == report["forecast_plan_id"] and fleet["economics_visible"]
        board = _ready(manager, "management", "fleet", "data-line")
        lines = board.evaluate_all("rs => rs.map(r => Number(r.dataset.line))")
        assert len(lines) == len(set(lines)) == LINES == fleet["totals"]["aircraft"]
        assert set(lines) == {a["LineNumber"] for a in model["PlanAircraftOutcome"]}
        assert any(a["controllable_cost_cents"] for a in fleet["aircraft"])
        manager.screenshot(path=out / "management.png")
        observed = clock.now()
        base.progress("usable fleet view", base.elapsed(clock.start))
        memory = Path(f"/proc/{pid}/status").read_text()
        return {
            "lead": proof,
            "manager": {
                "observed_utc": observed,
                "totals": fleet["totals"],
                "rendered_lines": lines,
            },
            "denied_http": {"anonymous": anonymous.status, "other_team": rejected.status},
            "elapsed_ms": base.elapsed(started),
            "web_peak_kib": int(memory.split("VmHWM:")[1].split()[0]),
            "browser": "Chromium " + browser.version,
            "viewport": VIEWPORT,
        }


if __name__ == "__main__":
    server()
