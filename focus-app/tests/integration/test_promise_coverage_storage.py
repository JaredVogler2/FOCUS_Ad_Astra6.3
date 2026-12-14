"""Frozen promises survive amendments, storage, scoped reads and labor corrections."""

from dataclasses import replace
from fractions import Fraction
from shutil import copytree

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.contracts.evaluation import PromiseCoverage
from focus.performance import history
from focus.performance.actuals import FixtureObservationReader
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from focus.performance.registry import load_registry
from focus.web.performance_api import get_performance, get_performance_rollup
from tests.integration.test_performance_rollup import DAY, LEAD
from tests.integration.test_pipeline_flow import progress, setup
from tests.integration.test_publication_service import role
from tests.integration.test_shift_evaluation import AT, LATER, SHIFT


def _row(svc):
    return next(r for r in history.rows(svc, shift_id=SHIFT) if r.team == "PROD-A")


def _read(svc):
    reader = role(svc, "app")
    detail = get_performance(reader, LEAD, shift_id=SHIFT)
    period = get_performance_rollup(reader, LEAD, level="team", date=DAY)
    assert period["diagnostics"]["promises"] == detail["diagnostics"]["promises"]
    return period["diagnostics"]["promises"]


def test_interval_correction_revises_coverage_without_changing_grade(tmp_path):
    ctx = setup(tmp_path / "runtime")
    progress(ctx, "source", "app", "stager", "signer")
    svc = replace(role(ctx[0], "evaluator"), clock=FixedClock(AT))
    run = collect_observations(svc, AT)
    evaluate_cut(svc, AT, run=run)
    first = _row(svc)
    goal = load_registry(svc, AT).goal_of_record("PROD-A", SHIFT)
    n = len({unit.job.id for unit in goal.units})
    assert n > 1
    assert first.evaluation.components.B > first.evaluation.components.B0  # amended
    assert first.shift.loss_by_cause["promises"] == PromiseCoverage(n, 1, Fraction(1, n))
    assert _read(svc)["share"]["exact"] == str(Fraction(1, n))
    proof = history.evidence(svc, first.evaluation)
    assert content_sha256(proof) == first.evaluation.evidence_sha

    # Retract the labor interval, leaving every completion event in place.
    dest = tmp_path / "corrected"
    copytree(svc.settings.app_root / "fixtures/inputs/manufacturing_demo/observations", dest)
    path = dest / "actual_intervals.json"
    doc = strict_loads(path.read_bytes())
    doc["rows"].append(
        {
            **doc["rows"][0],
            "IS_VOIDED": True,
            "SOURCE_REVISION": "2",
            "OBSERVED_AT_UTC": "2026-10-26T20:08:00Z",
        }
    )
    doc["receipt"].update(
        captured_at_utc="2026-10-26T20:10:00Z", covered_through_utc="2026-10-26T20:10:00Z"
    )
    path.write_bytes(canonical_bytes(doc))
    later = replace(svc, clock=FixedClock(LATER))
    run = collect_observations(later, LATER, reader=FixtureObservationReader(dest))
    assert next(r for r in run.receipts if r.feed == "actual_intervals").admitted == 1
    evaluate_cut(later, LATER, run=run)
    revised = _row(later)
    assert revised.shift.loss_by_cause["promises"] == PromiseCoverage(n, 0, Fraction(0))
    assert _read(later)["touched"] == 0
    assert revised.evaluation.score == first.evaluation.score
    assert revised.evaluation.components == first.evaluation.components
    assert revised.evaluation.supersedes == first.evaluation.evaluation_id
    assert history.evidence(later, first.evaluation) == proof


def test_bad_interval_withholds_promises_without_suppressing_other_diagnostics(tmp_path):
    ctx = setup(tmp_path / "runtime")
    progress(ctx, "source", "app", "stager", "signer")
    svc = replace(role(ctx[0], "evaluator"), clock=FixedClock(AT))
    dest = tmp_path / "bad"
    copytree(svc.settings.app_root / "fixtures/inputs/manufacturing_demo/observations", dest)
    path = dest / "actual_intervals.json"
    doc = strict_loads(path.read_bytes())
    doc["rows"][0]["END_UTC"] = doc["rows"][0]["START_UTC"]
    path.write_bytes(canonical_bytes(doc))
    run = collect_observations(svc, AT, reader=FixtureObservationReader(dest))
    assert next(r for r in run.receipts if r.feed == "actual_intervals").quarantined == 1
    evaluate_cut(svc, AT, run=run)
    assert _read(svc) is None
    diagnostics = _row(svc).shift.loss_by_cause
    assert diagnostics["swap"] is not None and diagnostics["executability"] is not None
