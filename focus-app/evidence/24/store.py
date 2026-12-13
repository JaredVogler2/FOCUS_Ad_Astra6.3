"""Run on the fixed, disposable SQL Server 2022 fixture only.

    bash evidence/24/seed.sh -- python -m evidence.24.store

The rating input is the corrected fixture. This is a weekly write, lifecycle
and retention rehearsal. Separate tests compare the view inputs with SQL.
"""

import json
import os
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

from focus.codec import content_sha256, strict_loads
from focus.data.gridiron_inputs import FixtureInputs
from focus.data.gridiron_results import SqlResults
from focus.data.gridiron_setup import save_setup, verify_setup
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.gridiron.evidence import EvidenceReader, collect_week_evidence, franchise_meta
from focus.gridiron.league import build_setup
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import algorithm_version, rate_week
from focus.gridiron.serializers import decode_rating, rating_payload
from focus.runtime import build_services
from tests.sql.test_pipeline_grants import _Principal
from tools.build_gridiron_demo import FIXTURE
from tools.gridiron_seed import disposable_settings

_KEY = b"TEST-GRIDIRON-IDENTITY"
_ACTOR = content_sha256("synthetic-stage-24")


@contextmanager
def _roles(admin):
    users = {name: "test24_" + uuid4().hex for name in ("focus_gridiron_worker", "focus_retention")}
    with admin.transaction() as cur:
        cur.execute(
            "SELECT DB_NAME(), USER_NAME(), ORIGINAL_LOGIN(), CONVERT(int,SERVERPROPERTY('ProductMajorVersion'))"
        )
        if cur.fetchone() != ("FOCUS_VERIFY", "dbo", "sa", 16) or os.getenv(
            "FOCUS_GRIDIRON_SEED_STAGE"
        ) not in ("corrected", "empty"):
            raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
        for role, user in users.items():
            cur.execute(f"CREATE USER [{user}] WITHOUT LOGIN; ALTER ROLE [{role}] ADD MEMBER [{user}]")
    try:
        yield tuple(_Principal(admin, name) for name in users.values())
    finally:
        with admin.transaction() as cur:
            for name in users.values():
                cur.execute(f"DROP USER [{name}]")


@contextmanager
def _refused(error):
    try:
        yield
    except SqlError as exc:
        if error in (exc.code, exc.number):
            return
        raise
    raise AssertionError("Missing expected refusal")


def _check_grants(worker):
    with worker.transaction() as cur:
        cur.execute("""
            SELECT IS_ROLEMEMBER('focus_gridiron_worker'),IS_MEMBER('db_owner'),
            HAS_PERMS_BY_NAME('focus.TeamShiftPerformance','OBJECT','SELECT'),
            HAS_PERMS_BY_NAME('gridiron.Week','OBJECT','UPDATE'),
            HAS_PERMS_BY_NAME('gridiron.PlayerRating','OBJECT','DELETE'),
            HAS_PERMS_BY_NAME('gridiron.usp_ErasePlayerEvidence','OBJECT','EXECUTE')
        """)
        role, owner, *prohibited = cur.fetchone()
        assert role == 1 and not owner and not any(prohibited)


def _aggregate(worker, run_id):
    with worker.transaction() as cur:
        result = {}
        for table in (
            "FranchiseRating",
            "FranchiseAttribute",
            "PlayerRating",
            "PlayerAttribute",
            "PlayerPositionFit",
        ):
            cur.execute(
                f"SELECT COUNT(*) FROM {worker.resolve('gridiron.' + table)} WHERE RatingRunId=%s",
                (run_id,),
            )
            result[table] = cur.fetchone()[0]
        cur.execute(
            "SELECT SubjectKind,COUNT(*) FROM gridiron.MeasureReceipt WHERE RatingRunId=%s GROUP BY SubjectKind",
            (run_id,),
        )
        totals = dict(cur.fetchall())
        for kind in ("PLAYER", "FRANCHISE"):
            result[kind + "_measures"] = totals.get(kind, 0)
        cur.execute(
            "SELECT Payload FROM gridiron.FranchiseRating WHERE RatingRunId=%s ORDER BY FranchiseId",
            (run_id,),
        )
        teams = tuple(row[0] for row in cur.fetchall())
        cur.execute(
            "SELECT ExactPayload FROM gridiron.MeasureReceipt WHERE RatingRunId=%s AND SubjectKind='FRANCHISE' ORDER BY SubjectId,MeasureCode",
            (run_id,),
        )
        receipts = tuple(row[0] for row in cur.fetchall())
        assert all(b"GPL-" not in raw for raw in (*teams, *receipts))
        result["team_payloads_sha"] = content_sha256(
            [sha256(r).hexdigest() for r in (*teams, *receipts)]
        )
        return result


def _retention(admin, worker, retention, services, run, cutoff):
    before = _aggregate(worker, run.id)
    keep_days = GridironPolicy.from_policy(services.policies.gridiron).retention_player_evidence_days
    with _refused("SQL_PERMISSION_DENIED"), worker.transaction() as cur:
        cur.execute("DELETE FROM gridiron.PlayerRating WHERE RatingRunId=%s", (run.id,))
    # DELETE on a selected parent with child rows would hit the FK first.
    # A zero-match statement exercises the immutable-table trigger under dbo.
    with _refused(52062), admin.transaction() as cur:
        cur.execute("DELETE FROM gridiron.PlayerRating WHERE 1=0")
    pid = next(p.player_id for p in run.players if p.status == "READY")
    with retention.transaction() as cur:
        cur.execute(
            """
            DECLARE @n int;
            EXEC gridiron.usp_ErasePlayerEvidence %s,%s,%s,%s,@n OUTPUT;
            SELECT @n;
        """,
            (pid, cutoff.replace(tzinfo=None).isoformat(), _ACTOR, "erase-stage24"),
        )
        erased = cur.fetchone()[0]
    assert erased == 1 + 8 + 3 + 10
    after = _aggregate(worker, run.id)
    assert after["PlayerRating"] == before["PlayerRating"] - 1
    assert after["team_payloads_sha"] == before["team_payloads_sha"]

    def purge(apply):
        with retention.transaction() as cur:
            cur.execute(
                """
                DECLARE @n int;
                EXEC gridiron.usp_PurgePlayerEvidence %s,%s,%s,%s,'synthetic-rehearsal',%s,%s,@n OUTPUT,%s,'FIXTURE',%s;
            """,
                (
                    "S24-purge-" + str(apply),
                    services.policies.planning.policy_id,
                    keep_days,
                    apply,
                    (cutoff + timedelta(days=keep_days + 1)).replace(tzinfo=None).isoformat(),
                    _ACTOR,
                    services.settings.scope_key,
                    "GPO-" + services.policies.gridiron.content_sha,
                ),
            )
            return cur.fetchone()[5:7]

    remaining = sum(
        after[k] for k in ("PlayerRating", "PlayerAttribute", "PlayerPositionFit", "PLAYER_measures")
    )
    assert purge(0) == (remaining, 0) and _aggregate(worker, run.id) == after
    assert purge(1) == purge(1) == (remaining, remaining)
    final = _aggregate(worker, run.id)
    assert all(final[k] == (v if k.startswith(("F", "team_")) else 0) for k, v in before.items())
    return {
        "before": before,
        "erased": erased,
        "purged": remaining,
        "after": final,
        "retention_replay": True,
        "worker_direct_delete": "denied",
        "zero_match_delete_trigger": 52062,
    }


def _ratings(admin, worker, retention):
    _check_grants(worker)
    cfg = replace(admin.factory.settings, role="gridiron", gridiron_enabled=True)
    services = build_services(cfg, repositories=RuntimeRepositories(worker))
    policy = GridironPolicy.from_policy(services.policies.gridiron)
    scope = cfg.scope_key
    source = FixtureInputs.from_directory(scope, FIXTURE / "demo_history", corrected=True)
    setup = build_setup(
        strict_loads((FIXTURE / "demo_league.json").read_bytes()),
        cfg,
        policy,
        identity_key=_KEY,
        authorities=source,
    )
    assert save_setup(services, setup) == "created" and save_setup(services, setup) == "unchanged"
    reader = EvidenceReader(
        source,
        cfg,
        services.policies.grading,
        setup.franchises,
        setup.players,
        setup.enrollments,
        setup.roster,
    )
    repo = SqlResults(scope, worker, encode=rating_payload, decode=decode_rating)
    week = setup.weeks[0]
    now = week.cutoff_utc + timedelta(microseconds=123456)
    params = {"now": now, "actor_subject_hash": _ACTOR, "request_id": "open-stage24"}
    with _refused("SCOPE_MISMATCH"):
        repo.open_week(scope.lower(), week.id, **params)
    with _refused(52020):
        repo.open_week(scope, week.id, expected_version=2, **params)
    assert repo.open_week(scope, week.id, **params) == repo.open_week(scope, week.id, **params) == 2
    verify_setup(services, setup)
    evidence = collect_week_evidence(
        reader, setup.league, setup.season, week, policy, identity_key=_KEY
    )
    run = rate_week(evidence, {}, policy)
    assert run.outcome == "FROZEN" and len(run.franchises) == 6 and run.players
    options = {
        "policy_id": setup.season.policy_id,
        "cutoff_utc": week.cutoff_utc,
        "franchise_meta": franchise_meta(evidence),
        "now": now,
        "algorithm_version": algorithm_version(policy),
        "expected_version": 2,
    }
    with _refused(52020):
        repo.write_rating_run(scope, run, **(options | {"expected_version": 1}))

    def broken_decode(_):
        raise ValueError("synthetic readback fault")

    broken = SqlResults(scope, worker, encode=rating_payload, decode=broken_decode)
    with _refused("GRIDIRON_RATING_READBACK_FAILED"):
        broken.write_rating_run(scope, run, **options)
    assert repo.rating_run(scope, week.id, 1) is None
    assert repo.write_rating_run(scope, run, **options)
    assert not repo.write_rating_run(scope, run, **(options | {"now": now + timedelta(hours=1)}))
    with _refused(52010):
        repo.write_rating_run(scope, run, **(options | {"algorithm_version": "different"}))
    stored = repo.rating_run(scope, week.id, 1)
    assert rating_payload(stored) == rating_payload(run)
    retained = repo.franchise_result(scope, week.id, 1)
    assert retained.franchises == run.franchises and retained.proofs == run.proofs
    assert len(retained.measures) == 5 * len(run.franchises)
    report = {
        "fixture": "corrected",
        "reader": "fixture files",
        "writer": "focus_gridiron_worker",
        "iso_week": week.iso_week,
        "inputs_sha": run.inputs_sha,
        "outputs_sha": content_sha256(stored),
        "replayed": True,
        "readback_rollback": True,
        "stale_open_and_write": 52020,
        "conflicting_replay": 52010,
        "feeds": len(run.feeds),
        "week_open": True,
        "promoted_to_head": False,
    }
    second = setup.weeks[1]
    repo.open_week(
        scope, second.id, now=second.cutoff_utc, actor_subject_hash=_ACTOR, request_id="open-second"
    )
    invalid = replace(
        evidence,
        week=second,
        feeds=(),
        inputs_sha=content_sha256(()),
        structural_reason="FEED_UNREADABLE",
    )
    rejected = rate_week(invalid, {}, policy)
    assert rejected.outcome == "REJECTED"
    assert repo.write_rating_run(
        scope,
        rejected,
        **(options | {"cutoff_utc": second.cutoff_utc, "now": second.cutoff_utc, "franchise_meta": {}}),
    )
    assert repo.rating_run(scope, second.id, 1) == rejected
    assert not _aggregate(worker, rejected.id)["FranchiseRating"]
    report["rejected_franchise_rows"] = 0
    report["retention"] = _retention(admin, worker, retention, services, run, now)
    assert retained == repo.franchise_result(scope, week.id, 1)
    report["verified_franchises_after_erasure"] = len(retained.franchises)
    with _refused("GRIDIRON_RATING_READBACK_FAILED"):
        repo.write_rating_run(scope, run, **options)
    report["replay_after_erasure"] = "refused"
    return report


def main():
    if not __debug__:
        raise RuntimeError("Verification requires Python assertions")
    admin = SqlStore(SqlConnectionFactory(disposable_settings()))
    with _roles(admin) as (worker, retention):
        output = _ratings(admin, worker, retention)
    print("S24STORE", json.dumps(output, sort_keys=True))


if __name__ == "__main__":
    main()
