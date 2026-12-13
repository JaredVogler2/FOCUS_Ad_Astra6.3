"""Synthetic fixture transport comparison. Run from the focus-app directory."""

import gc
import json
import os
import platform
import subprocess
import tempfile
import tracemalloc
import zlib
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import median
from time import monotonic_ns, process_time_ns

from focus.codec import canonical_bytes, strict_loads
from focus.data import fixture_gzip
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import Payload
from focus.data.plan_store import Plans

ROOT = Path(__file__).resolve().parents[3]
FILES = (
    "focus/codec.py",
    "focus/data/fixture_store.py",
    "focus/data/fixture_gzip.py",
    "focus/data/fixture_pages.py",
    "focus/data/fixture_display.py",
    "focus/data/payloads.py",
    "focus/data/plan_store.py",
    "focus/data/snapshot_store.py",
    "evidence/30/gzip/compare.py",
)
SEED = 2601027
PAIRS = 4


def measure(operation):
    gc.collect()
    tracemalloc.start()
    try:
        started = monotonic_ns()
        cpu = process_time_ns()
        result = operation()
        cpu_ns = process_time_ns() - cpu
        wall_ns = monotonic_ns() - started
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return result, {"peak_traced_bytes": peak, "cpu_ns": cpu_ns, "wall_ns": wall_ns}


def trial(payload, threshold):
    """Mirror just the fixture transport branch after admission, with zero rows."""
    raw = payload.raw
    sid = "SNP-" + payload.content_sha
    slot = "artifact:" + sid
    separate = len(raw) >= threshold
    with tempfile.TemporaryDirectory() as tmp:
        store = FixtureStore(Path(tmp))
        reader = Plans(store)

        def write():
            with store.transaction(slot, snapshot_payload=raw if separate else None) as state:
                state.update(scope="DEMO", fields={})
                if not separate:
                    state["gzip"] = b64encode(payload.payload_gzip).decode("ascii")

        _, writing = measure(write)
        restored, reading = measure(lambda: reader.read_snapshot("DEMO", sid))
        if restored != raw:
            raise RuntimeError("Snapshot readback differs")
        folder = store._folder(slot)
        head = strict_loads((folder / "HEAD").read_bytes())
        revision = folder / (head["sha"] + ".json")
        gz = folder / (payload.content_sha + ".gz")
        if head["version"] != 1 or gz.exists() != separate:
            raise RuntimeError("Unexpected fixture transport")
        files = {
            "revision_bytes": revision.stat().st_size,
            "gzip_file_bytes": gz.stat().st_size if separate else 0,
            "readback_sha256": sha256(restored).hexdigest(),
        }
        return {"write": writing, "read": reading}, files


def run():
    source = Random(SEED).randbytes(6 << 20)
    payload = Payload(canonical_bytes({"frames": [b64encode(source).decode("ascii")]}))
    thresholds = {"inline": len(payload.raw) + 1, "sidecar": fixture_gzip.THRESHOLD}
    if thresholds["sidecar"] > len(payload.raw):
        raise RuntimeError("Input no longer exercises default sidecar branch")
    # Prime imports before starting allocation measurements.
    for threshold in (0, 4096):
        trial(Payload(b"{}"), threshold)
    records = {name: {"trials": [], "threshold_bytes": t} for name, t in thresholds.items()}
    for pair in range(PAIRS):
        for name in reversed(records) if pair % 2 else records:
            result, files = trial(payload, thresholds[name])
            row = records[name]
            if row.setdefault("files", files) != files:
                raise RuntimeError("Size or content changed between trials")
            row["trials"].append(result)
    for row in records.values():
        row["median"] = {
            op: {k: median(t[op][k] for t in row["trials"]) for k in row["trials"][0][op]}
            for op in ("read", "write")
        }
    return {
        "synthetic": True,
        "scope": "Fixture transport only, no projection rows",
        "pairs": PAIRS,
        "seed": SEED,
        "raw_bytes": len(payload.raw),
        "raw_sha256": payload.content_sha,
        "source_sha256": {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in FILES},
        "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "dirty_measured_files": subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=all", "--", *FILES],
            cwd=ROOT,
            text=True,
        ).splitlines(),
        "host": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "zlib": zlib.ZLIB_RUNTIME_VERSION,
            "PYTHONHASHSEED": os.environ.get("PYTHONHASHSEED"),
        },
        "cases": records,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
