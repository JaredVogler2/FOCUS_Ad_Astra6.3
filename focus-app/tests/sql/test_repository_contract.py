"""One source and policy contract. Both stores exercise the same public methods."""

import gzip
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.contracts.runs import SourceDataset, SourceRun
from focus.data.fixture_store import FixtureStore
from focus.data.source_store import (
    BeginResult,
    ReadinessGap,
    RunEvidence,
    Sources,
    StoredDataset,
    seed_policies,
)
from focus.data.sql import SqlError
from focus.data.sql_store import require_exact_scope
from focus.ids import digest_id
from focus.policy import load_policy, policy_hashes

ROOT = Path(__file__).resolve().parents[2]
CUTOFF = datetime(2026, 10, 26, 9, 40, 0, 159237, tzinfo=UTC)
ROWS = b'{"line":101,"station":"CS744"}\n{"line":102,"station":"CS744"}\n'
RECEIPT = canonical_bytes({"dataset": "cs_windows", "batch": "édition 3", "complete": True})
ZERO = Decimal(0)


@pytest.fixture
def run():
    return _request("SITE=DEMO;PROGRAM=" + uuid4().hex, "shift-1")


@pytest.fixture
def policy(store):
    p = load_policy(ROOT, "rebuild-v1")
    Sources(store).register(p)
    return p


def _restart(store):
    if isinstance(store, FixtureStore):
        return Sources(FixtureStore(store.path))
    return Sources(store)


def _request(scope, key, cutoff=CUTOFF):
    return SourceRun(
        digest_id("RUN", (scope, key)),
        scope,
        key,
        "FIXTURE",
        "CAPTURING",
        cutoff,
        cutoff,
        None,
        (),
        None,
    )


def _begin(repo, run, policy):
    return repo.begin(run, policy_id=policy.policy_id, code_ref="contract-v1", actor="worker")


def _capture(run, name="cs_windows", raw=ROWS):
    return SourceDataset(
        digest_id("DS", (run.id, name)),
        run.id,
        name,
        "WEB_APP.FOCUS_" + name.upper(),
        True,
        "ROWS" if raw else "CERTIFIED_EMPTY",
        raw.count(b"\n"),
        "a" * 64,
        "b" * 64,
        sha256(raw).hexdigest(),
        CUTOFF,
        "UTC",
        Decimal("0.33"),
    )


def _put_cs(repo, run):
    ds = _capture(run)
    repo.put_dataset(
        ds,
        gzip.compress(ROWS, mtime=0),
        receipt=RECEIPT,
        source_max_load_utc=CUTOFF - timedelta(minutes=20),
    )
    return ds


def _finish(repo, run, policy):
    _begin(repo, run, policy)
    _put_cs(repo, run)
    repo.complete(run.id, canonical_bytes({"run": run.id}), ZERO)


def test_policy_seed_replay_and_revision_collision(store):
    names = ("rebuild-v1", "grading-demo-v1", "gridiron-v1")
    policies = [load_policy(ROOT, name) for name in names]
    assert seed_policies(store, ROOT) == tuple(p.policy_id for p in policies)
    assert seed_policies(store, ROOT) == tuple(p.policy_id for p in policies)
    original = policies[0]
    doc = strict_loads(canonical_bytes(original.content_document))
    doc["note"] = "a changed reference without a revision bump"
    semantic, content = policy_hashes(doc)
    assert semantic == original.semantic_sha and content != original.content_sha
    collision = replace(original, content_document=doc, content_sha=content)
    with pytest.raises(SqlError, match="POLICY_REVISION_CONFLICT"):
        Sources(store).register(collision)
    with pytest.raises(SqlError, match="INVALID_POLICY"):
        Sources(store).register(replace(original, semantic_sha="1" * 64))
    _restart(store).register(original)


def test_repository_contract(store, run, policy):
    repo = Sources(store)
    assert repo.head(run.scope) is None
    assert _begin(repo, run, policy) == BeginResult(run.id, False, "CAPTURING")
    ds = _put_cs(repo, run)
    gap = ReadinessGap("CAPTURE_SKEW", "RUN", "BLOCKS_EXECUTABLE", "Écart de 31 minutes")
    optional = replace(
        _capture(run, "inspection_holds", b""),
        mandatory=False,
        receipt_status="FAILED",
        captured_at=CUTOFF + timedelta(minutes=31),
        freshness_hours=None,
    )
    repo.put_dataset(optional, None, receipt=b'{"error":"RECEIPT_MISSING"}')
    gaps = [
        gap,
        ReadinessGap(
            "DATASET_FAILED", "DATASET", "CONDITIONAL", "Missing receipt", dataset=optional.name
        ),
        ReadinessGap(
            "HOLD_UNKNOWN", "JOB", "BLOCKS_ALL_PLANS", "Status unknown", line=101, entity_key="101-1"
        ),
    ]
    repo.put_gaps(run.id, gaps)
    repo = _restart(store)
    assert _begin(repo, run, policy) == BeginResult(run.id, True, "CAPTURING")
    assert repo.read_run(run.id).datasets == (ds, optional)
    assert repo.read_datasets(run.id) == [
        StoredDataset(ds, gzip.compress(ROWS, mtime=0), RECEIPT, CUTOFF - timedelta(minutes=20)),
        StoredDataset(optional, None, b'{"error":"RECEIPT_MISSING"}', None),
    ]
    assert repo.read_gaps(run.id) == gaps
    manifest = canonical_bytes(
        {"run": run.id, "max_capture_skew_minutes": "31.00", "datasets": [ds.id, optional.id]}
    )
    repo.complete(run.id, manifest, Decimal("31.00"))
    repo.complete(run.id, manifest, Decimal("31.00"))
    with pytest.raises(SqlError, match="SOURCE_RUN_ALREADY_COMPLETE_WITH_DIFFERENT_MANIFEST"):
        repo.complete(run.id, b"{}", ZERO)
    assert _begin(repo, run, policy) == BeginResult(run.id, True, "COMPLETE")
    assert repo.read_evidence(run.id) == RunEvidence(
        policy.policy_id, "contract-v1", "worker", Decimal(31), manifest, None, None
    )
    result = repo.read_run(run.id)
    assert result.capture_end >= result.capture_start
    assert result.manifest_sha == sha256(manifest).hexdigest()
    with pytest.raises(SqlError, match="SOURCE_RUN_SEALED"):
        _put_cs(repo, run)
    with pytest.raises(SqlError, match="SOURCE_RUN_SEALED"):
        repo.put_gaps(run.id, [])
    with pytest.raises(SqlError, match="ONLY_A_CAPTURING_RUN_CAN_BE_REJECTED"):
        repo.reject(run.id, "TOO_LATE", b"{}")
    assert repo.head(run.scope) is None
    assert repo.promote(run.scope, run.id, 0) == 1
    assert _restart(store).promote(run.scope, run.id, 0) == 1
    head = repo.head(run.scope)
    assert (head.run_id, head.version, head.cutoff_utc) == (run.id, 1, CUTOFF)
    assert head.updated_at.utcoffset() == timedelta(0)


def test_fixture_store_never_creates_a_live_source_run(store, run, policy):
    repo = Sources(store)
    with pytest.raises(SqlError, match="FIXTURE_MODE_REQUIRED"):
        _begin(repo, replace(run, mode="LIVE"), policy)
    with pytest.raises(SqlError, match="SOURCE_RUN_NOT_FOUND"):
        repo.read_run(run.id)
    assert repo.head(run.scope) is None
    assert _begin(repo, run, policy) == BeginResult(run.id, False, "CAPTURING")


def test_replay_rejects_changed_cutoff_mode_or_policy(store, run, policy):
    repo = Sources(store)
    unknown = replace(policy, content_sha="0" * 64)
    with pytest.raises(SqlError, match="POLICY_NOT_REGISTERED"):
        _begin(repo, run, unknown)
    assert not _begin(repo, run, policy).replayed
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        _begin(repo, run, unknown)
    grading = load_policy(ROOT, "grading-demo-v1")
    repo.register(grading)
    for request, bundle in (
        (replace(run, cutoff=CUTOFF + timedelta(microseconds=1)), policy),
        (replace(run, mode="LIVE"), policy),
        (run, grading),
    ):
        with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
            _begin(repo, request, bundle)
    assert repo.read_run(run.id).cutoff == CUTOFF
    assert repo.read_evidence(run.id).policy_id == policy.policy_id


def test_resume_preserves_first_capture_and_rejects_changed_data_or_gaps(store, run, policy):
    repo = Sources(store)
    _begin(repo, run, policy)
    ds = _put_cs(repo, run)
    gap = ReadinessGap("MISSING", "DATASET", "CONDITIONAL", "Unknown", "inspection_holds")
    repo.put_gaps(run.id, [gap])
    original = repo.read_datasets(run.id)
    repo = _restart(store)
    _begin(repo, run, policy)
    repo.put_dataset(
        replace(ds, captured_at=CUTOFF + timedelta(minutes=1)),
        gzip.compress(ROWS, mtime=1),
        receipt=RECEIPT,
    )
    repo.put_gaps(run.id, [gap])
    changed = ROWS.replace(b"101", b"501")
    with pytest.raises(SqlError, match="CAPTURE_RESUME_MISMATCH"):
        repo.put_dataset(_capture(run, raw=changed), gzip.compress(changed, mtime=0), receipt=RECEIPT)
    with pytest.raises(SqlError, match="CAPTURE_RESUME_MISMATCH"):
        repo.put_gaps(run.id, [replace(gap, detail="Changed")])
    assert repo.read_datasets(run.id) == original
    assert repo.read_gaps(run.id) == [gap]


def test_mandatory_failure_rejects_and_retains_prior_head(store, run, policy):
    repo = Sources(store)
    _finish(repo, run, policy)
    repo.promote(run.scope, run.id, 0)
    prior = repo.head(run.scope)
    bad = _request(run.scope, "shift-2")
    _begin(repo, bad, policy)
    with pytest.raises(SqlError, match="CS_WINDOWS_NOT_IN_RUN"):
        repo.complete(bad.id, b"{}", ZERO)
    _put_cs(repo, bad)
    missing = replace(_capture(bad, "master_task_list", b""), receipt_status="EMPTY_UNCERTIFIED")
    repo.put_dataset(missing, None, receipt=b'{"certified_empty":false}')
    with pytest.raises(SqlError, match="MANDATORY_DATASET_NOT_CAPTURED"):
        repo.complete(bad.id, b"{}", ZERO)
    detail = canonical_bytes({"dataset": missing.name, "status": missing.receipt_status})
    repo.reject(bad.id, "MANDATORY_DATASET_NOT_CAPTURED", detail)
    repo = _restart(store)
    repo.reject(bad.id, "REPEATED", b"{}")
    assert _begin(repo, bad, policy) == BeginResult(bad.id, True, "REJECTED")
    evidence = repo.read_evidence(bad.id)
    assert (evidence.reject_code, evidence.reject_detail) == ("MANDATORY_DATASET_NOT_CAPTURED", detail)
    assert repo.read_run(bad.id).status == "REJECTED"
    with pytest.raises(SqlError, match="ONLY_A_CAPTURING_RUN_CAN_COMPLETE"):
        repo.complete(bad.id, b"{}", ZERO)
    with pytest.raises(SqlError, match="HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE"):
        repo.promote(bad.scope, bad.id, 1)
    assert repo.head(run.scope) == prior


def test_promotion_checks_scope_version_and_cutoff(store, run, policy):
    repo = Sources(store)
    later = _request(run.scope, "shift-2", CUTOFF + timedelta(hours=8))
    _finish(repo, run, policy)
    _finish(repo, later, policy)
    with pytest.raises(SqlError, match="HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE"):
        repo.promote(run.scope + "-other", run.id, 0)
    assert repo.promote(run.scope, run.id, 0) == 1
    with pytest.raises(SqlError, match="SOURCE_HEAD_VERSION_CONFLICT"):
        repo.promote(run.scope, later.id, 0)
    assert repo.promote(run.scope, later.id, 1) == 2
    with pytest.raises(SqlError, match="SOURCE_HEAD_ONLY_MOVES_FORWARD_IN_CUTOFF_TIME"):
        repo.promote(run.scope, run.id, 2)
    assert repo.head(run.scope).run_id == later.id


def test_head_requires_exact_scope_even_when_database_collation_matches(store, run, policy):
    repo = Sources(store)
    _finish(repo, run, policy)
    aliases = (run.scope.lower(), run.scope + " ")
    for alias in aliases:
        with pytest.raises(SqlError, match="HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE"):
            repo.promote(alias, run.id, 0)
    assert repo.head(run.scope) is None
    for version in (None, True, -1, 2**63 - 1):
        with pytest.raises(SqlError, match="INVALID_INTEGER"):
            repo.promote(run.scope, run.id, version)
    assert repo.promote(run.scope, run.id, 0) == 1
    for alias in aliases:
        assert repo.head(alias) is None
        with pytest.raises(SqlError, match="HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE"):
            repo.promote(alias, run.id, 1)
    assert repo.head(run.scope).run_id == run.id


def test_cannot_replace_another_scope_head_via_padded_run(store, run, policy):
    repo = Sources(store)
    other = _request(run.scope + " ", "different-shift")
    for request in (run, other):
        _finish(repo, request, policy)
    assert repo.promote(run.scope, run.id, 0) == 1
    # SQL Server pads text comparisons. Fixture keys remain fully distinct.
    expected = "SOURCE_HEAD_VERSION_CONFLICT" if isinstance(store, FixtureStore) else "SCOPE_MISMATCH"
    with pytest.raises(SqlError, match=expected):
        repo.promote(other.scope, other.id, 1)
    assert repo.head(other.scope) is None
    assert repo.head(run.scope).run_id == run.id


def test_concurrent_promotions_have_one_winner(store, run, policy):
    repo = Sources(store)
    same_cut = _request(run.scope, "same-cut")
    for request in (run, same_cut):
        _finish(repo, request, policy)

    def attempt(request):
        try:
            return _restart(store).promote(request.scope, request.id, 0)
        except SqlError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(attempt, (run, same_cut)))
    assert set(results) == {1, "SOURCE_HEAD_VERSION_CONFLICT"}
    assert repo.head(run.scope).run_id == (run, same_cut)[results.index(1)].id


def test_dataset_integrity_and_certified_empty(store, run, policy):
    repo = Sources(store)
    _begin(repo, run, policy)
    ds = _capture(run)
    compressed = gzip.compress(ROWS, mtime=0)
    with pytest.raises(SqlError, match="DATASET_HASH_MISMATCH"):
        repo.put_dataset(replace(ds, content_sha="0" * 64), compressed, receipt=RECEIPT)
    for metadata, raw in (
        (ds, None),
        (ds, compressed[:-2]),
        (replace(ds, rows_captured=3), compressed),
    ):
        with pytest.raises(SqlError, match="DATASET_READBACK_INVALID"):
            repo.put_dataset(metadata, raw, receipt=RECEIPT)
    assert repo.read_datasets(run.id) == []
    empty = _capture(run, raw=b"")
    receipt = b'{"certified_empty":true}'
    repo.put_dataset(empty, None, receipt=receipt)
    assert repo.read_datasets(run.id) == [StoredDataset(empty, None, receipt, None)]
    repo.complete(run.id, b"{}", ZERO)
    assert repo.read_run(run.id).status == "COMPLETE"


@pytest.mark.parametrize(
    ("table", "args", "stored"),
    [
        ("focus.SourceHead", {}, ("SCOPE ",)),
        ("focus.PlanHead", {"purpose": "EXECUTABLE"}, ("SCOPE", "executable")),
        ("focus.ObservationHead", {}, ("scope",)),
        ("focus.EvaluationHead", {"series_key": "team"}, ("SCOPE", "team ")),
        ("focus.Event", {"dedupe_keys": ("fact",)}, (1,)),
    ],
)
def test_sql_write_locks_aliases_under_database_collation(table, args, stored):
    cursor, database = Mock(), Mock()
    database.resolve.return_value = "[focus].[ExactKey]"
    cursor.fetchone.return_value = stored
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        require_exact_scope(cursor, database, table, "SCOPE", **args)
    database.resolve.assert_called_once_with(table)
    statement, params = cursor.execute.call_args.args
    assert "[focus].[ExactKey]" in statement and "(UPDLOCK,HOLDLOCK)" in statement
    assert "SCOPE" in params and "SCOPE" not in statement
    if table == "focus.Event":
        assert params == ('["fact"]', "SCOPE", bytearray("SCOPE".encode("utf-16-le")))
    cursor.fetchone.return_value = None
    require_exact_scope(cursor, database, table, "SCOPE", **args)
