"""Instrumentation only. Require the same privileges, requests, metadata and outputs."""

from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, strict_loads
from tools import benchmark_cycle as cycle

runner = import_module("evidence.30.resident_cut.runner")
observe = import_module("evidence.30.resident_cut.observe")


def test_insert_count_and_data_roundtrip_without_worker_metadata_or_credentials(monkeypatch):
    counts = {}
    data = {"hash": "original"}
    inserts = {"one": {"orders": 5}}
    response = {"data": data, "inserts": inserts}
    monkeypatch.setattr(cycle, "_worker", lambda *args: (data, inserts))

    def call(store, role, payload):
        result, written = cycle._worker(payload)
        return strict_loads(canonical_bytes({"data": result, "inserts": written}))

    monkeypatch.setattr(cycle, "_call", call)
    with observe.instrument(), runner.observers(counts):
        assert cycle._call(None, "app", {"step": "one", "password": "private"}) == response
        with pytest.raises(ValueError):
            cycle._call(None, "app", {"step": "one"})
    assert cycle._call is call
    assert counts["one"].keys() == {"calls", "process_ns"}
    assert b"private" not in canonical_bytes(counts)
    assert data == {"hash": "original"}


@pytest.mark.parametrize(
    "role,step,suffix",
    [
        ("reader", "board_display", "board_time.compare"),
        ("reader", "display", "board_time.compare"),
        ("signer", "sign_accept_forecast", "resident_cut.observe"),
        ("source", "acquire_admit", "resident_cut.observe"),
        ("app", "audit", "resident_cut.observe"),
    ],
)
def test_child_routing_retains_environment_role_and_timeout(monkeypatch, role, step, suffix):
    request = {"role": role, "step": step}
    home, env = Path("private"), {"FOCUS_ROLE": "web" if role == "reader" else role}

    def launch(*args, **kwargs):
        assert args == (request, home, 40, None)
        assert kwargs == {"module": "evidence.30." + suffix, "env": env}
        return "result"

    monkeypatch.setattr(cycle, "_child", launch)
    with runner.observers({}):
        assert (
            cycle._child(request, home, 40, None, module="tools.benchmark_cycle", env=env) == "result"
        )
        with pytest.raises(ValueError):
            cycle._child(request, home, 40, None, module="unknown", env=env)
    assert cycle._child is launch


def test_traced_file_probe_includes_retained_data_and_graph_limit():
    data = strict_loads(Path(__file__).with_name("memory-45e0c5c.json").read_bytes())
    assert data["commit"].startswith("45e0c5c") and data["dirty"] is False
    b = data["graph_bytes"]
    assert b["entries"] == data["producer"]["prior"]["compiled"] == 102
    assert b["retained"] < b["charged"] == data["producer"]["prior"]["charged_bytes"]
    assert b["charged"] < b["budget"] == 16 << 20
    assert 0 < b["live_at_return"] <= b["peak"]
    assert b["peak"] + b["charged"] < b["payload_limit"] == 512 << 20
