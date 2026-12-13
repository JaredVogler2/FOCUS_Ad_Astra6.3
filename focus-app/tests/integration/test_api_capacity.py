"""Staffing follows the immutable admission and activated duty ledgers."""

from fractions import Fraction

from focus.data.dashboard_reads import SupportReads
from focus.web.app import create_app
from tests.integration import test_no_artifact_decode

published = test_no_artifact_decode.published_web


def _client(published_web, persona):
    svc, _ = published_web
    client = create_app(services=svc).test_client()
    assert client.post("/auth/demo-login", data={"persona": persona}).status_code == 303
    return client


def _read(client, name, **params):
    response = client.get("/api/v1/" + name, query_string=params)
    assert response.status_code == 200, response.json
    assert response.json["manifest"]["verified"]
    return response.json


def test_staffing_and_capacity(published):
    client = _client(published, "manager")
    day = "2026-10-26"
    data = _read(client, "workforce", date=day, shift=1)["data"]
    assert {r["shift"] for r in data["pools"]} == {1}
    assert {r["date"] for r in data["pools"]} == {day}
    staffing = {p["team"]: p for p in data["pools"]}
    assert (staffing["PROD-A"]["present"], staffing["PROD-A"]["absent"]) == (7, 1)
    assert staffing["PROD-A"]["skill_demand"] == [
        {"cert": "A", "demanded": 4, "alternative_slots": 0, "qualified": 7},
    ]
    support = staffing["MHE"]
    assert (support["virtual_count"], support["cap_forecast"]) == (10, 8)
    assert (support["n_executable"], support["cap_executable"], support["activated"]) == (0, 0, 0)
    assert support["available_minutes"] == 0 and support["utilization"] is None
    for purpose in ("EXECUTABLE", "FORECAST"):
        result = _read(client, "capacity", date=day, purpose=purpose)
        assert result["purpose"] == purpose
        for row in result["data"]["pools"]:
            assert row["activated"] <= row["cap"]
            assert row["capacity_minutes"] <= row["available_minutes"]
            if row["shift"] == 1:
                pool = staffing[row["team"]]
                assert row["cap"] == pool["cap_" + purpose.lower()]
            if ratio := row["utilization"]:
                assert Fraction(ratio["num"], ratio["den"]) == Fraction(
                    row["planned_duty_minutes"], row["available_minutes"]
                )
    assert _read(client, "workforce", date="2099-01-01")["status"] == "empty"


def test_shift_budget_and_scope(published):
    client = _client(published, "lead-prod-a")
    params = {"line": "1301", "limit": 1}
    response = _read(client, "budget", **params)
    first = response["data"]
    assert first["lines"] == [1301, 1302, 1304, 1305]
    assert {r["team"] for r in first["team_shifts"]} == {"PROD-A"}
    assert first["team_shift_scope"] == "ALL_SCOPED_LINES"
    first_shift = first["team_shifts"][0]
    assert first_shift["nva_minutes"] > 0
    assert first_shift["planned_duty_minutes"] == 565
    assert first_shift["capacity_minutes"] == 5 * 430
    assert first_shift["available_minutes"] == 7 * 430
    jobs = []
    while True:
        assert first["team_shifts"] == response["data"]["team_shifts"]
        (job,) = response["data"]["jobs"]
        assert job["line"] == 1301 and job["team"] == "PROD-A"
        assert job not in jobs
        jobs.append(job)
        if not response["next_cursor"]:
            break
        response = _read(client, "budget", **params, cursor=response["next_cursor"])
    assert len(jobs) == 4
    by_soi = {j["soi"]: j for j in jobs}
    a2 = by_soi["DEMO-1301-A2"]
    assert a2["planned_elapsed"] == a2["flow_budget_minutes"] == 90
    assert a2["crew"] == a2["crew_demand"] == 2
    assert by_soi["DEMO-1301-DONE1"]["planned_elapsed"] is None
    assert not _read(client, "budget", line="1303")["data"]["jobs"]
    assert {p["team"] for p in _read(client, "capacity")["data"]["pools"]} == {"PROD-A"}
    gaps = _read(client, "development")["data"]["skill_gaps"]
    assert {g["cert"] for g in gaps} == {"A", "B"}
    assert all(g["expiring_30d"] == 0 for g in gaps)


def test_unprojected_qualification_is_unknown(published, monkeypatch):
    client = _client(published, "lead-prod-a")
    original = SupportReads.stream

    def outside_horizon(self, table, fields, **filters):
        if table == "SnapshotQualificationReason":
            assert not filters["PoolId"]
        for row in original(self, table, fields, **filters):
            if table == "SnapshotPool":
                row = {**row, "EligibilityProjected": False}
            yield row

    monkeypatch.setattr(SupportReads, "stream", outside_horizon)
    (pool,) = _read(client, "workforce", shift=1)["data"]["pools"]
    assert not pool["eligibility_projected"]
    assert pool["skill_demand"][0]["qualified"] is None
    gaps = _read(client, "development")["data"]["skill_gaps"]
    assert gaps and all(g["qualified_people"] is None and g["expiring_30d"] is None for g in gaps)
