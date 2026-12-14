"""IE timing evidence is phase-specific and never credits additional work."""

from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.contracts.evaluation import MAX_IE_SIGNALS, decode_loss
from focus.performance import ie_feedback, lifecycle
from tests.unit.test_lifecycle import SHIFTS, TEAM, A, B, C, interval, t


def _queue(rows, *, elapsed=60, labor=100, phases=None):
    return ie_feedback.phase_overruns(
        SHIFTS[0].window,
        lifecycle.effective_intervals(rows),
        elapsed={r.work: Fraction(elapsed) for r in rows} if elapsed else {},
        labor={r.work: Fraction(labor) for r in rows} if labor else {},
        owners={A: TEAM, B: "OTHER"},
        phases=phases or {},
    )


def test_net_flow_vs_person_time_preserves_distinct_phases_and_owners():
    rows = [
        interval("start", t(5), t(6, 40)),
        interval("overlap", t(6), t(6, 40)),
        interval("other-worker", t(6, 10), t(6, 40), person="N"),
        interval("restart", t(8), t(9)),
        replace(interval("other-line", t(7), t(8, 5)), work=B),
        replace(interval("no-owner", t(7), t(9)), work=C),
    ]
    state = lifecycle.PhaseLifecycle(completed_at=t(8, 35))
    by_team = _queue(rows, phases={A: state})
    assert set(by_team) == {TEAM, "OTHER"}
    (first,) = by_team[TEAM].items
    assert first.job == A.job.id and first.phase == A.id and first.status == "COMPLETED"
    assert first.actual_elapsed == 75 and first.gap_elapsed == 15
    assert first.actual_person_minutes == 105 and first.gap_person_minutes == 5
    (second,) = by_team["OTHER"].items
    assert second.soi == first.soi and second.line != first.line
    assert second.status == "IN_PROGRESS" and second.job == B.job.id
    assert second.gap_elapsed == 5 and second.gap_person_minutes == 0


def test_unknowns_zeroes_retractions_and_exact_boundaries():
    row = interval("a", t(13, 30), t(16))
    assert not _queue([row])
    assert not _queue([row], elapsed=None, labor=None)
    second_person = interval("b", t(13, 30), t(16), person="N")
    (labor,) = _queue([row, second_person], elapsed=None)[TEAM].items
    assert labor.standard_elapsed is None and labor.gap_elapsed is None
    assert labor.actual_elapsed == 60 and labor.gap_person_minutes == 20
    void = interval("b", t(13, 30), t(16), person="N", revision="2", void=True, received=t(19))
    assert not _queue([row, second_person, void])
    over = replace(row, start=row.start - timedelta(seconds=1))
    (partial,) = _queue([over], labor=None)[TEAM].items
    assert partial.gap_elapsed == Fraction(1, 60) and partial.gap_person_minutes is None
    assert not _queue([over], phases={A: lifecycle.PhaseLifecycle(withdrawn=True)})
    assert not _queue([over], phases={A: lifecycle.PhaseLifecycle(disposition_unknown=True)})
    assert not _queue([over], phases={A: lifecycle.PhaseLifecycle(completed_at=t(5))})


def test_top_signals_bound_storage_and_preserve_total_and_typed_wire():
    phases = [replace(A, ordinal=i) for i in range(MAX_IE_SIGNALS + 4)]
    rows = [replace(interval(str(i), t(6), t(7, i + 1)), work=p) for i, p in enumerate(phases)]
    result = ie_feedback.phase_overruns(
        SHIFTS[0].window,
        rows,
        elapsed=dict.fromkeys(phases, Fraction(60)),
        labor={},
        owners=dict.fromkeys(phases, TEAM),
        phases={},
    )[TEAM]
    assert result.total == len(rows) and len(result.items) == MAX_IE_SIGNALS
    assert [item.gap_elapsed for item in result.items] == list(range(len(rows), 4, -1))
    old = {"promises": None, "swap": None, "executability": None}
    assert decode_loss(canonical_bytes(old)) == old
    assert ie_feedback.read_signals(SimpleNamespace(shift=SimpleNamespace(loss_by_cause=old))) is None
    wire = canonical_bytes({**old, "ie_feedback": result})
    assert decode_loss(wire)["ie_feedback"] == result
    assert canonical_bytes(decode_loss(wire)) == wire
    opaque = SimpleNamespace(shift=SimpleNamespace(loss_by_cause=strict_loads(wire)))
    assert ie_feedback.read_signals(opaque) == result
    with pytest.raises(ValueError):
        replace(result.items[0], gap_elapsed=Fraction(-1))
    with pytest.raises(ValueError):
        replace(result, total=1)
