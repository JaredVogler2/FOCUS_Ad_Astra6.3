"""One synthetic, SQL-backed shift cycle with isolated processes for restricted roles.

All roles use one monotonic timeline anchored to the fixture cut. Only the
installer owns the disposable admin login. Each child gets its own short-lived
role's credentials through a pipe, with a clean environment and no shell.
"""

from __future__ import annotations

import gc
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus import frame_kernel
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data import publication_store, snapshot_progress
from focus.data.goal_history import finalized_goals
from focus.data.registry import REGISTRY
from focus.data.runtime_store import Pipelines, RuntimeRepositories
from focus.data.sql import SqlConnectionFactory, observe_bulk_inserts
from focus.data.sql_store import SqlStore
from focus.engine.max.optimizer import sweep_trial
from focus.native import _trial_kernel, resolve_engine
from focus.orchestration import PLAN_STEPS, Pipeline
from focus.pipeline_source import create_request
from focus.pipeline_status import index_receipts
from focus.policy import load_policy_set
from focus.runtime import Services
from focus.simulation import benchmark_delivery, snapshot_timing
from focus.simulation.benchmark import _child
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_pipeline import display_engineering
from focus.simulation.benchmark_receipts import PURPOSES, frame_counts_valid, peak_rss_mb
from focus.simulation.scheduler_benchmark import ACQUISITION_STAGES
from focus.validation.plan import ARTIFACT_CHECKS, REQUIRED_CHECKS, VALIDATOR_VERSION
from tools.benchmark_replica import _ROLE_NAMES
from tools.benchmark_session import AppSession, StagerSession

_SIGN = "sign_accept_executable"
_ROLES = {"app": "scheduler", "reader": "web"}
_TARGET = ("127.0.0.1", 16393, "FOCUS_VERIFY")


def _require(ok, reason="BENCHMARK_INVALID"):
    if not ok:
        raise ValueError(reason)


@dataclass(frozen=True)
class _Clock:
    cut: datetime
    start: int

    def now(self):
        return self.cut + timedelta(microseconds=(perf_counter_ns() - self.start) // 1_000)


class _TimedSource(Pipeline):
    """Bracket the real claim on the cut clock. Leave SQL lease timestamps untouched."""

    def claim_step(self, spec, row):
        self.before_claim = self.services.clock.now()
        lease = super().claim_step(spec, row)
        self.after_claim = self.services.clock.now()
        return lease


class _TimedPair(Pipeline):
    """Split one scheduler process at the second step's lease attempt."""

    def claim_step(self, spec, row):
        if spec.name.startswith("validate_"):
            self.validation_start = perf_counter_ns()
            self.schedule_peak = peak_rss_mb()
            (self.services.settings.runtime_dir / ("starting_" + spec.name)).touch()
        return super().claim_step(spec, row)

    def run_step(self, spec, row):
        if not spec.name.startswith("validate_"):
            return super().run_step(spec, row)
        token = sweep_trial.current.set(None)
        try:
            return super().run_step(spec, row)
        finally:
            sweep_trial.current.reset(token)


def _clock_basis(flow, acquired):
    # StartedAtUtc uses the server date, often months apart from the fixture.
    # The claim occurred inside this interval. Only subtract cut-clock times.
    cut = flow.request.cutoff
    before, after = flow.before_claim, flow.after_claim
    _require(
        acquired.started_at is not None and acquired.attempts == 1 and cut <= before <= after,
        "INVALID_ACQUISITION_CLOCK",
    )
    return {
        "timeline": "SYNTHETIC_CUT_PLUS_MONOTONIC_ELAPSED",
        "step_timestamps": "SQL_SERVER_UTC"
        if isinstance(flow.store.store, SqlStore)
        else "FIXTURE_UTC",
        "recorded_start_utc": acquired.started_at,
        "before_claim_utc": before,
        "after_claim_utc": after,
        "cut_to_claim_lower_us": (before - cut) // timedelta(microseconds=1),
        "cut_to_claim_upper_us": (after - cut) // timedelta(microseconds=1),
    }


def _stage(services, empty):
    """Certify producer-declared empty relations on the same timed SQL source."""
    clock = services.clock
    store = services.repositories.sources.store
    first = clock.now()
    datasets = []
    with store.transaction() as cursor:
        for name in empty:
            spec = REGISTRY[name]
            _require(spec.layer == "SOURCE", "INVALID_EMPTY_CERTIFICATE")
            cursor.execute(f"SELECT COUNT_BIG(*) FROM {store.resolve(spec.source_object)}")
            _require(cursor.fetchone() == (0,), "EMPTY_CERTIFICATE_MISMATCH")
            datasets.append(
                {"dataset": name, "extraction_instant_utc": clock.cut, "status": "PUBLISHED", "rows": 0}
            )
    path = services.settings.runtime_dir / "stage.json"
    path.write_bytes(
        canonical_bytes(
            {
                "extraction_instant_utc": clock.cut,
                "datasets": datasets,
                "first_pull_utc": first,
                "duration_seconds": f"{(clock.now() - first).total_seconds():.6f}",
            }
        )
    )
    return path


def _source(services, admission, size):
    """Use the sealed projection inventory, never the benchmark's expected counts."""
    manifest = strict_loads(
        services.repositories.sources.read_evidence(admission["source_run_id"]).manifest
    )
    census = admission["census"]
    projection = manifest["projection_manifest"]
    tables = {t["table"]: t["rows"] for t in projection["tables"]}
    jobs = tables["focus.SnapshotJob"]
    people = tables["focus.SnapshotTeamAuthority"]
    _require(
        manifest["scope_key"] == services.settings.scope_key
        and manifest["snapshot"]["content_sha"] == admission["snapshot_sha"]
        and manifest["snapshot"]["projection_manifest_sha"] == content_sha256(projection)
        and census == manifest["census"]
        and size == census["lines"] == tables["focus.SnapshotAircraft"]
        and jobs == sum(census["dispositions"].values())
        and jobs + census["duplicate_rows"]
        == census["rows"]
        == admission["datasets"]["master_task_list"]["rows"]
        and tables["focus.SnapshotPerson"] >= people > 0,
        "FLEET_INCOMPLETE",
    )
    return {
        "fleet_counts": {
            "aircraft": size,
            "open_jobs": jobs - census["dispositions"].get("VERIFIED_COMPLETE", 0),
            "all_jobs": jobs,
            "phases": tables["focus.SnapshotPhase"],
            "edges": tables["focus.SnapshotEdge"],
            "people": people,
            "virtual_people": tables["focus.SnapshotPerson"] - people,
        },
    }


def _interrupt(point):
    if point == "accept":
        raise RuntimeError("Simulated interruption after durable acceptance")


def _interrupted(flow, result):
    """An accepted but unfinished plan must stay invisible to dispatch."""
    _require(result.get("code") == "STEP_FAILED", "INTERRUPTION_MISSED")
    plans = flow.services.repositories.plans
    stage = publication_store.find_stage(plans, flow.scope, key=flow.pid + ":EXECUTABLE")
    accepted = publication_store.accepted_for_stage(plans, flow.scope, stage.id)
    _require(
        accepted
        and not plans.head(flow.scope, "EXECUTABLE")
        and not publication_store.finalization(plans, flow.scope, "EXECUTABLE", accepted.id)
        and not any(e.topic == "plan.accepted" for e in flow.events()),
        "PARTIAL_PUBLICATION_VISIBLE",
    )
    return {"plan_id": accepted.id, "acceptance_sha": sha256(canonical_bytes(accepted)).hexdigest()}


def _proof(flow, purpose, receipts, counts, *, prior=None, delivery=None):
    """Check the four distinct, durable validation receipts and signed lineage."""
    plans = flow.services.repositories.plans
    version = 1 if prior is None else 2
    if prior is not None:
        _require(set(prior) == set(PURPOSES))
        old = prior[purpose]
        accepted = publication_store.accepted_plan(plans, flow.scope, old["plan_id"])
        _require(
            accepted.purpose == purpose
            and sha256(canonical_bytes(accepted)).hexdigest() == old["acceptance"]
            and publication_store.finalization(plans, flow.scope, purpose, accepted.id)
            == (1, datetime.fromisoformat(old["finalized_at_utc"])),
            "PRIOR_PUBLICATION_CHANGED",
        )
    suffix = purpose.lower()
    source = receipts["acquire_admit"]
    solved = receipts["schedule_" + suffix]
    prepared = receipts["validate_" + suffix]
    stage = receipts["stage_readback_" + suffix]
    signed = receipts["sign_accept_" + suffix]
    projected = receipts["project_" + suffix]
    rows = signed["row_counts"]
    candidate = solved["candidate_id"]
    plan = publication_store.accepted_for_stage(plans, flow.scope, stage["stage_id"])
    finalized = publication_store.finalization(plans, flow.scope, purpose, signed["plan_id"])
    _require(
        solved["purpose"] == purpose == plan.purpose
        and solved["snapshot_id"] == source["snapshot_id"]
        and solved["source_run_id"] == source["source_run_id"]
        and solved["global_optimality_proven"] is False
        and solved["jobs"]
        == sum(solved["dispositions"].values())
        == rows["PlanJobDisposition"]
        == counts["all_jobs"]
        and solved["phases"] == counts["phases"]
        and rows["PlanAircraftOutcome"] == counts["aircraft"]
        and rows["PlanDuty"] == solved["duties"] > 0
        and rows["PlanCrewMember"] >= rows["PlanAssignment"] == solved["assignments"] > 0
        and candidate == prepared["candidate_id"] == stage["candidate_id"] == plan.candidate_id
        and prepared["content_sha"] == stage["content_sha"] == signed["content_sha"] == plan.content_sha
        and plan.id
        == signed["plan_id"]
        == projected["plan_id"]
        == plans.head(flow.scope, purpose).plan_id
        and plan.readback_validation_id == stage["readback_validation_id"]
        and projected["verified"] is True
        and signed["current"] is True
        and plan.projection_manifest_sha == signed["manifest_sha"] == projected["rehashed_sha"]
        and signed["head_version"] == version
        and finalized == (version, datetime.fromisoformat(signed["finalized_at_utc"])),
        "BENCHMARK_PUBLICATION_MISMATCH",
    )
    if purpose == "EXECUTABLE":
        _require(signed["goals"] and signed["units"], "FROZEN_GOALS_MISSING")
    else:
        expected = counts["aircraft"]
        if prior is not None:
            expected = benchmark_delivery.checked_count(delivery, plan.id, expected)
        _require(
            not signed["goals"]
            and not signed["units"]
            and signed["delivery_receipt"] == "RECORDED"
            and signed["delivery_observations"] == expected,
            "DELIVERY_RECEIPT_MISSING",
        )
    proofs = {}
    for name, kind, identity in (
        ("candidate", "FINAL", solved["validation"]["id"]),
        ("serialized", "FINAL", prepared["validation_id"]),
        ("detached", "DETACHED", prepared["detached_validation_id"]),
        ("readback", "READBACK", stage["readback_validation_id"]),
    ):
        proof = plans.validation(flow.scope, identity)
        groups = REQUIRED_CHECKS if name == "candidate" else ARTIFACT_CHECKS
        _require(
            proof.id == identity
            and proof.kind == kind
            and proof.validator_version == VALIDATOR_VERSION
            and proof.valid
            and not proof.violations
            and not proof.required_skips
            and proof.policy_sha == flow.policy.semantic_sha
            and proof.snapshot_sha == source["snapshot_sha"]
            and proof.candidate_id == candidate == "CND-" + proof.plan_sha
            and proof.stage_id == (stage["stage_id"] if name == "readback" else None)
            and (name == "candidate" or proof.content_sha == stage["content_sha"])
            and set(groups) == proof.coverage.keys()
            and all(
                c.required
                and (
                    (c.status == "CHECKED" and c.items > 0)
                    or (k == "E_COMMITMENT" and c.status == "VACUOUS" and c.reason and c.items == 0)
                )
                for k, c in proof.coverage.items()
            ),
            "BENCHMARK_VALIDATION_MISMATCH",
        )
        proofs[name] = {
            "id": identity,
            "valid": proof.valid,
            "violations": len(proof.violations),
            "required_skips": proof.required_skips,
            "checks": proof.check_counts,
            "vacuous": {k: c.reason for k, c in proof.coverage.items() if c.status == "VACUOUS"},
        }
    return proofs, sha256(canonical_bytes(plan)).hexdigest()


def current_goals(frozen, prior=None):
    """Require every expected finalize, including the exact prior executable when advancing."""
    ordered = sorted(frozen, key=lambda item: item[0].version)
    versions = [record.version for record, _ in ordered]
    _require(versions == ([1] if prior is None else [1, 2]), "FROZEN_GOALS_MISSING")
    if prior is not None:
        record, _ = ordered[0]
        _require(
            record.plan_id == prior["EXECUTABLE"]["plan_id"]
            and record.receipt["goals_sha"] == prior["EXECUTABLE"]["goals_sha"],
            "PRIOR_GOALS_CHANGED",
        )
    return ordered[-1]


def _frozen(flow, receipts, *, prior=None):
    # Re-read the signed goal history, including exact membership, as of the
    # finalize stamp. Never infer the frozen target from later assignments.
    signed = receipts[_SIGN]
    stamp = datetime.fromisoformat(signed["finalized_at_utc"])
    store = flow.services.repositories.plans.store
    frozen = tuple(finalized_goals(store, flow.scope, stamp))
    record, goals = current_goals(frozen, prior)
    _require(
        record.plan_id == signed["plan_id"]
        and record.source == receipts["acquire_admit"]["source_run_id"]
        and record.snapshot == receipts["acquire_admit"]["snapshot_id"]
        and record.finalized == stamp
        and record.version == signed["head_version"]
        and record.planning_policy_id == flow.policy.policy_id
        and record.manifest == signed["manifest_sha"]
        and len(goals) == signed["goals"]
        and sum(len(goal.units) for goal in goals) == signed["units"],
        "FROZEN_GOALS_MISMATCH",
    )
    return {
        "goals_sha": record.receipt["goals_sha"],
        "goals": signed["goals"],
        "units": signed["units"],
    }


def _audit(flow, counts, *, prior=None):
    report = flow.store.status(flow.scope, flow.pid)
    steps = flow.steps()
    _, receipts = index_receipts(flow.services, flow.request, steps)
    events = flow.events()
    _require(
        report == flow.status()
        and report["state"] == "completed"
        and len(steps) == len(report["outbox"]) == len(receipts) == len(PLAN_STEPS)
        and sum(e.topic == "plan.accepted" for e in events) == 2
        and report["engineering"]["within_target"] is None
        and all(report["projection_status"][p] == "READ_MODEL_VERIFIED" for p in PURPOSES),
        "PIPELINE_INCOMPLETE",
    )
    proofs = {}
    acceptance = {}
    delivery = None
    if prior is not None:
        delivery = benchmark_delivery.review(
            flow.services.repositories.plans.store,
            flow.scope,
            flow.policy,
            (prior["FORECAST"]["plan_id"], receipts["sign_accept_forecast"]["plan_id"]),
        )
        _require(delivery[0] == prior["FORECAST"]["delivery"], "PRIOR_DELIVERY_CHANGED")
    for purpose in PURPOSES:
        proofs[purpose], acceptance[purpose] = _proof(
            flow, purpose, receipts, counts, prior=prior, delivery=delivery
        )
    # The emitted event payloads, acceptance signatures and all step versions
    # must stay byte-for-byte stable after resubmitting the original key.
    return {
        "report": report,
        "receipts": receipts,
        "acceptance": acceptance,
        **({"delivery_history": delivery} if delivery else {}),
        "frozen": _frozen(flow, receipts, prior=prior),
        "validation": proofs,
        "outbox_sha": content_sha256(sorted((e.key, e.topic, strict_loads(e.payload)) for e in events)),
    }


def _source_timer(home: Path, measured: dict, frames=None):
    """Checkpoint only completed durations inside this worker’s private directory."""
    path = home / "acquisition.json"

    def save(step, milliseconds):
        measured[step] = milliseconds
        temp = path.with_suffix(".writing")
        temp.write_bytes(canonical_bytes(measured))
        temp.replace(path)
        if frames is not None:
            temp.write_bytes(canonical_bytes(dict(frames)))
            temp.replace(home / "frames.json")

    return save


def _interrupted_source(home: Path, elapsed_ms: int) -> dict:
    """Recover only a bounded prefix of known counters, never raw worker output."""
    path = home / "acquisition.json"
    try:
        with path.open("rb") as fp:
            raw = fp.read(1025)
        if len(raw) > 1024:
            return {}
        data = strict_loads(raw)
    except (OSError, ValueError, RecursionError):
        return {}
    if type(data) is not dict or not data:
        return {}
    prefix = ACQUISITION_STAGES[: len(data)]
    if data.keys() != set(prefix) or any(type(v) is not int or v < 0 for v in data.values()):
        return {}
    if sum(data.values()) > elapsed_ms:
        return {}
    trial = {}
    try:
        with (home / "frames.json").open("rb") as fp:
            saved = fp.read(513)
        if len(saved) <= 512 and frame_counts_valid(counts := strict_loads(saved)):
            trial["source_frame_calls"] = counts
    except (OSError, ValueError, RecursionError):
        pass
    return {
        **trial,
        "acquisition_stages_ms": data,
        "last_completed_acquisition_stage": prefix[-1],
        **snapshot_timing.read(home, data, elapsed_ms),
    }


def _work(services, params, *, frames=None):
    cfg = services.settings
    step = params["step"]
    opts = params["options"]
    store = services.repositories.plans.store
    repo = Pipelines(store)
    replay = params.get("replay", False)
    if step == "board_display":
        from tools.benchmark_board import observe_board

        _require(params["role"] == "reader" and opts.get("observe_board") is True)
        report = repo.status(cfg.scope_key, params["pipeline_id"])
        return observe_board(services, report, params["expected"])
    if step == "display":
        from tools.benchmark_display import verify_display

        report = repo.status(cfg.scope_key, params["pipeline_id"])
        _require(report == params["report"], "REPORT_CHANGED")
        return verify_display(
            store,
            cfg,
            services.policies,
            services.clock,
            dict(report, manifest_sha=params["manifest_sha"]),
            opts["size"],
        )
    if step == "acquire_admit" and not replay:
        request = create_request(
            services,
            "stage30-shift",
            cutoff=services.clock.cut,
            stage_receipt=_stage(services, params["empty"]),
            planning="full",
            solver_enabled=opts["solver"] == "on",
            budget_seconds=opts["budget_seconds"],
            max_moves=opts["max_moves"],
        )
    else:
        request = repo.request(cfg.scope_key, params["pipeline_id"])
        _require(
            request
            and content_sha256(strict_loads(request.payload)) == params["request_sha"]
            and request.cutoff == services.clock.cut,
            "REQUEST_CHANGED",
        )
    measured = {}
    paired = params.get("through_validation", False)
    runner = _TimedSource if step == "acquire_admit" else _TimedPair if paired else Pipeline
    flow = runner(
        services,
        request,
        checkpoint=_interrupt if params.get("interrupt") else None,
        acquisition_observer=(
            _source_timer(cfg.runtime_dir, measured, frames)
            if step == "acquire_admit" and not replay
            else None
        ),
    )
    if step == "board_dispatch":
        from tools.benchmark_board import check_dispatch

        _require(params["role"] == "app" and opts.get("observe_board") is True)
        _, receipts = index_receipts(services, request, flow.steps())
        return check_dispatch(services, flow.status(), receipts)
    if step == "audit":
        return _audit(flow, params["fleet_counts"])
    result = flow.run_role(step=step, through_validation=paired)
    if params.get("interrupt"):
        return _interrupted(flow, result)
    _require(result["status"] == "ok", result.get("code", "BENCHMARK_STEP_FAILED"))
    if paired:
        _require(
            not replay
            and result["completed"] == [step, step.replace("schedule_", "validate_")]
            and result["verified_input_reused"] is True,
            "PAIRED_REPLAY_MISMATCH",
        )
        return {"validation_start": flow.validation_start, "schedule_peak": flow.schedule_peak}
    _require(result["completed"] == ([] if replay else [step]), "STEP_REPLAY_MISMATCH")
    if replay:
        return {}
    if step == "acquire_admit":
        stored, receipts = index_receipts(services, request, flow.steps())
        return {
            "clock_basis": _clock_basis(flow, stored[step]),
            "pipeline_id": request.pipeline_id,
            "request_sha": content_sha256(strict_loads(request.payload)),
            **_source(services, receipts[step], opts["size"]),
            "acquisition_stages_ms": measured,
        }
    return {}


def _dispatch(services, params):
    """Use the kernel only for first acquisition and the two fixture scheduling steps."""
    step = params["step"]
    if (
        params.get("replay")
        or params["options"].get("engine") != "native"
        or step not in ("acquire_admit", "schedule_executable", "schedule_forecast")
    ):
        return _work(services, params)
    _require(services.settings.mode == "fixture", "DISPOSABLE_REPLICA_REQUIRED")
    kernel = _trial_kernel()
    if step == "acquire_admit":
        with frame_kernel.benchmark(kernel) as frames:
            data = _work(services, params, frames=frames)
        return dict(data, frame_calls=dict(frames))
    with sweep_trial.enabled(kernel) as trial:
        data = _work(services, params)
    return dict(data, sweep_calls=dict(trial.calls))


def _services(params):
    role = params["role"]
    svc_role = "web" if role == "reader" else role
    _require(
        svc_role == os.environ["FOCUS_ROLE"] and re.fullmatch("trial30_[0-9a-f]{32}", params["login"]),
        "DISPOSABLE_REPLICA_REQUIRED",
    )
    cfg = load_settings(
        {
            "FOCUS_MODE": "fixture",
            "FOCUS_ENV": "test",
            "FOCUS_ROLE": svc_role,
            "FOCUS_RUNTIME_DIR": params["runtime_dir"],
            "FOCUS_SCOPE_KEY": params["scope"],
            "FOCUS_SQL_HOST": _TARGET[0],
            "FOCUS_SQL_PORT": str(_TARGET[1]),
            "FOCUS_SQL_DATABASE": _TARGET[2],
            "FOCUS_SQL_DRIVER": "pymssql",
            "FOCUS_SQL_TRUST_SERVER_CERTIFICATE": "true",
            "FOCUS_SQL_READ_TIMEOUT_SECONDS": "1800",
            "FOCUS_SQL_USER": params["login"],
            "FOCUS_SQL_PASSWORD": params.pop("password"),
        }
    )
    policies = load_policy_set(cfg)
    _require(policies.planning.semantic_sha == params["policy_sha"], "POLICY_MISMATCH")
    if "trial_gc" in params.get("options", {}):
        # This interpreter belongs to a disposable SQL worker. Keep the
        # web process and the ordinary application at their defaults.
        threshold = params["options"]["trial_gc"]
        _require(
            type(threshold) is int
            and threshold == 70000
            and gc.isenabled()
            and gc.get_threshold() == (700, 10, 10),
            "INVALID_COLLECTION_TRIAL",
        )
        if role in ("source", "app", "stager", "signer"):
            gc.set_threshold(threshold, 10, 10)
    store = SqlStore(SqlConnectionFactory(cfg))
    clock = _Clock(datetime.fromisoformat(params["cutoff"]), params["start"])
    return Services(cfg, clock, RuntimeRepositories(store), policies)


def _worker(params, *, services=None):
    role = params["role"]
    if services is None:
        services = _services(params)
    else:
        _require(
            role == services.settings.role == os.environ["FOCUS_ROLE"]
            and services.settings.mode == "fixture"
            and params["scope"] == services.settings.scope_key
            and params["login"] == services.settings.sql_user
            and params["policy_sha"] == services.policies.planning.semantic_sha
            and params["start"] == services.clock.start
            and datetime.fromisoformat(params["cutoff"]) == services.clock.cut
            and not params.get("replay")
            and (
                (
                    role == "app"
                    and params["step"] in ("schedule_executable", "board_dispatch", "schedule_forecast")
                )
                or (
                    role == "stager"
                    and params["options"].get("resident_stager") is True
                    and params["step"] in StagerSession.steps
                )
            ),
            "BENCHMARK_SESSION_INVALID",
        )
    cfg = services.settings
    store = services.repositories.plans.store
    with store.transaction() as cursor:
        cursor.execute(
            "SELECT USER_NAME(),IS_SRVROLEMEMBER('sysadmin'),IS_MEMBER('db_owner'),IS_ROLEMEMBER(%s)",
            (_ROLE_NAMES[role],),
        )
        _require(cursor.fetchone() == (cfg.sql_user, 0, 0, 1), "BENCHMARK_ROLE_MISMATCH")
    with observe_bulk_inserts() as inserts:
        if params["step"] == "acquire_admit" and not params.get("replay"):
            with snapshot_progress.observe(snapshot_timing.StorageTimer(cfg.runtime_dir)):
                if params["options"].get("binary_source") is True:
                    from focus.data.projections import stream_projection_trial
                    from focus.data.sql import binary_insert_trial, snapshot_insert_trial

                    _require(role == "source" and cfg.mode == "fixture")
                    with (
                        binary_insert_trial() as counters,
                        stream_projection_trial(),
                        snapshot_insert_trial(lookahead=True),
                    ):
                        data = _dispatch(services, params)
                    data["binary_source"] = counters
                else:
                    data = _dispatch(services, params)
        else:
            data = _dispatch(services, params)
    if params.get("interrupt") or params.get("replay"):
        _require(not inserts, "UNEXPECTED_RESUBMISSION_INSERT")
    return data, inserts


def _call(store, role, payload, timeout, home, observe):
    """Pass a single dedicated login, never a copy of the installer's environment."""
    bound = store.factory.settings
    _require(
        bound.mode == "fixture"
        and (bound.sql_host, bound.sql_port, bound.sql_database) == _TARGET
        and bound.role == ("web" if role == "reader" else role)
        and re.fullmatch("trial30_[0-9a-f]{32}", bound.sql_user or ""),
        "DISPOSABLE_REPLICA_REQUIRED",
    )
    status, stdout = _child(
        dict(payload, role=role, login=bound.sql_user, password=bound.sql_password.reveal()),
        home,
        timeout,
        observe,
        module="tools.benchmark_cycle",
        env={"PATH": os.defpath, "HOME": str(home), "LANG": "C.UTF-8", "FOCUS_ROLE": bound.role},
    )
    _require(status == 0, f"BENCHMARK_SIGNAL_{-status}" if status < 0 else "BENCHMARK_PROCESS_FAILED")
    return strict_loads(stdout)


def _seconds(ms):
    return ms // 1_000 if ms % 1_000 == 0 else f"{ms // 1_000}.{ms % 1_000:03}"


def _stages(receipts, durations, suffix):
    solved = receipts["schedule_" + suffix]
    return {
        **solved["timings_ms"],
        "first_pass": solved["search"]["first_pass_ms"],
        "search": solved["search"]["search_ms"],
        "acquire_admit": durations["acquire_admit"],
        "schedule": durations["schedule_" + suffix],
        "validate": durations["validate_" + suffix],
        "stage_readback": durations["stage_readback_" + suffix],
        "sign_accept_finalize": durations["sign_accept_" + suffix],
        "project": durations["project_" + suffix],
    }


def _observed(report, receipts, display):
    """Join actual browser evidence without modifying any durable step or status."""
    window = report["window"]
    engineering = display_engineering(report, receipts, display["observed_utc"])
    _require(
        engineering["reason"] is None
        and engineering["elapsed_seconds"] is not None
        and window["plan_and_dashboard_ready_utc"] == receipts[_SIGN]["finalized_at_utc"]
        and datetime.fromisoformat(display["observed_utc"])
        >= datetime.fromisoformat(receipts["sign_accept_forecast"]["finalized_at_utc"]),
        "DISPLAY_TIME_INVALID",
    )
    return engineering


def execute(cfg, policies, stores, cutoff, certified_empty_names, *, runtime_limit, progress, options):
    """Execute one fresh scope, including both purposes, first display and recovery checks."""
    sample = options["sample"]
    _require(
        type(sample) is int
        and sample in (0, 1, 2)
        and cfg.mode == "fixture"
        and cfg.scope_key.endswith(f":{sample}")
        and set(stores) == _ROLE_NAMES.keys()
        and len({s.factory.settings.sql_user for s in stores.values()}) == len(stores)
        and options["solver"] in ("off", "on"),
        "INVALID_BENCHMARK_SAMPLE",
    )
    resident = options.get("resident_app", False) is True
    trial = options.get("resident_stager", False) is True
    reuse, reuse_stage = {}, {}
    with (
        TemporaryDirectory(dir=cfg.runtime_dir.parent) as tmp,
        AppSession(Path(tmp), enabled=resident) as session,
        StagerSession(Path(tmp), enabled=trial) as stager,
    ):
        root = Path(tmp)
        shared = root / "publication"
        shared.mkdir()
        started = perf_counter_ns()
        base = {
            "scope": cfg.scope_key,
            "policy_sha": policies.planning.semantic_sha,
            "start": started,
            "cutoff": cutoff,
            "options": options,
        }
        inserts, peaks, timings = {}, {}, {}
        native = options.get("engine") == "native"
        acceleration = {"sweeps": {}}
        if native:
            engine = resolve_engine("native")

        def elapsed():
            return (perf_counter_ns() - started) // 1_000_000

        def call(role, step, *, label=None, **extra):
            label = label or step
            if progress:
                progress(stage=label, elapsed_ms=elapsed(), sample=sample)
            home = root / label
            home.mkdir()
            # The signer alone needs the private fixture key. Only app and
            # stager exchange artifacts, via their own publication directory.
            runtime = (
                cfg.runtime_dir if role == "signer" else shared if role in ("app", "stager") else home
            )
            start = perf_counter_ns()
            payload = dict(base, step=step, runtime_dir=str(runtime), **extra)
            name = _ROLES.get(role, role)

            def active_step():
                second = label.replace("schedule_", "validate_")
                if extra.get("through_validation") and (runtime / ("starting_" + second)).exists():
                    return second
                return label

            def observe(mb):
                if mb > peaks.get(name, 0):
                    peaks[name] = mb
                    if progress:
                        progress(stage=active_step(), elapsed_ms=elapsed(), peak_rss_mb=peaks)

            timeout = None if runtime_limit is None else runtime_limit - (start - started) / 1e9
            try:
                persistent = (
                    resident
                    and role == "app"
                    and not extra.get("replay")
                    and step in ("schedule_executable", "board_dispatch", "schedule_forecast")
                )
                invoke = session.call if persistent else _call
                staging = (
                    trial
                    and role == "stager"
                    and not extra.get("replay")
                    and step in StagerSession.steps
                )
                if staging:
                    invoke = stager.call
                out = invoke(stores[role], role, payload, timeout, home, observe)
                if persistent and "error" not in out:
                    reuse[step] = out["reuse"]
                if staging and "error" not in out:
                    reuse_stage[step] = out["reuse"]
            except ValueError:
                if progress:
                    now = elapsed()
                    detail = _interrupted_source(home, now) if label == "acquire_admit" else {}
                    progress(stage=active_step(), elapsed_ms=now, **detail)
                raise
            end = perf_counter_ns()
            rss = out["peak_rss_mb"]
            peaks[name] = max(peaks.get(name, 0), rss)
            timings[label] = {
                "role": role,
                "wall_ms": (end - start) // 1_000_000,
                "cumulative_ms": (end - started) // 1_000_000,
                "peak_rss_mb": rss,
            }
            measured = {label: timings[label]["wall_ms"]}
            if extra.get("through_validation") and "error" not in out:
                boundary = out["data"].pop("validation_start")
                before = out["data"].pop("schedule_peak")
                _require(start <= boundary <= end and 0 < before <= rss)
                second = label.replace("schedule_", "validate_")
                first_ms = (boundary - start) // 1_000_000
                second_ms = measured[label] - first_ms
                _require(second_ms >= 0)
                timings[second] = dict(timings[label], wall_ms=second_ms, process=label)
                timings[label].update(
                    wall_ms=first_ms,
                    cumulative_ms=(boundary - started) // 1_000_000,
                    peak_rss_mb=before,
                    process=label,
                )
                measured = {label: first_ms, second: second_ms}
            if progress:
                progress(
                    stage=active_step(),
                    elapsed_ms=elapsed(),
                    peak_rss_mb=peaks,
                    stages_ms=measured,
                )
            if label == "acquire_admit":
                now = elapsed()
                detail = _interrupted_source(home, now)
                if progress:
                    progress(elapsed_ms=now, **detail)
                if "error" not in out and "snapshot_storage" in detail:
                    out["data"]["snapshot_storage"] = detail["snapshot_storage"]
            _require("error" not in out, out.get("error"))
            if out["inserts"]:
                inserts[label] = out["inserts"]
            return out["data"]

        interruption = None
        board = None
        for spec in PLAN_STEPS:
            if sample == 1 and spec.name == _SIGN:
                interruption = call(spec.role, _SIGN, interrupt=True, label="interrupted_signer")
            if spec.name == "acquire_admit":
                source = call(spec.role, spec.name, empty=certified_empty_names)
                if native:
                    acceleration["frames"] = source.pop("frame_calls")
                    source["acceleration"] = acceleration
                base.update(pipeline_id=source["pipeline_id"], request_sha=source["request_sha"])
                if progress:
                    progress(stage=spec.name, fleet_counts=source["fleet_counts"])
            elif not spec.name.startswith("validate_"):
                paired = spec.name.startswith("schedule_")
                step_result = call(spec.role, spec.name, through_validation=paired)
                if native and paired:
                    purpose = spec.name.removeprefix("schedule_").upper()
                    counts = step_result["sweep_calls"]
                    acceleration["sweeps"][purpose] = counts
                    if counts.get("rust"):
                        engine = dict(engine, used="native", reason=None, available=True)
                    if progress:
                        progress(engine=engine, acceleration=acceleration)
            if spec.name == "project_executable" and options.get("observe_board") is True:
                expected = call("app", "board_dispatch")
                board = call("reader", "board_display", expected=expected)
        audit = call("app", "audit", fleet_counts=source["fleet_counts"])
        report = audit["report"]
        receipts = audit["receipts"]
        signed = receipts[_SIGN]
        if board is not None:
            board["engineering"] = display_engineering(report, receipts, board["observed_utc"])
        _require(
            all(
                s["status"] == "completed"
                and s["attempts"] == 1 + int(interruption is not None and s["name"] == _SIGN)
                for s in report["steps"]
            )
            and signed["recovered_from"] == ("READ_MODEL" if interruption else None)
            and (
                not interruption
                or (
                    interruption["plan_id"] == signed["plan_id"]
                    and interruption["acceptance_sha"] == audit["acceptance"]["EXECUTABLE"]
                )
            ),
            "RECOVERY_MISMATCH",
        )
        display = call("reader", "display", report=report, manifest_sha=signed["manifest_sha"])
        through_browser = elapsed()
        engineering = _observed(report, receipts, display)
        replay = None
        if interruption:
            before = elapsed()
            for spec in PLAN_STEPS:
                call(spec.role, spec.name, label="replay_" + spec.name, replay=True)
            repeated = call("app", "audit", label="replay_audit", fleet_counts=source["fleet_counts"])
            _require(repeated == audit, "REPLAY_CHANGED_EVIDENCE")
            replay = {
                "unchanged": True,
                "ms": elapsed() - before,
                "evidence_sha": content_sha256(repeated),
            }
        durations = {step["name"]: step["duration_ms"] for step in report["steps"]}
        window = report["window"]
        return {
            **source,
            **audit,
            "sample": sample,
            "synthetic": True,
            "paired_input_reuse": True,
            **({"app_reuse": reuse} if resident else {}),
            **({"stage_reuse": reuse_stage} if trial else {}),
            "recovered": bool(interruption),
            "interruption": interruption,
            "same_key_replay": replay,
            "table_inserts": inserts,
            "peak_rss_mb": peaks,
            "window": window,
            "plan_and_dashboard_ready_utc": window["plan_and_dashboard_ready_utc"],
            "engineering": engineering,
            "step_seconds": {
                **{step: _seconds(ms) for step, ms in durations.items()},
                **window["step_seconds"],
            },
            "stages_ms": _stages(receipts, durations, "executable"),
            "forecast_stages_ms": _stages(receipts, durations, "forecast"),
            "decision_digest": receipts["schedule_executable"]["decision_digest"],
            "search": receipts["schedule_executable"]["search"],
            "validity": {
                "valid": True,
                "violations": 0,
                "required_skips": 0,
                "inventory_complete": True,
                "coverage_nonzero": True,
            },
            "display": display,
            **({"executable_board": board} if board is not None else {}),
            "timings": timings,
            "wall_through_browser_shutdown_ms": through_browser,
            "total_ms": elapsed(),
        }


def _main():
    try:
        data, inserts = _worker(strict_loads(sys.stdin.buffer.read()))
        response = {"data": data, "inserts": inserts}
    except Exception as exc:  # noqa: BLE001 - never print credentials from child errors
        response = {"error": error_code(exc)}
    sys.stdout.buffer.write(canonical_bytes(dict(response, peak_rss_mb=peak_rss_mb())))


if __name__ == "__main__":
    _main()
