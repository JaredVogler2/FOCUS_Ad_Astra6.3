"""Measure full admission and the two optimized operations against one verified dated cut."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from dataclasses import replace
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

APP = Path(__file__).resolve().parents[3]
BASE = "84a5d02d5dd55c746c53d215289e108e6f050456"
PAIRS = 6
LIMIT = 716 * 1024 * 1024
SEED = 2601027


def inputs(tmp):
    paths = ["focus", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock"]
    raw = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        archive.extractall(tmp, filter="data")
    sys.path.insert(0, str(tmp))


def module(name):
    path = APP / "focus/data" / (name + ".py")
    spec = spec_from_file_location("trial_" + name, path)
    result = module_from_spec(spec)
    sys.modules[spec.name] = result
    spec.loader.exec_module(result)
    return result, sha256(path.read_bytes()).hexdigest()


def dated_cut(root):
    from focus.data import acquisition
    from focus.simulation.benchmark import load_production_cut

    class Ready(Exception):
        pass

    def stop(ctx, observer):
        raise Ready(ctx)

    with patch.object(acquisition, "_admit_readback", stop):
        try:
            load_production_cut(root, 1, SEED, timings={}, dated=True)
        except Ready as exc:
            return exc.args[0]
    raise RuntimeError("Expected a verified readback")


def run(root):
    from focus import codec, ids, timebase
    from focus.data import qualifications, quality, readiness, source_store, sourcetime
    from focus.data import snapshot_builder as sb
    from focus.engine.benchmark import _hardware, _peak_rss_kib

    initial = dated_cut(root)
    trial_graph, graph_hash = module("graph_rules")
    trial_source, source_hash = module("source_store")
    methods = {
        "control": (quality.propagate, source_store._text),
        "trial": (trial_graph.propagate, trial_source._text),
    }
    series = {variant: [] for variant in methods}
    original_gaps = readiness.DispositionBook.job_gaps
    expected = None
    snapshot = None

    def sample(variant, verify_snapshot):
        nonlocal expected, snapshot
        propagate, text = methods[variant]
        measured = {}

        def observed(*args):
            start = process_time_ns()
            result = propagate(*args)
            measured["propagate_ns"] = process_time_ns() - start
            return result

        def gaps(self):
            start = process_time_ns()
            yield from original_gaps(self)
            measured["job_gaps_ns"] = process_time_ns() - start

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
        with (
            patch.object(quality, "propagate", observed),
            patch.object(source_store, "_text", text),
            patch.object(readiness.DispositionBook, "job_gaps", gaps),
        ):
            wall, cpu = monotonic_ns(), process_time_ns()
            out = sb._admit_readback(ctx)
            measured["cpu_ns"] = process_time_ns() - cpu
            measured["elapsed_ns"] = monotonic_ns() - wall
        measured["propagate_and_job_gaps_ns"] = measured["propagate_ns"] + measured["job_gaps_ns"]
        assert out.reconciliation.ok and len(out.census.jobs) == 4688
        topo = out.sections["graph"].topology
        facts = {
            "jobs": len(out.census.jobs),
            "gaps": len(out.gaps),
            "gap_counts": dict(out.gaps_summary),
            "reconciliation": dict(out.reconciliation.counts),
            "conversions": out.ctx.tz.counter.snapshot(),
            "edges": len(out.sections["graph"].edges),
            "phases": len(out.sections["phases"]),
            "cycles": len(topo.cycles),
            "partners": len(topo.partners),
            "reasons_and_gaps_sha": codec.content_sha256(
                [out.book._final, out.book._reasons, out.gaps], stream=True
            ),
        }
        if expected is None:
            expected = facts
        assert facts == expected
        if verify_snapshot:
            payload = sb.build_snapshot(out).payload
            pair = {"sha": payload.content_sha, "bytes": len(payload.raw)}
            if snapshot is None:
                snapshot = pair
            assert snapshot == pair
        return measured

    for i in range(PAIRS + 1):
        for name in methods if i % 2 else reversed(methods):
            row = sample(name, i == 0)
            if i:
                series[name].append(row)
    return {
        "base": BASE,
        "scope": "One synthetic dated line, full _admit_readback on already verified in-memory inputs",
        "synthetic": True,
        "aircraft": 1,
        "seed": SEED,
        "pythonhashseed": 42,
        "pairs": PAIRS,
        "peak_rss_kib_including_setup": _peak_rss_kib(),
        "address_limit_bytes": LIMIT,
        "host": _hardware(),
        "facts": expected,
        "snapshot": snapshot,
        "trial_sources": {"graph_rules": graph_hash, "source_store": source_hash},
        "samples": series,
        "medians": {
            name: {k: median(row[k] for row in rows) for k in rows[0]} for name, rows in series.items()
        },
        "trial_wins": {
            k: sum(b[k] < a[k] for a, b in zip(series["control"], series["trial"], strict=True))
            for k in series["control"][0]
        },
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42" or not __debug__:
        raise SystemExit("Use PYTHONHASHSEED=42 and enable assertions")
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        inputs(root)
        print(json.dumps(run(root), indent=2, sort_keys=True))
