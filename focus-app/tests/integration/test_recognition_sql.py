"""A62, A127. Exercise the same scoped operations over fixture and disposable SQL."""

import os
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

import pytest

from focus.codec import canonical_bytes
from focus.contracts.evaluation import BadgeAward, RecognitionEvent, badge_base_key
from focus.data.recognition_store import RecognitionStore
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.orchestration import Pipeline
from focus.performance import history
from focus.pipeline_source import create_request
from tests.integration.test_evaluation_sql import _proposal
from tests.integration.test_pipeline_flow import progress, setup, worker
from tests.integration.test_pipeline_sql import _replica_roles
from tests.sql.test_pipeline_grants import principals  # noqa:F401


def test_scoped_recognition_store(tmp_path):
    ctx = setup(tmp_path, "recognition-proof")
    progress(ctx, "source", "app", "stager", "signer")
    svc = worker(ctx, "evaluator").services
    _exercise(svc, svc.repositories.plans.store)


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_recognition_sql_dedupe_and_append_only(_disposable, principals, tmp_path):  # noqa:F811
    _, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "recognition-proof", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for role in ("source", "app", "stager", "signer"):
        result = Pipeline(roles[role], request).run_role()
        assert result["status"] == "ok", result
    event, badge = _exercise(roles["evaluator"], principals["reader"])
    ev = _disposable.resolve("focus.RecognitionEvent")
    bd = _disposable.resolve("focus.BadgeAward")
    # Target the leaf rows. Deleting their parents first trips the self-FK
    # (547) before the AFTER DELETE trigger can report its own error.
    reversal = digest_id("REC", (event.scope_key, "correction:" + event.dedupe_key))
    revocation = digest_id("BDG", (badge.scope_key, badge.dedupe_key.removesuffix("#r1") + "#r2"))
    for table, key, identity, number in (
        (ev, "RecognitionEventId", reversal, 51852),
        (bd, "BadgeAwardId", revocation, 51853),
    ):
        for operation in (f"UPDATE {table} SET Revision=Revision", f"DELETE FROM {table}"):
            with pytest.raises(SqlError) as err, _disposable.transaction() as cur:
                cur.execute(f"{operation} WHERE {key}=%s", (identity,))
            assert err.value.number == number
    # Ignore the Python guards and exercise the actual dedupe and reversal indexes,
    # check constraint and least-privilege grants, all against this isolated scope.
    statement = f"""INSERT INTO {ev}
        (RecognitionEventId,ScopeKey,DedupeKey,BaseKey,EventType,Team,ValueDisplay,
         Revision,SupersedesRecognitionEventId,PolicyId,CreatedAtUtc,Payload)
        VALUES(%s,%s,%s,'trial',%s,%s,%s,1,%s,%s,SYSUTCDATETIME(),0x7B7D)"""
    for principal, key, kind, value, prior, expected in (
        ("evaluator", event.dedupe_key, "completion_credited", 1, None, 2627),
        ("evaluator", "second-reversal", "correction_applied", -1, event.recognition_event_id, 2601),
        ("evaluator", "negative", "completion_credited", -1, None, 547),
        ("reader", "denied", "completion_credited", 1, None, 229),
    ):
        with pytest.raises(SqlError) as err, principals[principal].transaction() as cur:
            cur.execute(
                statement,
                (
                    digest_id("REC", ("guard", event.scope_key, key)),
                    event.scope_key,
                    key,
                    kind,
                    event.team,
                    value,
                    prior,
                    event.policy_id,
                ),
            )
        assert err.value.number == expected
    with (
        pytest.raises(SqlError, match="SQL_PERMISSION_DENIED"),
        principals["gridiron"].transaction() as cur,
    ):
        cur.execute(f"SELECT TOP 1 Team FROM {ev}")
    with principals["reader"].transaction() as cur:
        for table, key, identity, row in (
            (ev, "RecognitionEventId", event.recognition_event_id, event),
            (bd, "BadgeAwardId", badge.badge_award_id, badge),
        ):
            cur.execute(f"SELECT Payload FROM {table} WHERE {key}=%s", (identity,))
            assert cur.fetchone() == (canonical_bytes(row),)


def _exercise(svc, reader):
    e, evidence, shift = _proposal(svc)
    assert history.append(svc, e, evidence).appended
    scope, team = e.scope_key, e.team
    store = svc.repositories.plans.store
    write = RecognitionStore(store, role="evaluator")
    read = RecognitionStore(reader, role="web")
    unit_id = shift.jobs[0].unit_id
    base = f"completion:{unit_id}"
    key = base + "#r1"
    event = RecognitionEvent(
        digest_id("REC", (scope, key)),
        scope,
        key,
        base,
        "completion_credited",
        team,
        e.goal_id,
        Fraction(761, 35),
        1,
        None,
        e.policy_id,
        e.knowledge_time_utc,
        (unit_id,),
        (e.evaluation_id,),
        {"production_day": shift.production_day.isoformat()},
    )
    label = badge_base_key("SteadyShift", team, e.shift_id)
    badge = BadgeAward(
        digest_id("BDG", (scope, label + "#r1")),
        scope,
        label + "#r1",
        "SteadyShift",
        team,
        e.shift_id,
        1,
        False,
        None,
        e.knowledge_time_utc,
        (e.evaluation_id,),
        (event.recognition_event_id,),
    )
    assert read.snapshot(scope).version == (0, 0)
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        read.append(scope, (event,))
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        RecognitionStore(store, role="gridiron").events(scope)
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        write.append(scope + " ", (event,))
    with pytest.raises(SqlError, match="AWARD_EVIDENCE_MISSING"):
        write.append(
            scope, (event,), (replace(badge, earning_event_ids=(digest_id("REC", "missing"),)),)
        )
    assert not read.events(scope)
    alias = f"completion:alternate:{unit_id}"
    with pytest.raises(SqlError, match="REVISION_CONTENT_CONFLICT"):
        write.append(
            scope,
            (
                replace(
                    event,
                    base_key=alias,
                    dedupe_key=alias + "#r1",
                    recognition_event_id=digest_id("REC", (scope, alias + "#r1")),
                ),
            ),
        )
    with pytest.raises(SqlError, match="AWARD_EVIDENCE_MISSING"):
        write.append(scope, (replace(event, evidence_refs=(digest_id("EVT", "no-evaluation"),)),))
    with pytest.raises(SqlError, match="AWARD_EVIDENCE_MISSING"):
        write.append(
            scope,
            (
                replace(
                    event,
                    event_type="badge_earned",
                    value=Fraction(),
                    base_key=label,
                    dedupe_key=label + "#r1",
                    recognition_event_id=digest_id("REC", (scope, label + "#r1")),
                ),
            ),
        )
    with pytest.raises(SqlError, match="HEAD_MOVED"):
        write.append(scope, (event,), (badge,), expected_heads={})
    assert write.append(
        scope,
        (event, event),
        (badge,),
        expected_version=(0, 0),
        expected_heads={e.series_key: e.evaluation_id},
    ) == (1, 1)
    assert write.append(scope, (event,), (badge,), expected_version=(0, 0)) == (0, 0)
    with pytest.raises(SqlError, match="REVISION_CONTENT_CONFLICT"):
        write.append(scope, (replace(event, value=event.value + 1),))
    assert read.snapshot(scope, teams=(team,)) == ((event,), (badge,), {team: event.value})
    assert read.snapshot(scope, teams=(team.lower(),)) == ((), (), {})
    assert read.snapshot(scope, teams=()) == ((), (), {})
    assert read.snapshot(scope + " ") == ((), (), {})
    assert read.xp(scope) == {team: Fraction(761, 35)}
    key = "correction:" + event.dedupe_key
    correction = replace(
        event,
        recognition_event_id=digest_id("REC", (scope, key)),
        base_key=key,
        dedupe_key=key,
        value=-event.value,
        event_type="correction_applied",
        supersedes=event.recognition_event_id,
        created_at_utc=event.created_at_utc + timedelta(seconds=1),
    )
    revoke = replace(
        badge,
        badge_award_id=digest_id("BDG", (scope, label + "#r2")),
        dedupe_key=label + "#r2",
        supersedes=badge.badge_award_id,
        revoked=True,
        revision=2,
        awarded_at_utc=correction.created_at_utc,
    )
    with pytest.raises(SqlError, match="HEAD_MOVED"):
        write.append(scope, (correction,), (revoke,), expected_version=(0, 0))
    with pytest.raises(SqlError, match="INVALID_RECOGNITION_REVERSAL"):
        write.append(scope, (replace(correction, value=Fraction(-1)),), (revoke,))
    assert read.snapshot(scope).version == (1, 1)
    assert write.append(scope, (correction,), (revoke,), expected_version=(1, 1)) == (1, 1)
    assert write.append(scope, (correction,), (revoke,)) == (0, 0)
    assert read.events(scope) == (event, correction)
    assert read.badges(scope) == (badge, revoke)
    assert read.xp(scope) == {team: Fraction()}
    return event, badge


def test_long_firebreak_key_keeps_correction_room_without_truncation():
    period = digest_id("PHS", "release") + ":" + digest_id("SNP", "graph")
    assert len(period) <= 160
    teams = ("A" * 79 + "1", "A" * 79 + "2")
    bases = {badge_base_key("Firebreak", t, period) for t in teams}
    assert len(bases) == 2
    assert all(len(f"correction:{base}#r2147483647") <= 240 for base in bases)
