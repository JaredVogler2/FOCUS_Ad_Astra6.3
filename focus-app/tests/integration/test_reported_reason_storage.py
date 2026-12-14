"""A floor explanation can arrive after collection without changing the verified grade."""

from dataclasses import replace

from focus.clock import FixedClock
from focus.codec import canonical_bytes
from focus.performance import commands, history
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from focus.performance.registry import load_registry
from focus.web.performance_api import get_performance, get_performance_jobs
from tests.integration.test_observation_commands import _report, _run
from tests.integration.test_performance_rollup import DAY, LEAD
from tests.integration.test_pipeline_flow import progress, setup
from tests.integration.test_publication_service import role
from tests.integration.test_shift_evaluation import AT, LATER, SHIFT


def test_late_my_day_explanation_survives_drilldown_without_credit_or_private_details(tmp_path):
    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager", "signer")
    svc = replace(role(ctx[0], "evaluator"), clock=FixedClock(AT))
    run = collect_observations(svc, AT)
    evaluate_cut(svc, AT, run=run)
    first = history.canonical(svc, "PROD-A", SHIFT)
    goal = load_registry(svc, AT).goal_of_record("PROD-A", SHIFT)
    target = next(u for u in goal.units if u.job.native_id == "DEMO-1301-FGI")
    later = replace(svc, clock=FixedClock(LATER))
    later.repositories.worker_runs.clock = later.clock
    report = _report(
        later,
        target,
        "floor-feedback",
        kind="BLOCKED",
        reason="LOST_PART",
        item_ref="PRIVATE-PART-REFERENCE",
        notes="PRIVATE-FLOOR-NOTE",
        effective_at=goal.window.start.isoformat(),
    )
    receipt = _run(later, commands.report_observation, "mechanic-a05", report)
    assert receipt["verified"] is False
    assert not any(change.appended for change in evaluate_cut(later, AT)[0])
    revisions, _ = evaluate_cut(later, LATER)
    assert [change.evaluation.team for change in revisions if change.appended] == ["PROD-A"]
    current = history.canonical(later, "PROD-A", SHIFT)
    assert current.supersedes == first.evaluation_id
    assert current.components == first.components and current.score == first.score
    proof = history.evidence(later, current)
    assert b"PRIVATE-" not in canonical_bytes(proof)
    assert target.id not in proof["relieved"]
    reader = role(later, "app")
    (goal_read,) = get_performance(reader, LEAD, shift_id=SHIFT)["goals"]
    rows = {item["unit_id"]: item for item in goal_read["units"]}
    target_row = rows[target.id]
    assert target_row["outcome"] == "missed" and not target_row["silent_miss"]
    assert target_row["causes"] == ["REPORTED_LOST_PART"]
    assert any(row["silent_miss"] for row in rows.values())
    jobs = get_performance_jobs(reader, LEAD, level="team", date=DAY, group="job_aircraft")
    reported = [row for row in jobs["jobs"] if "REPORTED_LOST_PART" in row["causes"]]
    assert [(r["line"], r["soi"]) for r in reported] == [(target.job.line, target.job.native_id)]
    assert b"PRIVATE-" not in canonical_bytes(jobs)
    assert not any(change.appended for change in evaluate_cut(later, LATER)[0])
