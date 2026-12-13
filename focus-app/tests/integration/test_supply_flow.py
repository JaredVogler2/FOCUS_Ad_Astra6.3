"""A part gates its own aircraft. Shared resources cross lines, precedence never does."""

from tests.integration.test_no_artifact_decode import published_web  # noqa: F401
from tests.integration.test_plan_views import _client, _get


def assert_supply_flow(web):
    supply = _client(web, "supply")
    reply = _get(supply, "shortages")
    data = reply["data"]
    (part,) = data["shortages"]
    assert part["line"] == 1305 and part["record_id"] == "50501"
    assert part["receipt_status"] == "ETA_CONDITIONAL"
    assert part["forecast_floor_utc"] == "2026-10-28T04:00:00Z"
    assert part["aircraft_controllable_cents"] is None
    assert part["blocked_count"] >= 3
    assert {"DEMO-1305-CHILD5", "DEMO-1305-ROOT5", "DEMO-1305-NEXT5"} <= {
        r["soi"] for r in part["affected"]
    }
    later = next(r for r in part["affected"] if r["soi"] == "DEMO-1305-NEXT5")
    assert later["job"] in part["descendants"] and not later["direct_gate"]
    assert later["reason"] == "PREDECESSOR_NOT_EXECUTABLE"
    assert not part["details_truncated"]
    (bounded,) = _get(supply, "shortages", line=1305, limit=1)["data"]["shortages"]
    assert bounded["details_truncated"] and len(bounded["affected"]) == 1
    assert bounded["blocked_count"] == part["blocked_count"]
    assert _get(supply, "shortages", line=1301)["data"]["total"] == 0
    lead = _get(_client(web, "lead-prod-b"), "shortages")["data"]
    assert lead["scope_limited"]
    assert not lead["shortages"][0]["affected"]
    first = supply.get("/api/v1/history?limit=1").json
    assert first["next_cursor"] and len(first["data"]["plans"]) == 1
    later = supply.get(
        "/api/v1/history", query_string={"cursor": first["next_cursor"], "limit": 1}
    ).json
    assert first["data"]["plans"][0]["plan_id"] != later["data"]["plans"][0]["plan_id"]
    assert later["next_cursor"] is None


def test_part_milestone_follows_local_network(published_web):  # noqa: F811
    assert_supply_flow(published_web[0])
