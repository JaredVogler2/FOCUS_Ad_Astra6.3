"""Run with the folder from evidence/30/snapshot50/measure.py.

From focus-app:
(ulimit -v 435000 && PYTHONHASHSEED=42 python -B -m evidence.30.reader_speed.compare /tmp/measure30/50)
Extracts 256 rows from each of seven synthetic collections using the existing
pinned sample hashes. Measures parser setup, streaming read and exact canonical
checks only. Frame extraction, decompression, domain conversion and delivery
are excluded. The two readers use the same interpreter and codec.
"""

from __future__ import annotations

import argparse
import cProfile
import json
import pstats
import resource
import subprocess
import sys
from hashlib import sha256
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import process_time_ns

from focus.codec import canonical_bytes
from focus.data import dense_snapshot

BASE = "c81bb154b2cf80e926c3a3d5842c39cc840ef723"
MODULE = "focus/data/dense_snapshot.py"
PAIRS = 24


def _baseline():
    original = subprocess.check_output(["git", "show", f"{BASE}:focus-app/{MODULE}"])
    with TemporaryDirectory() as folder:
        path = Path(folder) / "original.py"
        path.write_bytes(original)
        spec = spec_from_file_location("_control_dense", path)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
    return module, sha256(original).hexdigest()


def _samples(folder):
    source = import_module("evidence.30.snapshot50.typed30paths")
    expected = json.loads(Path("evidence/30/snapshot50/typed30paths.json").read_bytes())
    hashes = {
        sample["collection"].split(".")[-1]: sample["canonical_sha256"]
        for sample in expected["samples"]
    }
    inputs = {}
    for number, name, marker, mapping in source._SAMPLES:
        rows = source._rows(folder, number, marker, mapping)
        encoded = canonical_bytes(rows)
        if len(rows) != 256 or sha256(encoded).hexdigest() != hashes[name]:
            raise ValueError("Unexpected collection bytes")
        inputs[name] = b'{"rows":' + encoded + b"}"
    return inputs


def _read(module, wire):
    reader = module._Reader(None, set(), None, source=(wire,))
    result = reader.read()
    if reader.i != len(reader.data) or any(reader.chunks):
        raise ValueError("Trailing bytes")
    return result


def _profile(mod, inputs):
    probe = cProfile.Profile()
    for wire in inputs.values():
        probe.runcall(_read, mod, wire)
    stats = pstats.Stats(probe)
    calls = {"total": stats.total_calls}
    for (_, _, name), (_, count, *_) in stats.stats.items():
        if name in {"_unique", "_value", "encode_plain", "raw_decode"}:
            calls[name] = calls.get(name, 0) + count
    return calls


def compare(folder):
    baseline, digest = _baseline()
    modules = {"baseline": baseline, "candidate": dense_snapshot}
    inputs = _samples(folder)
    times = {name: {v: [] for v in modules} for name in inputs}
    totals = {v: [] for v in modules}
    for trial in range(PAIRS + 1):
        order = list(modules) if trial % 2 else list(reversed(modules))
        for name, wire in inputs.items():
            for variant in order:
                module = modules[variant]
                start = process_time_ns()
                result = _read(module, wire)
                duration = process_time_ns() - start
                if canonical_bytes(result) != wire:
                    raise ValueError("Read changed canonical data")
                del result
                if trial:
                    times[name][variant].append(duration)
        if trial:
            for variant in modules:
                totals[variant].append(sum(t[variant][-1] for t in times.values()))
    return {
        "scope": "Synthetic bounded parser and canonical byte checks only, no frame unpacking or typed conversion",
        "synthetic": True,
        "python": sys.version.split()[0],
        "pairs": PAIRS,
        "rows_per_sample": 256,
        "first_variant_in_timed_pairs": "baseline",
        "pair_totals_cpu_ns": totals,
        "median_total_cpu_ns": {v: median(t) for v, t in totals.items()},
        "candidate_faster_pairs": sum(a > b for a, b in zip(*totals.values(), strict=True)),
        "samples": [
            {
                "collection": name,
                "original_canonical_sha256": sha256(wire[8:-1]).hexdigest(),
                "wrapped_bytes": len(wire),
                "median_cpu_ns": {v: median(t) for v, t in times[name].items()},
            }
            for name, wire in inputs.items()
        ],
        "separate_profile_calls": {name: _profile(mod, inputs) for name, mod in modules.items()},
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "address_space_limit": resource.getrlimit(resource.RLIMIT_AS)[0],
        "baseline": BASE,
        "baseline_module_sha256": digest,
        "sources": {
            p: sha256(Path(p).read_bytes()).hexdigest()
            for p in (
                MODULE,
                "focus/codec.py",
                "evidence/30/snapshot50/typed30paths.py",
                "evidence/30/reader_speed/compare.py",
            )
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(compare(parser.parse_args().folder), indent=2, sort_keys=True))
