"""Stage 26. Read back real accepted plans with scope and current dispatch evidence."""

from dataclasses import replace
from datetime import datetime, timedelta

from focus.clock import FixedClock
from focus.publication.dispatch import _dispatch, dispatch_max_age
from focus.web.app import create_app
from focus.web.plan_views import _station_loads
from tests.integration.test_no_artifact_decode import published_web  # noqa: F401


def _client(web, persona):
    client = create_app(services=web).test_client()
    assert client.post("/auth/demo-login", data={"persona": persona}).status_code == 303
    return client


def _get(client, path, **filters):
    result = client.get("/api/v1/" + path, query_string=filters)
    assert result.status_code == 200, result.json
    doc = result.json
    assert doc["manifest"]["verified"] is True
    return doc


def test_shift_book_and_scoped_day(published_web):  # noqa: F811
    web, _ = published_web
    lead = _client(web, "lead-prod-a")
    book = _get(lead, "shiftbook")["data"]
    assert book["shift_id"] == "DEMO:2026-10-26:S1"
    assert book["goal"]["b0"] == {"num": 550, "den": 1}
    assignments = book["assignments"]
    assert len(assignments) == 4
    assert book["crew_count"] == 5
    assert [a["start"] for a in assignments] == sorted(a["start"] for a in assignments)
    assert all(len(a["crew"]) == a["crew_count"] for a in assignments)
    assert all(a["team"] == "PROD-A" for a in assignments)
    gantt = _get(lead, "gantt")["data"]
    assert gantt["shifts"][0]["protected"][0][2] == "PRE"
    assert {a["assignment_id"] for a in assignments} <= {
        r["assignment_id"] for p in gantt["people"] for r in p["rows"]
    }
    for path in ("team-lead", "shiftbook", "gantt", "jobs"):
        assert lead.get(f"/api/v1/{path}?team=PROD-B").status_code == 403

    manager = _client(web, "manager")
    for path in ("team-lead", "myday"):
        assert manager.get(f"/api/v1/{path}").status_code == 400
    day = _get(manager, "myday", person="DEMO-A1-04")["data"]
    assert day["teams"] == ["PROD-A"]
    assert day["totals_minutes"]["work"] == 120
    assert day["certifications"][0]["cert_code"] == "A"
    (duty,) = day["duties"]
    assert duty["soi"] == "DEMO-1301-A1"
    assert duty["assignment"] in {a["assignment_id"] for a in assignments}
    assert [m["display_name"] for m in duty["crewmates"]] == ["DEMO-A1-08"]
    mechanic = _client(web, "mechanic-a05")
    own = _get(mechanic, "myday")["data"]
    assert own["person"] == "DEMO-A1-05"
    assert own["duties"] == [] and own["certifications"]
    assert mechanic.get("/api/v1/myday?person=DEMO-A1-04").status_code == 403


def test_shift_lead_recheck_preserves_plan_and_expires(published_web):  # noqa: F811
    web, _ = published_web
    lead = _client(web, "lead-prod-a")
    first = _get(lead, "team-lead")
    board = first["data"]
    assert first["status"] == "unknown"
    future = _get(lead, "team-lead", shift=2)["data"]
    assert future["proposals"] == []
    assert future["proposal_reasons"][0]["code"] == "SHIFT_NOT_STARTED"
    assert board["counts"] == {"actions": 4, "unchecked": 4, "dispatchable": None, "blocked": None}
    assert all(a["rank"] is None and a["dispatchable"] is None for a in board["actions"])
    assert {m["display_name"] for a in board["actions"] for m in a["crew"]} == {
        f"DEMO-A1-{n:02}" for n in (1, 2, 4, 6, 8)
    }

    app = replace(web, settings=replace(web.settings, role="app"))
    ids = [r["assignment_id"] for r in board["actions"]]
    checks = _dispatch(app, first["plan_id"], ids, {"PROD-A"})
    latest = _get(lead, "team-lead")
    assert latest["plan_id"] == first["plan_id"]
    assert latest["data"]["goal"] == board["goal"]
    assert latest["status"] == "ready"
    assert latest["data"]["counts"]["unchecked"] == 0
    assert [a["rank"] for a in latest["data"]["actions"]] == [1, 2, 3, 4]
    for action, check in zip(
        latest["data"]["actions"], sorted(checks, key=lambda c: c.rank), strict=True
    ):
        assert action["assignment_id"] == check.assignment_id
        assert action["dispatchable"] is check.allowed
        assert action["reasons"] == list(check.reasons)

    beyond = web.clock.now() + dispatch_max_age(web.policies.planning) + timedelta(seconds=1)
    later = replace(web, clock=FixedClock(beyond))
    client = _client(later, "lead-prod-a")
    assert _get(client, "team-lead")["data"]["date"] == "2026-10-27"
    stale = _get(client, "team-lead", date=board["date"], shift=board["shift"])
    assert stale["status"] == "stale"
    assert stale["data"]["proposals"] == []
    assert stale["data"]["proposal_reasons"][0]["code"] == "SHIFT_ENDED"
    assert stale["reasons"][0]["code"] == "DISPATCH_CHECK_STALE"
    for a in stale["data"]["actions"]:
        assert a["dispatchable"] is None
        assert a["last_dispatchable"] is not None
        assert "DISPATCH_CHECK_STALE" in a["reasons"]
    manager = _client(later, "manager")
    day = _get(manager, "myday", person="DEMO-A1-04", date=board["date"])
    assert day["status"] == "stale"
    assert day["data"]["duties"][0]["readiness"]["dispatchable"] is None


def test_station_loads_use_exact_scoped_job_keys_and_an_inclusive_cutoff():
    cutoff = datetime.fromisoformat("2026-11-01T05:30:00Z")
    facts = [
        {"StationText": "0744", "FactStatus": "ADMITTED", "EarliestUtc": cutoff.isoformat()},
        {"StationText": "744", "FactStatus": "ADMITTED", "EarliestUtc": "2026-11-01T06:30:00Z"},
        {"StationText": "0741", "FactStatus": "GAP", "EarliestUtc": None},
        {"StationText": "0743", "FactStatus": "ADMITTED", "EarliestUtc": "2026-11-01T04:00:00Z"},
    ]
    scoped = {"a": "0744", "b": "0744", "c": "744", "d": "0741", "e": "0740", "f": None}
    loads = _station_loads(facts, scoped, cutoff)
    # Both 01:30 instants have the same local clock reading as DST ends.
    assert [(r["station"], r["released_jobs"], r["state"]) for r in loads] == [
        ("0740", 1, "LOAD_UNKNOWN"),
        ("0741", 1, "LOAD_UNKNOWN"),
        ("0744", 2, "LOAD_REACHED"),
        ("744", 1, "AWAITING_LOAD"),
        (None, 1, "LOAD_UNKNOWN"),
    ]
    assert all(r["earliest_utc"] is None for r in loads if r["state"] == "LOAD_UNKNOWN")
    assert all(r["state"] == "LOAD_UNKNOWN" for r in _station_loads(facts, scoped, None))
    assert _station_loads(facts, {}, cutoff) == []


def test_fleet_reconciles_outcomes_and_withholds_values(published_web):  # noqa: F811
    web, _ = published_web
    manager = _client(web, "manager")
    fleet = _get(manager, "fleet")["data"]
    assert fleet["totals"] == {
        "aircraft": 6,
        "jobs": 19,
        "verified_complete": 1,
        "completion_conditional": 2,
        "completion_known": 3,
        "completion_unknown": 1,
    }
    assert fleet["outcome_purpose"] == "FORECAST"
    assert sum(d["finishing"] for d in fleet["burndown"]) == 17
    assert fleet["burndown"][-1]["remaining"] == 1
    aircraft = _get(manager, "aircraft/1301")["data"]
    assert aircraft["cutoff"] == fleet["cutoff"]
    assert aircraft["station_loads"] == [
        {
            "station": "0744",
            "released_jobs": 4,
            "earliest_utc": "2026-10-26T04:00:00Z",
            "state": "LOAD_REACHED",
        }
    ]
    assert aircraft["cs"]["station"] == 744
    assert aircraft["cs"]["gate"] == "2026-10-28"
    assert aircraft["cost"]["due_utc"] == "2026-10-31T04:00:00Z"
    assert aircraft["cost"]["daily_rate_cents"] == "8437207.00"
    assert aircraft["economics"]["operator"] == "British Airways"
    assert aircraft["cost"]["controllable_cents"] == "0.00"
    assert len(aircraft["completion_history"]) == 2
    economics = _get(manager, "economics")["data"]
    for purpose, unknown in (("EXECUTABLE", [1305, 1306]), ("FORECAST", [1306])):
        plan = economics["plans"][purpose]
        assert plan["plan_id"] == fleet[purpose.lower() + "_plan_id"]
        assert plan["unknown_lines"] == unknown and not plan["complete_fleet"]
    unknown = next(line for line in economics["lines"] if line["line"] == 1306)
    assert unknown["controllable_cents"] is None
    objective = _get(manager, "objective")["data"]
    executable = objective["plans"]["EXECUTABLE"]
    assert executable["plan_id"] == fleet["executable_plan_id"]
    assert executable["cost_known"] == 4 and executable["unplanned_open_jobs"] == 7
    assert objective["window"]["data_cut_utc"] == fleet["cutoff"]

    lead = _client(web, "lead-prod-a")
    assert lead.get("/api/v1/economics").status_code == 403
    fleet = _get(lead, "fleet")
    assert "ECONOMICS_RESTRICTED" in {m["code"] for m in fleet["reasons"]}
    assert not fleet["data"]["economics_visible"]
    assert all(r["controllable_cost_cents"] is None for r in fleet["data"]["aircraft"])
    detail = _get(lead, "aircraft/1303")["data"]
    assert detail["station_loads"] == []
    assert detail["cost"] is None and all(v is None for v in detail["economics"].values())
    assert detail["census"]["restricted"] == 3 and detail["jobs"] == detail["timeline"] == []
    critical = _get(lead, "criticality")["data"]
    assert critical["highest_cost_per_day_usd"] is None
    assert all(r["cost_per_day_usd"] is None for r in critical["lines"])


def test_jobs_scope_seek_admission_and_dependency_detail(published_web):  # noqa: F811
    web, _ = published_web
    manager = _client(web, "manager")
    all_jobs = _get(manager, "jobs")["data"]
    assert all_jobs["total"] == 19
    admitted = _get(manager, "jobs", disposition="admitted")["data"]
    assert admitted["total"] == 17
    assert {r["admission"] for r in admitted["jobs"]} == {"ADMITTED"}
    assert {r["disposition"] for r in admitted["jobs"]} == {"BLOCKED", "SCHEDULED"}

    lead = _client(web, "lead-prod-a")
    seen = []
    filters = {"limit": 5}
    for _ in range(3):
        page = _get(lead, "jobs", **filters)
        assert page["data"]["total"] == 12
        seen.extend(page["data"]["jobs"])
        filters["cursor"] = page["next_cursor"]
    assert filters["cursor"] is None
    assert seen == [r for r in all_jobs["jobs"] if r["team"] == "PROD-A"]
    outside = next(r for r in all_jobs["jobs"] if r["team"] == "PROD-B")
    for key in (outside["job_id"], "JOB-" + "f" * 64):
        denied = lead.get("/api/v1/jobs/" + key)
        assert denied.status_code == 404 and denied.json["error"]["code"] == "NOT_FOUND"
    jobs = _get(lead, "jobs", line=1305, disposition="blocked")["data"]["jobs"]
    by_soi = {r["soi"]: r["job_id"] for r in jobs}
    successor = _get(lead, "jobs/" + by_soi["DEMO-1305-NEXT5"])["data"]
    assert successor["plan_outcome"]["reason_code"] == "PREDECESSOR_NOT_EXECUTABLE"
    assert successor["predecessors"][0]["job_id"] == by_soi["DEMO-1305-ROOT5"]
    assert successor["predecessors"][0]["line"] == 1305
    assert len(successor["phases"]) == 2 and len(successor["internal_edges"]) == 1
    child = _get(lead, "jobs/" + by_soi["DEMO-1305-CHILD5"])["data"]
    assert child["shortages"][0]["release_id"] == child["releases"][0]["id"]


def test_sql_reader_scopes_and_batches_long_identity_filters():
    """Compile against the shipped catalog without a server or a permissive SQL principal."""
    from pathlib import Path
    from types import SimpleNamespace

    import pytest

    from focus.codec import strict_loads
    from focus.data.plan_reads import PlanReads
    from focus.data.sql import SqlCatalog, SqlError

    catalog = SqlCatalog(Path(__file__).resolve().parents[2])
    store = SimpleNamespace(catalog=catalog, resolve=catalog.resolve)
    binding = SimpleNamespace(snapshot_id="SNP-" + "0" * 64, plan_id="PLN-" + "1" * 64)
    read = PlanReads(store, "DEMO", binding, {"PROD-A"})
    ids = {f"JOB-{i:064x}" for i in range(5000)}
    filters = read._conditions("SnapshotRoleDemand", {"JobId": ids})
    _, query, args = read._query("SnapshotRoleDemand", ["JobId", "PhaseId"], filters)
    assert "OPENJSON" in query and len(args) == 4
    assert args[0] == binding.snapshot_id and set(strict_loads(args[1])) == ids
    assert "PROD-A" not in query and "[DemandTeam]" in query
    assert args[2:] == ("PROD-A", bytearray("PROD-A".encode("utf-16-le")))
    assert read.rows("PlanAssignment", "JobId", Team="prod-a") == []
    with pytest.raises(SqlError, match="COLUMN_NOT_ALLOWLISTED"):
        read._query("SnapshotJob", ["Payload"], {})
