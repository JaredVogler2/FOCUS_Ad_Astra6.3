"""CPU-only comparison of snapshot projection binding and independent row readback."""

import gc
import json
import os
from datetime import UTC, datetime
from functools import cache
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median
from time import perf_counter_ns, process_time_ns

from focus.data import projections as p
from focus.data.sql import bulk_insert, observe_bulk_inserts
from focus.engine.benchmark import _hardware, _peak_rss_kib, _revision

STRIDE = 6
PAIRS = 3


class _Capture:
    """No driver. Every measured table fits in one parameterized batch."""

    def __init__(self, rows):
        self.sizes = iter(len(group) for group in rows.values())
        self.commands = []

    def execute(self, sql, params=()):
        if not params:
            assert sql == "SELECT @@TRANCOUNT, XACT_STATE()"
            self.answer = (1, 1)
            return
        self.commands.append((sql, params))
        self.answer = (next(self.sizes),)

    def fetchone(self):
        return self.answer


@cache
def _wall_columns(table):
    return tuple(
        c.name
        for c in p._fields(table)
        if c.name.endswith("Local") and c.sql_type.startswith("datetime2(")
    )


def _old_bind(table, row, sid):
    typed = p._typed(table, row, sid)
    for column in _wall_columns(table):
        value = typed[column]
        if value is not None:
            typed[column] = datetime.fromisoformat(value).replace(tzinfo=UTC)
    return typed


def _old_write(cursor, sid, rows, manifest):
    assert p.projection_manifest(rows) == manifest
    for table in p._keys():
        if table in rows:
            block = bulk_insert(
                cursor,
                p._catalog(),
                table,
                (_old_bind(table, row, sid) for row in rows[table]),
                batch_rows=10000,
                common_id=sid,
            )
            assert block.rows == len(rows[table])


def _old_hash(records, table):
    _, conversions = p._layout(table)
    digest = sha256()
    seen = 0
    for row in records:
        digest.update(p._wire(c(v, True) for c, v in zip(conversions, row, strict=True)))
        seen += 1
    return seen, digest.hexdigest()


def _time(write, read, sid, rows, manifest, reference, stored):
    gc.collect()
    cursor = _Capture(rows)
    with observe_bulk_inserts() as log:
        start = process_time_ns(), perf_counter_ns()
        write(cursor, sid, rows, manifest)
        write_us = (process_time_ns() - start[0]) // 1000
        write_wall_us = (perf_counter_ns() - start[1]) // 1000
    assert cursor.commands == reference
    assert [entry["table"] for entry in log] == list(rows)
    assert all(entry["batches"] == 1 and entry["rows"] == len(rows[entry["table"]]) for entry in log)
    start = process_time_ns(), perf_counter_ns()
    observed = {table: read(records, table) for table, records in stored.items()}
    hash_us = (process_time_ns() - start[0]) // 1000
    hash_wall_us = (perf_counter_ns() - start[1]) // 1000
    assert observed == {d.table: (d.rows, d.sha256) for d in manifest.tables}
    return {
        "write_with_precheck_cpu_us": write_us,
        "write_with_precheck_wall_us": write_wall_us,
        "rehash_cpu_us": hash_us,
        "rehash_wall_us": hash_wall_us,
        "combined_cpu_us": write_us + hash_us,
        "combined_wall_us": write_wall_us + hash_wall_us,
    }


def main():
    if not __debug__:
        raise RuntimeError("Enable assertions for the parity check")
    case = import_module("evidence.04.projections").Case(1)
    source = {"focus.Snapshot" + name: group[::STRIDE] for name, group in case.line(1201).items()}
    rows = {
        table: [p._typed(table, row, case.snapshot) for row in source[table]]
        for table in p._keys()
        if table in source
    }
    manifest = p.projection_manifest(rows)
    stored = {
        table: [tuple(r.values()) for r in sorted(records, key=lambda r, table=table: p._key(table, r))]
        for table, records in rows.items()
    }
    cursor = _Capture(rows)
    _old_write(cursor, case.snapshot, rows, manifest)
    args = case.snapshot, rows, manifest, cursor.commands, stored
    paths = {"control": (_old_write, _old_hash), "current": (p.write_projections, p._digest_sql_rows)}
    for path in paths.values():
        _time(*path, *args)
    runs = {label: [] for label in paths}
    for i in range(PAIRS):
        for label in paths if not i % 2 else reversed(paths):
            runs[label].append(_time(*paths[label], *args))
    medians = {
        label: {key: median(x[key] for x in samples) for key in samples[0]}
        for label, samples in runs.items()
    }
    docs = [Path(p.__file__), Path(import_module("focus.data.sql").__file__), Path(__file__)]
    receipt = {
        "synthetic": True,
        "experiment": "snapshot-projection-cpu",
        "engine": "python",
        **_revision(),
        "hardware": _hardware(),
        "files": {f.name: sha256(f.read_bytes()).hexdigest() for f in docs},
        "config": {
            "source": case.spec,
            "line": 1201,
            "stride": STRIDE,
            "bound_rows": 10000,
            "pairs": PAIRS,
            "nice": os.nice(0),
            "driver": None,
            "sql_server": None,
        },
        "policy": {case.policy.policy_id: case.policy.semantic_sha},
        "measured_rows": {t: len(v) for t, v in rows.items()},
        "total_rows": sum(len(v) for v in rows.values()),
        "manifest_sha256": manifest.sha256,
        "bound_bytes_identical": True,
        "rehash_identical": True,
        "decision_digest": None,
        "schedule_produced": False,
        "measurements": runs,
        "medians": medians,
        "peak_process_rss_kib": _peak_rss_kib(),
    }
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
