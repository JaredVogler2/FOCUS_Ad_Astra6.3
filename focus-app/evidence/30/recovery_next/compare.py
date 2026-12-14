"""Disposable, restricted source transaction, precommit failure, recovery and readback."""

import argparse
import json
import os
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, perf_counter_ns
from unittest.mock import patch

from focus import frame_kernel
from focus.codec import canonical_bytes, strict_loads
from focus.data import projections, snapshot_progress, sql
from focus.data.scale_fixture import SEED
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.ids import digest_id
from focus.native import _trial_kernel
from focus.pipeline_source import create_request
from focus.pipeline_status import index_receipts
from focus.simulation import snapshot_timing
from focus.simulation.benchmark import _child
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tools.benchmark_cycle import _require, _services, _source, _stage, _TimedSource
from tools.benchmark_replica import _target, replica

_NAME = "evidence.30.recovery_next.compare"
_STEP = "acquire_admit"
_KEY = "stage30-recovery"
_TABLES = ("focus.SnapshotJob", "focus.SnapshotPhase", "focus.SnapshotEdge")
_ORDER = (False, True, True, False)


def _pairs(repo, snapshot_id, document):
    pairs = {}
    entries = {r["table"]: projections.TableDigest(**r) for r in document["tables"]}
    for name in _TABLES:
        item = entries[name]
        series = []
        with repo.store.transaction() as cur:
            for indexed in _ORDER:
                start = monotonic_ns()
                used = projections._verify_projection_table(
                    cur, repo.store.catalog, snapshot_id, item, indexed=indexed
                )
                elapsed = monotonic_ns() - start
                _require(used == indexed, "UNEXPECTED_ORDER_FALLBACK")
                series.append({"indexed": used, "wall_ns": elapsed})
        pairs[name] = {"rows": item.rows, "sha256": item.sha256, "samples": series}
    return pairs


def source(params):
    services = _services(params)
    repo = services.repositories.sources
    cfg = services.settings
    with repo.store.transaction() as cur:
        cur.execute(
            "SELECT USER_NAME(),IS_SRVROLEMEMBER('sysadmin'),IS_MEMBER('db_owner'),"
            "IS_ROLEMEMBER('focus_source_worker'),DB_NAME()"
        )
        _require(cur.fetchone() == (cfg.sql_user, 0, 0, 1, "FOCUS_VERIFY"))
    fault = params["fault"]
    home = cfg.runtime_dir
    stage = _stage(services, params["empty"]) if fault else home / "stage.json"
    request = create_request(
        services,
        _KEY,
        cutoff=services.clock.cut,
        stage_receipt=stage,
        planning="full",
        max_moves=0,
        solver_enabled=False,
    )
    measured = {}
    flow = _TimedSource(services, request, acquisition_observer=measured.__setitem__)
    run_id = digest_id("RUN", (request.scope, _KEY))
    snapshots = Snapshots(repo.store)
    _require(repo.head(request.scope) is None)
    if not fault:
        _require(repo.read_run(run_id).status == "COMPLETE" and snapshots.for_run(run_id) is None)
    insert = projections.write_projections
    observation = {}
    # A fresh timer path prevents the recovered receipt from reading any failed-worker state.
    timing = home / ("first" if fault else "retry")
    timing.mkdir()

    def write(cur, sid, rows, manifest, catalog):
        insert(cur, sid, rows, manifest, catalog)
        cur.execute("SELECT @@TRANCOUNT, XACT_STATE()")
        _require(cur.fetchone() == (1, 1))
        observation.update(
            snapshot=sid,
            manifest=manifest.sha256,
            tables=len(manifest.tables),
            rows=sum(t.rows for t in manifest.tables),
        )
        if fault:
            observation["fault_ns"] = perf_counter_ns()
            raise SqlError("SQL_UNAVAILABLE")

    kernel = _trial_kernel()
    _require(callable(getattr(kernel, "checked_ascii_group", None)), "NATIVE_REQUIRED")
    with (
        patch.object(projections, "write_projections", write),
        frame_kernel.benchmark(kernel) as frames,
        sql.observe_bulk_inserts() as inserts,
        sql.binary_insert_trial() as counters,
        projections.stream_projection_trial(),
        sql.snapshot_insert_trial(lookahead=True),
        snapshot_progress.observe(snapshot_timing.StorageTimer(timing)),
    ):
        result = flow.run_role(step=_STEP)
    stop = perf_counter_ns()
    step = next(row for row in flow.steps() if row.name == _STEP)
    _require(repo.read_run(run_id).status == "COMPLETE" and observation)
    evidence = repo.read_evidence(run_id).manifest
    doc = strict_loads(evidence)
    sid = "SNP-" + doc["snapshot"]["content_sha"]
    _require(
        sid == observation["snapshot"]
        and observation["manifest"] == doc["snapshot"]["projection_manifest_sha"]
    )
    observation.update(
        source_manifest=sha256(evidence).hexdigest(),
        pipeline=request.pipeline_id,
        step_status=step.status,
        attempts=step.attempts,
        cumulative_ms=(stop - params["start"]) // 1_000_000,
        stages_ms=measured,
        frame_calls=dict(frames),
        binary=counters,
        peak_mib=peak_rss_mb(),
        gaps=[i for i in inserts if i["table"] == "focus.ReadinessGap"],
    )
    _require(
        sum(item["rows"] for item in inserts if item["table"] in projections._keys())
        == observation["rows"]
    )
    if fault:
        _require(
            result.get("code") == "SQL_UNAVAILABLE"
            and step.status == "pending"
            and step.attempts == 1
            and step.output_sha is None
            and not result["completed"]
        )
        _require(
            repo.head(request.scope) is None
            and snapshots.for_run(run_id) is None
            and not snapshots.projection_counts(sid),
            "PARTIAL_SNAPSHOT",
        )
        observation.update(
            rows_after_rollback=0,
            promoted=False,
            fault_to_failed_step_ms=(stop - observation.pop("fault_ns")) // 1_000_000,
        )
    else:
        _require(result["completed"] == [_STEP] and step.attempts == 2 and step.status == "completed")
        _, receipts = index_receipts(services, request, flow.steps())
        receipt = receipts[_STEP]
        head = repo.head(request.scope)
        _require(
            head
            and head.run_id == receipt["source_run_id"] == run_id
            and head.version == 1
            and receipt["snapshot_id"] == sid
            and "capture" not in measured
            and "complete" not in measured
        )
        storage = strict_loads((timing / "storage.json").read_bytes())
        _require(snapshot_timing.valid(storage, measured["store_snapshot"], inserts))
        observation.update(
            promoted=True,
            version=head.version,
            storage=storage,
            **_source(services, receipt, params["size"]),
        )
        before = flow.steps()
        replay = flow.run_role(step=_STEP)
        _require(
            replay["replayed"]
            and not replay["completed"]
            and flow.steps() == before
            and repo.head(request.scope) == head,
            "SOURCE_REPLAY_MISMATCH",
        )
        observation["replay_unchanged"] = True
        observation["reads"] = _pairs(repo, sid, doc["projection_manifest"])
    return observation


def storage(cur):
    cur.execute("""
        SELECT
          (SELECT SUM(CONVERT(bigint,size))*8192 FROM sys.database_files WHERE type=0),
          (SELECT SUM(CONVERT(bigint,size))*8192 FROM sys.database_files WHERE type=1),
          used_log_space_in_bytes,
          (SELECT SUM(CONVERT(bigint,size))*8192 FROM tempdb.sys.database_files),
          (SELECT log_reuse_wait_desc FROM sys.databases WHERE database_id=DB_ID())
        FROM sys.dm_db_log_space_usage
    """)
    return dict(zip(("data", "log", "log_used", "tempdb", "reuse_wait"), cur.fetchone(), strict=True))


def run(size, adr):
    import pymssql

    settings = _target()
    release = {}
    with (
        closing(SqlConnectionFactory(settings).connect_reader()) as db,
        closing(db.cursor()) as monitor,
        TemporaryDirectory() as tmp,
    ):
        monitor.execute(
            "SELECT DB_NAME(),@@TRANCOUNT,CONVERT(varchar(50),SERVERPROPERTY('ProductVersion'))"
        )
        name, depth, version = monitor.fetchone()
        _require(name == "FOCUS_VERIFY" and depth == 0 and version.startswith("16."))
        # Only the installer changes the private fixture. Both arms get simple recovery.
        monitor.execute("ALTER DATABASE [FOCUS_VERIFY] SET RECOVERY SIMPLE")
        monitor.execute(
            "ALTER DATABASE [FOCUS_VERIFY] SET ACCELERATED_DATABASE_RECOVERY = "
            + ("ON" if adr else "OFF")
        )
        monitor.execute(
            "SELECT recovery_model_desc,is_accelerated_database_recovery_on FROM "
            "sys.databases WHERE database_id=DB_ID()"
        )
        _require(monitor.fetchone() == ("SIMPLE", adr))
        out = {
            **provenance(),
            "synthetic": True,
            "aircraft": size,
            "seed": SEED,
            "adr": adr,
            "server": version,
            "pymssql": pymssql.__version__,
            "recovery": "SIMPLE",
            "schedule_produced": False,
            "end_to_end_ms": None,
            "files": {
                f: sha256(Path(f).read_bytes()).hexdigest()
                for f in (
                    "focus/data/projections.py",
                    "focus/data/source_store.py",
                    "focus/data/sql.py",
                    "evidence/30/recovery_next/compare.py",
                )
            },
        }
        with replica(Path(tmp), size, SEED, release=release, dated=True) as (
            cfg,
            policies,
            stores,
            cut,
            empty,
        ):
            monitor.execute("CHECKPOINT")
            out["before"] = storage(monitor)
            out["released"] = release["visible_jobs"]
            home = Path(tmp) / "worker"
            home.mkdir()
            bound = stores["source"].factory.settings
            start = perf_counter_ns()
            for label in ("interrupted", "recovered"):
                samples = []

                def observe(_mb, samples=samples):
                    now = (perf_counter_ns() - start) // 1_000_000
                    if not samples or now - samples[-1]["elapsed_ms"] >= 4000:
                        samples.append(dict(elapsed_ms=now, **storage(monitor)))
                        monitor.execute("CHECKPOINT")

                params = {
                    "scope": cfg.scope_key,
                    "policy_sha": policies.planning.semantic_sha,
                    "start": start,
                    "cutoff": cut,
                    "runtime_dir": str(home),
                    "role": "source",
                    "login": bound.sql_user,
                    "password": bound.sql_password.reveal(),
                    "empty": empty,
                    "fault": label == "interrupted",
                    "size": size,
                }
                status, data = _child(
                    params,
                    home,
                    1200,
                    observe,
                    module=_NAME,
                    env={"PATH": os.defpath, "HOME": tmp, "LANG": "C.UTF-8", "FOCUS_ROLE": "source"},
                )
                _require(status == 0, "SOURCE_PROCESS_FAILED")
                row = strict_loads(data)
                _require("error" not in row, row.get("error"))
                out[label] = dict(row, samples=samples, after=storage(monitor))
                print(
                    label,
                    row["step_status"],
                    row["rows"],
                    row["cumulative_ms"],
                    file=sys.stderr,
                    flush=True,
                )
            for key in ("source_manifest", "pipeline", "manifest", "snapshot", "rows", "tables"):
                _require(out["interrupted"][key] == out["recovered"][key], "RECOVERY_MISMATCH")
            _require(out["recovered"]["fleet_counts"]["all_jobs"] == out["released"])
    return out


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            response = source(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - never expose SQL, field values or secrets
            response = {"error": error_code(exc)}
        sys.stdout.buffer.write(canonical_bytes(response) + b"\n")
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--aircraft", type=int, choices=[1, 5], required=True)
        parser.add_argument("--adr", choices=["on", "off"], required=True)
        args = parser.parse_args()
        print(json.dumps(run(args.aircraft, args.adr == "on"), indent=2, sort_keys=True))
