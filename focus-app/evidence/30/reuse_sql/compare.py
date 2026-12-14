"""Two real admissions over a disposable SQL database. Compare the writer under rollback."""

import json
import os
import sys
import traceback
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, sql
from focus.data.runtime_store import Pipelines
from focus.data.scale_fixture import SEED
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.simulation.benchmark import _child
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require
from tools.benchmark_replica import replica

from ..set_insert.compare import _owner
from .refresh import refresh
from .transfer import MODES, TABLES, index, sample


def bind(cur, cat, previous, sid, current_sha, scope):
    runs, snaps, head = (
        cat.resolve("focus." + name) for name in ("SourceRun", "Snapshot", "vSourceHead")
    )
    cur.execute(
        f"SELECT a.ScopeKey,b.ScopeKey,h.ScopeKey,h.HeadVersion,a.SourceRunId,x.ProjectionManifestSha,y.ProjectionManifestSha "
        f"FROM {head} h JOIN {runs} a ON h.SourceRunId=a.SourceRunId "
        f"JOIN {snaps} x ON x.SourceRunId=a.SourceRunId "
        f"JOIN {snaps} y ON x.PolicyId=y.PolicyId JOIN {runs} b ON y.SourceRunId=b.SourceRunId "
        "WHERE x.SnapshotId=%s AND y.SnapshotId=%s AND a.CutoffUtc<b.CutoffUtc AND a.Status='COMPLETE' "
        "AND x.Namespace='FIXTURE' AND y.Namespace='FIXTURE' AND a.Mode='FIXTURE' AND b.Mode='FIXTURE'",
        (previous["sid"], sid),
    )
    _require(
        cur.fetchall()
        == [(scope, scope, scope, 1, previous["run"], previous["manifest"], current_sha)],
        "INVALID_PREVIOUS_CUT",
    )


def worker(params):
    day = params["options"]["day"]
    _require(params["step"] == "acquire_admit" and params["role"] == "source" and day in (1, 2))
    original = p.write_projections
    create = cycle.create_request
    previous = params["previous"]
    _require((previous is None) == (day == 1))
    tables = {}
    directory = Path(params["runtime_dir"]).parent / "day1"

    def request(services, key, **kw):
        _require(key == "stage30-shift")
        return create(services, f"study45-day-{day}", **kw)

    def write(cursor, sid, rows, manifest, catalog):
        proofs = {e.table: e for e in manifest.tables}
        owner = _owner(cursor)
        if previous:
            bind(cursor, catalog, previous, sid, manifest.sha256, params["scope"])

        def insert(cur, cat, name, values, **kwargs):
            if name in TABLES:
                _require(cur is cursor and cat is catalog and name not in tables)
                _require(kwargs == {"batch_rows": 10000, "common_id": sid})
                path = directory / name
                if day == 1:
                    tables[name] = index(path, rows[name], proofs[name])
                else:
                    trials = tables[name] = [
                        sample(cur, cat, proofs[name], rows[name], sid, mode, owner, previous, path)
                        for mode in MODES
                    ]
                    for key in ("delta", "sent", "transferred_bytes"):
                        _require(trials[0][key] == trials[-1][key] and trials[1][key] == trials[2][key])
            return sql.bulk_insert(cur, cat, name, values, **kwargs)

        with patch.object(p, "bulk_insert", insert):
            original(cursor, sid, rows, manifest, catalog)
        _require(_owner(cursor) == owner)

    with (
        patch.object(cycle, "create_request", request),
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(p, "write_projections", write),
    ):
        data, inserts = cycle._worker(params)
    _require(tables.keys() == TABLES)
    return {"data": data, "inserts": inserts, "tables": tables, "peak_mib": peak_rss_mb()}


def verified(store, scope, run_id, sid, proof):
    start = perf_counter_ns()
    repo = Sources(store)
    doc = strict_loads(repo.read_evidence(run_id).manifest)
    _require(
        repo.read_run(run_id).status == "COMPLETE"
        and doc["scope_key"] == scope
        and sid == "SNP-" + doc["snapshot"]["content_sha"]
    )
    info = doc["projection_manifest"]
    manifest = p.ProjectionManifest(
        tuple(p.TableDigest(**e) for e in info["tables"]), tuple(info["deferred_tables"])
    )
    _require(manifest.sha256 == doc["snapshot"]["projection_manifest_sha"])
    expected = {e.table: e.rows for e in manifest.tables}
    snapshots = Snapshots(store)
    _require(snapshots.projection_counts(sid) == {k: v for k, v in expected.items() if v})
    snapshots.verify(sid, manifest)
    for e in manifest.tables:
        if e.table in TABLES:
            for r in proof[e.table] if isinstance(proof[e.table], list) else [proof[e.table]]:
                _require((e.rows, e.sha256) == (r["rows"], r["sha256"]))
    return {
        "manifest": manifest.sha256,
        "rows": sum(expected.values()),
        "tables_checked": len(expected),
        "verify_ns": perf_counter_ns() - start,
    }


def isolated(request, home, timeout, observe, *, module, env):
    _require(module == "tools.benchmark_cycle")
    return _child(request, home, timeout, observe, module="evidence.30.reuse_sql.compare", env=env)


def stop_after_input(stores, scope, pid):
    """Exercise terminal failure after acquisition so the next day has a free scope."""
    for step in cycle.PLAN_STEPS:
        if step.name not in {"schedule_executable", "schedule_forecast", "retention"}:
            continue
        repo = Pipelines(stores[step.role])
        states = {s.name: s for s in repo.steps(scope, pid)}
        _require(
            states["acquire_admit"].status == "completed" and states[step.name].status == "pending"
        )
        lease = repo.claim(
            scope,
            pid,
            step,
            role=step.role,
            owner="study-source-only",
            expected_version=states[step.name].version,
            lease_seconds=900,
            max_attempts=1,
        )
        repo.fail(lease, "STUDY_INPUT_ONLY", retryable=False, max_attempts=1)
    pipeline = Pipelines(stores["source"])
    statuses = {s.name: s.status for s in pipeline.steps(scope, pid)}
    _require(
        pipeline.active(scope) is None
        and statuses["acquire_admit"] == "completed"
        and all(
            state in ("failed", "blocked") for key, state in statuses.items() if key != "acquire_admit"
        )
    )
    return statuses


def run():
    days = []
    base = None
    with (
        TemporaryDirectory() as tmp,
        replica(Path(tmp), 1, SEED, release={}, dated=True) as (cfg, policies, stores, cut, empty),
    ):
        store = stores["source"]
        repo = Sources(store)
        for day in (1, 2):
            if day == 2:
                cut, empty, _ = refresh(cfg, cut)
            print("Starting cut", day, file=sys.stderr, flush=True)
            home = Path(tmp) / f"day{day}"
            home.mkdir()
            params = {
                "scope": cfg.scope_key,
                "policy_sha": policies.planning.semantic_sha,
                "start": perf_counter_ns(),
                "cutoff": cut,
                "runtime_dir": str(home),
                "step": "acquire_admit",
                "empty": empty,
                "previous": base,
                "options": {
                    "size": 1,
                    "day": day,
                    "engine": "native",
                    "solver": "off",
                    "max_moves": 0,
                    "budget_seconds": None,
                    "binary_source": True,
                },
            }
            with patch.object(cycle, "_child", isolated):
                out = cycle._call(store, "source", params, 700, home, lambda _: None)
            elapsed = perf_counter_ns() - params["start"]
            if "error" in out:
                raise ValueError(out)
            data = out["data"]
            fleet = data["fleet_counts"]
            print(fleet, file=sys.stderr, flush=True)
            _require(
                (fleet["all_jobs"], fleet["open_jobs"]) == ((4688, 4688) if day == 1 else (4876, 4875))
            )
            head = repo.head(cfg.scope_key)
            _require(head and head.version == day and head.cutoff_utc == cut)
            sid = (
                "SNP-"
                + strict_loads(repo.read_evidence(head.run_id).manifest)["snapshot"]["content_sha"]
            )
            audit = verified(store, cfg.scope_key, head.run_id, sid, out["tables"])
            replay = cycle._call(
                store,
                "source",
                dict(
                    params,
                    replay=True,
                    pipeline_id=data["pipeline_id"],
                    request_sha=data["request_sha"],
                ),
                300,
                home,
                lambda _: None,
            )
            _require(
                replay.get("data") == {}
                and replay.get("inserts") == []
                and repo.head(cfg.scope_key) == head
            )
            days.append(
                {
                    "day": day,
                    "head_version": head.version,
                    "cut": cut.isoformat(),
                    "fleet": fleet,
                    "snapshot": sid,
                    "instrumented_worker_ns": elapsed,
                    "study": out["tables"],
                    "audit": audit,
                    "replay_inserts": 0,
                    "intentional_stop": stop_after_input(stores, cfg.scope_key, data["pipeline_id"]),
                    "peak_mib": out["peak_mib"],
                }
            )
            if day == 1:
                base = {
                    "sid": sid,
                    "run": head.run_id,
                    "index": out["tables"],
                    "manifest": audit["manifest"],
                }
            else:
                _require(sid != base["sid"] and head.run_id != base["run"])
                first = verified(store, cfg.scope_key, base["run"], base["sid"], base["index"])
                _require(first["manifest"] == base["manifest"])
    folder = Path(__file__).parent
    return dict(
        **provenance(),
        cuts=days,
        retained_first=first,
        study_sha256={
            f: sha256((folder / f).read_bytes()).hexdigest()
            for f in ("compare.py", "transfer.py", "refresh.py", "run.sh")
        },
    )


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = worker(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - never print SQL values or credentials
            result = {
                "error": error_code(exc),
                "frames": [
                    (Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)
                ],
            }
        sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
    else:
        print(json.dumps(run(), indent=2, sort_keys=True))
