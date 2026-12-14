"""Time independent checks of six discarded collections and the retained census."""

import json
import resource
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter_ns, process_time_ns

import focus_native

from focus.codec import canonical_bytes, strict_loads
from focus.data import dense_snapshot as dense
from focus.native import PROTOCOL
from focus.simulation.benchmark_receipts import provenance

from ..reader_speed.compare import _read, _samples

FILES = (
    "native/Cargo.toml",
    "native/Cargo.lock",
    "native/src/lib.rs",
    "native/src/fragment.rs",
    "focus/data/dense_snapshot.py",
    "focus/codec.py",
    "evidence/30/snapshot50/typed30paths.py",
    "evidence/30/reader_speed/compare.py",
    "evidence/30/fragment_next/compare.py",
)


def samples(directory):
    path = Path("evidence/30/snapshot50/typed30paths.json")
    inputs = _samples(directory)
    collections = {}
    for sample in strict_loads(path.read_bytes())["samples"]:
        path = sample["collection"].split(".")
        data = strict_loads(inputs[path[-1]])["rows"]
        for k in reversed(path):
            data = {k: data}
        collections[sample["collection"]] = canonical_bytes(data)
    return collections


def run(directory):
    if type(focus_native.PROTOCOL) is not int or focus_native.PROTOCOL != PROTOCOL or PROTOCOL != 3:
        raise RuntimeError("Unexpected native protocol")
    cases = samples(directory)
    expected = {name: canonical_bytes(_read(dense, wire)) for name, wire in cases.items()}
    calls = {}
    inputs = {}
    timings = []
    for name, wire in cases.items():
        with dense._discarded_ascii_trial(focus_native) as counts:
            if canonical_bytes(_read(dense, wire)) != expected[name]:
                raise RuntimeError("Changed output")
        if bool(counts["entries"]) != name.startswith("sections."):
            raise RuntimeError("Unexpected coverage")
        calls[name] = dict(counts)
        inputs[name] = {
            "bytes": len(wire),
            "input_sha256": sha256(wire).hexdigest(),
            "output_sha256": sha256(expected[name]).hexdigest(),
        }
    arms = (("reference", None), ("trial", focus_native))
    for i in range(16):
        pair = {}
        for name, module in arms if i % 2 == 0 else reversed(arms):
            with dense._discarded_ascii_trial(module) as counts:
                wall, cpu = perf_counter_ns(), process_time_ns()
                output = {key: _read(dense, wire) for key, wire in cases.items()}
                pair[name] = {"cpu_ns": process_time_ns() - cpu, "wall_ns": perf_counter_ns() - wall}
            if {k: canonical_bytes(v) for k, v in output.items()} != expected:
                raise RuntimeError("Changed retained bytes")
            if counts["entries"] != (sum(t["entries"] for t in calls.values()) if module else 0):
                raise RuntimeError("Unexpected dispatch")
            del output
        timings.append(pair)
    return {
        **provenance(),
        "synthetic": True,
        "scope": "Seven 256-row collections including a retained census. Parser only.",
        "protocol": PROTOCOL,
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
        "files": {n: sha256(Path(n).read_bytes()).hexdigest() for n in FILES},
        "module_sha256": sha256(Path(focus_native.focus_native.__file__).read_bytes()).hexdigest(),
        "inputs": inputs,
        "counts": calls,
        "pairs": timings,
        "median_ms": {
            name: {
                c: round(median(t[name][c + "_ns"] for t in timings) / 1e6, 3) for c in ("cpu", "wall")
            }
            for name, _ in arms
        },
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "address_limit_bytes": resource.getrlimit(resource.RLIMIT_AS)[0],
    }


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2, sort_keys=True))
