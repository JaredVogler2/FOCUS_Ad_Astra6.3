"""Run one synthetic first shift through twelve real planning steps and replay its key."""

from __future__ import annotations

import argparse
import os
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from importlib import import_module
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from shutil import copytree
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

from focus.calendar import ShiftPolicy
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.runtime_store import Pipelines, RuntimeRepositories
from focus.orchestration import PLAN_STEPS, Pipeline
from focus.pipeline_source import create_request
from focus.runtime import Services
from focus.validation.plan import ARTIFACT_CHECKS, REQUIRED_CHECKS

base = import_module("evidence.17.fleet.trial")
checks = import_module("evidence.19.fleet.trial")


class TrialClock:
    """Anchor real elapsed time to a synthetic shift, including the source pull."""

    def __init__(self, cut):
        self.cut = cut
        self.start = perf_counter_ns()

    def now(self):
        return self.cut + timedelta(microseconds=(perf_counter_ns() - self.start) // 1000)


def elapsed(start):
    return (perf_counter_ns() - start) // 1_000_000


def progress(*parts):
    print(*parts, file=sys.stderr, flush=True)


def cycle(roles, request, *, replay, started):
    timings = {}
    cpu = process_time_ns()
    for spec in PLAN_STEPS:
        start = perf_counter_ns()
        service = roles[spec.role]
        if spec.role == "source":
            saved = request
        else:
            repo = Pipelines(service.repositories.plans.store)
            saved = repo.request(request.scope, request.pipeline_id)
            assert saved == request
        flow = Pipeline(service, saved)
        result = flow.run_role(step=spec.name)
        if result["status"] != "ok":
            raise ValueError(
                spec.name, result.get("code"), [(s.name, s.status, s.error_code) for s in flow.steps()]
            )
        assert result["completed"] == ([] if replay else [spec.name])
        timings[spec.name] = {
            "wall_ms": elapsed(start),
            "cumulative_ms": elapsed(started),
            "peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
        }
        progress("replay" if replay else "cold", spec.name, timings[spec.name]["cumulative_ms"])
    timed = {
        "wall_ms": elapsed(started),
        "role_cpu_ms": (process_time_ns() - cpu) // 1_000_000,
        "steps": timings,
    }
    report = Pipelines(roles["reader"].repositories.plans.store).status(
        request.scope, request.pipeline_id
    )
    assert report["state"] == "completed" and len(report["outbox"]) == 12
    assert report["engineering"]["within_target"] is None
    assert all(s["attempts"] == 1 and s["status"] == "completed" for s in report["steps"])
    assert len([e for e in flow.events() if e.topic == "plan.accepted"]) == 2
    return timed, report, flow.steps()


def verify(roles, request, report, steps):
    receipts = {s.name: strict_loads(s.receipt) for s in steps}
    scope = request.scope
    app = roles["app"].repositories.plans
    source = receipts["acquire_admit"]
    assert source["census"]["lines"] == 50
    assert source["datasets"]["master_task_list"]["rows"] == 800
    results = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        suffix = purpose.lower()
        solved = receipts["schedule_" + suffix]
        cand = solved["candidate_id"]
        pre = receipts["validate_" + suffix]
        stage = receipts["stage_readback_" + suffix]
        signed = receipts["sign_accept_" + suffix]
        project = receipts["project_" + suffix]
        assert solved["jobs"] == 800 and solved["snapshot_id"] == source["snapshot_id"]
        assert solved["source_run_id"] == source["source_run_id"]
        assert pre["candidate_id"] == stage["candidate_id"] == cand
        assert pre["content_sha"] == stage["content_sha"] == signed["content_sha"]
        assert project["verified"] and project["rehashed_sha"] == signed["manifest_sha"]
        assert project["plan_id"] == signed["plan_id"] == report[suffix + "_plan_id"]
        assert signed["head_version"] == 1 and signed["current"] and signed["finalized_at_utc"]
        assert app.head(scope, purpose).plan_id == signed["plan_id"]
        counts = signed["row_counts"]
        assert counts["PlanAssignment"] == solved["assignments"] > 0
        assert counts["PlanDuty"] == solved["duties"] > 0
        assert counts["PlanCrewMember"] >= counts["PlanAssignment"]
        assert counts["PlanJobDisposition"] == sum(solved["dispositions"].values()) == 800
        assert counts["PlanAircraftOutcome"] == 50
        assert solved["objective"]["aircraft"] == 50
        assert solved["search"]["max_moves"] == 0
        if purpose == "EXECUTABLE":
            assert signed["goals"] and signed["units"]
        else:
            assert not signed["goals"] and not signed["units"]
            assert signed["delivery_observations"] == 50
        valid = {}
        for key, kind, identity in (
            ("candidate", "FINAL", solved["validation"]["id"]),
            ("serialized", "FINAL", pre["validation_id"]),
            ("detached", "DETACHED", pre["detached_validation_id"]),
            ("readback", "READBACK", stage["readback_validation_id"]),
        ):
            proof = app.validation(scope, identity)
            assert proof.kind == kind and proof.snapshot_sha == source["snapshot_sha"]
            assert proof.stage_id == (stage["stage_id"] if kind == "READBACK" else None)
            groups = REQUIRED_CHECKS if key == "candidate" else ARTIFACT_CHECKS
            if key != "candidate":
                assert proof.content_sha == stage["content_sha"]
            valid[key] = checks.check(proof, groups, cand)
            valid[key]["items"] = proof.check_counts
        results[purpose] = {
            "candidate_id": cand,
            "decision_digest": solved["decision_digest"],
            "worker_run_id": solved["worker_run_id"],
            "worker_ms": solved["timings_ms"],
            "dispositions": solved["dispositions"],
            "objective": solved["objective"],
            "planning": solved["planning"],
            "search": solved["search"],
            "published": signed,
            "project": project,
            "checks": valid,
        }
    return {"source": source, "results": results}


def run(cfg, policies, stores, cut, path, preparation_ms):
    clock = TrialClock(cut)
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
        "p20-first-shift",
        cutoff=cut,
        stage_receipt=path,
        max_moves=0,
        solver_enabled=False,
    )
    cold, report, steps = cycle(roles, request, replay=False, started=clock.start)
    replay, again, repeated = cycle(roles, request, replay=True, started=perf_counter_ns())
    assert report == again and steps == repeated
    verified = verify(roles, request, report, steps)
    return {
        "synthetic": True,
        "backend": "sql_replica" if path else "fixture",
        "profile": base.PROFILE.parameters(),
        "aircraft": 50,
        "jobs": 800,
        "setup_ms_excluded": preparation_ms,
        "cold": cold,
        "idempotent_replay": replay,
        "unchanged_steps_and_report": True,
        "report_sha": content_sha256(report),
        "window": report["window"],
        "engineering": report["engineering"],
        "outbox": report["outbox"],
        "pipeline_id": request.pipeline_id,
        "scope": request.scope,
        "peak_kib_after_audit": getrusage(RUSAGE_SELF).ru_maxrss,
        **verified,
    }


@contextmanager
def replica(root, cfg):
    """Use only the disposable loopback store and each role's isolated SQL user."""
    from focus.data.sql import SqlConnectionFactory
    from focus.data.sql_store import SqlStore
    from focus.economics.rate_table_store import RateTableStore
    from tests.integration.test_economics_admission import _replica_empty_receipt
    from tests.integration.test_rate_table_sql import _load
    from tests.sql.test_pipeline_grants import _ROLES, _Principal
    from tools.load_source_replica import load

    if os.environ.get("FOCUS_CONTRACT_SQL") != "1":
        raise ValueError("DISPOSABLE_REPLICA_REQUIRED")
    target = import_module("evidence.04.rehearse").settings(os.environ)
    copytree(target.app_root / "schema", root / "schema")
    counts = load(replace(target, app_root=root, env="test"), cfg.scenario_id)
    assert counts["master_task_list"] == 800
    progress("replica populated", sum(counts.values()), "rows")
    settings = replace(cfg, scope_key=cfg.scope_key + ":" + uuid4().hex)
    admin = SqlStore(SqlConnectionFactory(target))
    rates = RateTableStore(admin)
    table = _load(rates, settings.scope_key)
    rates.activate(settings.scope_key, table.rate_table_id, 0, "D-31")
    path = _replica_empty_receipt(admin, settings, root / "stage.json")
    names = {s.role: _ROLES[s.role] for s in PLAN_STEPS}
    names["reader"] = "focus_app_reader"
    users = {name: "fleet20_" + uuid4().hex for name in names}
    with admin.transaction() as cur:
        for name, user in users.items():
            cur.execute(
                f"CREATE USER [{user}] WITHOUT LOGIN; ALTER ROLE [{names[name]}] ADD MEMBER [{user}]"
            )
    try:
        stores = {name: _Principal(admin, user) for name, user in users.items()}
        source = stores["source"]
        factory = source.factory

        def source_reader():
            connection = factory.connect_reader()
            try:
                with connection.cursor() as cur:
                    cur.execute(f"EXECUTE AS USER = '{source.user}'")
                    cur.execute("SELECT IS_ROLEMEMBER('focus_source_worker'),USER_NAME()")
                    assert cur.fetchone() == (1, source.user)
            except BaseException:
                connection.close()
                raise
            return connection

        source.factory = SimpleNamespace(
            settings=factory.settings, connect=factory.connect, connect_reader=source_reader
        )
        yield settings, stores, path
    finally:
        with admin.transaction() as cur:
            for user in users.values():
                cur.execute(f"DROP USER [{user}]")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sql", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise ValueError("Assertions required")
    started = perf_counter_ns()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        cfg, policies, store, cuts = base.setup(root / "runtime")
        cut = cuts[0]
        zone = ZoneInfo(ShiftPolicy.from_policy(policies.planning).timezone)
        fixture, _ = base.inputs(cut, zone, {}, None)
        fixture.write(root / "fixtures" / "inputs" / cfg.scenario_id)
        cfg = replace(cfg, app_root=root)
        if args.sql:
            with replica(root, cfg) as (settings, stores, path):
                result = run(settings, policies, stores, cut, path, elapsed(started))
        else:
            stores = dict.fromkeys({s.role for s in PLAN_STEPS} | {"reader"}, store)
            result = run(cfg, policies, stores, cut, None, elapsed(started))
    print(canonical_bytes(result).decode())


if __name__ == "__main__":
    main()
