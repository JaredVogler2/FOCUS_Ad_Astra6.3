"""Measure only preparation of a sealed snapshot on a fixed synthetic admission."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from contextlib import chdir
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import zip_longest
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

BASE = "5d2f9f924a41dfb5ee509f171c24cf9ad8d847a9"
APP = Path(__file__).resolve().parents[3]
LIMIT = 1450 << 20
ORDER = ("original", "revised", "revised", "original") * 4
SPEC = {
    "aircraft": 50,
    "baseline_tasks": 128,
    "rework_tasks": 80,
    "cs722_profile": True,
    "rework_weights": (1, 1, 4, 4),
    "release_lead_days": 30,
    "horizon_days": 90,
    "etrac_dates": "complete",
    "seed": 2601027,
}


def require(test):
    if not test:
        raise RuntimeError("CUT_PARITY_FAILED")


def check_chunks(document, codecs):
    from focus import codec

    raw = codec.canonical_bytes(document)
    offset = groups = maximum = 0
    for a, b in zip_longest(*(m.canonical_chunks(document) for m in codecs.values())):
        require(type(a) is bytes and a == b == raw[offset : offset + len(a)])
        offset += len(a)
        groups += 1
        maximum = max(maximum, len(a))
    require(offset == len(raw))
    return {
        "logical_sha": sha256(raw).hexdigest(),
        "bytes": offset,
        "chunks": groups,
        "largest": maximum,
    }


def measure(admitted, codecs):
    from focus import frame_kernel, native
    from focus.data import dense_snapshot
    from focus.data import snapshot_builder as sb
    from focus.simulation.benchmark_receipts import fleet_counts

    kernel = native._trial_kernel()
    require(kernel is not None and kernel.PROTOCOL == 3)
    with patch.object(sb, "_snapshot_payload", wraps=sb._snapshot_payload) as counted:
        reference = sb.build_snapshot(admitted)
        document = counted.call_args.args[0]
    wire = reference.payload.raw
    require(dense_snapshot.wire_encoding(wire) == dense_snapshot.SHARED)
    logical = check_chunks(document, codecs)
    require(sha256(b"".join(dense_snapshot.blocks(wire))).hexdigest() == logical["logical_sha"])
    observations = []
    calls = {}
    for label in (*codecs, *ORDER):
        module = codecs[label]
        gc.collect()
        with (
            patch.object(dense_snapshot, "canonical_chunks", module.canonical_chunks),
            frame_kernel.enabled(kernel) as counters,
            frame_kernel.initial_writer(),
        ):
            wall, cpu = monotonic_ns(), process_time_ns()
            result = sb.build_snapshot(admitted)
            row = {
                "variant": label,
                "cpu_ns": process_time_ns() - cpu,
                "elapsed_ns": monotonic_ns() - wall,
            }
            require(result.id == reference.id and result.payload.raw == wire)
            require(result.counts == reference.counts and result.gaps == reference.gaps)
            require(counters["json"] > 0 and counters["encode"] > 0 and counters["python_encode"] == 0)
            require(dict(counters) == calls.setdefault("both", dict(counters)))
            del result
        observations.append(row)
        print(label, row["cpu_ns"], row["elapsed_ns"], file=sys.stderr, flush=True)
    samples = observations[2:]
    return {
        "snapshot": reference.id,
        "counts": dict(reference.counts),
        "fleet": fleet_counts(reference),
        "gaps": len(admitted.gaps),
        "codec": dense_snapshot.SHARED,
        "wire_bytes": len(wire),
        "canonical": logical,
        "calls": calls["both"],
        "protocol": kernel.PROTOCOL,
        "warmups": observations[:2],
        "samples": samples,
        "medians": {
            label: {
                clock: median(r[clock] for r in samples if r["variant"] == label)
                for clock in ("cpu_ns", "elapsed_ns")
            }
            for label in codecs
        },
    }


def run(folder):
    from focus import codec
    from focus.data.fullscale_fixture import FleetSpec, build_fleet
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from tests.unit.test_fullscale_fixture import _read_and_admit

    require(Path(codec.__file__).resolve() == folder / "focus/codec.py")
    spec = spec_from_file_location("revised_codec", APP / "focus/codec.py")
    revised = module_from_spec(spec)
    sys.modules[revised.__name__] = revised
    spec.loader.exec_module(revised)
    codecs = {"original": codec, "revised": revised}
    admitted = _read_and_admit(build_fleet(FleetSpec(**SPEC)), folder / "fixture")
    require(admitted.reconciliation.ok and len(admitted.census.jobs) == 5794)
    # Exercise dense encoding on this smaller cut. No schema or runtime threshold change.
    admitted.ctx.dense = admitted.ctx.shared_digests = True
    results = measure(admitted, codecs)
    return {
        "synthetic": True,
        "sql": False,
        "scheduled": False,
        "spec": SPEC,
        "hashseed": 42,
        "hardware": _hardware(),
        "base": BASE,
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "codec_sha": {
            name: sha256(Path(module.__file__).read_bytes()).hexdigest()
            for name, module in codecs.items()
        },
        "address_limit": LIMIT,
        "peak_rss_kib": _peak_rss_kib(),
        **results,
    }


def main():
    require(os.environ.get("PYTHONHASHSEED") == "42" and __debug__)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        paths = ["focus", "fixtures", "tests", "sql", "schema", "pyproject.toml", "requirements.lock"]
        data = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
        with tarfile.open(fileobj=io.BytesIO(data)) as files:
            files.extractall(folder, filter="data")
        del data
        sys.path.insert(0, tmp)
        with chdir(folder):
            print(json.dumps(run(folder), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
