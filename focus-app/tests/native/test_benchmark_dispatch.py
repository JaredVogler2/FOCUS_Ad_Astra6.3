"""Opt-in starts and frame operations must stay out of ordinary scheduling."""

import sys
from contextvars import Context
from copy import deepcopy
from types import SimpleNamespace

import pytest

from focus import frame_kernel, framing, native
from focus.codec import CodecError
from focus.data import dense_snapshot as dense
from focus.data import snapshot_builder
from focus.engine.max.optimizer import sweep_trial
from focus.simulation import benchmark
from focus.simulation.benchmark_receipts import compare, validate_receipt

_RAW = b'"' + b"a" * 64 + b'"'


def _wire():
    return b"".join(framing.framed_parts([_RAW], dense.START, 65))


def _read(wire):
    return b"".join(dense.framed_blocks(wire, dense.START, 65))


def test_scope_nested_and_no_implicit_import(monkeypatch):
    monkeypatch.setattr(native, "import_module", lambda name: pytest.fail(name))
    ref = _wire()
    assert _read(ref) == _RAW
    kernel = SimpleNamespace(digest_tokens=framing._digest_tokens, restore_digest_tokens=dense._restore)
    with pytest.raises(RuntimeError), frame_kernel.enabled(kernel) as calls:
        assert _wire() == ref and _read(ref) == _RAW
        assert Context().run(frame_kernel.tokenizer) is None
        with frame_kernel.enabled(None) as nested:
            assert _wire() == ref and _read(ref) == _RAW
        assert nested == {"encode": 0, "restore": 0, "python_encode": 2, "python_restore": 2}
        assert _read(_wire()) == _RAW
        raise RuntimeError
    assert calls == {"encode": 4, "restore": 4, "python_encode": 0, "python_restore": 0}
    assert frame_kernel.tokenizer() is None and _read(_wire()) == _RAW


def test_unsupported_inputs_and_corruption_are_distinct():
    kernel = SimpleNamespace(digest_tokens=lambda x: None, restore_digest_tokens=lambda *args: None)
    with frame_kernel.enabled(kernel) as calls:
        assert _read(_wire()) == _RAW
        assert calls == {"encode": 0, "restore": 0, "python_encode": 2, "python_restore": 2}
    for bad in [(b"",), [b"", _RAW], (None, b""), (b"A", b"12345"), (b"", b"12345")]:
        kernel.digest_tokens = lambda x, result=bad: result
        with frame_kernel.enabled(kernel), pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
            _wire()
    wire = _wire()
    for bad in (b"", bytearray(_RAW), b"a" * 65):
        kernel.restore_digest_tokens = lambda *args, result=bad: result
        with frame_kernel.enabled(kernel), pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
            _read(wire)

    def fail(*args):
        raise ValueError("private detail")

    kernel.restore_digest_tokens = fail
    with frame_kernel.enabled(kernel), pytest.raises(CodecError, match="^SNAPSHOT_REBUILD_MISMATCH$"):
        _read(wire)


def test_wrong_protocol_and_default_never_call_wheel(monkeypatch):
    def forbidden(*args):
        pytest.fail("incompatible kernel was called")

    wrong = SimpleNamespace(
        PROTOCOL=True,
        candidate_starts=forbidden,
        digest_tokens=forbidden,
        restore_digest_tokens=forbidden,
    )
    monkeypatch.setitem(sys.modules, "focus_native", wrong)
    monkeypatch.setattr(snapshot_builder, "_DENSE_JOBS", 1)
    observations = []
    trial = benchmark.run_size(
        5, engine="native", max_moves=0, progress=lambda **d: observations.append(d)
    )
    steps = {row["stage"]: row for row in observations}
    elapsed = [row["worker_elapsed_ms"] for row in observations]
    assert elapsed == sorted(elapsed)
    assert not steps["capture"]["acceleration"]["frames"]["python_encode"]
    assert steps["projection_rows"]["acceleration"]["frames"]["python_encode"]
    assert steps["replay"]["acceleration"]["frames"]["python_restore"]
    assert trial["engine"]["reason"] == "NATIVE_PROTOCOL_MISMATCH"
    assert trial["acceleration"]["frames"]["python_encode"]
    assert trial["acceleration"]["frames"]["python_restore"]
    assert all(c["unavailable"] for c in trial["acceleration"]["sweeps"].values())
    monkeypatch.setattr(native, "import_module", forbidden)
    ref = benchmark.run_size(5, max_moves=0)
    assert "acceleration" not in ref
    _parity(ref, trial)


def _parity(ref, trial):
    assert frame_kernel.tokenizer() is None and sweep_trial.current.get() is None
    assert ref["snapshot_id"] == trial["snapshot_id"]
    for key, plan in ref["purposes"].items():
        for field in (
            "decision_digest",
            "checks",
            "coverage",
            "deliveries",
            "objective",
            "assignments",
        ):
            assert plan[field] == trial["purposes"][key][field]


def test_both_real_paths_and_evidence(monkeypatch):
    kernel = pytest.importorskip("focus_native")
    if not all(hasattr(kernel, fn) for fn in ("candidate_starts", "restore_digest_tokens")):
        pytest.skip("Full benchmark wheel unavailable")
    monkeypatch.setattr(snapshot_builder, "_DENSE_JOBS", 1)
    monkeypatch.setattr(snapshot_builder, "_SHARED_JOBS", 1)
    monkeypatch.setattr("focus.data.digest_window._SLOTS", 256)
    monkeypatch.setattr("focus.data.digest_window._slot", lambda key: key[0])
    ref = benchmark.run_size(5, max_moves=0)
    steps = {}
    trial = benchmark.run_size(
        5, engine="native", max_moves=0, progress=lambda **d: steps.update({d["stage"]: d})
    )
    assert steps["projection_rows"]["acceleration"]["frames"]["encode"] > 0
    assert steps["verify"]["acceleration"]["frames"]["restore"] > 0
    assert not steps["verify"]["acceleration"]["sweeps"]
    assert steps["validation_executable"]["engine"]["used"] == "native"
    _parity(ref, trial)
    assert trial["engine"]["used"] == "native"
    stats = trial["acceleration"]
    assert all(stats["frames"][k] > 0 for k in ("encode", "restore"))
    assert all(stats["frames"][k] == 0 for k in ("python_encode", "python_restore"))
    assert all(counts["rust"] > 0 for counts in stats["sweeps"].values())
    for field in ("EXECUTABLE", "FORECAST"):
        damaged = deepcopy(trial)
        damaged["acceleration"]["sweeps"][field]["rust"] = 0
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(damaged)
    mixed = deepcopy(trial)
    mixed["acceleration"]["sweeps"]["FORECAST"] = {"unsupported_role": 1}
    mixed["purposes"]["FORECAST"]["engine"] = native.resolve_engine("native")
    assert compare(trial, mixed)["code"] == "ENGINE_MISMATCH"
    mixed["purposes"]["FORECAST"]["engine"]["reason"] = "NATIVE_PROTOCOL_MISMATCH"
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(mixed)
    del trial["acceleration"]
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(trial)


def test_native_discarded_sections_have_separate_counts_across_runs():
    from focus.simulation.benchmark_receipts import frame_counts_valid

    wheel = pytest.importorskip("focus_native")
    if not hasattr(wheel, "checked_ascii_group"):
        pytest.skip("Wheel predates the optional fragment reader")
    body = {"census": {"jobs": list(range(256))}, "sections": {"test": {"jobs": ["a" * 32] * 600}}}
    wire = dense.encode(body)
    expected = dense.document(wire, keep=set())
    with frame_kernel.benchmark(wheel) as counts:
        assert dense.document(wire, keep={("sections", "test")}) == body
        assert "fragment_groups" not in counts
        assert dense.document(wire, keep=set()) == expected
        assert counts["fragment_entries"] == 512 and counts["fragment_groups"] == 2
        first_pass = counts.copy()
        with frame_kernel.benchmark(None) as disabled:
            assert dense.document(wire, keep=set()) == expected
            assert "fragment_groups" not in disabled
        assert counts == first_pass
        assert dense.document(wire, keep=set()) == expected
        assert counts["fragment_bytes"] == 2 * first_pass["fragment_bytes"]
    assert dense._DISCARD_TRIAL.get() is None
    assert frame_counts_valid(dict(counts))
    for key in ("fragment_groups", "fragment_entries", "fragment_bytes"):
        damaged = dict(counts)
        del damaged[key]
        assert not frame_counts_valid(damaged)
        for value in (False, 0, -1, 2**62):
            assert not frame_counts_valid(dict(counts) | {key: value})
    assert not frame_counts_valid(dict(counts) | {"restore": 0})
