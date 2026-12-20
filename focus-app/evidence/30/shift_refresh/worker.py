"""Disposable source, app and reader measurements. No process receives another role's login."""

import sys
import traceback
from collections import Counter
from datetime import datetime
from functools import partial
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.datasets import SqlDatasetReader
from focus.data.source_store import Sources
from focus.engine.projections import decision_digest
from focus.simulation import benchmark_delivery
from focus.validation.decode import decode_candidate
from tools import benchmark_board as board
from tools import benchmark_cycle as cycle
from tools import benchmark_display as display
from tools.benchmark_cycle import _require

from ..board_time import compare
from . import orders, safety
from .derived import Trial
from .scenario import CUTOFF, NEXT


def source(services, params, frames):
    opts = params["study"]
    cfg, clock = services.settings, services.clock
    _require(
        cfg.mode == "fixture"
        and cfg.role == "source"
        and params["step"] == "acquire_admit"
        and params["options"]["size"] == 50
        and clock.cut == (CUTOFF if opts["arm"] == "prior" else NEXT),
        "SYNTHETIC_SHIFT_REQUIRED",
    )
    root = Path(opts["root"])
    trial = Trial(root, opts["arm"], opts["previous"])
    stage, request, put = cycle._stage, cycle.create_request, Sources.put_dataset
    capture = SqlDatasetReader.capture
    feeds, profile = {}, {}

    def mark(*args):
        path = stage(*args)
        profile["first_pull_utc"] = strict_loads(path.read_bytes())["first_pull_utc"]
        return path

    def automatic(svc, key, **kw):
        _require(kw["planning"] == "full" and key == "stage30-shift")
        if opts["scenario"] != "prior":
            kw["planning"] = "auto"
            key = "stage30-next-shift"
        return request(svc, key, **kw)

    def pull(reader, spec, *args, **kwargs):
        begin = perf_counter_ns()
        out = capture(reader, spec, *args, **kwargs)
        if spec.name != orders._SPEC.name:
            return out
        _require("exchange" not in profile and reader.scope_key == cfg.scope_key)
        profile["independent_master_sql_us"] = (perf_counter_ns() - begin) // 1000
        first = datetime.fromisoformat(profile["first_pull_utc"])
        actual, profile["exchange"] = orders.refresh(
            out,
            scope=cfg.scope_key,
            root=root,
            clock=clock,
            first_pull=first,
            size=opts["jobs"],
            scenario=opts["scenario"],
            arm=opts["arm"],
        )
        trial.order_sha = actual.content_sha
        return actual

    def persist(repo, ds, data, **kwargs):
        _require(ds.name not in feeds)
        saved = put(repo, ds, data, **kwargs)
        feeds[ds.name] = [
            ds.rows_captured,
            ds.receipt_status,
            ds.query_sha,
            ds.schema_sha,
            ds.content_sha,
        ]
        return saved

    with (
        patch.object(cycle, "_stage", mark),
        patch.object(cycle, "create_request", automatic),
        patch.object(SqlDatasetReader, "capture", pull),
        patch.object(Sources, "put_dataset", persist),
        trial.observe(),
    ):
        result = cycle._work(services, params, frames=frames)
    _require(
        len(feeds) == 46
        and feeds["master_task_list"][0] == opts["jobs"]
        and feeds["master_task_list"][4] == trial.order_sha,
        "MISSING_TRIAL_FEEDS",
    )
    _require(trial.summary and trial.passes, "MISSING_TRIAL_DERIVATIONS")
    result["observations"] = {
        **profile,
        "feeds": feeds,
        "derived": trial.summary,
        "projection_pass_us": trial.passes,
        "resident_bytes": sum(p.stat().st_size for p in root.rglob("*") if p.is_file()),
    }
    return result


def browser():
    """Hash all values only after the ordinary independent DOM and permission checks."""
    board_rows, fleet_rows, work = board._verify_rows, display._verify_rows, cycle._work
    hashes = {}

    def lead(data, rendered, expected):
        board_rows(data, rendered, expected)
        # Per-cut assignment IDs and check times have already been checked against
        # the signed projection. Retain the job, rank, named crew, times and reasons.
        hashes["board_display"] = content_sha256(
            [{k: v for k, v in row.items() if k != "id"} for row in rendered]
        )

    def manager(data, rendered):
        fleet_rows(data, rendered)
        hashes["display"] = content_sha256(rendered)

    def read(services, params, **kwargs):
        result = work(services, params, **kwargs)
        result["display_values_sha"] = hashes[params["step"]]
        return result

    with (
        patch.object(board, "_verify_rows", lead),
        patch.object(display, "_verify_rows", manager),
        patch.object(cycle, "_work", read),
    ):
        compare.worker()


_audit = cycle._audit


def _inspect(flow, counts, *, prior):
    data = _audit(flow, counts, prior=prior)
    plans = flow.services.repositories.plans
    if prior is None:
        data["delivery_history"] = benchmark_delivery.review(
            plans.store, flow.scope, flow.policy, (data["receipts"]["sign_accept_forecast"]["plan_id"],)
        )
    evidence = {}
    for purpose in cycle.PURPOSES:
        solved = data["receipts"]["schedule_" + purpose.lower()]
        cid = solved["candidate_id"]
        plan = decode_candidate(plans.read_candidate(flow.scope, cid), candidate_id=cid)
        outcomes = plan.aircraft_outcomes
        _require(
            decision_digest(plan) == solved["decision_digest"]
            and plan.purpose == purpose
            and len(outcomes) == 50
            and len(plan.dispositions) == counts["all_jobs"]
            and {r["line"] for r in outcomes}
            == (set(range(1201, 1251)) if prior else set(range(1201, 1250)) | {1251}),
            "UNCHECKED_DECISION",
        )
        evidence[purpose] = {
            "outcome_costs_sha": content_sha256([(r["line"], r["cost"]) for r in outcomes]),
            "costs": plan.receipt["baseline_comparison"]["final_costs"],
            "commitments": dict(Counter(c.outcome for c in plan.commitment_results)),
        }
        if purpose == "FORECAST" and prior:
            evidence[purpose]["holds"] = safety.audit(
                plans.store, flow.scope, data["receipts"]["sign_accept_forecast"]["plan_id"], plan
            )
        del plan
    signed = data["receipts"]["sign_accept_executable"]
    stamp = datetime.fromisoformat(signed["finalized_at_utc"])
    _, goals = cycle.current_goals(cycle.finalized_goals(plans.store, flow.scope, stamp), prior)
    evidence["targets_sha"] = content_sha256(
        sorted(
            (
                g.team,
                g.shift_id,
                g.window,
                g.ot_window,
                g.b0,
                g.grading_policy_id,
                sorted(
                    content_sha256(
                        {k: v for k, v in strict_loads(canonical_bytes(u)).items() if k != "id"}
                    )
                    for u in g.units
                ),
            )
            for g in goals
        )
    )
    data["decision_review"] = evidence
    return data


def run():
    params = strict_loads(sys.stdin.buffer.read())
    try:
        if params["role"] == "source":
            with patch.object(cycle, "_dispatch", _source_dispatch):
                data, inserts = cycle._worker(params)
        else:
            _require(params["role"] == "app" and params["step"] in ("audit", "board_dispatch"))
            prior = params["prior"]
            with (
                patch.object(cycle, "_audit", partial(_inspect, prior=prior)),
                patch.object(board, "check_dispatch", partial(board.check_dispatch, prior=prior)),
            ):
                data, inserts = cycle._worker(params)
        response = {"data": data, "inserts": inserts}
    except Exception as exc:  # noqa: BLE001 - no raw driver errors, rows, paths or credentials
        response = {
            "error": cycle.error_code(exc),
            "where": [
                [Path(f.filename).name, f.lineno] for f in traceback.extract_tb(exc.__traceback__)[-6:]
            ],
        }
    sys.stdout.buffer.write(canonical_bytes({**response, "peak_rss_mb": cycle.peak_rss_mb()}))


def _source_dispatch(services, params):
    _require(params["options"]["engine"] == "native")
    with cycle.frame_kernel.benchmark(cycle._trial_kernel()) as frames:
        data = source(services, params, frames)
    data["frame_calls"] = dict(frames)
    return data


if __name__ == "__main__":
    run()
