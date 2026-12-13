"""Stage 25. Exact rating projection, atomic replay and immediate synthetic erasure."""

import os
from dataclasses import replace
from datetime import timedelta
from importlib import import_module
from pathlib import Path
from uuid import uuid4

import pytest

from focus.clock import FixedClock
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.gridiron_fixture import FixtureWeeks
from focus.data.gridiron_inputs import FixtureInputs
from focus.data.gridiron_results import FixtureResults, SqlResults
from focus.data.gridiron_setup import save_setup
from focus.data.retention_store import erase_player_evidence
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.gridiron.evidence import EvidenceReader, collect_week_evidence, franchise_meta
from focus.gridiron.league import build_setup
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import algorithm_version, rate_week
from focus.gridiron.serializers import decode_rating, rating_payload
from focus.retention import run as purge
from focus.runtime import build_services
from tests.sql.test_pipeline_grants import principals  # noqa: F401
from tools.gridiron_seed import disposable_settings

_ROOT = Path(__file__).resolve().parents[2] / "fixtures/gridiron"
_KEY = b"TEST-GRIDIRON-IDENTITY"
_ACTOR = "a" * 64


def _inputs(tmp_path, store=None):
    cfg = load_settings({"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    services = build_services(cfg, repositories=RuntimeRepositories(store) if store else None)
    scope = cfg.scope_key
    policy = GridironPolicy.from_policy(services.policies.gridiron)
    source = FixtureInputs.from_directory(scope, _ROOT / "demo_history", corrected=True)
    spec = strict_loads((_ROOT / "demo_league.json").read_bytes())
    if store:
        spec["league_code"] = "ERASE-" + uuid4().hex
    setup = build_setup(spec, cfg, policy, identity_key=_KEY, authorities=source)
    assert save_setup(services, setup) == "created"
    reader = EvidenceReader(
        source,
        cfg,
        services.policies.grading,
        setup.franchises,
        setup.players,
        setup.enrollments,
        setup.roster,
    )
    week = setup.weeks[0]
    now = week.cutoff_utc + timedelta(microseconds=123456)
    evidence = collect_week_evidence(
        reader, setup.league, setup.season, week, policy, identity_key=_KEY
    )
    run = rate_week(evidence, {}, policy)
    options = {
        "policy_id": setup.season.policy_id,
        "cutoff_utc": week.cutoff_utc,
        "now": now,
        "franchise_meta": franchise_meta(evidence),
        "algorithm_version": algorithm_version(policy),
        "expected_version": 2,
    }
    return services, setup, run, options


def _erase(services, repo, setup, run, now):
    scope = services.settings.scope_key
    retained = repo.franchise_result(scope, run.week_id, 1)
    assert retained.inputs_sha == run.inputs_sha
    assert retained.franchises == run.franchises and len(retained.measures) == len(run.franchises) * 5
    player = next(p.player_id for p in run.players if p.status == "READY")
    avatar = next(p.id for p in setup.players if p.kind == "AVATAR")
    with pytest.raises(SqlError, match="52044"):
        erase_player_evidence(services, "GPL-" + "0" * 64, "unknown", now=now)
    with pytest.raises(SqlError, match="52045"):
        erase_player_evidence(services, avatar, "avatar", now=now)
    with pytest.raises(SqlError, match="INVALID_RETENTION_REQUEST"):
        erase_player_evidence(services, player, "x" * 81, now=now)
    assert repo.rating_run(scope, run.week_id, 1) == run
    assert erase_player_evidence(services, player, "erase-1", now=now) == 22
    with pytest.raises(SqlError, match="GRIDIRON_ERASE_REQUEST_CONFLICT"):
        erase_player_evidence(services, player, "erase-1", now=now)
    assert erase_player_evidence(services, player, "erase-2", now=now) == 0
    assert repo.franchise_result(scope, run.week_id, 1) == retained
    with pytest.raises(SqlError, match="GRIDIRON_RATING_READBACK_FAILED"):
        repo.rating_run(scope, run.week_id, 1)
    return player, retained


def test_fixture_exact_retry_rollback_and_erasure(tmp_path):
    services, setup, run, options = _inputs(tmp_path)
    scope = services.settings.scope_key
    store = services.repositories.plans.store
    repo = FixtureResults(scope, store, encode=rating_payload, decode=decode_rating)
    weeks = FixtureWeeks(scope, store)
    now = options["now"]
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        repo.rating_run(scope.lower(), run.week_id, 1)
    with pytest.raises(SqlError, match="GRIDIRON_ILLEGAL_TRANSITION"):
        repo.write_rating_run(scope, run, **(options | {"expected_version": 1}))
    assert weeks.advance_week(run.week_id, 1, "OPEN", None, _ACTOR, "open", now) == 2
    with pytest.raises(SqlError, match="52020"):
        repo.write_rating_run(scope, run, **(options | {"expected_version": 1}))

    def fail(_):
        raise ValueError("injected readback failure")

    broken = FixtureResults(scope, store, encode=rating_payload, decode=fail)
    with pytest.raises(SqlError, match="GRIDIRON_RATING_READBACK_FAILED"):
        broken.write_rating_run(scope, run, **options)
    assert repo.rating_run(scope, run.week_id, 1) is None
    assert repo.write_rating_run(scope, run, **options)
    assert weeks.advance_week(run.week_id, 2, "RATING_FROZEN", run.id, _ACTOR, "freeze", now) == 3
    assert not repo.write_rating_run(scope, run, **(options | {"now": now + timedelta(hours=1)}))
    with pytest.raises(SqlError, match="52010"):
        repo.write_rating_run(scope, run, **(options | {"algorithm_version": "changed"}))
    with pytest.raises(SqlError, match="RETENTION_ROLE_REQUIRED"):
        erase_player_evidence(services, run.players[0].player_id, "wrong-role", now=now)
    keeper = replace(services, settings=replace(services.settings, role="retention"))
    pid, retained = _erase(keeper, repo, setup, run, now)
    state = store.get("gridiron:" + scope)
    assert state["Player"][pid]["kind"] == "SYNTHETIC_PERSON"
    assert len(state["PlayerRating"]) == len(run.players) - 1
    assert all(
        run.id + ":" + pid not in state[t]
        for t in ("PlayerRating", "PlayerPositionFit", "PlayerAttribute", "MeasureReceipt")
    )
    assert {
        e["reason_code"] for e in state["Audit"].values() if e["event_kind"] == "EVIDENCE_ERASED"
    } == {"ROWS=22", "ROWS=0"}
    later = replace(keeper, clock=FixedClock(now + timedelta(days=401)))
    total = (
        len(run.players)
        + len(run.fits)
        + sum(len(p.attributes) for p in run.players)
        + len(run.measures)
        - len(retained.measures)
    )
    for apply in (False, True):
        receipt = purge(later, "GRIDIRON_PLAYER_EVIDENCE", apply, key="fixture-erase")
        assert receipt.eligible == total - 22 and receipt.deleted == (total - 22 if apply else 0)
        assert purge(later, "GRIDIRON_PLAYER_EVIDENCE", apply, key="fixture-erase") == receipt
    assert repo.franchise_result(scope, run.week_id, 1) == retained
    with store.transaction("gridiron:" + scope) as state:
        next(iter(state["FranchiseRating"].values()))["status"] = "ALTERED"
    with pytest.raises(SqlError, match="GRIDIRON_RATING_READBACK_FAILED"):
        repo.franchise_result(scope, run.week_id, 1)


@pytest.fixture
def result_stores(request):
    if os.getenv("FOCUS_GRIDIRON_SEED_STAGE") in ("empty", "corrected"):
        admin = SqlStore(SqlConnectionFactory(disposable_settings()))
        with import_module("evidence.24.store")._roles(admin) as (worker, keeper):
            yield admin, worker, keeper
    else:
        users = request.getfixturevalue("principals")
        yield request.getfixturevalue("_disposable"), users["gridiron"], users["retention"]


@pytest.mark.sqlserver
@pytest.mark.skipif(os.getenv("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required")
def test_sql_erasure_real_principals(tmp_path, result_stores):
    admin, worker, retention = result_stores
    services, setup, run, options = _inputs(tmp_path, worker)
    scope = services.settings.scope_key
    repo = SqlResults(scope, worker, encode=rating_payload, decode=decode_rating)
    now = options["now"]
    assert (
        repo.open_week(scope, run.week_id, now=now, actor_subject_hash=_ACTOR, request_id="open") == 2
    )
    assert repo.write_rating_run(scope, run, **options)
    keeper = replace(services, settings=replace(services.settings, role="retention"))
    with pytest.raises(SqlError, match="SQL_PERMISSION_DENIED"):
        erase_player_evidence(keeper, run.players[0].player_id, "denied", now=now)
    keeper = replace(keeper, repositories=RuntimeRepositories(retention))
    pid, _ = _erase(keeper, repo, setup, run, now)
    with admin.transaction() as cur:
        cur.execute(
            "SELECT ReasonCode FROM gridiron.Audit WHERE EntityId=%s AND EventKind='EVIDENCE_ERASED'",
            (pid,),
        )
        assert {r[0] for r in cur.fetchall()} == {"ROWS=22", "ROWS=0"}
