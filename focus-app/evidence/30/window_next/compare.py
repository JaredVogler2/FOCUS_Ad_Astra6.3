"""Time V3 dictionary reads for two synthetic frames, with and without outer checks."""

import json
import resource
import subprocess
import sys
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter_ns, process_time_ns
from types import SimpleNamespace

import focus_native

from focus import frame_kernel
from focus.data import dense_snapshot as dense
from focus.data import digest_window
from focus.native import PROTOCOL
from focus.simulation.benchmark_receipts import provenance

from ..restore.compare import FILES, read

FILES = (*FILES, "native/src/window.rs", "focus/frame_kernel.py", "evidence/30/window_next/compare.py")


def samples(directory):
    writer = digest_window.DigestWindow()
    for i in range(2):
        frame = read(directory, i)
        raw = dense._binary(frame[1])
        data = writer.pack(raw)
        keys = len(raw) // 32
        references = (33 * keys - len(data)) // 30
        if i and not references:
            raise RuntimeError("Missing cross-frame reuse")
        encoded = frame[0][: frame.start(1)] + b64encode(data) + frame[0][frame.end(1) :]
        yield (
            {
                "sha256": sha256(encoded).hexdigest(),
                "raw_sha256": frame[5].decode(),
                "entries": keys,
                "references": references,
                "expanded_bytes": int(frame[4]),
            },
            dense._FRAME.fullmatch(encoded),
            data,
            raw,
        )


def run(directory):
    if type(focus_native.PROTOCOL) is not int or focus_native.PROTOCOL != PROTOCOL or PROTOCOL != 3:
        raise RuntimeError("Wrong ABI")
    items = list(samples(directory))
    stats = {}
    control = SimpleNamespace(restore_digest_tokens=focus_native.restore_digest_tokens)
    arms = (("python", control), ("native", focus_native))
    for task in ("dictionary", "unpack"):
        cases = []
        for index in range(4):
            case = {"order": [], "measurements": {}}
            for name, module in arms if index % 2 == 0 else reversed(arms):
                case["order"].append(name)
                with frame_kernel.enabled(module) as calls:
                    wall, cpu = perf_counter_ns(), process_time_ns()
                    window = frame_kernel.read_window(digest_window.DigestWindow, digest_window._SLOTS)
                    if task == "dictionary":
                        out = [
                            window.unpack(data, meta["expanded_bytes"] // 65)
                            for meta, _, data, _ in items
                        ]
                    else:
                        for _, frame, _, _ in items:
                            block = dense._unpack(frame, window=window)
                            del block
                    del window
                    duration = {"cpu_ns": process_time_ns() - cpu, "wall_ns": perf_counter_ns() - wall}
                    if task == "dictionary":
                        if out != [raw for *_, raw in items]:
                            raise RuntimeError("Different dictionaries")
                        del out
                    if calls["window" if name == "native" else "python_window"] != 2 or calls[
                        "restore"
                    ] != (2 if task == "unpack" else 0):
                        raise RuntimeError("Unexpected dispatch")
                    case["measurements"][name] = {**duration, "counts": dict(calls)}
            cases.append(case)
        stats[task] = {
            "pairs": cases,
            "median_ms": {
                name: {
                    c: round(median(r["measurements"][name][c + "_ns"] for r in cases) / 1e6, 3)
                    for c in ("cpu", "wall")
                }
                for name, _ in arms
            },
        }
    return {
        **provenance(),
        "synthetic": True,
        "scope": "First two V3 frames. Both unpack arms use Rust restore and Python outer checks.",
        "protocol": PROTOCOL,
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
        "files": {name: sha256(Path(name).read_bytes()).hexdigest() for name in FILES},
        "module_sha256": sha256(Path(focus_native.focus_native.__file__).read_bytes()).hexdigest(),
        "samples": [meta for meta, *_ in items],
        "stats": stats,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "address_limit_bytes": resource.getrlimit(resource.RLIMIT_AS)[0],
    }


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2, sort_keys=True))
