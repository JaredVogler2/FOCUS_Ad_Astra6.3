"""Compare complete typed batch work on small synthetic frame prefixes.

Pass the snapshot sizing folder and the application directory in an aa2143e
checkout. Only the two pinned Python modules are read from the control tree.
Both variants use the same current domain constructors and codec.
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
from hashlib import sha256
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from time import process_time_ns

from focus.codec import _convert, canonical_bytes
from focus.data import staging_snapshot

samples = import_module("evidence.30.snapshot50.typed30paths")
_REPEATS = 20
_CONTROL = {
    "typed_batches": "fbdb8963c584bcebc4baa16b94f9d106fab006a447b234e99bafc4cc54c4235c",
    "staging_snapshot": "0f2c962b9e3fa9fd62c19e35e8879fbf4be23445efca4754025ec538abff41ff",
}


def _baseline(root):
    loaded = {}
    for name, digest in _CONTROL.items():
        path = root / "focus" / "data" / (name + ".py")
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Expected aa2143e version of {name}")
        spec = spec_from_file_location("_original_" + name, path)
        module = module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        loaded[name] = module
    original = loaded["staging_snapshot"]
    original.batch_readers = loaded["typed_batches"].batch_readers
    return original


def _inputs(root):
    control = json.loads(Path("evidence/30/snapshot50/typed30paths.json").read_bytes())
    hashes = {s["collection"]: s["canonical_sha256"] for s in control["samples"]}
    inputs = {}
    for number, name, marker, mapping in samples._SAMPLES:
        path = next(path for path in staging_snapshot._BATCH_SCHEMA if path[-1] == name)
        batch = samples._rows(root, number, marker, mapping)
        wire = canonical_bytes(batch)
        assert sha256(wire).hexdigest() == hashes[".".join(path)]
        inputs[path] = wire
    return inputs


def measure(root, control):
    modules = {"baseline": _baseline(control), "candidate": staging_snapshot}
    inputs = _inputs(root)
    expected = {
        variant: {
            path: _convert(json.loads(wire), mod._BATCH_SCHEMA[path], True)
            for path, wire in inputs.items()
        }
        for variant, mod in modules.items()
    }
    cpu_ns = {p: {variant: [] for variant in modules} for p in inputs}
    setup_ns = {variant: [] for variant in modules}
    totals = {variant: [] for variant in modules}
    for trial in range(_REPEATS + 1):
        # Reverse order every pass. Each reader starts with empty pools.
        # Warm up the interpreter once, then time all pairs.
        order = list(modules) if trial % 2 else list(reversed(modules))
        readers = {}
        for variant in order:
            start = process_time_ns()
            readers[variant] = modules[variant]._StagerBatches()
            elapsed = process_time_ns() - start
            if trial:
                setup_ns[variant].append(elapsed)
        for path, wire in inputs.items():
            for variant in order:
                reader = readers[variant]
                batch = json.loads(wire)
                start = process_time_ns()
                reader(path, batch)
                finished = reader.finish_collection(path, {} if type(batch) is dict else [])
                elapsed = process_time_ns() - start
                if trial:
                    cpu_ns[path][variant].append(elapsed)
                typed = tuple(finished) if path[0] == "census" else reader._take(path[-1])
                assert canonical_bytes(typed) == wire
                assert typed == expected[variant][path]
                del typed, batch, finished, reader
        for variant in modules:
            assert not readers[variant].values
            if trial:
                totals[variant].append(sum(cpu_ns[p][variant][-1] for p in inputs))
    return {
        "synthetic": True,
        "scope": "Typed conversion, pooling, collection and finish only, excluding JSON and transport",
        "rows_per_sample": samples._ROWS,
        "pairs": _REPEATS,
        "first_variant_in_timed_pairs": "baseline",
        "setup_ns": setup_ns,
        "pair_totals_ns": totals,
        "median_total_ns": {variant: median(values) for variant, values in totals.items()},
        "candidate_faster_pairs": sum(
            a > b for a, b in zip(totals["baseline"], totals["candidate"], strict=True)
        ),
        "samples": [
            {
                "collection": ".".join(path),
                "typed_equal": True,
                "canonical_sha256": sha256(wire).hexdigest(),
                "cpu_ns": cpu_ns[path],
                "median_ns": {v: median(times) for v, times in cpu_ns[path].items()},
            }
            for path, wire in inputs.items()
        ],
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "allowed_address_space": resource.getrlimit(resource.RLIMIT_AS)[0],
        "python": sys.version.split()[0],
        "baseline": _CONTROL,
        "sources": {
            file: sha256(Path(file).read_bytes()).hexdigest()
            for file in (
                "focus/codec.py",
                "focus/contracts/runs.py",
                "focus/data/staging_snapshot.py",
                "focus/data/typed_batches.py",
                "focus/ids.py",
                "evidence/30/snapshot50/typed30paths.py",
                "evidence/30/hydration/compare.py",
            )
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", type=Path)
    parser.add_argument("baseline_app", type=Path)
    args = parser.parse_args()
    print(json.dumps(measure(args.frames, args.baseline_app), indent=2, sort_keys=True))
