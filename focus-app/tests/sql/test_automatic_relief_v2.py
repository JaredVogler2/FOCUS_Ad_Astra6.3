"""Exercise v2 corrections against a signed SQL replica with separate worker and reader roles.

Run after tools.load_source_replica in the disposable FOCUS_VERIFY environment.
The observation inputs are isolated JSON, leaving the shared landing feeds untouched.
"""

import os
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.data.runtime_store import RuntimeRepositories
from focus.orchestration import Pipeline
from focus.performance import history
from focus.performance.actuals import FixtureObservationReader
from focus.performance.collection import collect_observations
from focus.performance.commands import review_queue
from focus.performance.context import plan_inputs, registry_with_history
from focus.performance.evaluation import evaluate_cut
from focus.pipeline_source import create_request
from focus.web.performance_api import get_performance, get_performance_rollup
from tests.integration.test_excusal_relief_v2 import CLOSED, _two_shift_feeds
from tests.integration.test_performance_rollup import DAY, LEAD, SHIFT
from tests.integration.test_pipeline_sql import _replica_roles
from tests.sql.test_pipeline_grants import principals  # noqa: F401


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.getenv("FOCUS_CONTRACT_SQL") != "1" or os.getenv("FOCUS_SQL_DATABASE") != "FOCUS_VERIFY",
    reason="requires the loaded disposable source replica",
)
def test_sql_automatic_relief_and_corrected_attendance(_disposable, principals, tmp_path):  # noqa: F811
    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "auto-relief", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for role in ("source", "app", "stager", "signer"):
        result = Pipeline(roles[role], request).run_role()
        assert result["status"] == "ok", (role, result)

    svc = roles["evaluator"]
    registry, _ = registry_with_history(svc, CLOSED)
    goal = registry.goal_of_record("PROD-A", SHIFT)
    unit = next(u for u in goal.units if u.job.native_id == "DEMO-1302-B1")
    plan, _ = plan_inputs(svc, goal.plan_id)
    person = next(
        a.crew[0].person.native_id
        for a in plan.assignments
        if a.phase == unit.phase and a.shift_id == SHIFT
    )
    feeds = tmp_path / "feeds"
    _two_shift_feeds(svc, feeds)
    # The SQL plan already includes the emergency job. No amendment is needed.
    amendment = feeds / "goal_amendments.json"
    doc = strict_loads(amendment.read_bytes())
    doc["rows"].clear()
    doc["receipt"]["certified_empty"] = True
    amendment.write_bytes(canonical_bytes(doc))
    attendance = feeds / "attendance_evidence.json"
    feed = strict_loads(attendance.read_bytes())

    def assess(minutes, present):
        at = CLOSED + timedelta(minutes=minutes)
        if present is not None:
            key = "ATTENDANCE-CORRECTION" if present else "CALL-OFF"
            observed = (at - timedelta(minutes=1)).isoformat()
            feed["rows"].append(
                {
                    **feed["rows"][0],
                    "PERSON_KEY": person,
                    "SOURCE_EVENT_KEY": key,
                    "EVIDENCE_REF": key,
                    "PRESENT": present,
                    "RECORDED_AT_UTC": observed if present else "2026-10-26T11:10:00Z",
                    "OBSERVED_AT_UTC": observed,
                }
            )
            feed["receipt"].update(captured_at_utc=at.isoformat(), covered_through_utc=at.isoformat())
            attendance.write_bytes(canonical_bytes(feed))
        worker = replace(svc, clock=FixedClock(at))
        run = collect_observations(worker, at, reader=FixtureObservationReader(feeds))
        assert not run.quarantine
        kwargs = {"run": run, "team": goal.team, "shift_id": SHIFT}
        (saved,), _ = evaluate_cut(worker, at, **kwargs)
        assert saved.appended
        (replay,), _ = evaluate_cut(worker, at, **kwargs)
        assert not replay.appended and replay.evaluation == saved.evaluation
        assert not review_queue(worker, scope)["claims"]
        reader = replace(
            worker,
            settings=replace(worker.settings, role="web"),
            repositories=RuntimeRepositories(principals["reader"]),
        )
        row = saved.evaluation
        proof = history.evidence(reader, row)
        assert not proof["pending_claims"] and not proof["decisions"]
        assert (unit.id in proof["relieved"]) == (present is False)
        links = {uid for uid, _ in proof["automatic_relief"]}
        assert links == set(proof["relieved"])
        if present is False:
            causes = {c["claim_id"]: c["cause"] for c in proof["claims"]}
            assert {causes[k] for uid, k in proof["automatic_relief"] if uid == unit.id} == {
                "CAPACITY_SHORTAGE"
            }
        current = get_performance(reader, LEAD, shift_id=SHIFT)["pooled"]
        pooled = get_performance_rollup(reader, LEAD, date=DAY, level="team", period="shift", shift=1)
        assert current["score"] == pooled["official"]["score"] == row.score
        assert current["components"]["e"] == pooled["official"]["components"]["e"] == row.components.E
        return row

    before = assess(0, None)
    excused = assess(10, False)
    corrected = assess(20, True)
    assert before.score == corrected.score == Decimal("32.9")
    assert excused.score == Decimal("49.0")
    assert excused.components == replace(
        before.components,
        E=before.components.E + unit.standard_person_minutes,
        D=before.components.D - unit.standard_person_minutes,
    )
    assert corrected.components == before.components
    assert corrected.goal_set_sha == excused.goal_set_sha == before.goal_set_sha
    assert [r.evaluation for r in history.revisions(svc, goal.team, SHIFT)] == [
        corrected,
        excused,
        before,
    ]
