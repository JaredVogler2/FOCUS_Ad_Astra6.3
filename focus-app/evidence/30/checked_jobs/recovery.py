"""Reuse the pinned two-cut SQL failure drill with independently selected job checks."""

import os
import sys
import traceback
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import sql
from focus.simulation.benchmark_failures import error_code
from tools.benchmark_cycle import _require

from ..seal_sql import compare as seal


def worker(params):
    trial = p.stream_projection_trial
    insert = p.bulk_insert
    checked = []

    def checked_jobs():
        return trial(jobs=True, readback=True)

    def observe(cur, catalog, name, rows, **kwargs):
        if name == "focus.SnapshotJob":
            _require(type(rows) is sql._JobBindings)
            checked.append(name)
        return insert(cur, catalog, name, rows, **kwargs)

    with (
        patch.object(p, "stream_projection_trial", checked_jobs),
        patch.object(p, "bulk_insert", observe),
    ):
        report = seal.worker(params)
    _require(checked == ["focus.SnapshotJob"])
    return {**report, "job_streams": len(checked)}


def run():
    child = seal._child

    def launch(*args, module, **kwargs):
        _require(module == "evidence.30.seal_sql.compare")
        return child(*args, module="evidence.30.checked_jobs.recovery", **kwargs)

    with patch.object(seal, "_child", launch):
        report = seal.run()
    for name in (
        "focus/data/projections.py",
        "focus/data/sql.py",
        "evidence/30/checked_jobs/recovery.py",
    ):
        report["files"][name] = sha256(Path(name).read_bytes()).hexdigest()
    return report


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = worker(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - never include source values or credentials
            result = {
                "error": error_code(exc),
                "frames": [
                    (Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)
                ],
            }
    else:
        result = run()
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
