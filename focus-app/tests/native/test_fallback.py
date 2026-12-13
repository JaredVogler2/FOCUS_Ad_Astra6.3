"""A146. A requested accelerator can never be credited to an unsupported path."""

import sys
from types import SimpleNamespace

import pytest

from focus import native
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from tests.unit.test_engine_context import snapshot as admitted  # noqa: F401


def test_protocol_mismatch_uses_python(admitted, monkeypatch):  # noqa: F811
    monkeypatch.setitem(sys.modules, "focus_native", SimpleNamespace(PROTOCOL=native.PROTOCOL + 1))
    status = native.resolve_engine("native")
    assert status == {
        "requested": "native",
        "available": False,
        "used": "python",
        "reason": "NATIVE_PROTOCOL_MISMATCH",
        "protocol": native.PROTOCOL,
    }
    ctx = EngineContext.from_snapshot(admitted)
    _, plan, check = solve(ctx, max_moves=0, max_repairs=0, solver_enabled=False)
    assert check.valid and check.required_skips == 0
    assert plan.receipt["engine"]["used"] == "python"
    assert status["reason"] not in str(plan.receipt)


def test_missing_wheel_is_a_typed_fallback(monkeypatch):
    monkeypatch.setitem(sys.modules, "focus_native", None)
    assert native.resolve_engine("native")["reason"] == "NATIVE_UNAVAILABLE"
    assert native.resolve_engine("python")["reason"] is None
    with pytest.raises(ValueError, match="INVALID_ENGINE"):
        native.resolve_engine("unexpected")
