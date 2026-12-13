"""Source verification and journal parsing must agree on the very same immutable bytes."""

import gzip
from dataclasses import replace
from hashlib import sha256
from unittest.mock import patch

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import payloads
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.capture_journal import read_inputs, read_journal
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    cfg = load_settings({})
    store = FixtureStore(tmp_path_factory.mktemp("verified-capture"))
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    request = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "verified")
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED"
    return repo.read_run(result.run_id), repo


def test_all_capture_bytes_and_sealed_proofs_match_with_one_inflation(cut):
    run, repo = cut
    stored = repo.read_datasets(run.id)
    with patch.object(payloads, "_inflate", wraps=payloads._inflate) as inflate:
        journal = read_journal(run, repo)
    assert [call.args[0] for call in inflate.call_args_list] == [
        item.rows_gz for item in stored if item.rows_gz is not None
    ]
    evidence = repo.read_evidence(run.id)
    assert sha256(evidence.manifest).hexdigest() == run.manifest_sha
    manifest = strict_loads(evidence.manifest)
    assert canonical_bytes(journal.entries) == canonical_bytes(manifest["datasets"])
    assert len(journal.captures) == len(stored)
    for item in stored:
        name = item.dataset.name
        capture = journal.captures[name]
        raw = b"".join(canonical_bytes(row) + b"\n" for row in capture.rows)
        assert raw == (gzip.decompress(item.rows_gz) if item.rows_gz else b"")
        assert sha256(raw).hexdigest() == capture.content_sha == item.dataset.content_sha

    cfg = load_settings({})
    policies = load_policy_set(cfg)
    rebuilt = rebuild_from_run(
        run.id, repo, policies.planning, evidence.code_ref, settings=cfg, policy_set=policies
    )
    sealed = Snapshots(repo.store).for_run(run.id)
    assert rebuilt.payload.raw == sealed.payload.raw
    assert rebuilt.content_sha == manifest["snapshot"]["content_sha"]


def test_selected_inputs_verified_again_per_read(cut):
    run, repo = cut
    name = "cs_windows"
    (item,) = repo.read_datasets(run.id, names=frozenset({name}))
    size = len(gzip.decompress(item.rows_gz))
    bounded = Sources(repo.store, max_dataset_bytes=size)
    with patch.object(payloads, "_inflate", wraps=payloads._inflate) as inflate:
        first = read_inputs(run, bounded, {name})
        second = read_inputs(run, bounded, {name})
        assert first == second and set(first) == {name}
        assert inflate.call_count == 2
    too_small = Sources(repo.store, max_dataset_bytes=size - 1)
    verified = []
    with pytest.raises(SqlError, match="DATASET_READBACK_INVALID"):
        too_small.read_datasets(
            run.id, names=frozenset({name}), on_verified=lambda i, raw: verified.append(i)
        )
    assert not verified


def test_empty_capture_preserves_proof_without_inflating(cut):
    run, repo = cut
    empty = next(i for i in repo.read_datasets(run.id) if not i.dataset.rows_captured)
    points = []
    with patch.object(payloads, "_inflate", side_effect=AssertionError("empty gzip")):
        rows = repo.read_datasets(
            run.id,
            names=frozenset({empty.dataset.name}),
            on_verified=lambda i, raw: points.append((i, raw)),
        )
    assert rows == [empty] and points == [(empty, b"")]
    assert sha256(b"").hexdigest() == empty.dataset.content_sha


@pytest.mark.parametrize(
    ("mutation", "expected"),
    (
        ("digest", "DATASET_HASH_MISMATCH"),
        ("row_count", "DATASET_READBACK_INVALID"),
        ("terminator", "DATASET_READBACK_INVALID"),
        ("noncanonical", "DATASET_READBACK_INVALID"),
        ("gzip_crc", "DATASET_READBACK_INVALID"),
        ("trailing", "DATASET_READBACK_INVALID"),
        ("other_member", "DATASET_READBACK_INVALID"),
        ("receipt", "DATASET_FOREIGN_RUN"),
    ),
)
def test_record_replaced_after_verification_cannot_inherit_success(
    cut, monkeypatch, mutation, expected
):
    run, repo = cut
    original = repo.read_datasets

    def alter(run_id, **kwargs):
        (item,) = original(run_id, **kwargs)
        ds = item.dataset
        compressed = item.rows_gz
        if mutation == "digest":
            return [replace(item, dataset=replace(ds, content_sha="0" * 64))]
        if mutation == "row_count":
            return [replace(item, dataset=replace(ds, rows_captured=ds.rows_captured + 1))]
        if mutation == "receipt":
            body = strict_loads(item.receipt)
            body["source_run_id"] = "RUN-" + "f" * 64
            return [replace(item, receipt=canonical_bytes(body))]
        if mutation in ("terminator", "noncanonical"):
            raw = gzip.decompress(compressed)
            raw = raw[:-1] if mutation == "terminator" else b" " + raw
            ds = replace(ds, content_sha=sha256(raw).hexdigest())
            compressed = gzip.compress(raw, mtime=0)
        elif mutation == "gzip_crc":
            compressed = compressed[:-8] + bytes([compressed[-8] ^ 1]) + compressed[-7:]
        elif mutation == "trailing":
            compressed += b"garbage"
        elif mutation == "other_member":
            compressed += gzip.compress(b"", mtime=0)
        return [replace(item, dataset=ds, rows_gz=compressed)]

    monkeypatch.setattr(repo, "read_datasets", alter)
    with pytest.raises(SqlError, match=expected):
        read_inputs(run, repo, {"cs_windows"})
