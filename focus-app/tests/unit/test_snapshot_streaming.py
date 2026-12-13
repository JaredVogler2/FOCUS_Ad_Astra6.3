"""Large admissions and stored bytes retain the existing canonical snapshot identity."""

from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.contracts.runs import SourceRun
from focus.data import snapshot_builder as builder
from focus.data import snapshot_store as store
from focus.data.payloads import Payload, encode_payload
from focus.data.sql import SqlError
from focus.ids import digest_id

_CUT = datetime(2026, 10, 26, 9, 40, tzinfo=UTC)
_RUN = SourceRun(
    digest_id("RUN", ("DEMO", "sizing")),
    "DEMO",
    "sizing",
    "FIXTURE",
    "COMPLETE",
    _CUT,
    _CUT,
    _CUT,
    (),
    "e" * 64,
)
_POLICY = "POL-" + "a" * 64
_PROJECTION = "3" * 64


def _document(n):
    jobs = [
        {
            "job_id": f"JOB-{idx:064x}",
            "line": 1301,
            "soi": f"Équipe 😃 {idx}",
            "disposition": "ADMITTED",
            "conditional": (),
            "reasons": (),
            "executable_only": (),
        }
        for idx in range(n)
    ]
    return {
        "schema_version": 1,
        "namespace": _RUN.mode,
        "source_run_id": _RUN.id,
        "policy_id": _POLICY,
        "cutoff_utc": _CUT,
        "site": "DEMO",
        "program": "787",
        "datasets": {},
        "census": {"lines": [1301], "jobs": jobs},
        "sections": {
            "metadata": {j["job_id"]: (_CUT, "任務", i) for i, j in enumerate(reversed(jobs))}
        },
        "gaps_summary": {},
    }


def _check(raw, n):
    payload = Payload(raw)
    counts = {
        "CensusAircraft": 1,
        "CensusJobs": n,
        "AdmittedJobs": n,
        "BlockedJobs": 0,
        "QuarantinedJobs": 0,
        "ExcludedJobs": 0,
    }
    snapshot = store.StoredSnapshot(
        "SNP-" + payload.content_sha,
        _RUN.id,
        _POLICY,
        _RUN.mode,
        _RUN.scope,
        _CUT,
        payload,
        counts,
        _PROJECTION,
    )
    seal = store._Seal(_RUN, _POLICY, payload.content_sha, _PROJECTION)
    store._validate(snapshot, seal, _PROJECTION)
    return snapshot, seal


@pytest.mark.parametrize("n", [3999, 4000, 4001])
def test_threshold_preserves_exact_snapshot_bytes_and_sha(monkeypatch, n):
    value = _document(n)
    reference = encode_payload(value)

    def unused(*args, **kwargs):
        pytest.fail("wrong encoder selected")

    monkeypatch.setattr(builder, "encode_payload" if n >= 4000 else "canonical_chunks", unused)
    actual = builder._snapshot_payload(value)
    assert actual.raw == reference.raw
    assert actual.content_sha == reference.content_sha == sha256(reference.raw).hexdigest()
    assert actual.payload_gzip == reference.payload_gzip


@pytest.fixture(scope="module")
def raw():
    raw = builder._snapshot_payload(_document(4096)).raw
    assert len(raw) > 1 << 20
    return raw


def test_large_validation_without_full_reencoding(monkeypatch, raw):
    def small_only(value):
        assert isinstance(value, datetime)
        return canonical_bytes(value)

    monkeypatch.setattr(store, "canonical_bytes", small_only)
    snap, seal = _check(raw, 4096)
    bad = replace(snap, counts={**snap.counts, "AdmittedJobs": 4095})
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        store._validate(bad, seal, _PROJECTION)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        store._validate(snap, seal, "0" * 64)


def test_chunk_comparison_rejects_short_long_and_changed_buffers(raw):
    body = strict_loads(raw)
    assert store._canonical_matches(body, raw)
    assert not store._canonical_matches(body, raw[:-1])
    assert not store._canonical_matches(body, raw + b" ")
    assert not store._canonical_matches(body, raw.replace(b"4095", b"4094", 1))


def test_resealed_noncanonical_or_invalid_large_payload_still_rejected(raw):
    # Recompute every raw hash so detection requires parsing and exact re-encoding.
    noncanonical = raw.replace("É".encode(), b"\\u00c9", 1)
    assert strict_loads(noncanonical) == strict_loads(raw)
    for altered in (
        raw[:-1],
        raw + b" ",
        noncanonical,
        b'{"schema_version":1,' + raw[1:],
        raw.replace(b'"schema_version":1', b'"schema_version":1.0', 1),
        raw.replace(b'"line":1301', b'"line":1302', 1),
    ):
        with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
            _check(altered, 4096)


@pytest.mark.parametrize("n", [5, 4001])
def test_snapshot_rejects_overflow_but_accepts_exact_size(n):
    document = _document(n)
    raw = encode_payload(document).raw
    assert builder._snapshot_payload(document, max_bytes=len(raw)).raw == raw
    with pytest.raises(builder.AdmissionError, match="PAYLOAD_TOO_LARGE"):
        builder._snapshot_payload(document, max_bytes=len(raw) - 1)


def test_snapshot_stops_encoding_at_first_oversize_chunk(monkeypatch):
    def chunks(_value):
        yield b"abc"
        yield b"de"
        pytest.fail("continued past repository byte limit")

    monkeypatch.setattr(builder, "canonical_chunks", chunks)
    with pytest.raises(builder.AdmissionError, match="PAYLOAD_TOO_LARGE"):
        builder._snapshot_payload(_document(4000), max_bytes=4)
