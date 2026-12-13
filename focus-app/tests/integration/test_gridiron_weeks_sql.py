"""A93/A107 lifecycle and crash recovery under the restricted weekly SQL principal.

bash evidence/24/seed.sh -- python -m pytest -q tests/integration/test_gridiron_weeks_sql.py
"""

import os
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from importlib import import_module
from uuid import uuid4

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.gridiron_inputs import FixtureInputs
from focus.data.gridiron_results import SqlResults
from focus.data.gridiron_setup import GridironIdempotencyConflict, GridironVersionConflict, save_setup
from focus.data.gridiron_weeks import SqlWeeks
from focus.data.runtime_store import PipelineRequest, Pipelines, RuntimeRepositories, StepDefinition
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.gridiron import league
from focus.gridiron.contracts import Phase
from focus.gridiron.evidence import EvidenceReader, collect_week_evidence, franchise_meta
from focus.gridiron.game_contracts import FixtureSpec
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import algorithm_version, rate_week
from focus.gridiron.serializers import decode_rating, rating_payload
from focus.runtime import build_services
from tools.build_gridiron_demo import FIXTURE
from tools.gridiron_seed import disposable_settings

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(
        os.getenv("FOCUS_CONTRACT_SQL") != "1" or os.getenv("FOCUS_GRIDIRON_SEED_STAGE") != "corrected",
        reason="Requires an isolated SQL Server 2022 replica with the corrected demo history",
    ),
]
_KEY = b"TEST-GRIDIRON-IDENTITY"
_ACTOR = content_sha256("synthetic-week")
_REQUEST = "test-season"


@pytest.fixture(scope="module")
def initialized():
    admin = SqlStore(SqlConnectionFactory(disposable_settings()))
    with import_module("evidence.24.store")._roles(admin) as (worker, _):
        cfg = replace(admin.factory.settings, role="gridiron", gridiron_enabled=True)
        services = build_services(cfg, repositories=RuntimeRepositories(worker))
        policy = GridironPolicy.from_policy(services.policies.gridiron)
        spec = strict_loads((FIXTURE / "demo_league.json").read_bytes())
        spec["league_code"] = "SQL-" + uuid4().hex
        source = FixtureInputs.from_directory(cfg.scope_key, FIXTURE / "demo_history", corrected=True)
        setup = league.build_setup(spec, cfg, policy, identity_key=_KEY, authorities=source)
        assert save_setup(services, setup) == "created"
        repo = SqlWeeks(
            cfg.scope_key,
            worker,
            fixture_type=FixtureSpec,
            standing_type=league.StandingRow,
            award_type=league.Award,
            phase_type=Phase,
            standing_check=league.validate_standings,
            award_check=league.validate_awards,
            actor=_ACTOR,
            request_id=_REQUEST,
        )
        reader = EvidenceReader(
            source,
            cfg,
            services.policies.grading,
            setup.franchises,
            setup.players,
            setup.enrollments,
            setup.roster,
        )
        yield repo, setup, reader, policy


def test_week_state_machine_sql(initialized):
    repo, setup, reader, policy = initialized
    week = setup.weeks[0]
    sid = week.season_id
    now = week.cutoff_utc + timedelta(microseconds=123456)
    foreign = SqlWeeks(repo.scope.lower(), repo.store)
    with pytest.raises(SqlError, match="GRIDIRON_WEEK_UNKNOWN"):
        foreign.week(week.id)
    with pytest.raises(SqlError, match="GRIDIRON_SEASON_UNKNOWN"):
        foreign.awards(sid)
    assert tuple(w.id for w in repo.weeks(sid)) == tuple(w.id for w in setup.weeks)
    assert repo.closed_week_numbers_after(sid, 0) == ()
    assert not repo.season_closed(sid)
    with pytest.raises(SqlError, match="GRIDIRON_SEASON_INCOMPLETE"):
        repo.close_season(sid, now)
    assert repo.week(week.id).version == 1

    def advance(version, state, rating=None, at=now):
        return repo.advance_week(week.id, version, state, rating, _ACTOR, _REQUEST, at)

    with pytest.raises(SqlError, match="52021"):
        advance(1, "CLOSED")
    with pytest.raises(SqlError, match="52022"):
        advance(1, "OPEN", at=week.start_utc - timedelta(microseconds=1))
    with pytest.raises(GridironVersionConflict, match="52020"):
        advance(True, "OPEN")
    assert advance(1, "OPEN") == 2
    with pytest.raises(GridironVersionConflict, match="52020"):
        advance(1, "OPEN")
    with pytest.raises(SqlError, match="52023"):
        advance(2, "RATING_FROZEN", at=week.cutoff_utc - timedelta(microseconds=1))
    with pytest.raises(SqlError, match="52024"):
        advance(2, "RATING_FROZEN")
    assert repo.weeks(sid, ("OPEN",)) == (repo.week(week.id),)
    assert repo.week(week.id).current_rating_run_id is None
    assert repo.standings(sid, week.number) == repo.awards(sid) == ()

    evidence = collect_week_evidence(
        reader, setup.league, setup.season, week, policy, identity_key=_KEY
    )
    run = rate_week(evidence, {}, policy)
    assert run.outcome == "FROZEN"
    ratings = SqlResults(repo.scope, repo.store, encode=rating_payload, decode=decode_rating)
    assert ratings.write_rating_run(
        repo.scope,
        run,
        policy_id=setup.season.policy_id,
        cutoff_utc=week.cutoff_utc,
        franchise_meta=franchise_meta(evidence),
        now=now,
        algorithm_version=algorithm_version(policy),
        expected_version=2,
    )
    assert advance(2, "RATING_FROZEN", run.id) == 3
    frozen = repo.week(week.id)
    assert frozen.current_rating_run_id == run.id and frozen.revision == 1
    with pytest.raises(GridironVersionConflict, match="52047"):
        repo.revise_week_ratings(week.id, 2, run.id, "LATE_CORRECTION", _ACTOR, _REQUEST, now)
    with pytest.raises(SqlError, match="52028"):
        repo.revise_week_ratings(week.id, 3, run.id, "LATE_CORRECTION", _ACTOR, _REQUEST, now)
    # The procedure itself checks only existing fixtures. This first refusal
    # verifies the repository's count check rolls back both head and audit.
    with pytest.raises(SqlError, match="52025"):
        advance(3, "SIMULATED")
    assert repo.week(week.id) == frozen
    fixtures = tuple(league.create_fixtures(setup, week))

    def wrong_readback(*fields):
        return replace(FixtureSpec(*fields), slot=99)

    broken = SqlWeeks(repo.scope, repo.store, fixture_type=wrong_readback)
    with pytest.raises(SqlError, match="GRIDIRON_FIXTURE_READBACK_FAILED"):
        broken.write_fixtures(week.id, fixtures, now=now)
    assert repo.fixtures(week.id) == ()
    assert repo.write_fixtures(week.id, fixtures, now=now)
    assert not repo.write_fixtures(week.id, reversed(fixtures), now=now + timedelta(minutes=1))
    first, *others = fixtures
    swapped = replace(
        first, home_franchise_id=first.away_franchise_id, away_franchise_id=first.home_franchise_id
    )
    with pytest.raises(GridironIdempotencyConflict):
        repo.write_fixtures(week.id, [swapped, *others], now=now)
    assert repo.fixtures(week.id) == fixtures
    # Now the procedure rejects missing results directly.
    with pytest.raises(SqlError, match="52025"):
        advance(3, "SIMULATED")
    assert repo.week(week.id) == frozen
    with repo.store.transaction() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM gridiron.Audit WHERE EventKind='WEEK_ADVANCED' AND EntityId=%s",
            (week.id,),
        )
        assert cur.fetchone() == (2,)


def test_week_lease_recovery_sql(initialized):
    repo, setup, *_ = initialized
    week = setup.weeks[1]
    start = week.cutoff_utc + timedelta(microseconds=623456)
    key = "command|2026-W01"
    assert repo.week_run(week.id, key) is None

    def claim(at, owner):
        return repo.claim_week_run(week.id, key, "COMMAND", owner, 60, now=at, max_attempts=3)

    old = claim(start, "first")
    with pytest.raises(SqlError, match="GRIDIRON_WEEK_BUSY"):
        claim(start, "recovery")
    expiry = start + timedelta(seconds=60)
    recovered = claim(expiry, "recovery")
    assert recovered.id == old.id and recovered.attempts == recovered.version == 2
    with pytest.raises(SqlError, match="GRIDIRON_WEEK_LEASE_LOST"):
        repo.finish_week_run(old, "completed", {}, now=expiry)
    assert repo.week_run(week.id, key) == recovered
    retry = repo.finish_week_run(
        recovered, "failed", {"ok": False}, error_code="UNAVAILABLE", now=expiry
    )
    assert retry.version == 3 and retry.error_code == "UNAVAILABLE"
    last = claim(expiry, "final")
    assert last.receipt is None and last.error_code is None and last.attempts == 3
    receipt = {"code": "EVALUATE_PENDING", "counts": {"games": 0}, "at": "2026-01-04T00:00:00Z"}
    stored = repo.finish_week_run(last, "not_due", receipt, now=expiry)
    assert stored.status == "not_due" and stored.receipt == receipt and stored.owner is None
    assert claim(expiry + timedelta(days=3), "ignored") == stored
    assert repo.week_run(week.id, key) == stored
    assert repo.week(week.id).state == "UPCOMING"


def test_week_outbox_same_completion_transaction_sql(initialized):
    """Exercise receipt projection independently from game generation in an isolated scope."""
    repo, setup, *_ = initialized
    admin = Pipelines(SqlStore(repo.store.factory))
    worker = Pipelines(repo.store)
    step = StepDefinition("gridiron_week", 1, "gridiron")
    scope = "SITE=" + uuid4().hex
    now = setup.weeks[0].cutoff_utc
    a, b, c = (w.id for w in setup.weeks[:3])
    one = {"week_id": a, "revision": 1, "status": "completed", "duration_ms": 37}
    deferred = {"status": "not_due", "week_id": c}
    receipts = (
        [one, dict(one, week_id=b), deferred],
        [dict(one, duration_ms=700), dict(one, revision=2)],
        [deferred],
    )
    with repo.store.transaction() as cur:
        cur.execute("SELECT HAS_PERMS_BY_NAME('focus.Outbox','OBJECT','INSERT')")
        assert cur.fetchone()[0] != 1
    for i, weeks in enumerate(receipts):
        request = PipelineRequest(
            scope,
            f"event-{i}",
            now.date(),
            1,
            now + timedelta(minutes=20),
            now,
            "AUTO",
            20,
            b"{}",
            "test",
        )
        admin.ensure(request, (step,))
        lease = worker.claim(
            scope,
            request.pipeline_id,
            step,
            role="gridiron",
            owner="trial",
            expected_version=1,
            lease_seconds=90,
            max_attempts=2,
        )
        if i == 0:
            invalid = canonical_bytes({"weeks": [one, dict(one, revision=False)]})
            with pytest.raises(SqlError, match="DOMAIN_EVENT_NOT_ALLOWED"):
                worker.complete(lease, sha256(invalid).hexdigest(), invalid, 1)
            assert admin.outbox(scope) == ()
            assert admin.steps(scope, request.pipeline_id)[0].status == "running"
        body = canonical_bytes({"weeks": weeks})
        for _ in range(2):
            worker.complete(lease, sha256(body).hexdigest(), body, 1)
        pipeline_events = worker.outbox_for(scope, request.pipeline_id)
        assert len(pipeline_events) == 1 and pipeline_events[0].topic == "step.completed"
    events = admin.outbox(scope)
    assert len(events) == 6
    assert {e.key: strict_loads(e.payload) for e in events if e.topic == "gridiron.week.closed"} == {
        f"gridiron.week.closed:{wid}:{rev}": {"week_id": wid, "revision": rev}
        for wid, rev in ((a, 1), (b, 1), (a, 2))
    }
