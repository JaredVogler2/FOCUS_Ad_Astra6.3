"""Two dated SQL cuts, speculative aborts and one process restart on the second cut."""

import json
import os
import sys
import traceback
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import current_thread, main_thread
from time import perf_counter_ns
from unittest.mock import patch

from focus import frame_kernel
from focus.codec import canonical_bytes, strict_loads
from focus.data import acquisition, gap_writer, projections, snapshot_builder, sql
from focus.data.scale_fixture import SEED
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.ids import digest_id
from focus.native import _trial_kernel
from focus.pipeline_status import index_receipts
from focus.simulation.benchmark import _child
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require
from tools.benchmark_replica import replica

from ..parallel_sql.compare import readback
from ..reuse_sql.compare import stop_after_input, verified
from ..reuse_sql.refresh import refresh
from ..set_insert.compare import _owner

STEP = "acquire_admit"
GAP = "focus.ReadinessGap"


class Interrupted(Exception):
    pass


def worker(params):
    service = cycle._services(params)
    repo = service.repositories.sources
    home = service.settings.runtime_dir
    snapshots = Snapshots(repo.store)
    phase = params["phase"]
    _require(phase in ("initial", "interrupt", "retry"))
    first = phase == "initial"
    retry = phase == "retry"
    key = "study46-first" if first else "study46-second"
    stage = home / "stage.json" if retry else cycle._stage(service, params["empty"])
    request = cycle.create_request(
        service,
        key,
        cutoff=service.clock.cut,
        stage_receipt=stage,
        planning="full",
        max_moves=0,
        solver_enabled=False,
    )
    rid = digest_id("RUN", (request.scope, key))
    before = repo.head(request.scope)
    _require(before is None if first else before.version == 1 and before.run_id == params["base"])
    with repo.store.transaction() as cur:
        _owner(cur)
    if retry:
        _require(repo.read_run(rid).status == "COMPLETE" and snapshots.for_run(rid) is None)
    measures = {}
    flow = cycle._TimedSource(service, request, acquisition_observer=measures.__setitem__)
    record = {}
    timers = {}
    aborted = []
    proof = {}
    captured = {}
    previous = projections.write_projections
    write_gaps = Sources._store_gaps
    seal = Sources._seal
    initial = acquisition._admit_readback

    def observe_gaps(self, cur, run_id, items):
        _require(run_id == rid and not retry and current_thread() is not main_thread())
        timers["write_start"] = perf_counter_ns()
        record["owner"] = _owner(cur)
        write_gaps(self, cur, run_id, items)
        _require(_owner(cur) == record["owner"])
        timers["write_end"] = perf_counter_ns()
        record["gap_rows"] = len(items)

    def seal_source(self, cur, run_id, digest, raw, skew):
        _require(run_id == rid and _owner(cur) == record["owner"])
        seal(self, cur, run_id, digest, raw, skew)
        _require(_owner(cur) == record["owner"])
        timers["sealed"] = perf_counter_ns()
        if record.get("cancel") == "seal":
            raise Interrupted

    def admission(*args):
        admitted = initial(*args)
        _require(admitted.reconciliation.ok)
        captured["gaps"] = admitted.gaps
        if phase == "interrupt":
            for fault in ("prepare", "seal"):
                record["cancel"] = fault
                with sql.observe_bulk_inserts() as audit, sql.binary_insert_trial() as rpc:
                    try:
                        with gap_writer.pending_seal(repo, rid, admitted.gaps) as deliver:
                            if fault == "prepare":
                                raise Interrupted
                            # Only a rollback probe reaches this test-only control point.
                            from decimal import Decimal

                            deliver(
                                canonical_bytes(
                                    {"mode": "FIXTURE", "scope_key": request.scope, "run_id": rid}
                                ),
                                Decimal(0),
                            )
                    except Interrupted:
                        pass
                    else:
                        raise ValueError("ROLLBACK_NOT_EXERCISED")
                _require(len(audit) == 1 and audit[0]["rows"] == rpc["rows"] == len(admitted.gaps))
                _require(
                    repo.read_run(rid).status == "CAPTURING"
                    and repo.read_evidence(rid).manifest is None
                    and not repo.read_gaps(rid)
                    and repo.head(request.scope) == before
                    and snapshots.for_run(rid) is None
                )
                aborted.append(
                    {
                        "at": fault,
                        "acknowledged": rpc["rows"],
                        "rows_after": 0,
                        "sealed_inside_transaction": "sealed" in timers,
                    }
                )
                record.clear()
                timers.clear()
        timers["prepared_from"] = perf_counter_ns()
        return admitted

    def publish(cur, sid, rows, manifest, catalog):
        previous(cur, sid, rows, manifest, catalog)
        _owner(cur)
        proof.update(
            snapshot=sid,
            manifest=manifest.sha256,
            rows=sum(t.rows for t in manifest.tables),
            tables=len(manifest.tables),
        )
        if phase == "interrupt":
            raise sql.SqlError("SQL_UNAVAILABLE")

    with (
        patch.object(Sources, "_store_gaps", observe_gaps),
        patch.object(Sources, "_seal", seal_source),
        patch.object(acquisition, "_admit_readback", admission),
        patch.object(projections, "write_projections", publish),
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        frame_kernel.benchmark(_trial_kernel()),
        sql.observe_bulk_inserts() as inserted,
        sql.binary_insert_trial() as counters,
        projections.stream_projection_trial(),
        sql.snapshot_insert_trial(lookahead=True),
        gap_writer.trial(),
    ):
        outcome = flow.run_role(step=STEP)
    end = perf_counter_ns()
    step = next(s for s in flow.steps() if s.name == STEP)
    if not proof:
        raise ValueError("NO_PROJECTION")
    _require(repo.read_run(rid).status == "COMPLETE")
    raw = repo.read_evidence(rid).manifest
    doc = strict_loads(raw)
    sid = "SNP-" + doc["snapshot"]["content_sha"]
    _require(
        proof["manifest"] == doc["snapshot"]["projection_manifest_sha"] and proof["snapshot"] == sid
    )
    _require(
        counters["rows"] == sum(r["rows"] for r in inserted)
        and counters["inserts"] == sum(r["batches"] for r in inserted)
    )
    gaps = [i for i in inserted if i["table"] == GAP]
    _require(len(gaps) == (0 if retry else 1))
    _require(sum(i["rows"] for i in inserted if i["table"] != GAP) == proof["rows"])
    _require(step.attempts == (2 if retry else 1))
    readback(repo.store, rid, captured["gaps"])
    if not retry:
        _require(
            timers["prepared_from"]
            <= timers["write_start"]
            <= timers["write_end"]
            <= timers["sealed"]
            <= end
        )
        _require(gaps[0]["rows"] == record["gap_rows"] == len(captured["gaps"]))
    if phase == "interrupt":
        _require(
            outcome.get("code") == "SQL_UNAVAILABLE"
            and step.status == "pending"
            and not outcome["completed"]
            and snapshots.for_run(rid) is None
            and not snapshots.projection_counts(sid)
            and repo.head(request.scope) == before
        )
    else:
        _require(step.status == "completed" and outcome["completed"] == [STEP])
        head = repo.head(request.scope)
        _require(head.run_id == rid and head.version == (1 if first else 2))
        _, receipts = index_receipts(service, request, flow.steps())
        result = cycle._source(service, receipts[STEP], 1)
        prior = flow.steps()
        with sql.observe_bulk_inserts() as extra:
            replay = flow.run_role(step=STEP)
        _require(
            not extra
            and replay["replayed"]
            and not replay["completed"]
            and prior == flow.steps()
            and repo.head(request.scope) == head
        )
        proof.update(fleet=result["fleet_counts"], replay_insert_count=0)
    if retry:
        _require("capture" not in measures and "complete" not in measures and not record)
    record.pop("owner", None)
    return {
        "phase": phase,
        "source_run": rid,
        "status": step.status,
        "attempts": step.attempts,
        "projection": proof,
        "pipeline": request.pipeline_id,
        "head": repo.head(request.scope).version,
        "source_sha": sha256(raw).hexdigest(),
        "gaps": gaps,
        "verified_gap_rows": len(captured["gaps"]),
        "aborts": aborted,
        "peak_mib": peak_rss_mb(),
        "seal_ns": {k: v - timers["prepared_from"] for k, v in timers.items() if k != "prepared_from"},
        "stages_ms": measures,
        "cumulative_ms": (end - params["start"]) // 1000000,
    }


def run():
    trials = []
    with (
        TemporaryDirectory() as tmp,
        replica(Path(tmp), 1, SEED, release={}, dated=True) as (cfg, policies, stores, cut, empty),
    ):
        store = stores["source"]
        repo = Sources(store)
        for phase in ("initial", "interrupt", "retry"):
            print(phase, file=sys.stderr, flush=True)
            if phase == "interrupt":
                cut, empty, _ = refresh(cfg, cut)
            if phase != "retry":
                home = Path(tmp) / phase
                home.mkdir()
                start = perf_counter_ns()
            bound = store.factory.settings
            params = {
                "scope": cfg.scope_key,
                "policy_sha": policies.planning.semantic_sha,
                "start": start,
                "cutoff": cut,
                "runtime_dir": str(home),
                "role": "source",
                "login": bound.sql_user,
                "password": bound.sql_password.reveal(),
                "phase": phase,
                "empty": empty,
                "base": trials[0]["source_run"] if trials else None,
            }
            status, raw = _child(
                params,
                home,
                700,
                lambda _: None,
                module="evidence.30.seal_sql.compare",
                env={"PATH": os.defpath, "HOME": str(home), "LANG": "C.UTF-8", "FOCUS_ROLE": "source"},
            )
            _require(status == 0)
            report = strict_loads(raw)
            if "error" in report:
                raise ValueError(report)
            trials.append(report)
            if phase != "interrupt":
                report["stop"] = stop_after_input(stores, cfg.scope_key, report["pipeline"])
            base = trials[0]
            info = strict_loads(repo.read_evidence(base["source_run"]).manifest)
            proof = {t["table"]: t for t in info["projection_manifest"]["tables"]}
            report["first_version_check"] = verified(
                store, cfg.scope_key, base["source_run"], base["projection"]["snapshot"], proof
            )
            _require(report["first_version_check"]["manifest"] == base["projection"]["manifest"])
    a, b, c = trials
    _require(
        a["projection"]["fleet"]["all_jobs"] == 4688 and c["projection"]["fleet"]["open_jobs"] == 4875
    )
    _require(all(b[k] == c[k] for k in ("source_run", "pipeline", "source_sha", "verified_gap_rows")))
    _require(all(c["projection"][k] == v for k, v in b["projection"].items()))
    files = (
        "focus/data/source_store.py",
        "focus/data/acquisition.py",
        "focus/data/gap_writer.py",
        "evidence/30/seal_sql/compare.py",
    )
    return {
        "synthetic": True,
        "observations": trials,
        "files": {f: sha256(Path(f).read_bytes()).hexdigest() for f in files},
        **provenance(),
    }


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            data = worker(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - no data values or credentials
            data = {
                "error": error_code(exc),
                "frames": [
                    (Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)
                ],
            }
        sys.stdout.buffer.write(canonical_bytes(data) + b"\n")
    else:
        print(json.dumps(run(), indent=2, sort_keys=True))
