"""Pair a reference JSON producer and its opt-in native encoder on identical inputs."""

import gc
import json
import platform
import resource
from contextlib import nullcontext
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from focus import codec, frame_kernel, native
from focus.data import projections

ROOT = Path(__file__).resolve().parents[3]
PAIRS = 8


def paired(operation, kernel):
    observations = []
    calls = {}
    reference = operation()
    # Compare full bytes on every run. The hash identifies the common result.
    for i in range(PAIRS + 1):
        pair = {}
        for variant in ("rust", "python") if i % 2 else ("python", "rust"):
            gc.collect()
            with frame_kernel.enabled(kernel) as counters:
                start = perf_counter_ns()
                cpu = process_time_ns()
                with frame_kernel.initial_writer() if variant == "rust" else nullcontext():
                    output = operation()
                pair[variant] = {
                    "cpu_ns": process_time_ns() - cpu,
                    "wall_ns": perf_counter_ns() - start,
                }
                if output != reference:
                    raise ValueError("changed producer bytes")
                if variant == "rust":
                    if not counters["json"] or counters["python_json"]:
                        raise ValueError("kernel did not handle all expected batches")
                    if calls and calls != dict(counters):
                        raise ValueError("unstable dispatch counts")
                    calls = dict(counters)
                elif counters["json"]:
                    raise ValueError("native operation in control")
                del output
        if i:
            observations.append(pair)
    return {
        "sha256": sha256(reference).hexdigest(),
        "bytes": len(reference),
        "calls": calls,
        "samples": observations,
        "median_cpu_ms": {
            k: round(median(item[k]["cpu_ns"] for item in observations) / 1e6, 3)
            for k in ("python", "rust")
        },
        "cpu_wins": sum(item["rust"]["cpu_ns"] < item["python"]["cpu_ns"] for item in observations),
    }


def measure(folder):
    kernel = native._trial_kernel()
    if not callable(getattr(kernel, "canonical_bytes", None)):
        raise TypeError("protocol 3 wheel required")
    samples = import_module("evidence.30.chunks.compare").inventory()
    batches = paired(
        lambda: b"".join(codec.canonical_chunks(samples, _encode_group=frame_kernel.writer())), kernel
    )
    if batches["sha256"] != sha256(codec.canonical_bytes(samples)).hexdigest():
        raise ValueError("chunking mismatch")
    samples.clear()
    gc.collect()
    rows = import_module("evidence.30.manifest_next.compare").make_inputs(folder)
    manifest = paired(lambda: codec.canonical_bytes(projections.projection_manifest(rows)), kernel)
    files = [
        "focus/codec.py",
        "focus/frame_kernel.py",
        "focus/data/projections.py",
        "native/src/lib.rs",
        "evidence/30/encode_next/compare.py",
    ]
    return {
        "synthetic": True,
        "operation": "Initial JSON producer only. No SQL, storage, compression, validation or scheduling.",
        "pairs": PAIRS,
        "python": platform.python_version(),
        "protocol": kernel.PROTOCOL,
        "sha256": {f: sha256((ROOT / f).read_bytes()).hexdigest() for f in files},
        "rows": {k: len(v) for k, v in rows.items()},
        "inventory": batches,
        "manifest": manifest,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as work:
        print(json.dumps(measure(Path(work)), indent=2, sort_keys=True))
