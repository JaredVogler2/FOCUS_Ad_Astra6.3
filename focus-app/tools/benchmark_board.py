"""Optional, synthetic-only team handover between executable and forecast.

The app worker sends only counts and digests to the isolated browser worker.
The browser must discover its actual rows through the normal authorized API.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime
from types import MappingProxyType
from unittest.mock import patch

from focus.codec import content_sha256
from focus.data import publication_projections as projections
from focus.data.dispatch_store import DispatchStore
from focus.data.goal_history import finalized_goals
from focus.data.plan_store import _PROJECTION_KEYS, _plain, _without_nulls
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore, dashboard_reads
from focus.ids import require_id
from focus.publication.dispatch import _dispatch_batches
from focus.simulation.benchmark_pipeline import BOARD_PERSONA, BOARD_TEAM, board_identity
from focus.validation.dispatch import DISPATCH_CHECKS
from tools.benchmark_display import _browser, _require, _verify_reader

TEAM, _PERSONA = BOARD_TEAM, BOARD_PERSONA
_ROWS = """rs => rs.map(r => ({
    id: r.dataset.assignmentId, job: r.dataset.jobId, line: Number(r.dataset.line),
    rank: Number(r.querySelector('[data-field=rank]').innerText),
    soi: r.querySelector('[data-field=job] strong').innerText,
    times: Array.from(r.querySelectorAll('[data-field=time] time'), v => v.dateTime),
    crew: Array.from(r.querySelectorAll('[data-person-id]'), v => [v.dataset.personId, v.innerText]),
    state: r.querySelector('[data-field=dispatch] .dispatch').firstElementChild.innerText.toLowerCase(),
    reasons: Array.from(r.querySelectorAll('[data-reason]'), v => v.dataset.reason),
}))"""


def _ready(report, scope):
    _require(
        report["scope"] == scope
        and report["forecast_plan_id"] is None
        and report["projection_status"]["EXECUTABLE"] == "READ_MODEL_VERIFIED",
        "BOARD_PHASE_MISMATCH",
    )


def _sql_board_rows(store, scope, pid, shift, manifest_sha):
    """Hash the entire signed projection while retaining only the lead's shift."""
    team, _ = board_identity(scope)
    require_id(pid, "PLN")
    actions = {}
    crew = []
    with store.transaction() as cur:
        header = projections._sql_header(cur, store, scope, pid)
        if header is None or header.expected != manifest_sha:
            raise SqlError("PROJECTION_MANIFEST_MISSING_OR_MISMATCHED")

        def stream(name):
            # The manifest's canonical table order visits assignments before crew.
            for row in projections._sql_group(cur, store, pid, name):
                if name == "PlanAssignment":
                    if row["Team"] == team and row["ShiftId"] == shift:
                        actions[row["AssignmentId"]] = row
                elif name == "PlanCrewMember" and row["AssignmentId"] in actions:
                    crew.append(row)
                yield row

        counts, actual = projections._digest({name: stream(name) for name in _PROJECTION_KEYS})
        if not header.check(counts, actual):
            raise SqlError("PROJECTION_MANIFEST_MISSING_OR_MISMATCHED")
    # Preserve read_model's JSON timestamp spelling and omitted SQL nulls.
    return _plain(_without_nulls({"PlanAssignment": actions.values(), "PlanCrewMember": crew}))


def check_dispatch(services, report, receipts, *, prior=None):
    """App credentials only. Retain no raw assignments or names in the receipt."""
    cfg = services.settings
    _require(cfg.mode == "fixture" and cfg.role == "app", "DISPOSABLE_REPLICA_REQUIRED")
    scope = cfg.scope_key
    _ready(report, scope)
    team, _ = board_identity(scope)
    signed = receipts["sign_accept_executable"]
    pid = report["executable_plan_id"]
    shift = report["window"]["target_shift_id"]
    plans = services.repositories.plans
    rows = (
        _sql_board_rows(plans.store, scope, pid, shift, signed["manifest_sha"])
        if isinstance(plans.store, SqlStore)
        else plans.read_model(scope, pid)
    )
    actions = {
        a["AssignmentId"]: a
        for a in rows["PlanAssignment"]
        if a["Team"] == team and a["ShiftId"] == shift
    }
    crew = defaultdict(list)
    for m in rows["PlanCrewMember"]:
        if m["AssignmentId"] in actions:
            _require(not m["IsSynthetic"], "BOARD_SYNTHETIC_SEAT")
            crew[m["AssignmentId"]].append(m["PersonId"])
    del rows
    _require(
        actions
        and all(not a["Conditional"] and len(crew[k]) == a["CrewSize"] > 0 for k, a in actions.items()),
        "BOARD_CREW_MISSING",
    )
    stamp = datetime.fromisoformat(signed["finalized_at_utc"])
    from tools.benchmark_cycle import current_goals

    record, goals = current_goals(finalized_goals(plans.store, scope, stamp), prior)
    (goal,) = (g for g in goals if g.team == team and g.shift_id == shift)
    _require(
        record.plan_id == signed["plan_id"] == pid
        and record.manifest == signed["manifest_sha"]
        and goal.units
        and goal.b0 > 0,
        "BOARD_GOAL_MISMATCH",
    )
    ids = sorted(actions)
    checks = _dispatch_batches(services, pid, ids, frozenset({team}))
    store = DispatchStore(plans.store, scope)
    _require(sorted(c.assignment_id for c in checks) == ids, "BOARD_DISPATCH_INCOMPLETE")
    checks.sort(
        key=lambda c: (not c.allowed, c.rank, actions[c.assignment_id]["StartUtc"], c.assignment_id)
    )
    projected = []
    # The writes are complete. Each audit lookup still commits independently.
    with dashboard_reads(plans.store):
        for c in checks:
            stored, repair = store.read(c.id)
            proof = plans.validation(scope, c.validation_id)
            _require(
                stored == c
                and (repair is None) == c.allowed
                and c.validation_persisted
                and c.plan_id == pid
                and c.team == team
                and c.shift_id == shift
                and c.source_run_id == report["source_run_id"]
                and c.checked_at >= stamp
                and proof.kind == "DISPATCH"
                and not proof.required_skips
                and set(proof.coverage) == set(DISPATCH_CHECKS)
                and (not c.allowed or proof.valid and not proof.violations),
                "BOARD_DISPATCH_UNVERIFIED",
            )
            a = actions[c.assignment_id]
            projected.append(
                (
                    c.assignment_id,
                    a["JobId"],
                    a["LineNumber"],
                    a["Soi"],
                    a["StartUtc"],
                    a["EndUtc"],
                    sorted(crew[c.assignment_id]),
                    c.rank,
                    c.allowed,
                    c.reasons,
                    c.checked_at,
                )
            )
    allowed = sum(c.allowed for c in checks)
    headers = {}
    if prior is not None:
        old = prior["FORECAST"]
        _require(
            signed["head_version"] == 2
            and datetime.fromisoformat(old["accepted_at_utc"])
            <= datetime.fromisoformat(old["finalized_at_utc"])
            < datetime.fromisoformat(signed["accepted_at_utc"]),
            "BOARD_HISTORY_MISMATCH",
        )
        headers["prior_forecast"] = {
            "plan_id": old["plan_id"],
            "head_version": 1,
            "accepted_at": old["accepted_at_utc"],
            "manifest_ok": True,
        }
    return {
        **headers,
        "team": team,
        "shift_id": shift,
        "plan_id": pid,
        "source_run_id": report["source_run_id"],
        "manifest_sha": signed["manifest_sha"],
        "actions_sha": content_sha256(projected),
        "goal_sha": content_sha256((goal.id, goal.b0, sorted(u.id for u in goal.units))),
        "goal_units": len(goal.units),
        "named_people": len({p for members in crew.values() for p in members}),
        "counts": {
            "actions": len(ids),
            "dispatchable": allowed,
            "blocked": len(ids) - allowed,
            "unchecked": 0,
        },
        "reasons": dict(Counter(code for c in checks for code in c.reasons)),
        "checked": len(checks),
        "required_skips": 0,
    }


def _verify_heads(plans, expected):
    """The prior forecast header stays visible until the next accepted publication."""
    prior = expected.get("prior_forecast")
    forecast = plans["FORECAST"]
    current = plans["EXECUTABLE"]
    _require(
        current["head_version"] == (1 if prior is None else 2)
        and current["manifest_ok"] is True
        and forecast == prior
        and (
            prior is None
            or (
                forecast["manifest_ok"] is True
                and forecast["head_version"] == 1
                and forecast["plan_id"] != current["plan_id"]
                and datetime.fromisoformat(forecast["accepted_at"])
                < datetime.fromisoformat(current["accepted_at"])
            )
        ),
        "BOARD_HISTORY_MISMATCH",
    )


def _verify_binding(ctx, result, report, expected):
    team, persona = board_identity(report["scope"])
    user, scope = ctx["identity"], ctx["scope"]
    _require(
        ctx["mode"] == "fixture"
        and ctx["scope_key"] == report["scope"]
        and user["authenticated"] is True
        and user["persona"] == persona
        and set(user["grants"]) == {"reader", "team_lead"}
        and scope["all_teams"] is False
        and scope["teams"] == [team]
        and scope["person"] is None,
        "RESTRICTED_LEAD_REQUIRED",
    )
    _verify_heads(ctx["plans"], expected)
    plan = ctx["plans"]["EXECUTABLE"]
    data = result["data"]
    _require(
        expected["team"] == team
        and all(a["criticality"] is None for a in data["actions"])
        and result["status"] == "ready"
        and result["purpose"] == "EXECUTABLE"
        and result["manifest"]["verified"] is True
        and result["manifest"]["plan_projection_manifest_sha"] == expected["manifest_sha"]
        and ctx["source"]["run_id"]
        == report["source_run_id"]
        == result["source_run_id"]
        == expected["source_run_id"]
        and data["plan_id"]
        == result["plan_id"]
        == report["executable_plan_id"]
        == plan["plan_id"]
        == expected["plan_id"]
        and data["team"] == team
        and data["shift_id"] == expected["shift_id"] == report["window"]["target_shift_id"],
        "BOARD_BINDING_MISMATCH",
    )
    goal = data["goal"]
    _require(
        goal
        and goal["plan_id"] == data["plan_id"]
        and goal["team"] == team
        and goal["shift_id"] == data["shift_id"]
        and len(goal["units"]) == expected["goal_units"]
        and content_sha256((goal["goal_id"], goal["b0"], sorted(u["unit_id"] for u in goal["units"])))
        == expected["goal_sha"],
        "BOARD_GOAL_MISMATCH",
    )
    return data


def _verify_rows(data, rendered, expected):
    team = expected["team"]
    _require(
        data["counts"] == expected["counts"]
        and len(rendered) == len(data["actions"]) == expected["checked"] > 0,
        "BOARD_ROWS_MISSING",
    )
    projected = []
    for a, row in zip(data["actions"], rendered, strict=True):
        members = [[m["person_id"], m["display_name"]] for m in a["crew"]]
        _require(
            a["team"] == team
            and a["shift_id"] == expected["shift_id"]
            and not a["conditional"]
            and len(members) == a["crew_count"] > 0
            and all(name and name != ident for ident, name in members)
            and all(not m["synthetic"] for m in a["crew"])
            and row
            == {
                "id": a["assignment_id"],
                "job": a["job"],
                "line": a["line"],
                "soi": a["soi"],
                "rank": a["rank"],
                "times": [a["start"], a["end"]],
                "crew": members,
                "state": "dispatchable" if a["dispatchable"] else "waiting",
                "reasons": a["reasons"],
            },
            "BOARD_RENDER_MISMATCH",
        )
        projected.append(
            (
                a["assignment_id"],
                a["job"],
                a["line"],
                a["soi"],
                a["start"],
                a["end"],
                sorted(p for p, _ in members),
                a["rank"],
                a["dispatchable"],
                a["reasons"],
                a["checked_at"],
            )
        )
    _require(content_sha256(projected) == expected["actions_sha"], "BOARD_DISPATCH_MISMATCH")


def observe_board(services, report, expected):
    from focus.web import security

    cfg = services.settings
    _verify_reader(services.repositories.plans.store, cfg)
    _ready(report, cfg.scope_key)
    web = replace(cfg, role="web", inprocess_worker=False, sign_key_ref=None, sign_key_id=None)
    # A single server-owned lead for the generated team. Only this disposable
    # process sees it. No session injection or changes to the normal demo roles.
    team, persona = board_identity(cfg.scope_key)
    lead = security._demo(persona, "team_lead", team=team)
    with (
        patch.object(security, "DEMO_PERSONAS", MappingProxyType({persona: lead})),
        _browser(replace(services, settings=web)) as (page, origin, api),
    ):
        endpoint = "team-lead?team=" + team
        _require(page.request.get(api + endpoint).status == 401, "ANONYMOUS_ACCESS")
        login = page.request.post(
            origin + "/auth/demo-login", form={"persona": persona}, max_redirects=0
        )
        _require(login.status == 303, "LEAD_SIGNIN_FAILED")
        with (
            page.expect_response(api + "context") as ctx,
            page.expect_response(api + endpoint) as board,
        ):
            page.goto(origin + "/dashboard#" + endpoint)
        _require(ctx.value.ok and board.value.ok, "BOARD_READ_FAILED")
        data = _verify_binding(ctx.value.json()["data"], board.value.json(), report, expected)
        view = page.locator("main#main[aria-busy=false] [data-view=team-lead]")
        table = view.get_by_test_id("ranked-actions")
        rows = table.locator("tbody tr[data-assignment-id]")
        rows.first.wait_for(state="visible")
        for _ in range((expected["checked"] - 1) // 50):
            table.locator("xpath=../..").get_by_role(
                "button", name=re.compile("^Show .* more$")
            ).click()
        page.evaluate(
            "() => new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(() => ok())))"
        )
        _require(
            view.get_by_test_id("bindings").get_attribute("data-plan-id") == expected["plan_id"],
            "BOARD_DISPLAY_BINDING_MISMATCH",
        )
        _require(rows.first.locator("[data-person-id]").first.is_visible(), "BOARD_CREW_NOT_VISIBLE")
        _verify_rows(data, rows.evaluate_all(_ROWS), expected)
        seen = services.clock.now().isoformat()
        _require(page.request.get(api + "team-lead?team=PROD-02").status == 403, "BOARD_SCOPE_LEAK")
        fleet = page.request.get(api + "fleet")
        _require(fleet.ok, "BOARD_FLEET_READ_FAILED")
        limited = fleet.json()["data"]
        _require(
            limited["economics_visible"] is False
            and limited["forecast_plan_id"] is None
            and limited["outcome_purpose"] == "EXECUTABLE"
            and limited["executable_plan_id"] == expected["plan_id"]
            and all(a.get("controllable_cost_cents") is None for a in limited["aircraft"]),
            "BOARD_ECONOMICS_LEAK",
        )
    return dict(expected, synthetic=True, persona=persona, observed_utc=seen)
