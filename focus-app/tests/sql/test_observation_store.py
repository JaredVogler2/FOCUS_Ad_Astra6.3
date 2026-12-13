"""Identical first-ingestion and coverage contracts in synthetic and disposable stores."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from focus.codec import content_sha256
from focus.contracts.events import LifecycleEvent
from focus.data.observation_store import FeedReceipt, ObservationRun, Observations, QuarantineRow
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import JobKey, PersonKey, PhaseKey, digest_id

SCOPE = "SITE=CONTRACT04;PROGRAM=OBS"
NOW = datetime(2026, 10, 26, 11, 30, 24, 123456, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)


def test_receipts_and_quarantine_move_head_last(store):
    repo = Observations(store)
    sha = content_sha256(())
    feeds = (
        "actual_intervals",
        "goal_amendments",
        "disruption_claims",
        "excusal_decisions",
        "defect_evidence",
        "attendance_evidence",
    )
    required = FeedReceipt(
        "lifecycle_events", "ROWS", True, 2, 1, 0, 1, LATER, content_sha256(("event", "bad"))
    )
    optional = FeedReceipt(
        "holding_evidence", "NOT_PROBED", False, 0, 0, 0, 0, None, sha, "not installed"
    )
    receipts = (
        required,
        *(FeedReceipt(f, "CERTIFIED_EMPTY", True, 0, 0, 0, 0, NOW, sha) for f in feeds),
        optional,
    )
    q = QuarantineRow("lifecycle_events", "clé", "1", "BAD_CLOCK", "unreadable timestamp")
    run = ObservationRun(SCOPE, NOW, "FIXTURE", receipts, (q,))
    assert repo.head(SCOPE) is None
    for invalid in (None, True, -1, 2**63 - 1):
        with pytest.raises(SqlError, match="INVALID_INTEGER"):
            repo.record_observation_run(run, invalid, NOW)
    with pytest.raises(SqlError, match="RECEIPTS_INCOMPLETE"):
        repo.record_observation_run(replace(run, receipts=receipts[1:]), 0, NOW)
    assert repo.read_run(SCOPE, run.id) is None
    assert repo.head(SCOPE) is None
    assert repo.record_observation_run(run, 0, NOW) == (False, 1)
    assert repo.head(SCOPE) == (1, run)
    assert run.receipts[0].covered_through_utc == NOW
    assert repo.record_observation_run(run, 0, NOW) == (True, 1)
    with pytest.raises(SqlError, match="REVISION_CONTENT_CONFLICT"):
        repo.record_observation_run(replace(run, quarantine=()), 1, NOW)
    earlier = replace(run, as_of=NOW - timedelta(minutes=1))
    with pytest.raises(SqlError, match="OBSERVATION_HEAD_ONLY_MOVES_FORWARD_IN_AS_OF_TIME"):
        repo.record_observation_run(earlier, 1, NOW)
    assert repo.read_run(SCOPE, earlier.id) is None
    failed = FeedReceipt("lifecycle_events", "FAILED", False, 0, 0, 0, 0, None, sha, "TIMEOUT")
    run2 = ObservationRun(SCOPE, LATER, "FIXTURE", (failed, *receipts[1:]))
    with pytest.raises(SqlError, match="HEAD_MOVED"):
        repo.record_observation_run(run2, 0, LATER)
    assert repo.head(SCOPE) == (1, run)
    assert repo.record_observation_run(run2, 1, LATER) == (False, 2)
    assert repo.record_observation_run(run, 0, LATER) == (True, 2)
    assert repo.head(SCOPE) == (2, run2)
    assert repo.read_run(SCOPE, run.id) == run
    expected = "SCOPE_MISMATCH" if isinstance(store, SqlStore) else "HEAD_MOVED"
    with pytest.raises(SqlError, match=expected):
        repo.record_observation_run(replace(run2, scope=SCOPE + " "), 2, LATER)
    for other in ("UNRELATED", SCOPE.lower(), SCOPE + " "):
        assert repo.head(other) is None
        assert repo.read_run(other, run.id) is None
    if isinstance(store, SqlStore):
        with store.transaction() as cur:
            cur.execute(
                f"SELECT SourceKey,Code FROM {store.resolve('focus.ObservationQuarantine')} WHERE ObservationRunId=%s",
                (run.id,),
            )
            assert cur.fetchall() == [(q.source_key, q.code)]
            cur.execute(
                f"SELECT COUNT_BIG(*),SUM(CONVERT(int,Required)) FROM {store.resolve('focus.ObservationFeedReceipt')} WHERE ObservationRunId=%s",
                (run.id,),
            )
            assert cur.fetchone() == (8, 5)
            cur.execute(
                f"SELECT Usable,Status FROM {store.resolve('focus.vObservationCoverage')} WHERE ScopeKey=%s AND Feed=%s",
                (SCOPE, failed.feed),
            )
            assert cur.fetchone() == (False, "FAILED")


def test_append_events_preserves_first_knowledge_and_corrections(store):
    scope = SCOPE + ";EVENTS"
    repo = Observations(store)
    key = "lifecycle_events:K01#1"
    job = JobKey("contract", "OBS", 831, "clé", None, None, None, None)
    event = LifecycleEvent(
        digest_id("EVT", (scope, key)),
        "lifecycle_events",
        "SOURCE",
        "COMPLETED",
        PhaseKey(job, "WORK", 0),
        PersonKey("mécanicien", "fixture-demo"),
        NOW,
        NOW,
        NOW,
        NOW,
        1,
        "1",
        True,
        None,
        (),
    )
    next_key = "lifecycle_events:K01#2"
    correction = replace(
        event,
        id=digest_id("EVT", (scope, next_key)),
        source_revision="2",
        kind="VOIDED",
        supersedes=event.id,
        observed_at=LATER,
        ingested_at=LATER,
    )
    missing = replace(correction, supersedes=digest_id("EVT", (scope, "missing")))
    with pytest.raises(SqlError, match="SUPERSEDED_EVENT_NOT_FOUND"):
        repo.append_events(scope, {key: event, next_key: missing})
    assert repo.lifecycle_events(scope, LATER) == ()
    assert repo.append_events(scope, {next_key: correction, key: event}) == (2, 2, 0, ())
    assert repo.lifecycle_events(scope, NOW) == (event,)
    assert repo.lifecycle_events(scope, LATER, after=NOW) == (correction,)
    assert repo.append_events(scope, {key: replace(event, ingested_at=LATER)}) == (1, 0, 1, ())
    assert repo.append_events(scope, {next_key: correction}) == (1, 0, 1, ())
    changed = repo.append_events(scope, {key: replace(event, verified=False)})
    assert changed[:3] == (1, 0, 0)
    ((conflict, prior, offered),) = changed.conflicts
    assert conflict == key and prior != offered
    assert repo.lifecycle_events(scope, LATER) == (event, correction)
    for other in (SCOPE, scope.lower(), scope + " "):
        assert repo.lifecycle_events(other, LATER) == ()
        wrong_scope_parent = replace(correction, id=digest_id("EVT", (other, next_key)))
        with pytest.raises(SqlError, match="SUPERSEDED_EVENT_NOT_FOUND"):
            repo.append_events(other, {next_key: wrong_scope_parent})
    assert repo.head(scope) is None
    with pytest.raises(SqlError, match="EVENT_ID_MISMATCH"):
        repo.append_events("another-scope", {key: event})
