"""Quality calls are contingent on dispatch. A roster is not a qualification decision."""

from dataclasses import replace
from datetime import timedelta

from focus.clock import FixedClock
from focus.data.dashboard_reads import SupportReads
from focus.publication.dispatch import _dispatch, dispatch_max_age
from tests.integration.test_no_artifact_decode import published_web  # noqa: F401
from tests.integration.test_plan_views import _client, _get


def test_quality_slots_and_qualification_evidence(published_web):  # noqa: F811
    web, _ = published_web
    client = _client(web, "quality")
    result = _get(client, "quality")
    data = result["data"]
    assert result["status"] == "unknown"
    assert data["counts"] == {"total": 5, "scheduled": 5, "blocked": 0, "unknown": 0}
    assert data["call_counts"] == {"PROJECTED": 8}
    assert sum(h["minutes"] for h in data["holds"] if h["phase_kind"] == "IP_QA") == 45
    first, second = data["competition"]
    assert first["demand"] == 110
    assert data["qa_pools"][0]["roster"] == 4
    assert first["qualified_inspectors"] == 2
    assert second["demand"] == 45 and second["qualified_inspectors"] == 2
    assert second["qualified_activation_limit"] == 1
    assert sum(data["demand_minutes_by_shift"].values()) == sum(h["minutes"] for h in data["holds"])

    slots = [a for h in data["holds"] for a in h["calls"] if a["shift_id"] == first["shift"]]
    assert all(a["dispatchable"] is None for a in slots)
    app = replace(web, settings=replace(web.settings, role="app"))
    (check,) = _dispatch(app, result["plan_id"], [slots[0]["assignment_id"]], {"QA"})
    checked = _get(client, "quality")["data"]
    call = next(
        a for h in checked["holds"] for a in h["calls"] if a["assignment_id"] == check.assignment_id
    )
    assert call["dispatchable"] is check.allowed
    assert call["reasons"] == list(check.reasons)
    assert call["rank"] == check.rank
    assert call["state"] == ("DISPATCHABLE" if check.allowed else "BLOCKED")
    assert checked["call_counts"]["PROJECTED"] == 7
    beyond = web.clock.now() + dispatch_max_age(web.policies.planning) + timedelta(seconds=1)
    later = replace(web, clock=FixedClock(beyond))
    stale = _get(_client(later, "quality"), "quality")
    assert stale["status"] == "stale"
    assert stale["data"]["call_counts"] == {"STALE": 1, "PROJECTED": 7}
    assert all(a["dispatchable"] is None for h in stale["data"]["holds"] for a in h["calls"])


def test_production_teams_cannot_infer_qa_assignments(published_web):  # noqa: F811
    web, _ = published_web
    for persona, expected in (("lead-prod-a", 1), ("lead-prod-b", 4)):
        result = _get(_client(web, persona), "quality")
        data = result["data"]
        assert result["status"] == "unknown"
        assert result["reasons"][0]["code"] == "QA_SLOTS_RESTRICTED"
        assert data["counts"] == {
            "total": expected,
            "scheduled": None,
            "blocked": None,
            "unknown": expected,
        }
        assert all(h["scheduled"] is None and h["calls"] == [] for h in data["holds"])
        assert data["competition"] == data["qa_pools"] == [] and data["demand_minutes_by_shift"] is None


def test_qa_omitted_evidence_does_not_become_zero(published_web, monkeypatch):  # noqa: F811
    web, _ = published_web
    stream = SupportReads.stream

    def unprojected(reader, table, fields, **filters):
        for row in stream(reader, table, fields, **filters):
            if table == "SnapshotPool":
                row["EligibilityProjected"] = False
            yield row
        if table == "SnapshotJob" and "IpHoldStatus" in filters:
            yield {
                "JobId": "JOB-" + "a" * 64,
                "LineNumber": 1305,
                "Disposition": "BLOCKED",
                "IpHoldStatus": "UNKNOWN_LOCATION",
            }

    monkeypatch.setattr(SupportReads, "stream", unprojected)
    result = _get(_client(web, "quality"), "quality")
    data = result["data"]
    assert data["competition"] and all(c["qualified_inspectors"] is None for c in data["competition"])
    assert all(c["reasons"] == ["ELIGIBILITY_NOT_PROJECTED"] for c in data["competition"])
    (missing,) = (h for h in data["holds"] if not h["location_known"])
    assert missing["minutes"] is None and missing["calls"] == []
    assert missing["blocked_reasons"] == ["IP_HOLD_UNKNOWN_LOCATION"]
    assert data["counts"]["blocked"] == 1
