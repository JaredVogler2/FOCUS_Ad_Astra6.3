"""Verified shift relief and corrections require no human decisions."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from shutil import copytree, ignore_patterns

from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.performance import history
from focus.performance.actuals import FixtureObservationReader
from focus.performance.collection import collect_observations
from focus.performance.context import plan_inputs, registry_with_history
from focus.performance.evaluation import evaluate_cut
from focus.web.performance_api import get_performance, get_performance_rollup
from tests.integration.test_performance_rollup import DAY, LEAD
from tests.integration.test_pipeline_flow import progress, setup
from tests.integration.test_publication_service import role
from tests.integration.test_shift_evaluation import AT, SHIFT, _current

CLOSED = AT + timedelta(hours=8)


def _two_shift_feeds(svc, feeds):
    copytree(
        svc.settings.app_root / "fixtures/inputs/manufacturing_demo/observations",
        feeds,
        ignore=ignore_patterns("disruption_claims.json", "excusal_decisions.json"),
    )
    # B1 misses S1 but is completed off-plan on S2. Close the two shifts together.
    events = feeds / "lifecycle_events.json"
    lifecycle = strict_loads(events.read_bytes())
    # Use a clean lifecycle receipt for automatic attribution.
    lifecycle["rows"] = [r for r in lifecycle["rows"] if r["SOURCE_EVENT_KEY"] != "INVALID-REPORT"]
    done = next(r for r in lifecycle["rows"] if r["SOURCE_EVENT_KEY"] == "A1-DONE")
    lifecycle["rows"].append(
        {
            **done,
            "SOURCE_EVENT_KEY": "B1-DONE-LATE",
            "SOURCE_SEQUENCE": 7,
            "EVIDENCE_REF": "verified-late-B1",
            "LINE_NUMBER": 1302,
            "SOI": "DEMO-1302-B1",
            "EFFECTIVE_AT_UTC": "2026-10-26T22:00:00Z",
            "RECORDED_AT_UTC": "2026-10-26T22:00:00Z",
            "OBSERVED_AT_UTC": "2026-10-26T22:00:00Z",
        }
    )
    events.write_bytes(canonical_bytes(lifecycle))
    # The stock demo has a separate certification disruption on the same job.
    # Isolate attendance, with no user-submitted claims or decisions.
    stamp = CLOSED.strftime("%Y-%m-%dT%H:%M:%SZ")
    for source in feeds.glob("*.json"):
        doc = strict_loads(source.read_bytes())
        if source.stem == "holding_evidence":
            doc["rows"].clear()
            doc["receipt"]["certified_empty"] = True
        doc["receipt"].update(captured_at_utc=stamp, covered_through_utc=stamp)
        source.write_bytes(canonical_bytes(doc))


def test_corrected_absence_reverses_automatic_relief_in_shift_and_rollup(tmp_path):
    ctx = setup(tmp_path / "runtime")
    progress(ctx, "source", "app", "stager", "signer")
    svc = role(ctx[0], "evaluator")
    feeds = tmp_path / "feeds"
    _two_shift_feeds(svc, feeds)
    registry, _ = registry_with_history(svc, AT)
    goal = registry.goal_of_record("PROD-A", SHIFT)
    unit = next(u for u in goal.units if u.job.native_id == "DEMO-1302-B1")
    plan, _ = plan_inputs(svc, goal.plan_id)
    member = next(
        a.crew[0].person.native_id
        for a in plan.assignments
        if a.phase == unit.phase and a.shift_id == SHIFT
    )
    path = feeds / "attendance_evidence.json"
    feed = strict_loads(path.read_bytes())

    def evaluate(minutes, *, present=None):
        if present is not None:
            key = "ATTENDANCE-CORRECTION" if present else "CALL-OFF"
            feed["rows"].append(
                {
                    **feed["rows"][0],
                    "PERSON_KEY": member,
                    "SOURCE_EVENT_KEY": key,
                    "EVIDENCE_REF": key,
                    "PRESENT": present,
                    "RECORDED_AT_UTC": "2026-10-27T04:14:00Z" if present else "2026-10-26T11:10:00Z",
                    "OBSERVED_AT_UTC": "2026-10-27T04:15:00Z" if present else "2026-10-27T04:05:00Z",
                }
            )
        at = CLOSED + timedelta(minutes=minutes)
        now = replace(svc, clock=FixedClock(at))
        stamp = at.strftime("%Y-%m-%dT%H:%M:%SZ")
        feed["receipt"].update(captured_at_utc=stamp, covered_through_utc=stamp)
        path.write_bytes(canonical_bytes(feed))
        run = collect_observations(now, at, reader=FixtureObservationReader(feeds))
        assert not run.quarantine
        evaluate_cut(now, at, run=run)
        row = _current(now)["PROD-A"]
        reader = role(now, "app")
        first = get_performance(reader, LEAD, shift_id=SHIFT)
        shift = first["pooled"]
        losses = first["diagnostics"]["executability"]["loss_by_cause"]
        if present is False:
            assert losses["CAPACITY_SHORTAGE"]["exact"] == str(unit.standard_person_minutes)
        else:
            assert "CAPACITY_SHORTAGE" not in losses
        period = get_performance_rollup(reader, LEAD, level="team", date=DAY)["official"]
        later = get_performance(reader, LEAD, shift_id="DEMO:2026-10-26:S2")["pooled"]
        assert not any(reason.startswith("CLAIMS_PENDING_REVIEW") for reason in period["reasons"])
        assert shift["score"] == row.score
        # Excusing an earlier miss cannot erase the later shift's verified throughput.
        assert later["components"]["uc"] == period["components"]["uc"] == unit.standard_person_minutes
        assert later["components"]["e"] == 180
        assert later["score"] == Decimal("60.0")
        return row, period

    before, day = evaluate(0)
    excused, day_excused = evaluate(10, present=False)
    corrected, day_corrected = evaluate(20, present=True)
    # S1 earns 240 / 730 planned minutes. Relief reduces S1 demand to 490.
    # On S2, a late predecessor excuses 180 of 360 planned minutes. B1's 240
    # verified minutes add throughput only. Pool both shifts before applying caps.
    assert before.score == corrected.score == Decimal("32.9")
    assert excused.score == Decimal("49.0")
    assert day == day_corrected
    assert day["score"] == Decimal("42.2")
    assert day_excused["score"] == Decimal("57.3")

    _, observations = registry_with_history(svc, CLOSED + timedelta(minutes=20))
    assert not observations.decisions
    claims = [c for c in observations.claims if c.goal_id == goal.id]
    submitted = next(c for c in claims if c.status == "SUBMITTED")
    withdrawn = next(c for c in claims if c.status == "WITHDRAWN")
    assert submitted.attribution == withdrawn.attribution == "AUTO"
    assert submitted.cause == "CAPACITY_SHORTAGE" and withdrawn.supersedes == submitted.id
    assert submitted.units == (unit.id,)
    assert before.components.E == corrected.components.E == 0
    assert excused.components == replace(
        before.components,
        E=unit.standard_person_minutes,
        D=before.components.B - unit.standard_person_minutes,
    )
    assert corrected.components == before.components
    assert before.goal_set_sha == excused.goal_set_sha == corrected.goal_set_sha

    proof = history.evidence(svc, excused)
    assert proof["relieved"] == [unit.id]
    assert proof["automatic_relief"] == [[unit.id, submitted.id]]
    for prior in (before, corrected):
        evidence = history.evidence(svc, prior)
        assert not evidence["relieved"] and not evidence["automatic_relief"]
    assert excused.supersedes == before.evaluation_id
    assert corrected.supersedes == excused.evaluation_id
    assert [r.evaluation for r in history.revisions(svc, "PROD-A", SHIFT)] == [
        corrected,
        excused,
        before,
    ]


def _three_shift_feeds(svc, feeds, closed):
    """Complete B2 at 01:15 local on Tuesday under Monday's S3 addition."""
    _two_shift_feeds(svc, feeds)
    night = "2026-10-27T06:15:00Z"
    stamp = closed.strftime("%Y-%m-%dT%H:%M:%SZ")
    for path in feeds.glob("*.json"):
        doc = strict_loads(path.read_bytes())
        if path.stem == "lifecycle_events":
            done = next(r for r in doc["rows"] if r["SOURCE_EVENT_KEY"] == "B1-DONE-LATE")
            doc["rows"].append(
                {
                    **done,
                    "SOURCE_EVENT_KEY": "B2-OVERNIGHT",
                    "SOURCE_SEQUENCE": 8,
                    "SOI": "DEMO-1302-B2",
                    "EFFECTIVE_AT_UTC": night,
                    "RECORDED_AT_UTC": night,
                    "OBSERVED_AT_UTC": night,
                    "EVIDENCE_REF": "verified-overnight-B2",
                }
            )
        if path.stem == "goal_amendments":
            doc["rows"].append(
                {
                    **doc["rows"][0],
                    "AMENDMENT_KEY": "B2-NIGHT",
                    "SHIFT_NUMBER": 3,
                    "DECISION_AT_UTC": "2026-10-27T03:05:00Z",
                    "OBSERVED_AT_UTC": "2026-10-27T03:06:00Z",
                    "FEASIBILITY_REF": "fixture-s3-assessment",
                    "REASON": "Recover B2 after B1 finished during S2",
                }
            )
        doc["receipt"].update(captured_at_utc=stamp, covered_through_utc=stamp)
        path.write_bytes(canonical_bytes(doc))


def test_full_three_shift_production_day_credits_overnight_work_once(tmp_path):
    ctx = setup(tmp_path / "runtime")
    progress(ctx, "source", "app", "stager", "signer")
    closed = AT + timedelta(hours=16)
    svc = replace(role(ctx[0], "evaluator"), clock=FixedClock(closed))
    feeds = tmp_path / "feeds"
    _three_shift_feeds(svc, feeds, closed)
    run = collect_observations(svc, closed, reader=FixtureObservationReader(feeds))
    assert not run.quarantine
    evaluate_cut(svc, closed, run=run)
    reader = role(svc, "app")
    shifts = [get_performance(reader, LEAD, shift_id=f"DEMO:{DAY}:S{n}")["pooled"] for n in (1, 2, 3)]
    assert [s["score"] for s in shifts] == [Decimal("32.9"), Decimal("60.0"), Decimal("100.0")]
    assert [s["components"]["cp"] for s in shifts] == [240, 0, 180]
    assert [s["components"]["uc"] for s in shifts] == [0, 240, 0]
    day = get_performance_rollup(reader, LEAD, level="team", date=DAY, by="shift")
    assert day["team_shifts"] == len(day["series"]) == 3
    totals = day["official"]["components"]
    assert (totals["b"], totals["e"], totals["d"], totals["cp"], totals["uc"]) == (
        1270,
        180,
        1090,
        420,
        240,
    )
    assert day["official"]["score"] == Decimal("51.7")
    assert (
        get_performance_rollup(reader, LEAD, level="team", date=DAY + timedelta(days=1))["team_shifts"]
        == 0
    )
