"""Compare independent dense document verification on one full-density synthetic release."""

import gc
import json
import os
import platform
import resource
import subprocess
import sys
from hashlib import sha256
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.data import dense_snapshot as dense
from focus.data import snapshot_builder
from focus.data.fullscale_fixture import build_staggered_fixture
from tests.unit import test_fullscale_fixture as fixtures

CONTROL = "84a5d02d5dd55c746c53d215289e108e6f050456"
EXPECTED = "229838bdfdffd3cd77004f61ef6997834fd2146cb7db07feef506f3dabdc4eb0"


def baseline(folder):
    source = subprocess.check_output(
        ["git", "show", CONTROL + ":focus-app/focus/data/dense_snapshot.py"]
    )
    if sha256(source).hexdigest() != EXPECTED:
        raise ValueError("control source mismatch")
    path = folder / "baseline.py"
    path.write_bytes(source)
    spec = spec_from_file_location("baseline_dense", path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def release(folder):
    fleet = build_staggered_fixture(1, etrac_dates="complete")
    admit = import_module("evidence.30.bind_next.compare").dense_admit
    with patch.object(fixtures, "admit", admit):
        admission = fixtures._read_and_admit(fleet, folder)
    snap = snapshot_builder.build_snapshot(admission)
    wire = snap.payload.raw
    if dense.wire_encoding(wire) != dense.SHARED:
        raise ValueError("expected V3")
    return wire, dict(snap.counts)


def run(folder, pairs=6):
    control = baseline(folder)
    variants = {"control": control, "candidate": dense}
    wire, counts = release(folder)
    raw = b"".join(control.blocks(wire))
    if b"".join(dense.blocks(wire)) != raw:
        raise ValueError("different frame bytes")
    digest = sha256(raw).hexdigest()
    size = len(raw)
    del raw
    retained = None
    times = []
    for index in range(pairs + 1):
        trial = {}
        for name in variants if index % 2 else reversed(variants):
            mod = variants[name]
            gc.collect()
            start = perf_counter_ns()
            cpu = process_time_ns()
            # Use the same full verification and selective retention as the
            # SQL store before the optional typed staging consumer is installed.
            result = mod.document(wire, keep=set())
            trial[name] = {"cpu_ns": process_time_ns() - cpu, "wall_ns": perf_counter_ns() - start}
            encoded = canonical_bytes(result)
            if retained is None:
                retained = encoded
            if retained != encoded:
                raise ValueError("retained values changed")
            del result, encoded
        if index:
            times.append(trial)
    return {
        "scope": "V3 document including frame and JSON verification, one synthetic line, complete eTRAC dates",
        "control_commit": CONTROL,
        "control_sha256": EXPECTED,
        "source_sha256": {
            str(path): sha256(path.read_bytes()).hexdigest()
            for path in map(
                Path,
                (
                    "focus/data/dense_snapshot.py",
                    "focus/codec.py",
                    "evidence/30/bind_next/compare.py",
                    "evidence/30/dense_next/compare.py",
                ),
            )
        },
        "python": sys.version,
        "platform": platform.platform(),
        "affinity": sorted(os.sched_getaffinity(0)),
        "niceness": os.nice(0),
        "address_limit_bytes": resource.getrlimit(resource.RLIMIT_AS)[0],
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "counts": counts,
        "wire_bytes": len(wire),
        "wire_sha256": sha256(wire).hexdigest(),
        "logical_bytes": size,
        "logical_sha256": digest,
        "retained_sha256": sha256(retained).hexdigest(),
        "median_ms": {
            name: {
                clock: round(median(t[name][clock + "_ns"] for t in times) / 1e6, 3)
                for clock in ("cpu", "wall")
            }
            for name in variants
        },
        "pairs": times,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(run(Path(folder)), indent=2))
