"""A timed first-cut rehearsal against real SQL and two isolated authorized browser sessions."""

from __future__ import annotations

import argparse
import platform
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from types import SimpleNamespace

from focus.codec import canonical_bytes
from focus.data.runtime_store import Pipelines, RuntimeRepositories
from focus.orchestration import PLAN_STEPS, Pipeline
from focus.pipeline_source import create_request
from focus.pipeline_status import _engineering, index_receipts
from focus.publication.dispatch import worker_dispatch_check
from focus.runtime import Services
from tests.integration.test_dispatch_accepted import _request

from .display import TEAM, display
from .replica import ROLE_NAMES, base, prepare, replica

SIGN_STEP = "sign_accept_executable"


def _interrupt_after_accept(point):
    if point == "accept":
        raise RuntimeError("simulated signer failure after durable acceptance")


def run_steps(roles, request, started, *, recover, replay=False):
    timings = {}
    cpu = process_time_ns()
    for spec in PLAN_STEPS:
        start = perf_counter_ns()
        service = roles[spec.role]
        repo = Pipelines(service.repositories.plans.store)
        saved = request if spec.role == "source" else repo.request(request.scope, request.pipeline_id)
        assert saved == request
        attempt = 1
        if recover and spec.name == SIGN_STEP:
            attempt += 1
            if not replay:
                interrupted = Pipeline(service, saved, checkpoint=_interrupt_after_accept)
                assert interrupted.run_role(step=SIGN_STEP)["code"] == "STEP_FAILED"
                assert not service.repositories.plans.head(request.scope, "EXECUTABLE")
                assert not any(e.topic == "plan.accepted" for e in interrupted.events())
                saved = repo.request(request.scope, request.pipeline_id)
                assert saved == request
        flow = Pipeline(service, saved)
        result = flow.run_role(step=spec.name)
        assert result["status"] == "ok", result
        assert result["completed"] == ([] if replay else [spec.name])
        timings[spec.name] = {
            "wall_ms": base.elapsed(start),
            "cumulative_ms": base.elapsed(started),
            "peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
            "attempts": attempt,
        }
        base.progress("replay" if replay else "cycle", spec.name, base.elapsed(started))
    report = Pipelines(roles["reader"].repositories.plans.store).status(
        request.scope, request.pipeline_id
    )
    assert report["state"] == "completed" and len(report["outbox"]) == len(PLAN_STEPS)
    assert report["engineering"]["within_target"] is None
    steps = flow.steps()
    assert len(steps) == len(PLAN_STEPS)
    assert all(s.status == "completed" and s.attempts == timings[s.name]["attempts"] for s in steps)
    assert sum(e.topic == "plan.accepted" for e in flow.events()) == 2
    return (
        {
            "wall_ms": base.elapsed(started),
            "cpu_ms": (process_time_ns() - cpu) // 1_000_000,
            "steps": timings,
        },
        report,
        steps,
    )


def dispatch(app, plan_id):
    rows = app.repositories.plans.read_model(app.settings.scope_key, plan_id)
    assignments = sorted(
        (
            a
            for a in rows["PlanAssignment"]
            if a["Team"] == TEAM and a["ShiftNumber"] == 1 and str(a["ShiftDate"]) == "2026-10-26"
        ),
        key=lambda a: (a["StartUtc"], a["AssignmentId"]),
    )
    ids = [SimpleNamespace(id=a["AssignmentId"]) for a in assignments]
    assert len(ids) == 36
    checks = worker_dispatch_check(app, _request(app, plan_id, ids, TEAM))
    return rows, checks["checks"]


def observed(request, receipts, report, at):
    # Join a real browser observation into a copy. Never revise pipeline history.
    observed = dict(receipts["project_executable"], authorized_display_utc=at.isoformat())
    result = _engineering(
        request, dict(receipts, project_executable=observed), report["projection_status"]["EXECUTABLE"]
    )
    assert result["within_target"] is True and result["display_by_shift_start"] is True, result
    return result


def _run(cfg, stores, policies, clock, path, progress, out, recover):
    from .audit import verify

    roles = {
        name: Services(
            replace(cfg, role="web" if name == "reader" else name),
            clock,
            RuntimeRepositories(store),
            policies,
        )
        for name, store in stores.items()
    }
    request = create_request(
        roles["source"],
        "first-shift-26",
        cutoff=clock.cut,
        stage_receipt=path,
        max_moves=0,
        solver_enabled=False,
    )
    timed, report, steps = run_steps(roles, request, clock.start, recover=recover)
    app = roles["app"]
    _, receipts = index_receipts(app, request, steps)
    signed = receipts[SIGN_STEP]
    assert signed["recovered_from"] == ("READ_MODEL" if recover else None)
    assert not report["window"]["late"]
    start = perf_counter_ns()
    model, checks = dispatch(app, report["executable_plan_id"])
    timed["dispatch_ms"] = base.elapsed(start)
    base.progress("dispatch", len(checks), base.elapsed(clock.start))
    browser = display(stores["reader"], clock, out, report, model, checks, signed["manifest_sha"])
    timed["lead"] = observed(request, receipts, report, browser["lead"]["observed_utc"])
    timed["manager"] = observed(request, receipts, report, browser["manager"]["observed_utc"])
    timed["wall_through_browser_shutdown_ms"] = base.elapsed(clock.start)
    assert timed["wall_through_browser_shutdown_ms"] <= 900_000
    again, previous, replayed = run_steps(
        roles,
        request,
        perf_counter_ns(),
        recover=recover,
        replay=True,
    )
    assert previous == report and steps == replayed
    audit = verify(roles, report, receipts, checks, progress)
    return {
        "synthetic": True,
        "environment": {
            "python": platform.python_version(),
            "packages": {k: version(k) for k in ("pymssql", "playwright", "Flask")},
            "cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
            "memory_max": Path("/sys/fs/cgroup/memory.max").read_text().strip(),
        },
        "sql_roles": ROLE_NAMES,
        "policy_sha": policies.planning.semantic_sha,
        "pipeline": {
            "id": request.pipeline_id,
            "source_run_id": report["source_run_id"],
            "steps_sha": {s.name: s.output_sha for s in steps},
            "window": report["window"],
            "engineering": report["engineering"],
        },
        "recovered": recover,
        "timed": timed,
        "browser": browser,
        "same_key_replay": again,
        "verification": audit,
        "total_through_replay_and_audit_ms": base.elapsed(clock.start),
        "peak_runner_kib": getrusage(RUSAGE_SELF).ru_maxrss,
        "images": {p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(out.glob("*.png"))},
    }


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--recover", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as tmp:
        start = perf_counter_ns()
        cfg, policies, _, cut, progress = prepare(Path(tmp))
        with replica(cfg, cut, reuse=args.recover) as (cfg, stores, clock, path):
            wall = datetime.now(UTC)
            result = _run(cfg, stores, policies, clock, path, progress, out, args.recover)
            result["replica_setup_ms"] = (clock.start - start) // 1_000_000
            result["host_utc_after_producer_receipts"] = wall
            result["host_utc_after_audit"] = datetime.now(UTC)
    (out / "result.json").write_bytes(canonical_bytes(result) + b"\n")
    base.progress("validated", out)


if __name__ == "__main__":
    main()
