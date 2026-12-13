"""Bounded diagnostics for the first snapshot insert into a disposable SQL replica.

The source worker can be killed inside a transaction. Batch acknowledgements
are evidence of work attempted. Only the outer pipeline can prove publication.
"""

from pathlib import Path
from time import perf_counter_ns

from focus.codec import canonical_bytes, strict_loads
from focus.data.projections import _keys

_PHASES = (
    "seal",
    "validate",
    "locked_read",
    "gzip",
    "upload",
    "manifest",
    "projections",
    "commit",
    "stored",
)
_LIMIT = 16384


class StorageTimer:
    def __init__(self, home: Path):
        self.path = home / "storage.json"
        self.current = None
        self.finished = {}
        self.tables = {}
        self.size = 0

    def _save(self):
        tmp = self.path.with_suffix(".writing")
        tmp.write_bytes(
            canonical_bytes(
                {
                    "phase": self.current,
                    "completed_ms": self.finished,
                    "uploaded_bytes": self.size,
                    "acknowledged": self.tables,
                }
            )
        )
        tmp.replace(self.path)

    def phase(self, name):
        now = perf_counter_ns()
        if self.current:
            self.finished[self.current] = (now - self.started) // 1_000_000
        self.started = now
        self.current = name
        self._save()

    def uploaded(self, size):
        self.size = size
        self._save()

    def table(self, target):
        if self.current != "projections":
            return None
        values = self.tables[target] = {
            "rows": 0,
            "batches": 0,
            "json_bytes": 0,
            "driver_ms": 0,
            "elapsed_ms": 0,
        }
        self._save()
        started = perf_counter_ns()
        calls = 0

        def record(rows, batches, size, duration):
            nonlocal calls
            calls += duration
            elapsed = perf_counter_ns() - started
            values.update(
                rows=rows,
                batches=batches,
                json_bytes=size,
                driver_ms=calls // 1_000_000,
                elapsed_ms=elapsed // 1_000_000,
            )
            self._save()

        return record


def valid(data, budget_ms, inserts=None):
    """Require a phase prefix and allowlisted integer counts. Bind finished receipts to bulk logs."""
    if type(data) is not dict or data.keys() != {
        "phase",
        "completed_ms",
        "uploaded_bytes",
        "acknowledged",
    }:
        return False
    phase, times = data["phase"], data["completed_ms"]
    size, tables = data["uploaded_bytes"], data["acknowledged"]
    if phase not in _PHASES or type(times) is not dict or type(tables) is not dict:
        return False
    prefix = _PHASES[: _PHASES.index(phase)]
    if (
        times.keys() != set(prefix)
        or any(type(v) is not int or v < 0 for v in times.values())
        or sum(times.values()) > budget_ms
        or type(size) is not int
        or not 0 <= size < 2**31
        or (phase != "upload" and bool(size) != ("upload" in prefix))
        or (tables and "manifest" not in prefix)
        or not tables.keys() <= _keys().keys()
    ):
        return False
    elapsed = 0
    for row in tables.values():
        if (
            type(row) is not dict
            or row.keys() != {"rows", "batches", "json_bytes", "driver_ms", "elapsed_ms"}
            or any(type(v) is not int or not 0 <= v < 2**63 for v in row.values())
        ):
            return False
        n = row["batches"]
        if (
            not n <= row["rows"] <= n * 10000
            or not n * 2 <= row["json_bytes"] <= n * (4 << 20)
            or row["driver_ms"] > row["elapsed_ms"]
            or (not n and row["elapsed_ms"])
            or (n and row["json_bytes"] < row["rows"] * 3 + n)
        ):
            return False
        elapsed += row["elapsed_ms"]
    if elapsed > times.get("projections", budget_ms - sum(times.values())):
        return False
    if inserts is None:
        return True
    recorded = [entry for entry in inserts if entry["table"] in _keys()]
    return (
        phase == "stored"
        and len(recorded) == len(tables) > 0
        and tables.keys() == {entry["table"] for entry in recorded}
        and all(
            tables[r["table"]][k] == r[k] for r in recorded for k in ("rows", "batches", "json_bytes")
        )
    )


def read(home, stages, elapsed_ms):
    """Only export a valid acquisition subinterval, even after an interrupted write."""
    if "complete" not in stages:
        return {}
    try:
        with (home / "storage.json").open("rb") as fp:
            raw = fp.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            return {}
        data = strict_loads(raw)
    except (OSError, ValueError, RecursionError):
        return {}
    budget = stages.get("store_snapshot", elapsed_ms - sum(stages.values()))
    return {"snapshot_storage": data} if valid(data, budget) else {}
