"""Exercise the isolated weekly host through the real synthetic inputs."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from focus import cli, workers
from focus.clock import FixedClock
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.sql import SqlError
from focus.gridiron.worker import run_closed_weeks
from focus.orchestration import PLAN_STEPS, Pipeline, weekly_services, weekly_step
from focus.pipeline_source import create_request
from focus.runtime import build_services

AT = datetime.fromisoformat("2026-10-22T12:00:00Z")


@pytest.fixture
def services(tmp_path, monkeypatch):
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("FOCUS_ROLE", "gridiron")
    cfg = load_settings()
    spec = cfg.app_root / "fixtures/gridiron/demo_league.json"
    assert cli.gridiron_league(["--setup", str(spec)])["result"] == "created"
    return build_services(cfg, clock=FixedClock(AT))


def test_crash_resume_and_close_retry(services, monkeypatch):
    class Crash(BaseException):
        pass

    def crash(point):
        if point == "game_committed":
            raise Crash

    svc = weekly_services(services, AT, checkpoint=crash)
    first = svc.setup.weeks[0]
    key = "weekly-crash"
    with pytest.raises(Crash):
        run_closed_weeks(AT, svc, key, only=first.iso_week)
    head = svc.weeks.week(first.id)
    assert head.state == "RATING_FROZEN" and head.revision == 1
    committed = svc.current(1)
    assert len(committed) == 1
    with pytest.raises(SqlError, match="GRIDIRON_WEEK_BUSY"):
        run_closed_weeks(AT, svc, key, only=first.iso_week)
    later = replace(svc, now=lambda: AT + timedelta(hours=1), checkpoint=None, owner="other-worker")
    advance = later.weeks.advance_week
    stamps = []

    def race(*args):
        stamps.append(args[2])
        if len(stamps) == 1:
            raise SqlError("GRIDIRON_VERSION_CONFLICT", 52020)
        return advance(*args)

    monkeypatch.setattr(later.weeks, "advance_week", race)
    receipt = run_closed_weeks(AT, later, key, only=first.iso_week)
    assert stamps == ["SIMULATED", "SIMULATED", "CLOSED"]
    assert len(later.current(1)) == 3 and later.current(1)[0] == committed[0]
    assert receipt["weeks"][0]["games_by_outcome"] == {"SIMULATED": 3}
    assert later.weeks.week_run(first.id, key).attempts == 2
    store = services.repositories.plans.store
    slot = "gridiron:" + svc.scope
    before = store.revision_id(slot)
    assert receipt == run_closed_weeks(AT, later, key, only=first.iso_week)
    assert store.revision_id(slot) == before
    game = committed[0]
    replay = cli.gridiron_replay(["--fixture", game.spec.id, "--revision", "1"])
    assert replay["status"] == "ok" and replay["box_sha"] == game.box_sha


def test_due_previous_and_watermark_gates(services, monkeypatch):
    svc = weekly_services(services, AT)
    first, second = svc.setup.weeks[:2]
    for at, w, code in (
        (first.start_utc - timedelta(seconds=1), first, "CUTOFF_NOT_REACHED"),
        (AT, second, "PREVIOUS_WEEK_OPEN"),
        (AT, first, "EVALUATE_PENDING"),
    ):
        if code == "EVALUATE_PENDING":
            monkeypatch.setattr(type(svc.reader.inputs), "evaluate_watermark", lambda *args: None)
        result = run_closed_weeks(at, svc, code, only=w.iso_week)
        assert result["not_due"] == [{"week": w.iso_week, "reason": code}]
        assert not svc.weeks.week(w.id).revision
        assert svc.weeks.week_run(w.id, code).status == "not_due"


def test_worker_queue_roundtrip_and_ownership(services, monkeypatch):
    args = ["--week", "2026-W33", "--enqueue", "--as-of", "2026-10-22T12:00:00Z"]
    assert cli.gridiron_week(args)["code"] == "ROLE_MISMATCH"
    monkeypatch.setenv("FOCUS_ROLE", "app")
    pending = cli.gridiron_week(args)
    assert pending["created"] and not cli.gridiron_week(args)["created"]
    result = workers.run_once(services, "gridiron")
    assert result.status == "completed" and result.run_id == pending["run_id"]
    assert strict_loads(result.result_receipt)["weeks"][0]["week"] == "2026-W33"
    assert workers.run_once(services, "gridiron") is None
    assert cli.gridiron_replay(["--fixture", "GFX-" + "0" * 64])["code"] == "ROLE_MISMATCH"


def test_disabled_unconfigured_and_invalid_inputs(tmp_path, monkeypatch):
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("FOCUS_ROLE", "gridiron")
    svc = build_services(load_settings())
    assert cli.gridiron_week(["--closed"])["not_due"][0]["reason"] == "GRIDIRON_SETUP_REQUIRED"
    for args in (
        [],
        ["--closed", "--week", "2026-W40"],
        ["--week", "2026-W99"],
        ["--closed", "--as-of", "2026-10-22"],
    ):
        assert cli.gridiron_week(args)["status"] == "invalid"
    assert cli.gridiron_replay(["--fixture", "GFX-bad"])["status"] == "invalid"
    assert cli.gridiron_erase(["--player", "p", "--request-id", "r"])["code"] == "ROLE_MISMATCH"
    disabled = replace(svc, settings=replace(svc.settings, gridiron_enabled=False))
    assert weekly_step(disabled, AT, "test", "PIPELINE")["not_due"][0]["reason"] == "GRIDIRON_DISABLED"
    assert not list(tmp_path.iterdir())


def test_manufacturing_site_does_not_open_other_sites_league(tmp_path, monkeypatch):
    cfg = load_settings({"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    services = build_services(replace(cfg, scope_key=cfg.scope_key + ":OTHER"))

    def forbidden(*args, **kwargs):
        pytest.fail("manufacturing-only pipeline opened the demo roster")

    monkeypatch.setattr("focus.data.gridiron_inputs.FixtureInputs.from_directory", forbidden)
    reply = weekly_step(services, AT, "test", "PIPELINE")
    assert reply == {
        "status": "ok",
        "weeks": [],
        "not_due": [{"week": "*", "reason": "GRIDIRON_SETUP_REQUIRED"}],
    }
    with pytest.raises(ValueError, match="SCOPE_MISMATCH"):
        spec = strict_loads((cfg.app_root / "fixtures/gridiron/demo_league.json").read_bytes())
        weekly_services(services, AT, inputs=object(), spec=spec)
    assert not list(tmp_path.iterdir())


def test_gridiron_never_blocks_focus(tmp_path, monkeypatch):
    cfg = load_settings({"FOCUS_ROLE": "evaluator", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    service = build_services(cfg)
    request = create_request(service, "isolation", part="evaluate")
    host = Pipeline(service, request)
    assert all(s.role != "gridiron" for s in PLAN_STEPS)
    assert host.specs[-1].allow_failure and not host.specs[-1].in_window
    # Isolate the orchestration contract from the evaluation fixture. Real
    # observations and grading have their own independent integration tests.
    original = Pipeline._dispatch

    def fault(self, lease, inputs):
        if lease.step == "gridiron_week":
            raise SqlError("GRIDIRON_SIM_INVARIANT", 52033)
        return {"status": "ok", "step": lease.step}

    monkeypatch.setattr(Pipeline, "_dispatch", fault)
    assert host.run_role()["status"] == "ok"
    completed = host.steps()[:2]
    assert all(x.status == "completed" for x in host.steps()[:2])
    weekly = Pipeline(replace(service, settings=replace(cfg, role="gridiron")), request)
    weekly.run_role()
    assert host.steps()[:2] == completed
    assert host.steps()[-1].status != "completed"
    monkeypatch.setattr(Pipeline, "_dispatch", original)


def test_expired_correction_changes_nothing_and_same_key_keeps_first_cut(services, monkeypatch):
    from focus.gridiron import worker

    svc = weekly_services(services, AT)
    first = svc.setup.weeks[0]
    key = "closed-week-1"
    receipt = run_closed_weeks(AT, svc, key, only=first.iso_week)
    store = services.repositories.plans.store
    slot = "gridiron:" + svc.scope
    before = store.revision_id(slot)
    original = worker._evidence

    def changed(*args):
        return replace(original(*args), inputs_sha="e" * 64)

    monkeypatch.setattr(worker, "_evidence", changed)
    assert run_closed_weeks(AT, svc, key, only=first.iso_week) == receipt
    late = AT + timedelta(days=40)
    ignored = run_closed_weeks(late, svc, "too-late", only=first.iso_week, rebuild=True)
    assert ignored["not_due"] == [{"week": first.iso_week, "reason": "LATE_CORRECTION_IGNORED"}]
    assert ignored["weeks"] == []
    assert store.revision_id(slot) == before
    assert svc.weeks.week(first.id).revision == 1


def test_optional_step_not_registered_when_disabled(tmp_path):
    settings = load_settings(
        {
            "FOCUS_GRIDIRON_ENABLED": "false",
            "FOCUS_ROLE": "evaluator",
            "FOCUS_RUNTIME_DIR": str(tmp_path),
        }
    )
    svc = build_services(settings)
    request = create_request(svc, "disabled", part="evaluate")
    assert [step.name for step in Pipeline(svc, request).specs] == ["collect_observations", "evaluate"]
