"""A crash at the retry limit must leave recoverable evidence, never a fourth solve."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus import workers
from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import strict_loads
from focus.data.sql import SqlError
from focus.pipeline_source import create_request
from tests.integration.test_pipeline_flow import progress, setup, worker


class _Crash(BaseException):
    pass


def _after(seconds):
    return FixedClock(FIXTURE_CLOCK.now() + timedelta(seconds=seconds))


def _three_signers(ctx, point, final_error):
    for index in range(3):

        def crash(stage, index=index):
            if stage == ("sign" if index < 2 else point):
                raise _Crash if index < 2 else final_error

        owner = worker(ctx, "signer", clock=_after(index * 6), lease_seconds=5, checkpoint=crash)
        if index == 2 and final_error is TimeoutError:
            result = owner.run_role(step="sign_accept_executable")
            assert result["status"] == "ok", result
        else:
            with pytest.raises(_Crash):
                owner.run_role(step="sign_accept_executable")
        assert owner.steps()[4].attempts == index + 1


@pytest.mark.parametrize("fault", [_Crash, TimeoutError])
def test_finalized_last_attempt_recovers_receipt_and_never_solves_again(tmp_path, monkeypatch, fault):
    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager")
    plans = ctx[0].repositories.plans

    def forbidden(*a, **kw):
        pytest.fail("terminal signer attempted a solve or snapshot read")

    monkeypatch.setattr("focus.data.snapshot_store.Snapshots.get", forbidden)
    monkeypatch.setattr("focus.pipeline_schedule.schedule_step", forbidden)
    _three_signers(ctx, "finalize", fault)
    head = plans.head(ctx[1].scope, "EXECUTABLE")
    assert head.version == 1
    monkeypatch.setattr(plans, "finalize", forbidden)
    signer = worker(ctx, "signer", clock=_after(18))
    for _ in range(2):
        assert signer.run_role(step="sign_accept_executable")["status"] == "ok"
    sign = signer.steps()[4]
    assert sign.status == "completed" and sign.attempts == 3
    assert strict_loads(sign.receipt)["recovered_from"] == "COMPLETION"
    assert signer.status()["executable_plan_id"] == head.plan_id
    assert signer.status()["window"]["plan_and_dashboard_ready_utc"] == "2026-10-26T10:00:12Z"
    assert len([e for e in signer.events() if e.topic == "plan.accepted"]) == 1
    assert plans.head(ctx[1].scope, "EXECUTABLE") == head


def test_unfinalized_last_claim_is_exhausted(tmp_path):
    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager")
    _three_signers(ctx, "accept", _Crash)
    signer = worker(ctx, "signer", clock=_after(18))
    with pytest.raises(SqlError, match="EXHAUSTED"):
        signer.run_role(step="sign_accept_executable")
    sign = signer.steps()[4]
    assert sign.status == "failed" and sign.error_code == "EXHAUSTED" and sign.attempts == 3
    assert not ctx[0].repositories.plans.head(ctx[1].scope, "EXECUTABLE")
    assert not any(e.topic == "plan.accepted" for e in signer.events())


def test_recovery_after_third_crash_still_authenticates_and_guards_shift(tmp_path):
    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager")
    _three_signers(ctx, "finalize", _Crash)
    signer = worker(ctx, "signer", clock=_after(18))
    head = ctx[0].repositories.plans.head(signer.scope, "EXECUTABLE")
    store = signer.store.store
    with store.transaction("publication:" + signer.scope) as doc:
        doc["plans"][head.plan_id]["signature"] = "A" * 43 + "="
    assert signer.run_role(step="sign_accept_executable")["status"] == "error"
    assert not any(e.topic == "plan.accepted" for e in signer.events())
    # Even if the original receipt is irrecoverable a new key may not replace
    # the finalized plan. Close independent forecast steps to isolate this guard.
    with store.transaction("pipelines:" + signer.scope) as state:
        run = state["runs"][signer.pid]
        run["status"] = "failed"
        assert run.get("executable_plan_id") is None
    other = create_request(ctx[0], "other")
    with pytest.raises(SqlError, match="SHIFT_ALREADY_PLANNED"):
        worker((ctx[0], other), "source").ensure_pipeline()
    assert worker(ctx, "source").ensure_pipeline()


def test_expired_worker_closes_even_for_deferred_kind(tmp_path):
    svc = setup(tmp_path)[0]
    svc = replace(svc, settings=replace(svc.settings, role="app"))
    repo = svc.repositories.worker_runs
    repo.clock = FIXTURE_CLOCK
    job, _ = workers.enqueue("scenario", svc.settings.scope_key, "last", {}, "planner", services=svc)
    for i in range(3):
        old = workers.claim_run(svc, "app", job.run_id, owner=str(i))
        repo.clock = FixedClock(old.until + timedelta(seconds=1))
    done = workers.run_once(svc, "app")
    assert done.status == "failed" and done.error_code == "EXHAUSTED" and done.attempts == 3
    assert workers.run_once(svc, "app") is None
