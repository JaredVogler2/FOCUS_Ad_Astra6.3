"""Support grants and production dates bound every count and every page."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from focus.clock import FixedClock
from focus.contracts.evaluation import MAX_IE_SIGNALS, Overruns
from focus.data.fixture_store import FixtureStore
from focus.ids import digest_id
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from focus.web import support_inbox
from tests.integration.test_api_commands import (
    _as,
    _client,
    _drain,
    _metadata,
    _post,
    _report,
    published,
    site,
)
from tests.integration.test_api_pagination import _reply
from tests.integration.test_shift_evaluation import AT

__all__ = ("published", "site")
INBOX = "support-inbox"


def _add_reports(web):
    lead = _client(web, "lead-prod-a")
    c = _metadata(web)
    target = next(a for a in c.actions if a["JobId"] == c.job)
    pred = next(
        a["JobId"] for a in c.actions if a["LineNumber"] == target["LineNumber"] and a["JobId"] != c.job
    )
    for reason, refs in (
        ("WRONG_PREDECESSOR", {"predecessor_job_id": pred}),
        ("MISSING_PREDECESSOR", {"predecessor_job_id": pred}),
        ("UNKNOWN_PREDECESSOR", {}),
        ("MECHANIC_DAMAGE", {}),
        ("WRONG_ETRAC_JOB", {"item_ref": "E-902"}),
        ("LOST_PART", {"item_ref": "PART-A"}),
        ("SEARCHING_FOR_PARTS", {"item_ref": "PART-B"}),
        ("MISSING_TOOL", {"item_ref": "TOOL-1"}),
    ):
        body = _report(
            web,
            c,
            "floor-" + reason,
            kind="BLOCKED",
            reason=reason,
            notes="Investigate E-902 <b>at station</b> before release.",
            **refs,
        )
        queued = _post(lead, "reported-observations", body)
        _drain(_as(web, "evaluator"), queued["run_id"])
    return target["LineNumber"], pred


def test_inbox_routes_paging_and_projection_only(site, monkeypatch):
    line, pred = _add_reports(site)
    for persona in ("manager", "lead-prod-a", "mechanic-a05"):
        assert _client(site, persona)[0].get("/api/v1/support-inbox").status_code == 403
    original = FixtureStore.get

    def projected(store, slot):
        if slot.startswith(("observations:", "history:", "artifact:")):
            pytest.fail("support read must stay on bounded projections")
        return original(store, slot)

    monkeypatch.setattr(FixtureStore, "get", projected)
    eng = {
        "WRONG_PREDECESSOR",
        "MISSING_PREDECESSOR",
        "UNKNOWN_PREDECESSOR",
        "WRONG_ETRAC_JOB",
        "MECHANIC_DAMAGE",
    }
    parts = {"SEARCHING_FOR_PARTS", "LOST_PART", "WRONG_ETRAC_JOB"}
    for name, expected in (
        ("ie", eng),
        ("me", eng),
        ("quality", {"MECHANIC_DAMAGE"}),
        ("supply", parts),
        ("fulfillment", parts | {"MISSING_TOOL"}),
    ):
        data = _reply(_client(site, name)[0], INBOX)["data"]
        assert (data["date"], data["shift"], data["line"]) == ("2026-10-26", None, None)
        assert (data["overruns"] is not None) == (name == "ie")
        assert data["report_total"] == len(expected)
        assert {r["reason"] for r in data["reports"]} == expected
        for row in data["reports"]:
            assert row["line"] == line and row["shift"] == 1
            assert "person" not in row and "source_key" not in row
            if row["reason"] in {"WRONG_PREDECESSOR", "MISSING_PREDECESSOR"}:
                assert row["predecessor_job_id"] == pred and row["predecessor_soi"]
            if row["reason"] == "UNKNOWN_PREDECESSOR":
                assert row["predecessor_job_id"] is row["predecessor_soi"] is None
    ie = _client(site, "ie")[0]
    first = _reply(ie, INBOX, limit=2)
    cursor = first["next_cursor"]
    assert cursor
    _reply(_client(site, "me")[0], INBOX, "CURSOR_SCOPE_MISMATCH", cursor=cursor)
    _reply(ie, INBOX, "CURSOR_SCOPE_MISMATCH", line=line, cursor=cursor)
    rows = first["data"]["reports"]
    while cursor:
        result = _reply(ie, INBOX, limit=2, cursor=cursor)
        assert result["data"]["report_total"] == len(eng)
        rows.extend(result["data"]["reports"])
        assert len(rows) <= len(eng)
        cursor = result["next_cursor"]
    assert rows == _reply(ie, INBOX, line=line, date="2026-10-26", shift=1)["data"]["reports"]
    for filters in ({"shift": 2}, {"date": "2026-10-25"}, {"line": 99}):
        assert _reply(ie, INBOX, **filters)["data"]["report_total"] == 0


def test_ie_overruns_and_overnight_reporting_day(site):
    evaluator = replace(_as(site, "evaluator"), clock=FixedClock(AT))
    evaluate_cut(evaluator, AT, run=collect_observations(evaluator, AT))
    night = replace(site, clock=FixedClock(AT + timedelta(hours=10)))
    ie = _client(night, "ie")[0]
    data = _reply(ie, INBOX)["data"]
    assert data["date"] == "2026-10-26"  # Still shift 3 at 02:00 on the 27th
    alerts = data["overruns"]
    assert alerts["covered"] >= 1 and alerts["total"] == 1
    (alert,) = alerts["items"]
    assert alert["team"] == "PROD-A" and alert["soi"] == "DEMO-1301-A1" and alert["shift"] == 1
    assert alert["gap_elapsed"] == {"num": 4, "den": 1}
    assert alert["gap_person_minutes"] == {"num": 0, "den": 1}
    assert _reply(ie, INBOX, shift=1, line=1301)["data"]["overruns"] == alerts
    for filters in ({"shift": 2}, {"line": 1302}, {"date": "2026-10-27"}):
        assert _reply(ie, INBOX, **filters)["data"]["overruns"]["items"] == []
    assert _reply(_client(night, "me")[0], INBOX)["data"]["overruns"] is None


def test_shortlist_caps_and_line_filter_coverage(monkeypatch):
    from tests.unit.test_ie_phase_overruns import TEAM, _queue, interval, t

    (signal,) = _queue([interval("one", t(6), t(8))])[TEAM].items

    def rows(*args, **kwargs):
        assert kwargs == {"teams": ("PROD-A", "PROD-B"), "shift_number": 2}
        for team, line in (("PROD-A", 100), ("PROD-B", 101), ("PROD-B", 0)):
            items = tuple(
                replace(signal, line=line, phase=digest_id("PHS", (team, i)))
                for i in range(MAX_IE_SIGNALS)
            )
            value = Overruns(MAX_IE_SIGNALS + 7, items) if line else None
            yield SimpleNamespace(
                shift=SimpleNamespace(loss_by_cause={"ie_feedback": value}, shift_number=2),
                shift_id="DEMO:2026-10-26:S2",
                team=team,
                evaluation=SimpleNamespace(evaluation_id=team),
            )

    monkeypatch.setattr(support_inbox.history, "iter_rows", rows)
    args = (None, ("PROD-A", "PROD-B"), AT.date(), 2)
    all_lines = support_inbox._overruns(*args, None)
    assert len(all_lines["items"]) == MAX_IE_SIGNALS
    assert all_lines["total"] == 2 * (MAX_IE_SIGNALS + 7)
    assert (all_lines["covered"], all_lines["unavailable"], all_lines["omitted"]) == (2, 1, 14)
    subset = support_inbox._overruns(*args, 100)
    assert len(subset["items"]) == subset["total"] == MAX_IE_SIGNALS
    assert subset["omitted"] == 14 and {r["team"] for r in subset["items"]} == {"PROD-A"}
