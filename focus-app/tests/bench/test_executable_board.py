"""A lead sees a checked, scoped board before forecast. Manager evidence stays separate."""

from copy import deepcopy
from dataclasses import replace

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.runtime import build_services
from focus.simulation import benchmark_pipeline as pipeline
from focus.web import security
from tests.bench.test_benchmark_cycle import _stores
from tools import benchmark_board as board
from tools import benchmark_cycle as cycle
from tools import benchmark_display as display


def test_early_board_fixture_cycle(tmp_path, monkeypatch):
    """Only the SQL connection/roles are emulated. Use real fixture dispatch and Chromium."""
    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    cfg = replace(cfg, scope_key=cfg.scope_key + ":1")
    svc = build_services(cfg)
    monkeypatch.setattr(cycle, "_stage", lambda *args: None)
    monkeypatch.setattr(board, "TEAM", "PROD-A")
    monkeypatch.setattr(pipeline, "BOARD_TEAM", "PROD-A")
    monkeypatch.setattr(board, "_verify_reader", lambda *args: None)
    monkeypatch.setattr(
        display,
        "verify_display",
        lambda store, settings, policies, clock, report, size: display._observe(
            replace(svc, settings=settings, clock=clock), report, size
        ),
    )
    original = security.DEMO_PERSONAS
    calls = []

    def emulate(store, role, payload, timeout, home, observe):
        calls.append((role, payload["step"]))
        settings = replace(cfg, role=role if role != "reader" else "web")
        worker = replace(
            svc, settings=settings, clock=cycle._Clock(payload["cutoff"], payload["start"])
        )
        data = cycle._work(worker, dict(payload, role=role))
        return strict_loads(
            canonical_bytes({"peak_rss_mb": cycle.peak_rss_mb(), "inserts": [], "data": data})
        )

    monkeypatch.setattr(cycle, "_call", emulate)
    sample = cycle.execute(
        cfg,
        svc.policies,
        _stores(cfg),
        FIXTURE_CLOCK.now(),
        (),
        runtime_limit=120,
        progress=None,
        options={
            "sample": 1,
            "size": 6,
            "solver": "off",
            "max_moves": 0,
            "budget_seconds": None,
            "observe_board": True,
        },
    )
    assert security.DEMO_PERSONAS is original
    assert calls.count(("reader", "board_display")) == calls.count(("app", "board_dispatch")) == 1
    assert sample["same_key_replay"]["unchanged"] and sample["recovered"]
    pipeline._check_steps(sample)
    # The default 6-aircraft fixture starts at the shift itself. Its lead
    # observation must be marked late even if it takes less than 900 seconds.
    assert sample["executable_board"]["team"] == "PROD-A"
    pipeline.validate_board(sample)
    b = sample["executable_board"]
    assert b["checked"] > 0 and b["counts"]["unchecked"] == 0
    assert b["engineering"]["within_target"] and not b["engineering"]["display_by_shift_start"]
    assert b["observed_utc"] < sample["display"]["observed_utc"]
    assert "ASG-" not in str(b) and "DEMO-A" not in str(b)
    for path, value in (
        (("executable_board", "manifest_sha"), "b" * 64),
        (("executable_board", "observed_utc"), sample["display"]["observed_utc"]),
        (("executable_board", "counts", "unchecked"), 1),
        (("executable_board", "engineering", "within_target"), False),
        (("timings", "board_display", "role"), "app"),
        (("timings", "board_dispatch", "wall_ms"), sample["total_ms"]),
        (("timings", "schedule_forecast", "cumulative_ms"), 0),
        (("timings", "display", "cumulative_ms"), 0),
    ):
        changed = deepcopy(sample)
        cursor = changed
        for name in path[:-1]:
            cursor = cursor[name]
        cursor[path[-1]] = value
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            pipeline.validate_board(changed)


def test_board_refuses_fallback_forecast_and_broad_grants(tmp_path):
    svc = build_services(load_settings({"FOCUS_ROLE": "web", "FOCUS_RUNTIME_DIR": str(tmp_path)}))
    with pytest.raises(ValueError, match="DISPOSABLE_READER_REQUIRED"):
        board.observe_board(svc, {}, {})
    with pytest.raises(ValueError, match="BOARD_PHASE_MISMATCH"):
        board._ready({"scope": "fixture", "forecast_plan_id": "later"}, "fixture")
    user = security._demo(board._PERSONA, "team_lead", team=board.TEAM)
    ctx = {
        "identity": security.public_identity(user),
        "scope": security.public_scope(user),
        "mode": "fixture",
        "scope_key": "fixture",
    }
    for override in (
        {"scope": dict(ctx["scope"], all_teams=True)},
        {"scope": dict(ctx["scope"], teams=[board.TEAM, "PROD-02"])},
        {"identity": dict(ctx["identity"], grants=["reader", "team_lead", "manager"])},
    ):
        with pytest.raises(ValueError, match="RESTRICTED_LEAD_REQUIRED"):
            board._verify_binding(ctx | override, {}, {"scope": "fixture"}, {})


def test_render_and_api_must_match_the_independent_dispatch_projection():
    action = {
        "team": board.TEAM,
        "shift_id": "S1",
        "assignment_id": "assignment",
        "job": "job",
        "line": 1,
        "soi": "SOI",
        "rank": 1,
        "start": "start",
        "end": "end",
        "checked_at": "check",
        "dispatchable": False,
        "reasons": ["PREDECESSOR_OPEN"],
        "conditional": False,
        "crew_count": 1,
        "crew": [{"person_id": "person", "display_name": "name", "synthetic": False}],
    }
    row = {
        "id": "assignment",
        "job": "job",
        "line": 1,
        "soi": "SOI",
        "rank": 1,
        "times": ["start", "end"],
        "crew": [["person", "name"]],
        "state": "waiting",
        "reasons": ["PREDECESSOR_OPEN"],
    }
    expected = {
        "shift_id": "S1",
        "checked": 1,
        "counts": {"actions": 1},
        "actions_sha": content_sha256(
            [
                (
                    "assignment",
                    "job",
                    1,
                    "SOI",
                    "start",
                    "end",
                    ["person"],
                    1,
                    False,
                    ["PREDECESSOR_OPEN"],
                    "check",
                )
            ]
        ),
    }
    data = {"actions": [action], "counts": expected["counts"]}
    board._verify_rows(data, [row], expected)
    for field, value in (
        ("times", ["end", "start"]),
        ("crew", [["other", "name"]]),
        ("rank", 2),
        ("state", "dispatchable"),
        ("reasons", []),
    ):
        with pytest.raises(ValueError, match="BOARD_RENDER_MISMATCH"):
            board._verify_rows(data, [row | {field: value}], expected)
    # A matching forged API and DOM pair must still fail the app-side proof.
    tampered = dict(data, actions=[dict(action, dispatchable=True, reasons=[])])
    with pytest.raises(ValueError, match="BOARD_DISPATCH_MISMATCH"):
        board._verify_rows(tampered, [dict(row, state="dispatchable", reasons=[])], expected)
