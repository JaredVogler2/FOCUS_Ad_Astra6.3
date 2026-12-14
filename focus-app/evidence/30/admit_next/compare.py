"""Compare the same verified CS722 journal with only EvidenceRef validation changed."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from collections import Counter
from contextlib import chdir
from dataclasses import fields, replace
from datetime import UTC
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from operator import attrgetter
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

APP = Path(__file__).resolve().parents[3]
BASE = "34efed7033dbee6df33b3079f5eaf31493593de2"
SEED = 2601027
SOURCE = "focus/contracts/runs.py"
LIMIT = 900 << 20
PAIRS = 6


def require(condition):
    if not condition:
        raise RuntimeError("ADMISSION_PARITY_FAILED")


def load_trial(original):
    spec = spec_from_file_location("trial_runs", APP / SOURCE)
    candidate = module_from_spec(spec)
    sys.modules[spec.name] = candidate
    spec.loader.exec_module(candidate)
    require(candidate.EvidenceRef.__annotations__ == original.__annotations__)
    method = candidate.EvidenceRef.__post_init__
    # Keep one identity for nested record checks and exact-class dispatch.
    candidate.EvidenceRef = original
    return method


def capture(root):
    from focus.data import acquisition, fullscale_fixture
    from focus.simulation.benchmark import load_production_cut

    class Captured(Exception):
        pass

    def stop(ctx, observer):
        raise Captured(ctx)

    def cs722(size, seed, **kwargs):
        return fullscale_fixture.build_fleet(
            fullscale_fixture.FleetSpec(
                aircraft=size,
                seed=seed,
                release_lead_days=30,
                cs722_profile=True,
                rework_weights=(1, 1, 4, 4),
                **kwargs,
            )
        )

    with (
        patch.object(acquisition, "_admit_readback", stop),
        patch.object(fullscale_fixture, "build_staggered_fixture", cs722),
    ):
        try:
            load_production_cut(root, 1, SEED, timings={}, dated=True)
        except Captured as exc:
            return exc.args[0]
    raise RuntimeError("NO_VERIFIED_READBACK")


def run(root):
    from focus import codec, ids, timebase
    from focus.contracts import runs
    from focus.data import qualifications, sourcetime
    from focus.data import snapshot_builder as sb
    from focus.engine.benchmark import _hardware, _peak_rss_kib

    require(Path(runs.__file__).resolve() == root / SOURCE)
    ref = runs.EvidenceRef
    methods = {"control": ref.__post_init__, "trial": load_trial(ref)}
    initial = capture(root)
    getter = attrgetter(*(f.name for f in fields(ref)))
    rows = []
    counters = {}
    original_convert = codec._convert
    expected = None
    wire = None

    def admission():
        for cache in (
            ids._edge_id,
            ids._transport_id,
            timebase._cached_local,
            timebase._minute_start,
            timebase._utc_minute,
            qualifications._source_id,
            qualifications.bundle_id,
            qualifications.canonical_text,
            sourcetime._text_instant,
        ):
            cache.cache_clear()
        ctx = replace(
            initial, captures=sb._OwnedReadback(initial.captures), dense=True, shared_digests=True
        )
        gc.collect()
        start, cpu = monotonic_ns(), process_time_ns()
        out = sb._admit_readback(ctx)
        elapsed = {"cpu_ns": process_time_ns() - cpu, "wall_ns": monotonic_ns() - start}
        require(out.reconciliation.ok and len(out.census.jobs) == 4575)
        return out, elapsed

    def verify(out):
        nonlocal expected, wire
        snapshot = sb.build_snapshot(out)
        facts = {
            "counts": dict(out.reconciliation.counts),
            "gaps": dict(out.gaps_summary),
            "conversions": out.ctx.tz.counter.snapshot(),
            "edges": len(out.sections["graph"].edges),
            "phases": len(out.sections["phases"]),
            "ordered_reasons_gaps_sha": codec.content_sha256(
                [out.book._final, out.book._reasons, out.gaps], stream=True
            ),
            "snapshot": snapshot.id,
            "snapshot_bytes": len(snapshot.payload.raw),
            "wire_sha": sha256(snapshot.payload.raw).hexdigest(),
        }
        if expected is None:
            expected, wire = facts, snapshot.payload.raw
        require(expected == facts and wire == snapshot.payload.raw)

    def warmup(name, method):
        count = Counter({"evidence": 0, "utc": 0, "convert": 0})

        def collect(obj):
            values = getter(obj)
            if name == "control":
                rows.append(values)
            else:
                require(rows[count["evidence"]] == values)
            count["evidence"] += 1
            count["utc"] += obj.source_clock is not None and obj.source_clock.tzinfo is UTC
            method(obj)

        def convert(*args, **kwargs):
            count["convert"] += 1
            return original_convert(*args, **kwargs)

        with patch.object(ref, "__post_init__", collect), patch.object(codec, "_convert", convert):
            out, _ = admission()
        require(count["evidence"] == len(rows) > 0)
        counters[name] = dict(count)
        verify(out)

    for name, method in methods.items():
        warmup(name, method)
    print("checked warmups", counters, file=sys.stderr, flush=True)

    def sample(name):
        with patch.object(ref, "__post_init__", methods[name]):
            out, elapsed = admission()
            verify(out)
            del out
            gc.collect()
            # Replay only observed inputs. Keep each reference alive for the same span.
            start, cpu = monotonic_ns(), process_time_ns()
            replay = [ref(*args) for args in rows]
            elapsed["refs_cpu_ns"] = process_time_ns() - cpu
            elapsed["refs_wall_ns"] = monotonic_ns() - start
            require(len(replay) == len(rows))
            return elapsed

    samples = {name: [] for name in methods}
    for i in range(PAIRS):
        for name in reversed(methods) if i % 2 else methods:
            row = sample(name)
            samples[name].append(row)
            print(i, name, row, file=sys.stderr, flush=True)
    return {
        "synthetic": True,
        "aircraft": 1,
        "cs722": True,
        "dated": True,
        "seed": SEED,
        "baseline_tasks": 4500,
        "potential_rework": 3000,
        "rework_weights": [1, 1, 4, 4],
        "base": BASE,
        "pairs": PAIRS,
        "pythonhashseed": 42,
        "hardware": _hardware(),
        "limit_bytes": LIMIT,
        "peak_rss_kib": _peak_rss_kib(),
        "source_sha": {
            "control": sha256((root / SOURCE).read_bytes()).hexdigest(),
            "trial": sha256((APP / SOURCE).read_bytes()).hexdigest(),
            "driver": sha256(Path(__file__).read_bytes()).hexdigest(),
        },
        "facts": expected,
        "warmup_counts": counters,
        "samples": samples,
        "medians": {
            name: {k: median(r[k] for r in values) for k in values[0]}
            for name, values in samples.items()
        },
        "trial_wins": {
            k: sum(b[k] < a[k] for a, b in zip(samples["control"], samples["trial"], strict=True))
            for k in samples["control"][0]
        },
    }


if __name__ == "__main__":
    require(os.environ.get("PYTHONHASHSEED") == "42" and __debug__)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        paths = ["focus", "fixtures", "sql", "schema", "pyproject.toml", "requirements.lock"]
        raw = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
        with tarfile.open(fileobj=io.BytesIO(raw)) as files:
            files.extractall(root, filter="data")
        del raw
        sys.path.insert(0, str(root))
        with chdir(root):
            print(json.dumps(run(root), indent=2, sort_keys=True))
