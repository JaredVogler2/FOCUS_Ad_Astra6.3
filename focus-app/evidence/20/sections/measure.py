"""Measure the standalone codec using previously verified synthetic line 1301.

No new acquisition, solver invocation, promotion, authorization or display.
"""

from __future__ import annotations

import gc
import json
import platform
import resource
import subprocess
import sys
from dataclasses import asdict
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from time import perf_counter, process_time

from focus.codec import strict_loads
from focus.data.section_codec import DEFAULT_LIMITS, encode_section, iter_decoded

ROOT = Path(__file__).resolve().parents[3]


def measurement(value, raw):
    cpu = process_time()
    wall = perf_counter()
    encoded = encode_section(value)
    packed = (perf_counter() - wall, process_time() - cpu)
    digest = sha256(encoded).hexdigest()
    cpu = process_time()
    wall = perf_counter()
    got = sha256()
    target = memoryview(raw)
    offset = 0
    chunks = 0
    maximum = 0
    for chunk in iter_decoded(encoded, expected_sha256=digest):
        if chunk != target[offset : offset + len(chunk)]:
            raise ValueError("EXPANDED_BYTES_DIFFER")
        got.update(chunk)
        chunks += 1
        maximum = max(maximum, len(chunk))
        offset += len(chunk)
    if offset != len(raw):
        raise ValueError("TRUNCATED_SECTION")
    checked = (perf_counter() - wall, process_time() - cpu)
    return encoded, {
        "wire_bytes": len(encoded),
        "wire_sha256": digest,
        "raw_sha256": got.hexdigest(),
        "verified_bytes": offset,
        "output_chunks": chunks,
        "largest_output_chunk": maximum,
        "encode_wall_seconds": round(packed[0], 4),
        "encode_cpu_seconds": round(packed[1], 4),
        "verify_stream_and_compare_wall_seconds": round(checked[0], 4),
        "verify_stream_and_compare_cpu_seconds": round(checked[1], 4),
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def stream_worker():
    """Process a frame under a separate address-space cap without a source tree."""
    cap = 256 << 20
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    expected = sys.stdin.buffer.read(32).hex()
    frame = sys.stdin.buffer.read(DEFAULT_LIMITS.frame_bytes + 1)
    baseline = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t = perf_counter()
    cpu = process_time()
    size = 0
    expanded = sha256()
    for chunk in iter_decoded(frame, expected_sha256=expected):
        expanded.update(chunk)
        size += len(chunk)
    print(
        json.dumps(
            {
                "wall_seconds": round(perf_counter() - t, 4),
                "cpu_seconds": round(process_time() - cpu, 4),
                "address_space_limit_bytes": cap,
                "verified_bytes": size,
                "raw_sha256": expanded.hexdigest(),
                "peak_rss_after_frame_read_kib": baseline,
                "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            }
        )
    )


def main(worker):
    bridge = import_module("evidence.20.scale.bridge")
    line = 1301
    meta = strict_loads((bridge.CACHE / f"{line}.json").read_bytes())
    archived = strict_loads((ROOT / "evidence/20/scale/result.json").read_bytes())["lines"][0]
    if archived["line"] != line or archived["v1_sha"] != meta["v1_sha"]:
        raise ValueError("WRONG_FIXTURE")
    raw = bridge.restore(bridge.read_frame(line), meta)
    body = strict_loads(raw)
    receipt = {
        "line": line,
        "python": platform.python_version(),
        "platform": platform.system(),
        "canonical_codec_sha256": sha256((ROOT / "focus/codec.py").read_bytes()).hexdigest(),
        "codec_sha256": sha256((ROOT / "focus/data/section_codec.py").read_bytes()).hexdigest(),
        "bounds": asdict(DEFAULT_LIMITS),
        "jobs": len(body["census"]["jobs"]),
        "phases": len(body["sections"]["quality"]["phases"]),
        "edges": len(body["sections"]["graph"]["edges"]),
        "v1_sha256": meta["v1_sha"],
        "previous_experimental_wire_bytes": meta["wire_bytes"],
        "peak_rss_before_codec_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }
    if receipt["v1_sha256"] != sha256(raw).hexdigest():
        raise ValueError("SOURCE_MISMATCH")
    runs = []
    for _ in range(2):
        gc.collect()
        encoded, run = measurement(body, raw)
        runs.append(run)
    if runs[0]["wire_sha256"] != runs[1]["wire_sha256"]:
        raise ValueError("REPEAT_MISMATCH")
    # This worker started before we built the full reference. A later fork
    # would inherit a large historical high-water mark from the parent.
    response, _ = worker.communicate(bytes.fromhex(runs[0]["wire_sha256"]) + encoded, timeout=180)
    if worker.returncode:
        raise ValueError("STREAM_WORKER_FAILED")
    measured = json.loads(response)  # Timing telemetry includes fractional seconds.
    if measured["verified_bytes"] != len(raw) or measured["raw_sha256"] != meta["v1_sha"]:
        raise ValueError("STREAM_MISMATCH")
    print(json.dumps(dict(receipt, runs=runs, isolated_stream=measured), indent=2, sort_keys=True))


if __name__ == "__main__":
    if sys.argv[1:] == ["--stream"]:
        stream_worker()
    elif len(sys.argv) == 1:
        with subprocess.Popen(
            [sys.executable, "-B", "-m", "evidence.20.sections.measure", "--stream"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as child:
            main(child)
    else:
        raise SystemExit("unexpected argument")
