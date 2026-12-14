"""Compare dense projection inserts on a fresh, local, disposable SQL Server only."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, sql
from focus.simulation.benchmark import _child
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tools.benchmark_cycle import _require, _worker
from tools.benchmark_replica import replica

_MODULE = "evidence.30.transport_next.compare"
_MODES = ("plain", "ahead", "gzip", "both")
_SUFFIXES = ("Phase", "Edge", "ReworkLink", "JobRequirement", "RoleDemand")
_TABLES = {"focus.Snapshot" + name for name in _SUFFIXES}


class Observe:
    """Count only the batch parameter, excluding SQL, snapshot ID and driver quoting."""

    def __init__(self, cursor):
        self.cursor = cursor
        self.driver_ns = self.payload_bytes = self.packed = 0

    def execute(self, statement, params=()):
        if params:
            payload = params[-1]
            self.payload_bytes += len(payload)
            self.packed += int(isinstance(payload, bytes))
        self.start = perf_counter_ns()
        if params:
            self.cursor.execute(statement, params)
        else:
            self.cursor.execute(statement)

    def fetchone(self):
        row = self.cursor.fetchone()
        self.driver_ns += perf_counter_ns() - self.start
        return row


def check(cursor, catalog, entry, sid):
    """Read all columns in typed key order before rolling back this test batch."""
    target = catalog.resolve(entry.table)
    fields = ",".join(c.quoted for c in p._fields(entry.table))
    order = ",".join(
        f"CONVERT(varbinary(max),{c.quoted})" if "char" in c.sql_type else c.quoted
        for c in p._key_fields(entry.table)[1:]
    )
    cursor.execute(f"SELECT {fields} FROM {target} WHERE SnapshotId=%s ORDER BY {order}", (sid,))
    _require(p._digest_sql_rows(cursor, entry.table) == (entry.rows, entry.sha256))


def measure(cursor, catalog, entry, records, sid, mode):
    table = entry.table
    cursor.execute("SAVE TRANSACTION DenseTrial")
    observed = Observe(cursor)
    with sql.snapshot_insert_trial(
        lookahead=mode in ("ahead", "both"), adaptive_gzip=mode in ("gzip", "both")
    ):
        start = perf_counter_ns()
        result = sql.bulk_insert(
            observed,
            catalog,
            table,
            p._insert_rows(table, records, sid, catalog),
            batch_rows=10000,
            common_id=sid,
        )
        elapsed = perf_counter_ns() - start
    _require(result.rows == entry.rows and result.batches > 0)
    check(cursor, catalog, entry, sid)
    cursor.execute("ROLLBACK TRANSACTION DenseTrial")
    cursor.execute(f"SELECT COUNT_BIG(*) FROM {catalog.resolve(table)} WHERE SnapshotId=%s", (sid,))
    _require(cursor.fetchone() == (0,))
    return {
        "mode": mode,
        "wall_ns": elapsed,
        "driver_ns": observed.driver_ns,
        "payload_bytes": observed.payload_bytes,
        "packed": observed.packed,
        "rows": result.rows,
        "batches": result.batches,
        "json_bytes": result.json_bytes,
    }


def compare(params):
    """Run under the disposable source identity. Keep all real checks and the original final write."""
    _require(params["role"] == "source" and params["step"] == "acquire_admit")
    original = p.write_projections
    samples = {}

    def write(cursor, sid, rows, manifest, catalog):
        proofs = {entry.table: entry for entry in manifest.tables}
        _require(p.projection_manifest(rows) == manifest)

        def insert(cur, cat, name, values, **kwargs):
            if name in _TABLES:
                _require(
                    type(values) is sql._ScalarRows
                    and cur is cursor
                    and cat is catalog
                    and name not in samples
                )
                trial = []
                # Rotate first position across all four conditions.
                for i in range(len(_MODES)):
                    for mode in _MODES[i:] + _MODES[:i]:
                        result = measure(cur, cat, proofs[name], rows[name], sid, mode)
                        trial.append(result)
                _require(len({(r["rows"], r["batches"], r["json_bytes"]) for r in trial}) == 1)
                samples[name] = {"sha256": proofs[name].sha256, "trials": trial}
            return sql.bulk_insert(cur, cat, name, values, **kwargs)

        with patch.object(p, "bulk_insert", insert):
            original(cursor, sid, rows, manifest, catalog)

    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(p, "write_projections", write),
    ):
        data, _ = _worker(params)
    _require(samples.keys() == _TABLES and data["fleet_counts"]["all_jobs"] == 4688)
    return {"tables": samples, "fleet": data["fleet_counts"], "peak_mib": peak_rss_mb()}


def run(*, module=_MODULE):
    release = {}
    with (
        TemporaryDirectory() as tmp,
        replica(Path(tmp), 1, 2601027, release=release, dated=True) as (
            cfg,
            policies,
            stores,
            cut,
            empty,
        ),
    ):
        bound = stores["source"].factory.settings
        response, output = _child(
            {
                "scope": cfg.scope_key,
                "policy_sha": policies.planning.semantic_sha,
                "role": "source",
                "step": "acquire_admit",
                "runtime_dir": tmp,
                "login": bound.sql_user,
                "password": bound.sql_password.reveal(),
                "options": {"size": 1, "solver": "off", "max_moves": 0, "budget_seconds": None},
                "empty": empty,
                "start": perf_counter_ns(),
                "cutoff": cut,
            },
            Path(tmp),
            1200,
            lambda _: None,
            module=module,
            env={"PATH": os.defpath, "HOME": tmp, "LANG": "C.UTF-8", "FOCUS_ROLE": "source"},
        )
        _require(response == 0)
        result = strict_loads(output)
        _require("error" not in result, result.get("error"))
    return {**provenance(), "synthetic": True, "seed": 2601027, **result}


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - never publish values or credentials
            result = {"error": error_code(exc)}
    else:
        result = run()
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
