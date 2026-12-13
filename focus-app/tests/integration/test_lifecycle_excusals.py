"""A26. Effective sequencing, contemporaneous evidence and immutable trigger history."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from focus.contracts.events import ActualIntervalFact, LifecycleEvent
from focus.data.observation_store import ObservationHistory
from focus.ids import JobKey, PersonKey, PhaseKey, digest_id
from focus.performance.sequence import charge_reason, derive_violations, oos_for
from focus.runtime import build_services

AT = datetime(2026, 10, 26, 13, tzinfo=UTC)
A = PhaseKey(JobKey("DEMO", "787", 1301, "A", None, None, None, None), "WORK", 0)
B = replace(A, job=replace(A.job, native_id="B"))
C = replace(A, job=replace(A.job, native_id="C"))
R = replace(A, kind="RELEASE")
NOW = AT + timedelta(hours=4)


def event(phase, kind, offset=0, *, recorded=None, supersedes=None, directive=False):
    effective = AT + timedelta(minutes=offset)
    stamp = AT + timedelta(minutes=recorded) if recorded is not None else effective
    return LifecycleEvent(
        digest_id("EVT", (phase, kind, offset)),
        "lifecycle_events",
        "SOURCE",
        kind,
        phase,
        None,
        effective,
        stamp,
        stamp,
        NOW,
        None,
        "1",
        kind == "COMPLETED",
        supersedes,
        (),
        directive_sha="b" * 64 if directive else None,
    )


def graph(*edges):
    hard = [
        SimpleNamespace(pred=a.id, succ=b.id, type=rel, hard=True, lag_minutes=0) for a, b, rel in edges
    ]
    phases = tuple(
        SimpleNamespace(
            key=k, id=k.id, line=k.job.line, kind=k.kind, actual_start=None, actual_end=None
        )
        for k in {v for a, b, _ in edges for v in (a, b)}
    )
    return SimpleNamespace(
        scope="TEST",
        id="SNP-" + "3" * 64,
        sections={"graph": SimpleNamespace(edges=hard), "phases": phases},
    )


def violations(snap, *events, intervals=()):
    history = ObservationHistory(events=events, intervals=intervals)
    return derive_violations(snap, history, build_services().policies.grading, NOW)


def test_in_progress_successor_keeps_incomplete_predecessor_and_oos_survives():
    snap = graph((A, R, "FS"), (C, R, "FS"), (R, B, "FS"))
    start = event(B, "STARTED")
    known = event(A, "STARTED", -30)
    (before,) = violations(snap, known, start)
    (after,) = violations(snap, known, start, event(A, "COMPLETED", 30))
    assert before == after and set(after.incomplete) == {A, C}
    assert before.classification == "STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR"
    assert oos_for(B, (after,)) is True and len(snap.sections["graph"].edges) == 3
    (partial,) = violations(snap, start, event(A, "COMPLETED", -1))
    assert partial.incomplete == (C,)
    assert not violations(snap, start, event(A, "COMPLETED", 0), event(C, "COMPLETED", -1))


def test_oos_classification_uses_only_facts_known_at_start():
    snap = graph((A, B, "FS"))
    start = event(B, "STARTED")
    (direct,) = violations(snap, event(B, "STARTED", directive=True))
    assert direct.classification == "DIRECTED" and direct.is_discretionary is False
    (unproven,) = violations(
        snap, event(B, "STARTED", recorded=1, directive=True), event(A, "STARTED", -2, recorded=1)
    )
    assert unproven.classification == "UNCLASSIFIED" and oos_for(B, (unproven,)) is None
    prior = event(A, "COMPLETED", -2)
    (relied,) = violations(snap, start, prior, event(A, "VOIDED", 15, supersedes=prior.id))
    assert relied.classification == "RELIED_ON_RECORDED_COMPLETION"
    assert oos_for(B, (relied,)) is False
    assert not violations(snap, start, prior)


def test_ss_ff_lags_and_independent_aircraft():
    ss = graph((A, B, "SS"))
    assert not violations(ss, event(A, "STARTED", -4), event(B, "STARTED"))
    ss.sections["graph"].edges[0].lag_minutes = 5
    assert violations(ss, event(A, "STARTED", -4), event(B, "STARTED"))
    ff = graph((A, B, "FF"))
    (end,) = violations(ff, event(A, "STARTED", -1), event(B, "STARTED"), event(B, "COMPLETED", 10))
    assert (
        end.trigger_kind == "FINISH"
        and end.classification == "FINISHED_WITH_KNOWN_INCOMPLETE_PREDECESSOR"
    )
    assert not violations(ff, event(A, "COMPLETED", 1), event(B, "COMPLETED", 2))
    other = replace(A, job=replace(A.job, line=1302))
    assert violations(graph((A, B, "FS")), event(other, "COMPLETED", -1), event(B, "STARTED"))
    with pytest.raises(ValueError, match="CROSS_AIRCRAFT_PRECEDENCE"):
        violations(graph((other, B, "FS")), event(B, "STARTED"))


def test_interval_void_stops_charge_and_preserves_immutable_trigger():
    interval = ActualIntervalFact(
        "AIV-" + "8" * 64,
        "first",
        NOW,
        NOW,
        "1",
        B,
        PersonKey("Alice", "fixture-demo"),
        AT,
        AT + timedelta(minutes=8),
        False,
        None,
    )
    revoked = replace(interval, id="AIV-" + "9" * 64, source_revision="2", is_voided=True)
    (violation,) = violations(graph((A, B, "FS")), event(A, "STARTED", -15), intervals=(interval,))
    assert violation.is_discretionary and violation.trigger_interval_id == interval.id
    assert oos_for(B, (violation,), (interval,)) is True
    assert oos_for(B, (violation,), (interval, revoked)) is False
    assert charge_reason(violation, (interval, revoked)) == "TRIGGER_EVIDENCE_VOIDED"
    assert violation.incomplete == (A,) and violation.effective_at == AT


def test_job_event_and_implied_start_preserve_aircraft_identity():
    snap = graph((A, B, "FS"))
    done = replace(event(B, "COMPLETED"), work=None, job=B.job)
    (late,) = violations(snap, done)
    assert late.trigger_event_id == done.id and late.work == B and late.trigger_kind == "START"
    assert not violations(snap, replace(event(A, "COMPLETED", -3), work=None, job=A.job), done)
