"""IE shortlists persist with the original signed shift and survive evidence expiry."""

from dataclasses import replace
from datetime import timedelta

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256
from focus.performance import details, history, ie_feedback
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from focus.web.performance_api import get_performance
from tests.integration.test_performance_rollup import LEAD
from tests.integration.test_pipeline_flow import progress, setup
from tests.integration.test_publication_service import role
from tests.integration.test_shift_evaluation import AT, SHIFT


def test_completed_overrun_relay_is_automatic_persistent_and_grade_independent(tmp_path):
    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager", "signer")
    svc = replace(role(ctx[0], "evaluator"), clock=FixedClock(AT))
    run = collect_observations(svc, AT)
    evaluate_cut(svc, AT, run=run)
    reader = role(svc, "app")

    def read():
        return {r.team: r for r in history.rows(reader, shift_id=SHIFT)}

    rows = read()
    team = rows["PROD-A"]
    evaluation = team.evaluation
    assert content_sha256(history.evidence(reader, evaluation)) == evaluation.evidence_sha
    assert evaluation.components.Cp == 240
    queue = ie_feedback.read_signals(team)
    assert queue.total == 1
    (item,) = queue.items
    assert (item.line, item.soi, item.status) == (1301, "DEMO-1301-A1", "COMPLETED")
    assert (item.standard_elapsed, item.actual_elapsed, item.gap_elapsed) == (120, 124, 4)
    assert (item.standard_person_minutes, item.actual_person_minutes, item.gap_person_minutes) == (
        240,
        124,
        0,
    )
    assert b"DEMO-A1-01" not in canonical_bytes(queue)
    assert all(
        not ie_feedback.read_signals(row).total for name, row in rows.items() if name != "PROD-A"
    )
    assert "ie_feedback" not in get_performance(reader, LEAD, shift_id=SHIFT)["diagnostics"]
    assert not any(change.appended for change in evaluate_cut(svc, AT)[0])
    details.retention(role(svc, "retention"), apply=True, as_of=AT + timedelta(days=91))
    stored = read()["PROD-A"]
    assert stored.details_expired and ie_feedback.read_signals(stored) == queue
