"""Measure a real, restricted acquisition in a fresh synthetic SQL Server database."""

import argparse
import json
import shutil
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import content_sha256, strict_loads
from focus.data import projections
from focus.data.runtime_store import Pipelines
from focus.data.scale_fixture import SEED
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.simulation import snapshot_timing
from focus.simulation.benchmark_pipeline import _check_binary_source
from focus.simulation.benchmark_receipts import frame_counts_valid, provenance
from focus.simulation.scheduler_benchmark import ACQUISITION_STAGES
from tools.benchmark_cycle import _call, _interrupted_source, _require
from tools.benchmark_replica import _target, replica

from ..recovery_next.compare import storage

STEP = "acquire_admit"
TABLES = tuple(sorted((*projections._keys(), "focus.ReadinessGap")))
MIN_FREE = 3 << 30


def prepare(cur, mode):
    """Only a disposable installer may change the empty physical test structures."""
    cur.execute(
        "SELECT DB_NAME(),USER_NAME(),@@TRANCOUNT,CONVERT(varchar(50),SERVERPROPERTY('ProductVersion'))"
    )
    database, user, depth, version = cur.fetchone()
    _require((database, user, depth) == ("FOCUS_VERIFY", "dbo", 0) and version.startswith("16."))
    _require(mode in ("NONE", "PAGE", "ROW"))
    catalog = projections._catalog()
    for name in TABLES:
        target = catalog.resolve(name)
        cur.execute(f"SELECT TOP (1) 1 FROM {target}")
        _require(cur.fetchone() is None, "REPLICA_NOT_EMPTY")
    cur.execute("ALTER DATABASE [FOCUS_VERIFY] SET RECOVERY SIMPLE")
    cur.execute("ALTER DATABASE [FOCUS_VERIFY] SET ACCELERATED_DATABASE_RECOVERY = ON")
    cur.execute(
        "SELECT recovery_model_desc,is_accelerated_database_recovery_on FROM sys.databases WHERE database_id=DB_ID()"
    )
    _require(cur.fetchone() == ("SIMPLE", True))
    if mode != "NONE":
        for name in TABLES:
            cur.execute(
                f"ALTER INDEX ALL ON {catalog.resolve(name)} REBUILD WITH (DATA_COMPRESSION={mode})"
            )
    return version


def sizes(cur, mode):
    """Observe used and reserved pages by table across every index after verification."""
    result = {}
    for name in TABLES:
        cur.execute(
            """
            SELECT p.data_compression_desc,s.index_id,s.row_count,s.used_page_count,s.reserved_page_count
            FROM sys.dm_db_partition_stats s JOIN sys.partitions p ON p.partition_id=s.partition_id
            WHERE s.object_id=OBJECT_ID(%s)
        """,
            (name,),
        )
        rows = cur.fetchall()
        _require(rows and all(r[0] == mode and r[1] > 0 for r in rows))
        result[name] = {
            "rows": sum(r[2] for r in rows if r[1] == 1),
            "indexes": len(rows),
            "used": sum(r[3] for r in rows),
            "reserved": sum(r[4] for r in rows),
            "clustered": sum(r[3] for r in rows if r[1] == 1),
        }
    return result


def audit(store, scope, data, inserts):
    """Independently bind the promoted head to the manifest, target counts and pipeline."""
    repo = Sources(store)
    head = repo.head(scope)
    _require(head and head.version == 1)
    run = repo.read_run(head.run_id)
    evidence = repo.read_evidence(head.run_id).manifest
    doc = strict_loads(evidence)
    _require(run.status == "COMPLETE" and doc["scope_key"] == scope)
    sid = "SNP-" + doc["snapshot"]["content_sha"]
    expected = {r["table"]: r["rows"] for r in doc["projection_manifest"]["tables"]}
    _require(expected.keys() == projections._keys().keys())
    actual = Snapshots(store).projection_counts(sid)
    _require(actual == {k: v for k, v in expected.items() if v})
    counts = {row["table"]: row["rows"] for row in inserts}
    _require(len(inserts) == len(counts) and counts.keys() == set(TABLES))
    _require(all(counts[k] == v for k, v in expected.items()))
    pipeline = Pipelines(store)
    request = pipeline.request(scope, data["pipeline_id"])
    _require(
        request
        and request.scope == scope
        and content_sha256(strict_loads(request.payload)) == data["request_sha"]
    )
    steps = pipeline.steps(scope, data["pipeline_id"])
    (acquired,) = (s for s in steps if s.name == STEP)
    _require(
        acquired.status == "completed"
        and acquired.attempts == 1
        and sha256(acquired.receipt).hexdigest() == acquired.output_sha
    )
    receipt = strict_loads(acquired.receipt)
    _require(
        receipt["source_run_id"] == head.run_id
        and receipt["head_version"] == head.version
        and receipt["snapshot_id"] == sid
        and receipt["census"] == doc["census"]
        and receipt["datasets"]["master_task_list"]["rows"] == data["fleet_counts"]["all_jobs"]
        and receipt["first_pull_utc"] is not None
        and receipt["stage_receipt_sha"]
    )
    return {
        "snapshot": sid,
        "step_sha": acquired.output_sha,
        "attempts": acquired.attempts,
        "source_run": head.run_id,
        "cutoff": receipt["cutoff"],
        "first_pull": receipt["first_pull_utc"],
        "stage_sha": receipt["stage_receipt_sha"],
        "source_manifest": sha256(evidence).hexdigest(),
        "projection_manifest": doc["snapshot"]["projection_manifest_sha"],
        "version": head.version,
        "tables": len(expected),
        "rows": sum(expected.values()),
    }


def measure(size, mode):
    settings = _target()
    result = {
        **provenance(),
        "synthetic": True,
        "compression": mode,
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "adr": True,
        "recovery": "SIMPLE",
        "seed": SEED,
        "schedule_produced": False,
        "end_to_end_ms": None,
        "cs722": size == 50,
    }
    with (
        closing(SqlConnectionFactory(settings).connect_reader()) as db,
        closing(db.cursor()) as monitor,
        TemporaryDirectory() as tmp,
    ):
        result["server"] = prepare(monitor, mode)
        release = {}
        _require(all(t["rows"] == 0 for t in sizes(monitor, mode).values()))
        with replica(Path(tmp), size, SEED, release=release, dated=True, cs722=size == 50) as (
            cfg,
            policies,
            stores,
            cut,
            empty,
        ):
            home = Path(tmp) / "input"
            home.mkdir()
            monitor.execute("CHECKPOINT")
            result["release"] = {k: v for k, v in release.items() if k != "lines"}
            result["before"] = storage(monitor)
            samples = []
            result["samples"] = samples
            worker = stores["source"]
            start = perf_counter_ns()

            def elapsed():
                return (perf_counter_ns() - start) // 1_000_000

            def observe(rss):
                free = shutil.disk_usage(tmp).free
                _require(free > MIN_FREE, "LOW_DISK")
                now = elapsed()
                if samples and now - samples[-1]["elapsed_ms"] < 4000:
                    return
                detail = _interrupted_source(home, now)
                state = detail.get("snapshot_storage", {})
                rows = sum(i["rows"] for i in state.get("acknowledged", {}).values())
                stage = detail.get("last_completed_acquisition_stage")
                samples.append(
                    {
                        "elapsed_ms": now,
                        "free": free,
                        "peak_mib": rss,
                        "last": stage,
                        "rows": rows,
                        "storage": state.get("phase"),
                        **storage(monitor),
                    }
                )
                monitor.execute("CHECKPOINT")
                print(
                    now, stage, state.get("phase"), rows, rss, free >> 20, file=sys.stderr, flush=True
                )

            params = {
                "scope": cfg.scope_key,
                "policy_sha": policies.planning.semantic_sha,
                "start": start,
                "cutoff": cut,
                "runtime_dir": str(home),
                "step": STEP,
                "empty": empty,
                "options": {
                    "size": size,
                    "engine": "native",
                    "solver": "off",
                    "max_moves": 0,
                    "budget_seconds": None,
                    "binary_source": True,
                },
            }
            out = _call(worker, "source", params, 1800, home, observe)
            end = elapsed()
            _require("error" not in out, out.get("error"))
            data, inserts = out["data"], out["inserts"]
            timings = data["acquisition_stages_ms"]
            counters = _interrupted_source(home, end)
            stored = counters["snapshot_storage"]
            _require(
                timings.keys() == set(ACQUISITION_STAGES)
                and timings == counters["acquisition_stages_ms"]
                and sum(timings.values()) <= end
                and snapshot_timing.valid(stored, timings["store_snapshot"], inserts)
                and frame_counts_valid(data["frame_calls"])
                and (size == 1 or data["frame_calls"].get("fragment_entries", 0) > 0)
                and data["fleet_counts"]["all_jobs"] == release["visible_jobs"]
            )
            _check_binary_source(
                {
                    "binary_source": data["binary_source"],
                    "table_inserts": {STEP: inserts},
                    "snapshot_storage": stored,
                }
            )
            principal = SqlStore(worker.factory)
            first = audit(principal, cfg.scope_key, data, inserts)
            before = Pipelines(principal).steps(cfg.scope_key, data["pipeline_id"])
            replay = _call(
                worker,
                "source",
                dict(
                    params,
                    replay=True,
                    pipeline_id=data["pipeline_id"],
                    request_sha=data["request_sha"],
                ),
                120,
                home,
                lambda _: None,
            )
            _require(
                replay.get("data") == {}
                and replay["inserts"] == []
                and first == audit(principal, cfg.scope_key, data, inserts)
                and before == Pipelines(principal).steps(cfg.scope_key, data["pipeline_id"])
            )
            pages = sizes(monitor, mode)
            _require(all(pages[i["table"]]["rows"] == i["rows"] for i in inserts))
            result.update(
                acquire_ms=end,
                peak_mib=out["peak_rss_mb"],
                after=storage(monitor),
                pages=pages,
                observed=data,
                inserts=inserts,
                storage=stored,
                verified=first,
                replay_unchanged=True,
            )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, choices=(1, 5, 50), required=True)
    parser.add_argument("--compression", choices=("NONE", "PAGE", "ROW"), required=True)
    opts = parser.parse_args()
    print(json.dumps(measure(opts.size, opts.compression), indent=2, sort_keys=True))
