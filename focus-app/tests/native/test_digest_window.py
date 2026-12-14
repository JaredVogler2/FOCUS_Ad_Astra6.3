"""V3 reader parity. Every stream has a fresh window, including rewind and failure."""

from contextvars import Context
from random import Random
from types import SimpleNamespace

import pytest

from focus import frame_kernel
from focus.codec import CodecError, canonical_bytes
from focus.data import dense_snapshot as dense
from focus.data import digest_window
from focus.native import PROTOCOL
from focus.simulation.benchmark_receipts import _dispatch_signature, frame_counts_valid


@pytest.fixture(scope="module")
def kernel():
    module = pytest.importorskip("focus_native")
    assert type(module.PROTOCOL) is int and module.PROTOCOL == PROTOCOL == 3
    if not hasattr(module, "DigestWindow"):
        pytest.skip("This wheel predates the optional V3 reader")
    return module


def _window():
    return frame_kernel.read_window(digest_window.DigestWindow, digest_window._SLOTS)


def test_colliding_prefixes_and_reuse_across_arbitrary_frames(kernel):
    first, other, last = bytes(32), b"\0\0\3" + bytes(29), b"\xff" * 32
    rng = Random(2601027)
    candidates = [rng.randbytes(32) for _ in range(4096)]
    with frame_kernel.enabled(kernel) as counts:
        trial = _window()
        writer = digest_window.DigestWindow()
        rows = [first + first + other + other + last, last + other + first, first + last, b""]
        rows.extend(b"".join(rng.choices(candidates, k=rng.randint(0, 250))) for _ in range(500))
        payloads = [writer.pack(raw) for raw in rows]
        del writer
        reference = digest_window.DigestWindow()
        for raw, data in zip(rows, payloads, strict=True):
            n = len(raw) // 32
            assert reference.unpack(data, n) == trial.unpack(data, n) == raw
        assert counts["window"] == len(rows) and counts["python_window"] == 0
        # A second, equally valid V3 document must start without any prior facts.
        with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
            _window().unpack(payloads[1], 3)
        assert counts["window"] == len(rows)


@pytest.mark.parametrize(
    "bad",
    [
        b"\x80",
        b"\x80\0",
        b"\x80\0\0",
        b"\xbf\xff\xff",
        b"\xc0\0\0",
        b"\x01\0\0",
        bytes(32),
        bytes(66),
        bytes(33) + b"\x80\0\1",
    ],
)
def test_reject_missing_forward_truncated_nonminimal_and_bad_markers(kernel, bad):
    with frame_kernel.enabled(kernel) as counts:
        for reader in (_window(), digest_window.DigestWindow()):
            with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
                reader.unpack(bad, 10)
        assert not counts["window"] and not counts["python_window"]


def test_capacity_exact_types_and_no_leaked_error_state(kernel):
    with frame_kernel.enabled(kernel) as counts:
        for data, limit in (
            (bytes(33), False),
            (bytes(33), True),
            (bytearray(33), 1),
            (b"", -1),
            (b"", dense._MAX_IDS + 1),
            (bytes(33) + b"\x80\0\0", 1),
        ):
            with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
                _window().unpack(data, limit)
        assert counts["window"] == counts["python_window"] == 0


def test_actual_v3_wire_hashes_canonicality_and_fallback(kernel, monkeypatch):
    # Both entry types are present after the first frame.
    monkeypatch.setattr(dense, "_BLOCK", 280)
    value = {"demo": ["JOB-" + f"{i % 2 << 224:064x}" for i in range(21)]}
    wire = dense.encode(value, shared=True)
    with frame_kernel.enabled(kernel) as counts:
        assert dense.encode(value, shared=True) == wire
        assert "window" not in counts
        assert dense.document(wire, keep=set()) == value
        assert counts["window"] == counts["restore"] > 1
        assert counts["python_window"] == 0
        assert isinstance(Context().run(_window), digest_window.DigestWindow)
        with pytest.raises(CodecError):
            dense.document(wire.replace(b'"schema_version":3', b'"schema_version":2'), keep=set())
        with frame_kernel.enabled(None) as fallback:
            assert b"".join(dense.blocks(wire)) == canonical_bytes(value)
            assert fallback["window"] == 0
            assert fallback["python_window"] == fallback["python_restore"] > 1
        # A structurally well-sized but false dictionary cannot pass SHA checks.
        fake = SimpleNamespace(DigestWindow=lambda: SimpleNamespace(unpack=lambda raw, n: bytes(64)))
        with frame_kernel.enabled(fake), pytest.raises(CodecError):
            dense.document(wire, keep=set())
    assert isinstance(_window(), digest_window.DigestWindow)


@pytest.mark.parametrize("bad", [b"", bytes(31), bytes(64), None, bytearray(32)])
def test_malformed_extension_result_cannot_resume_in_python(bad):
    module = SimpleNamespace(DigestWindow=lambda: SimpleNamespace(unpack=lambda raw, n: bad))
    with frame_kernel.enabled(module) as counts, pytest.raises(CodecError):
        _window().unpack(bytes(33), 1)
    assert not counts["window"] and not counts["python_window"]


def test_receipts_preserve_history_and_distinguish_changed_dispatch():
    basic = {"encode": 1, "restore": 1, "python_encode": 0, "python_restore": 0}
    counts = {"window": 1, "python_window": 0}
    assert frame_counts_valid(basic) and frame_counts_valid(basic | counts)
    assert frame_counts_valid(basic | counts | {"json": 2, "python_json": 0})
    assert not frame_counts_valid(basic | {"window": 1})
    assert not frame_counts_valid(basic | counts | {"window": True})

    def signature(frames):
        return _dispatch_signature({"frames": frames, "sweeps": {"EXECUTABLE": {}, "FORECAST": {}}})

    assert signature(basic) != signature(basic | counts)
