"""Isolated reference vs installed wheel. The solver never dispatches to this code."""

import json
import platform
import statistics
import subprocess
import zlib
from hashlib import sha256
from pathlib import Path
from time import process_time_ns

import focus_native

from focus.codec import canonical_bytes, content_sha256
from focus.data import dense_snapshot as dense
from focus.native import PROTOCOL, resolve_engine, trial_canonical_bytes, trial_content_sha256
from focus.simulation.benchmark_receipts import provenance


def compare(reference, trial, reps=5):
    before = []
    after = []
    for i in range(reps):
        pair = ((before, reference), (after, trial))
        results = []
        for samples, fn in pair[:: 1 if i % 2 else -1]:
            start = process_time_ns()
            result = fn()
            samples.append((process_time_ns() - start) // 1000)
            results.append(result)
        assert results[0] == results[1]
    return {
        "reference_us": before,
        "trial_us": after,
        "median_reference_us": statistics.median(before),
        "median_trial_us": statistics.median(after),
        "output_hash": sha256(results[0]).hexdigest() if type(results[0]) is bytes else results[0],
    }


def census(idx):
    return {
        "job_id": "JOB-" + sha256(str(idx).encode()).hexdigest(),
        "line": 1301 + idx // 7500,
        "soi": f"Équipe {idx}",
        "disposition": "ADMITTED",
        "reasons": [],
        "executable_only": [],
        "conditional": [],
        "team": f"PROD-{idx % 6}",
        "station": "0700",
        "earliest": "2026-10-26T06:00:00Z",
        "actual_start": None,
        "actual_complete": None,
    }


def run():
    assert focus_native.PROTOCOL == PROTOCOL and resolve_engine("native")["used"] == "python"
    rows = [census(i) for i in range(7500)]
    batch = rows[:256]
    frame = canonical_bytes(rows * 12)
    assert len(frame) < dense._BLOCK
    files = [
        "native/Cargo.lock",
        "native/Cargo.toml",
        "native/src/lib.rs",
        "native/src/tokens.rs",
        "focus/native.py",
        "focus/data/dense_snapshot.py",
        "evidence/30/native/compare.py",
    ]
    return {
        **provenance(),
        "synthetic": True,
        "scope": "isolated census-shaped records, no scheduling",
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
        "python": platform.python_version(),
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "kernel_protocol": PROTOCOL,
        "files": {p: sha256(Path(p).read_bytes()).hexdigest() for p in files},
        "module_sha": sha256(Path(focus_native.focus_native.__file__).read_bytes()).hexdigest(),
        "clock": "process CPU microseconds",
        "unique_jobs": len(rows),
        "batch": len(batch),
        "batch_bytes": compare(lambda: canonical_bytes(batch), lambda: trial_canonical_bytes(batch)),
        "batch_sha": compare(lambda: content_sha256(batch), lambda: trial_content_sha256(batch)),
        "census_bytes": compare(lambda: canonical_bytes(rows), lambda: trial_canonical_bytes(rows)),
        "census_sha": compare(lambda: content_sha256(rows), lambda: trial_content_sha256(rows)),
        "frame_rows": len(rows) * 12,
        "frame_bytes": len(frame),
        "frame_input_sha": sha256(frame).hexdigest(),
        "v2_pack": compare(
            lambda: dense._pack(frame, 0),
            lambda: dense._pack(frame, 0, tokenizer=focus_native.digest_tokens),
        ),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
