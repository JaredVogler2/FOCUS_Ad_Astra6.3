"""The synthetic dashboard is authorized, isolated from FOCUS and read only."""

from contextlib import closing
from datetime import date
from hashlib import sha256

import pytest

from focus.config import load_settings
from focus.sim.db import SCHEMA_VERSION, open_db
from focus.web.app import create_app
from focus.web.operations import REGISTRY
from tests.integration.test_api_registry import _check_output

VIEWS = {op.path[5:] for op in REGISTRY if op.path.startswith("/sim/")}
SHIFT = "DEMO:2026-10-26:S1"


def seed_study(path):
    with closing(open_db(path)) as db:
        db.execute(
            """INSERT INTO sim_run(run_id,schema_version,seed,fleet_seed,planning,policy_sha,
            profile,aircraft,days,status,synthetic,status_label,timezone)
            VALUES('study',?,11,12,'auto','abc',?,2,1,'COMPLETE',1,'DEMONSTRATION','America/New_York')""",
            (
                SCHEMA_VERSION,
                '{"fleet":{"baseline_tasks":20},"floor":{"duration_sigma":0.15},"private":"hide-me"}',
            ),
        )
        db.execute(
            "INSERT INTO sim_shift VALUES(?,?,?,?,?,?,?,?,?)",
            (
                SHIFT,
                date(2026, 10, 26).isoformat(),
                1,
                "2026-10-26T09:40:00Z",
                "2026-10-26T10:00:00Z",
                "2026-10-26T18:00:00Z",
                "READY",
                101,
                1,
            ),
        )
        db.execute(
            """INSERT INTO plan_run(plan_id,shift_id,purpose,valid,mode,violations,required_skips,assignments,unplaced)
                      VALUES('plan',?,'EXECUTABLE',1,'full',0,0,2,1)""",
            (SHIFT,),
        )
        for i in range(2):
            line = 1201 + i
            team = f"PROD-{i + 1:02}"
            db.execute(
                "INSERT INTO plan_aircraft VALUES('plan',?,'AA','9',NULL,NULL,NULL,?,NULL)",
                (line, "3/2" if i else None),
            )
            db.execute(
                """INSERT INTO plan_assignment VALUES('plan',?,?,?,?,'job','ABC',?,
                '2026-10-26T10:20:00Z','2026-10-26T10:50:00Z','["F01-1-0001"]',?,'A','30/1','WORK')""",
                (str(i), SHIFT, team, str(i), line, i + 1),
            )
            db.execute("INSERT INTO plan_capacity VALUES(?,?,10,'4000/1','60/1',1)", (SHIFT, team))
            db.execute(
                """INSERT INTO perf_team_shift (team,shift_id,team_size,stored_status,stored_score,output_spm)
                VALUES(?,?,10,?,?,'100/1')""",
                (team, SHIFT, "scored" if i else "neutral", "72.5" if i else None),
            )
            db.execute(
                "INSERT INTO exec_supply VALUES (?,?,?,?,'LATE',NULL)", (SHIFT, line, str(i), "part")
            )
            db.execute(
                "INSERT INTO perf_claim VALUES (?,?,?,'LATE_PART',1,'evidence')", (team, SHIFT, str(i))
            )
            db.execute(
                "INSERT INTO perf_recognition VALUES(?,?,?,?,'1/1','1/10')", (team, SHIFT, str(i), line)
            )
            db.execute("INSERT INTO method_trait VALUES (?,'TB0','null',NULL)", (team,))
        db.execute(
            "UPDATE perf_team_shift SET stored=? WHERE team='PROD-02'",
            ('{"D":"65/1","Cp":"31/2","E":"0/1"}',),
        )
        db.execute("INSERT INTO method_source VALUES(?,'master_task_list',100,1)", (SHIFT,))
        db.commit()


def app_for_study(folder):
    return create_app(
        load_settings(
            {
                "FOCUS_RUNTIME_DIR": str(folder / "runtime"),
                "FOCUS_SIM_DB": str(folder / "fleet.db"),
                "FOCUS_ROLE": "web",
            }
        )
    )


def _login(client, persona="manager"):
    assert client.post("/auth/demo-login", data={"persona": persona}).status_code == 303


def test_missing_outdated_and_authorization_before_any_connection(tmp_path, monkeypatch):
    import sqlite3

    path = tmp_path / "fleet.db"
    client = app_for_study(tmp_path).test_client()
    assert len(VIEWS) == 11
    for page in ("/simulation", "/simulation/ios"):
        response = client.get(page)
        assert response.status_code == 302 and response.location.endswith(page)
    for name in VIEWS:
        assert client.get("/api/v1/sim/" + name).status_code == 401
    _login(client)
    for name in VIEWS:
        response = client.get("/api/v1/sim/" + name)
        assert response.status_code == 200
        assert response.json["reasons"][0]["code"] == "SIMULATION_NOT_RUN"
        assert "python -m focus.sim.runner" in response.json["data"]["build_command"]
        assert response.json["data"]["synthetic"]
    assert not path.exists()
    path.write_text("outdated file")
    assert client.get("/api/v1/sim/overview").json["reasons"][0]["code"] == "SIMULATION_SCHEMA_OUTDATED"
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: pytest.fail("read before scope"))
    _login(client, "lead-prod-a")
    for name in VIEWS:
        assert client.get("/api/v1/sim/" + name).status_code == 403
    for page in ("/simulation", "/simulation/ios"):
        assert client.get(page).status_code == 403


def test_simulation_operations_and_bounded_pages(tmp_path):
    path = tmp_path / "fleet.db"
    seed_study(path)
    before = sha256(path.read_bytes()).digest()
    client = app_for_study(tmp_path).test_client()
    _login(client)
    for name in VIEWS:
        url = "/api/v1/sim/" + name
        response = client.get(url, query_string={"limit": "1"})
        assert response.status_code == 200, (name, response.json)
        first = response.json
        data = first["data"]
        assert first["status"] == "ready", (name, first)
        assert data["synthetic"] and data["status_label"] == "DEMONSTRATION"
        assert first["plan_id"] is first["source_run_id"] is first["manifest"] is None
        assert len(data["rows"]) == 1
        assert b"hide-me" not in response.data
        _check_output(REGISTRY[f"get_sim_{name}"].data_schema, data, name)
        if name not in {"methods", "overview"}:
            assert first["next_cursor"]
            second = client.get(url, query_string={"limit": "1", "cursor": first["next_cursor"]}).json
            assert second["next_cursor"] is None and second["data"]["rows"] != data["rows"]
        assert client.post(url).status_code == 405
        assert client.get(url + "?db=anything").status_code == 400
    assert sha256(path.read_bytes()).digest() == before
    assert sorted(p.name for p in path.parent.glob("fleet.db*")) == ["fleet.db"]
    assert client.get("/api/v1/sim/aircraft").json["data"]["rows"][1]["late_cost_cents"] == {
        "num": "3",
        "den": "2",
    }
    performance = client.get("/api/v1/sim/performance").json["data"]["rows"]
    assert [row["stored_score"] for row in performance] == [None, "72.5"]
    assert performance[1]["components"]["Cp"] == {"num": "31", "den": "2"}
    assert performance[1]["components"]["E"] == {"num": "0", "den": "1"}
    assert performance[1]["components"]["U"] is None
    _login(client, "supply")
    restricted = client.get("/api/v1/sim/aircraft").json
    assert restricted["reasons"][0]["code"] == "ECONOMICS_RESTRICTED"
    assert all(row["late_cost_cents"] is None for row in restricted["data"]["rows"])


def test_no_invalid_dispatch_and_cursor_revision_binding(tmp_path):
    import sqlite3

    path = tmp_path / "fleet.db"
    seed_study(path)
    client = app_for_study(tmp_path).test_client()
    _login(client)
    url = "/api/v1/sim/dispatch"
    token = client.get(url + "?limit=1").json["next_cursor"]
    assert client.get(url, query_string={"cursor": token, "line": 1201}).status_code == 400
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE plan_run SET valid=0")
        db.commit()
    assert client.get(url, query_string={"cursor": token}).status_code == 409
    assert client.get(url).json["data"]["rows"] == []
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE sim_run SET status_label='OFFICIAL'")
        db.commit()
    assert client.get(url).json["reasons"][0]["code"] == "SIMULATION_SCHEMA_OUTDATED"
