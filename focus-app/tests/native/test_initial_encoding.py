"""Only synthetic writers can opt into native initial encoding."""

from contextvars import Context
from copy import deepcopy
from types import SimpleNamespace

import pytest

from focus import frame_kernel
from focus.codec import CodecError, canonical_chunks, encode_plain
from focus.data import dense_snapshot, projections, snapshot_builder
from focus.data.connection import SqlError
from focus.simulation import benchmark
from focus.simulation.benchmark_receipts import compare, validate_receipt
from tests.unit.test_fixture_projection_fastpath import _scalar


def _rows():
    table = "focus.SnapshotEdge"
    return {table: [{c.name: _scalar(c) for c in projections._fields(table)}]}


def test_explicit_nested_scope_and_fallback():
    missing = SimpleNamespace(canonical_bytes=lambda value: None)
    rows = _rows()
    ref = projections.projection_manifest(rows)
    with frame_kernel.enabled(missing) as calls:
        with frame_kernel.initial_writer():
            assert frame_kernel.writer() is not encode_plain
            assert Context().run(frame_kernel.writer) is encode_plain
            assert projections.projection_manifest(rows) == ref
            assert calls["python_json"] == 1 and calls["json"] == 0
        assert frame_kernel.writer() is encode_plain
        assert projections.projection_manifest(rows) == ref
        assert calls["python_json"] == 1


@pytest.mark.parametrize(
    "answer",
    [b"", "[]", b"{}", b"!", b"[]" * ((4 << 20) + 1)],
    ids=["empty", "str", "dict", "broken", "large"],
)
def test_wrong_batch_result_rejected_and_context_restored(answer):
    stub = SimpleNamespace(canonical_bytes=lambda value: answer)
    with frame_kernel.enabled(stub):
        with (
            pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"),
            frame_kernel.initial_writer(),
        ):
            projections.projection_manifest(_rows())
        assert frame_kernel.writer() is encode_plain


def test_plausible_wrong_digest_rejected_on_independent_readback():
    rows = _rows()
    with frame_kernel.enabled(SimpleNamespace(canonical_bytes=lambda value: b"[]")):
        with frame_kernel.initial_writer():
            incorrect = projections.projection_manifest(rows)
        sid = next(iter(rows.values()))[0]["SnapshotId"]
        with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
            projections.verify_projections(rows, sid, incorrect)


def test_real_kernel_canonical_groups_and_unsupported_integers():
    kernel = pytest.importorskip("focus_native")
    data = {"z": [{"a": "航空\\\n", "b": 3} for _ in range(1800)], "n": [1 << 96, True, None]}
    expected = b"".join(canonical_chunks(data))
    wire = dense_snapshot.encode(data)
    with frame_kernel.enabled(kernel) as calls:
        with frame_kernel.initial_writer():
            assert b"".join(canonical_chunks(data, _encode_group=frame_kernel.writer())) == expected
            assert dense_snapshot.encode(data) == wire
        assert calls["json"] > 0 and calls["python_json"] > 0
        prior = calls["json"]
        assert dense_snapshot.encode(data) == wire
        assert calls["json"] == prior


def test_measure_producer_only_and_compare_equal_engine_settings(monkeypatch):
    pytest.importorskip("focus_native")
    monkeypatch.setattr(snapshot_builder, "_DENSE_JOBS", 1)
    steps = {}
    doc = benchmark.run_size(
        5, engine="native", max_moves=0, progress=lambda **d: steps.update({d["stage"]: d})
    )

    def count(step):
        return steps[step]["acceleration"]["frames"]["json"]

    assert 0 < count("projection_rows") < count("complete") == count("replay")
    assert doc["acceleration"]["frames"]["json"] == count("complete")
    tampered = deepcopy(doc)
    tampered["acceleration"]["frames"]["json"] = True
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(tampered)
    for key in ("json", "python_json"):
        del tampered["acceleration"]["frames"][key]
    assert compare(doc, tampered)["code"] == "ENGINE_MISMATCH"
