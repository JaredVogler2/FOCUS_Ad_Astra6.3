"""A lead sees a checked, scoped board before forecast. Manager evidence stays separate."""


import pytest

from focus.codec import content_sha256
from focus.config import load_settings
from focus.runtime import build_services
from focus.web import security
from tools import benchmark_board as board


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
