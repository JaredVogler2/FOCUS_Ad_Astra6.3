"""Create a local test season once per session, or reuse a supplied read-only test directory."""

from datetime import UTC, datetime
from pathlib import Path

from focus.clock import FixedClock
from focus.config import load_settings
from focus.runtime import build_services
from focus.web.app import create_app


def demo_app(path):
    settings = load_settings(
        {
            "FOCUS_RUNTIME_DIR": str(path),
            "FOCUS_MODE": "fixture",
            "FOCUS_ROLE": "web",
            "FOCUS_GRIDIRON_ENABLED": "true",
        }
    )
    return create_app(settings, clock=FixedClock(datetime(2026, 11, 15, 12, tzinfo=UTC)))


def prepare(path):
    from dataclasses import replace

    from focus.codec import strict_loads
    from focus.data.gridiron_inputs import FixtureInputs
    from focus.data.gridiron_setup import save_setup
    from focus.gridiron.league import build_setup
    from focus.gridiron.policy import GridironPolicy
    from focus.gridiron.worker import run_closed_weeks
    from focus.orchestration import weekly_services

    settings = load_settings({"FOCUS_RUNTIME_DIR": str(path), "FOCUS_ROLE": "gridiron"})
    svc = build_services(settings)
    folder = settings.app_root / "fixtures/gridiron"
    setup = build_setup(
        strict_loads((folder / "demo_league.json").read_bytes()),
        settings,
        GridironPolicy.from_policy(svc.policies.gridiron),
        identity_key=b"TEST-GRIDIRON-IDENTITY",
        authorities=FixtureInputs.from_directory(settings.scope_key, folder / "demo_history"),
    )
    assert save_setup(svc, setup) == "created"
    for index, day in enumerate(("2026-10-22", "2026-10-23", "2026-11-15")):
        at = datetime.fromisoformat(day + "T12:00:00Z")
        weekly = weekly_services(replace(svc, clock=FixedClock(at)), at)
        result = run_closed_weeks(
            at, weekly, "command|closed|" + day + "T12:00:00Z", rebuild=index == 1
        )
        assert len(result["weeks"]) == (10, 1, 2)[index]
        assert all(r["to_state"] == "CLOSED" and not r["guard_hits"] for r in result["weeks"])
    return Path(path)
