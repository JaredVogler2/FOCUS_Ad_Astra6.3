"""Job-count diagnostics and their evidence boundary are independent of scoring."""

from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import pytest

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.config import load_settings
from focus.contracts.evaluation import PromiseCoverage, decode_loss
from focus.performance.diagnostics import pooled_diagnostics, promise_coverage
from focus.performance.evaluation import _inputs
from focus.policy import load_policy_set
from tests.unit.test_lifecycle import SHIFTS, A, B, C, interval, registry, t


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).grading


def test_promises_count_full_job_identity_once_and_require_promised_phase(policy):
    qa = replace(A, kind="FINAL_QA")
    _, goal = registry(policy, phases=((A, 1), (A, 2), (qa, None), (B, None), (C, None)))
    assert A.job.native_id == B.job.native_id and A.job.line != B.job.line
    # QA, multiple phases and segments of one job are a single promise.
    observed = {A, qa, replace(B, ordinal=9), replace(C, job=replace(C.job, revision="other"))}
    assert promise_coverage(goal, observed) == PromiseCoverage(3, 1, Fraction(1, 3))
    assert promise_coverage(goal, {qa, B, C}) == PromiseCoverage(3, 3, Fraction(1))
    assert promise_coverage(goal, set()) == PromiseCoverage(3, 0, Fraction(0))
    _, empty = registry(policy, phases=())
    assert promise_coverage(empty, {A}) == PromiseCoverage(0, 0, None)


def test_only_effective_labor_overlapping_shift_counts_even_without_completion(policy):
    reg, goal = registry(policy, phases=((A, None), (B, None), (C, None)), ot=True)
    rows = (
        interval("prior", t(5), t(6)),
        interval("ot", t(14, 30), t(15)),
        interval("recalled", t(7), t(8)),
        interval("recalled", t(7), t(8), revision="2", void=True, received=t(18)),
        replace(interval("cross", t(5), t(6, 1)), work=B),
        replace(interval("also", t(6), t(6, 1), person="X"), work=B),
        replace(interval("during", t(14, 29), t(15)), work=C),
    )
    facts = SimpleNamespace(intervals=rows, events=(), attendance=())
    data = _inputs(reg, facts, None, None)
    assert data.worked_phases[SHIFTS[0].shift_id] == {B, C}
    assert data.worked_phases[SHIFTS[1].shift_id] == {A, C}
    assert promise_coverage(goal, data.worked_phases[goal.shift_id]).share == Fraction(2, 3)


def _row(**fields):
    loss = {"swap": None, "executability": None, **fields}
    return SimpleNamespace(team="A", shift=SimpleNamespace(loss_by_cause=loss))


def test_period_uses_totals_and_withholds_when_any_record_is_missing():
    first = _row(promises=PromiseCoverage(3, 1, Fraction(1, 3)))
    second = _row(promises=PromiseCoverage(1, 1, Fraction(1)))
    empty = _row(promises=PromiseCoverage(0, 0, None))
    result = pooled_diagnostics(iter((first, second, empty)))
    assert result["promises"] == PromiseCoverage(4, 2, Fraction(1, 2))
    for unknown in (_row(), _row(promises=None)):
        assert pooled_diagnostics([first, unknown])["promises"] is None
        assert pooled_diagnostics([unknown, second])["promises"] is None
    assert pooled_diagnostics([_row()]) == {"swap": None, "executability": None}


def test_loss_roundtrip_rejects_malformed_or_inconsistent_promise_records():
    coverage = PromiseCoverage(3, 1, Fraction(1, 3))
    for row in (_row(), _row(promises=None), _row(promises=coverage)):
        wire = canonical_bytes(row.shift.loss_by_cause)
        restored = decode_loss(wire)
        assert restored == row.shift.loss_by_cause
        assert canonical_bytes(restored) == wire
    broken = strict_loads(wire)
    del broken["promises"]["touched"]
    with pytest.raises(CodecError):
        decode_loss(canonical_bytes(broken))
    with pytest.raises(ValueError):
        PromiseCoverage(3, 4, Fraction(4, 3))
    with pytest.raises(ValueError):
        PromiseCoverage(3, 1, Fraction(1, 2))
