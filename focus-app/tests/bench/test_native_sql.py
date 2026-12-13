"""Check actual SQL benchmark dispatch scope, fallback and per-sample claims."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus import frame_kernel, framing
from focus.codec import canonical_bytes, strict_loads
from focus.data import dense_snapshot as dense
from focus.engine.max.optimizer import sweep_trial
from focus.native import PROTOCOL
from focus.simulation.benchmark_receipts import compare, read_receipt, validate_receipt
from tools import benchmark_cycle as cycle

_SERVICES = SimpleNamespace(settings=SimpleNamespace(mode="fixture"))
_ARCHIVE = Path(__file__).resolve().parents[2] / "evidence/30/dated/pipeline/1/python.json"
_EMPTY = {"encode": 0, "restore": 0, "python_encode": 0, "python_restore": 0}


@pytest.mark.parametrize(
    "step",
    [
        "acquire_admit",
        "schedule_executable",
        "schedule_forecast",
        "validate_executable",
        "stage_readback_forecast",
        "sign_accept_executable",
        "audit",
        "display",
    ],
)
def test_isolation_and_explicit_scope(step, monkeypatch):
    kernel = SimpleNamespace(PROTOCOL=PROTOCOL, digest_tokens=framing._digest_tokens)
    calls = []

    def work(services, params, *, frames=None):
        active = sweep_trial.current.get()
        calls.append((frame_kernel.tokenizer() is not None, active is not None))
        if active:
            active.calls["unsupported_role"] += 1
        if frames is not None:
            framing._pack(b'"' + b"a" * 64 + b'"', 0, tokenizer=frame_kernel.tokenizer())
        return {}

    monkeypatch.setattr(cycle, "_work", work)
    monkeypatch.setattr(cycle, "_trial_kernel", lambda: kernel)
    args = {"step": step, "options": {"engine": "native"}}
    result = cycle._dispatch(_SERVICES, args)
    expected = (step == "acquire_admit", step.startswith("schedule_"))
    assert calls == [expected]
    assert result == (
        {"frame_calls": _EMPTY | {"encode": 1}}
        if expected[0]
        else {"sweep_calls": {"unsupported_role": 1}}
        if expected[1]
        else {}
    )
    assert sweep_trial.current.get() is frame_kernel.tokenizer() is None
    monkeypatch.setattr(cycle, "_trial_kernel", lambda: pytest.fail("unexpected import"))
    cycle._dispatch(_SERVICES, args | {"replay": True})
    cycle._dispatch(_SERVICES, args | {"options": {"engine": "python"}})
    assert calls[1:] == [(False, False)] * 2


@pytest.mark.parametrize("wheel", [True, False])
def test_initial_writes_preserve_exact_json_and_report_observed_calls(tmp_path, monkeypatch, wheel):
    if wheel:
        pytest.importorskip("focus_native")
    else:
        monkeypatch.setattr(cycle, "_trial_kernel", lambda: None)
    body = {"a": ["café", 1, None, True], "b": "D-" + "7" * 64}

    def work(services, params, *, frames):
        with frame_kernel.initial_writer():
            wire = dense.encode(body)
        assert b"".join(dense.framed_blocks(wire, dense.START, framing._BLOCK)) == canonical_bytes(body)
        cycle._source_timer(tmp_path, {}, frames)("capture", 2)
        return {"wire": wire}

    monkeypatch.setattr(cycle, "_work", work)
    result = cycle._dispatch(_SERVICES, {"step": "acquire_admit", "options": {"engine": "native"}})
    assert result["wire"] == dense.encode(body)
    counts = result["frame_calls"]
    assert counts["encode"] == counts["restore"] == int(wheel)
    assert counts["python_encode"] == counts["python_restore"] == int(not wheel)
    assert bool(counts.get("json")) is wheel
    assert cycle._interrupted_source(tmp_path, 2)["source_frame_calls"] == counts
    for bad in (
        b"{}",
        b" " * 513 + canonical_bytes(counts),
        canonical_bytes(counts | {"restore": False}),
        canonical_bytes(counts | {"secret": "do not export"}),
    ):
        (tmp_path / "frames.json").write_bytes(bad)
        assert "source_frame_calls" not in cycle._interrupted_source(tmp_path, 2)


def _document(used):
    doc = read_receipt(_ARCHIVE)
    doc["config"]["engine_requested"] = "native"
    doc["engine"].update(
        requested="native",
        available=used,
        used="native" if used else "python",
        reason=None if used else "NATIVE_UNAVAILABLE",
    )
    trial = {
        "frames": _EMPTY | {"encode": 2},
        "sweeps": {"EXECUTABLE": {"rust": int(used)}, "FORECAST": {"crew_gate": 1}},
    }
    doc["acceleration"] = trial
    for row in doc["samples"]:
        row["acceleration"] = deepcopy(trial)
    return strict_loads(canonical_bytes(doc))


def test_credit_only_sweeps_and_bind_all_three_samples():
    ref = _document(False)
    native = _document(True)
    for doc in (ref, native):
        validate_receipt(doc)
    assert compare(native, ref)["code"] == "ENGINE_MISMATCH"
    for i in range(3):
        for bad in (True, -1, "1", 0):
            altered = deepcopy(native)
            altered["samples"][i]["acceleration"]["sweeps"]["EXECUTABLE"]["rust"] = bad
            with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
                validate_receipt(altered)
    ref["engine"] = native["engine"]
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(ref)
    del native["acceleration"]
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(native)
