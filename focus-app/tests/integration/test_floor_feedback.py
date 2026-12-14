"""Mechanic and lead reports are unverified requests for help on a single aircraft."""

from focus import workers
from focus.codec import strict_loads
from focus.data.command_reads import CommandReads
from focus.data.observation_store import Observations
from focus.performance.commands import REPORT_ROUTES
from focus.web.input_contract import COMMAND_BODIES
from focus.web.read_model_guard import bind_plan
from focus.web.security import DEMO_PERSONAS, RequestContext
from tests.integration.test_api_commands import (
    _LEAD,
    _as,
    _client,
    _drain,
    _metadata,
    _post,
    _report,
    published,
    site,
)

__all__ = ("published", "site")
_PATH = "reported-observations"


def _aircraft(web, job):
    ctx = RequestContext(DEMO_PERSONAS["manager"], web.settings, web, "report-jobs")
    cut = bind_plan(ctx)
    rows = list(
        web.repositories.plans.store.display_rows(ctx.scope_key, cut.snapshot_id, "SnapshotJob")
    )
    line = next(row["LineNumber"] for row in rows if row["JobId"] == job)
    same = next(row for row in rows if row["LineNumber"] == line and row["JobId"] != job)
    other = next(row for row in rows if row["LineNumber"] != line)
    return cut, same, other


def _saved(site):
    events = Observations(site.repositories.plans.store).reports(
        site.settings.scope_key, site.clock.now()
    )
    assert all(
        e.kind == "REPORTED_BLOCKER" and e.origin == "REPORTED" and not e.verified for e in events
    )
    details = (strict_loads(event.detail) for event in events)
    return {d["reason"]: d for d in details}


def test_predecessor_feedback_is_scoped_and_replayable(site, monkeypatch):
    c = _metadata(site)
    lead = _client(site, _LEAD)
    cut, same, other = _aircraft(site, c.job)
    for reason, info in (
        ("MISSING_PREDECESSOR", {"predecessor_soi": same["Soi"]}),
        ("WRONG_PREDECESSOR", {"predecessor_job_id": same["JobId"]}),
    ):
        body = _report(site, c, "test-" + reason, kind="BLOCKED", reason=reason)
        _post(lead, _PATH, body, 422, "PREDECESSOR_REQUIRED")
        for invalid in (
            {"predecessor_job_id": c.job},
            {"predecessor_job_id": other["JobId"]},
            {"predecessor_soi": "not-on-this-aircraft"},
        ):
            _post(lead, _PATH, body | invalid, 422, "PREDECESSOR_NOT_ON_AIRCRAFT")
        both = {"predecessor_job_id": same["JobId"], "predecessor_soi": same["Soi"]}
        _post(lead, _PATH, body | both, 422, "PREDECESSOR_REQUIRED")
        result = _post(lead, _PATH, body | info)
        assert _post(lead, _PATH, body | info)["replayed"]
        receipt = _drain(_as(site, "evaluator"), result["run_id"])
        assert receipt["routes"] == ["ME", "IE"] and receipt["verified"] is False
        detail = _saved(site)[reason]
        assert detail["predecessor_job_id"] == same["JobId"]
        assert detail["predecessor_soi"] == same["Soi"]
        assert detail["notes"] == body["notes"] and detail["plan_id"] == c.plan
        _post(lead, _PATH, body | info | {"notes": "Different."}, 409, "IDEMPOTENCY_CONFLICT")

    # A stale or incorrect web projection cannot create a misidentified
    # relationship. The evaluator validates the pinned number in its sealed cut.
    with monkeypatch.context() as m:
        m.setattr(CommandReads, "predecessor_by_soi", lambda *_: same["JobId"])
        request = body | {"idempotency_key": "stale-number", "predecessor_soi": "BAD-NUMBER"}
        queued = _post(lead, _PATH, request)
    result = workers.run_once(_as(site, "evaluator"), "evaluator")
    assert result.run_id == queued["run_id"] and result.error_code == "PREDECESSOR_NOT_ON_AIRCRAFT"

    # The same number can exist on other aircraft. An ambiguous revision on this
    # aircraft requires the exact job ID. Native identifiers are never normalized.
    store = site.repositories.plans.store
    repo = CommandReads(store, site.settings.scope_key, None)
    monkeypatch.setattr(store, "display_rows", lambda *_: [same, other | {"Soi": same["Soi"]}])
    assert repo.predecessor_by_soi(cut, same["LineNumber"], same["Soi"]) == same["JobId"]
    assert repo.predecessor_by_soi(cut, same["LineNumber"], same["Soi"] + " ") is None
    monkeypatch.setattr(store, "display_rows", lambda *_: [same, same | {"JobId": other["JobId"]}])
    assert repo.predecessor_by_soi(cut, same["LineNumber"], same["Soi"]) is None


def test_unidentified_work_damage_and_material_reports(site):
    reasons = COMMAND_BODIES["create_reported_observation"]["properties"]["reason"]["enum"]
    assert set(reasons) == REPORT_ROUTES.keys()
    c = _metadata(site)
    lead = _client(site, _LEAD)
    desks = ["fulfillment", "LSCC", "supply_chain"]
    for reason, ref, routes in (
        ("UNKNOWN_PREDECESSOR", None, ["ME", "IE"]),
        ("MECHANIC_DAMAGE", None, ["QA", "ME", "IE"]),
        ("SEARCHING_FOR_PARTS", "PART-012", desks),
        ("LOST_PART", "PART-010", desks),
        ("WRONG_ETRAC_JOB", "ET-0005", [*desks, "ME", "IE"]),
    ):
        body = _report(site, c, "test-" + reason, kind="BLOCKED", reason=reason)
        if ref:
            _post(lead, _PATH, body, 422, "ITEM_REQUIRED")
            body["item_ref"] = ref
        if reason == "WRONG_ETRAC_JOB":
            _post(lead, _PATH, body, 422, "ETRAC_REFERENCE_REQUIRED")
            body["notes"] = "eTRAC ET-0005 appears to hold the wrong job."
        _post(lead, _PATH, body | {"notes": " "}, 422, "INVALID_BODY")
        _post(lead, _PATH, body | {"predecessor_job_id": c.job}, 422, "INVALID_BODY")
        result = _post(lead, _PATH, body)
        receipt = _drain(_as(site, "evaluator"), result["run_id"])
        assert receipt["routes"] == routes and receipt["verified"] is False
        saved = _saved(site)[reason]
        assert saved["item_ref"] == ref and saved["notes"] == body["notes"]
        assert saved["predecessor_job_id"] is None and saved["predecessor_soi"] is None
