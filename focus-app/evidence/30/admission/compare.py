"""Compare one full-density synthetic aircraft admission on isolated source trees."""

from __future__ import annotations

import argparse
import cProfile
import gc
import io
import json
import os
import platform
import pstats
import resource
import subprocess
import sys
import tarfile
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

APP = Path(__file__).resolve().parents[3]
BASE = "aa2143e2b3a2918c83627514a8733504c9e66d4c"
MODIFIED = {
    "focus/data/sourcetime.py": "3e02f66cb07fa9b818b47fac6e5c41cb134dc07e433ba0b5bee0479cef159e15",
    "focus/data/qualifications.py": "665894609ddda5fa5224bc0debb679b0ac454acf43469daba20d68e8dbcee962",
    "focus/data/graph_rules.py": "fc6b1ec1a1d28bdcb197672f8079f555b6d4eba88594fd2181c6f8c4ec1c2040",
    "focus/data/readiness.py": "57a5b8488ea6d951b932bf13a8d972854727c752e4b8a88500be987da0009311",
}
LIMIT = 850_000 * 1024
TRIALS = 3


def _measure(root):
    sys.path.insert(0, str(root))
    from focus import codec, ids, timebase
    from focus.contracts.runs import EvidenceRef
    from focus.data import qualifications, sourcetime
    from focus.data import snapshot_builder as sb
    from focus.data.fullscale_fixture import build_production_fixture
    from tests.unit import test_fullscale_fixture as fixture

    if Path(codec.__file__).resolve().parents[1] != root:
        raise RuntimeError("Expected temporary source tree")
    fleet = build_production_fixture(1)
    # Stop the test helper immediately after validated capture. Invoke actual
    # built-in admission steps on a fresh outer map and counter for each sample.
    fixture.admit = lambda ctx: ctx
    with TemporaryDirectory() as directory:
        initial = fixture._read_and_admit(fleet, Path(directory))
    result = {
        "base": BASE,
        "sources_sha256": {p: sha256((root / p).read_bytes()).hexdigest() for p in MODIFIED},
        "host": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu": Path("/proc/cpuinfo")
            .read_text()
            .partition("model name")[2]
            .splitlines()[0]
            .partition(":")[2]
            .strip(),
            "logical": os.cpu_count(),
            "cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
            "memory_max": Path("/sys/fs/cgroup/memory.max").read_text().strip(),
            "rlimit_as": resource.getrlimit(resource.RLIMIT_AS)[0],
        },
        "synthetic": {
            "cutoff": fleet.cutoff.isoformat(),
            "spec": json.loads(codec.canonical_bytes(fleet.spec)),
        },
        "samples": [],
    }

    profile = cProfile.Profile()
    for visit in range(TRIALS + 1):
        for cache in (
            ids._edge_id,
            ids._transport_id,
            timebase._cached_local,
            timebase._minute_start,
            timebase._utc_minute,
            qualifications._source_id,
            qualifications.bundle_id,
            qualifications.canonical_text,
            getattr(sourcetime, "_text_instant", None),
        ):
            if cache is not None:
                cache.cache_clear()
        ctx = replace(
            initial, captures=sb._OwnedReadback(initial.captures), dense=True, shared_digests=True
        )
        gc.collect()
        if visit == TRIALS:
            out = profile.runcall(sb._admit_readback, ctx)
        else:
            phases = {}

            def observe(name, elapsed_ms, phases=phases):
                nonlocal mark
                now = process_time_ns()
                phases[name] = (now - mark) / 1e9
                mark = now

            wall = monotonic_ns()
            mark = cpu = process_time_ns()
            out = sb._admit_readback(ctx, observe)
            result["samples"].append(
                {
                    "cpu_s": (process_time_ns() - cpu) / 1e9,
                    "wall_s": (monotonic_ns() - wall) / 1e9,
                    "stage_cpu_s": phases,
                }
            )
        if not out.reconciliation.ok or len(out.ctx.census.jobs) != 7500:
            raise RuntimeError("Expected reconciled full inventory")
        book = out.ctx.book
        facts = {
            "dispositions_reasons_gaps_sha256": codec.content_sha256(
                [book._final, book._reasons, out.gaps], stream=True
            ),
            "gap_counts": dict(out.gaps_summary),
            "reconciliation": dict(out.reconciliation.counts),
            "conversions": out.ctx.tz.counter.snapshot(),
            "phases": len(out.sections["phases"]),
            "edges": len(out.sections["graph"].edges),
            "triggers": len(out.sections["inspections"].triggers),
        }
        if facts != result.setdefault("facts", facts):
            raise RuntimeError("Repeat changed facts")
        if visit in (0, TRIALS):
            payload = sb.build_snapshot(out).payload
            snapshot = {"sha256": payload.content_sha, "bytes": len(payload.raw)}
            if snapshot != result.setdefault("snapshot", snapshot):
                raise RuntimeError("Repeat changed snapshot")
            del payload
        del book, out, ctx
    samples = result["samples"]
    result["median_cpu_s"] = median(s["cpu_s"] for s in samples)
    result["median_stage_cpu_s"] = {
        stage: median(s["stage_cpu_s"][stage] for s in samples) for stage in samples[0]["stage_cpu_s"]
    }
    stats = pstats.Stats(profile)
    calls = {"total": stats.total_calls}
    for (file, line, name), (_, count, *_) in stats.stats.items():
        key = Path(file).stem + "." + name
        if key in (
            "sourcetime.instant",
            "sourcetime.from_settings",
            "sourcetime.parse_datetime",
            "sourcetime._text_instant",
            "timebase.resolve_local",
            "graph_rules.propagate",
            "phase_checks.check_phase_model",
            "readiness.dependency_state",
            "readiness.unschedulable",
            "codec.__post_init__",
            "qualifications.evidence_ref",
            "qualifications._reference",
        ):
            calls[key] = count
        elif key == "runs.__post_init__" and line == EvidenceRef.__post_init__.__code__.co_firstlineno:
            calls["EvidenceRef.__post_init__"] = count
    result["calls"] = calls
    result["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return result


def compare(pair):
    before, after = pair["before"], pair["after"]
    for key in ("base", "host", "synthetic", "facts", "snapshot"):
        if before[key] != after[key]:
            raise RuntimeError("Mismatch in " + key)
    for name in (
        "sourcetime.instant",
        "graph_rules.propagate",
        "phase_checks.check_phase_model",
        "codec.__post_init__",
        "EvidenceRef.__post_init__",
    ):
        if before["calls"][name] != after["calls"][name]:
            raise RuntimeError("Validation count changed for " + name)
    if before["base"] != BASE or after["sources_sha256"] != MODIFIED:
        raise RuntimeError("Unexpected source revision")
    if before["snapshot"] != {
        "bytes": 7_467_435,
        "sha256": "86391fd89df065d1c745441c496107954d8f93f019de9dd83fcfcadd72484e23",
    } or before["facts"]["dispositions_reasons_gaps_sha256"] != (
        "3fb8b36a3abbaf15e00f3ed78270fb260bb7d060f21e223b7053f18d80825566"
    ):
        raise RuntimeError("Unexpected synthetic snapshot or disposition evidence")


def run(revision):
    with TemporaryDirectory() as tmp:
        paths = [
            "focus",
            "fixtures",
            "schema",
            "sql",
            "pyproject.toml",
            "tests/unit/test_fullscale_fixture.py",
        ]
        archive = subprocess.check_output(
            ["git", "archive", BASE, *("focus-app/" + p for p in paths)], cwd=APP.parent
        )
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tree:
            tree.extractall(tmp, filter="data")
        root = Path(tmp) / "focus-app"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("FOCUS_", "PYTHON"))}
        env["PYTHONHASHSEED"] = "0"
        pair = {}
        for case in ("before", "after"):
            if case == "after":
                for p, expected in MODIFIED.items():
                    src = (
                        (APP / p).read_bytes()
                        if not revision
                        else subprocess.check_output(
                            ["git", "show", f"{revision}:focus-app/{p}"], cwd=APP.parent
                        )
                    )
                    if sha256(src).hexdigest() != expected:
                        raise RuntimeError("Revised source hash mismatch for " + p)
                    (root / p).write_bytes(src)
            pair[case] = json.loads(
                subprocess.check_output(
                    [sys.executable, "-B", str(Path(__file__).resolve()), "measure"], cwd=root, env=env
                )
            )
        compare(pair)
        print(json.dumps(pair, indent=2, sort_keys=True))


if __name__ == "__main__":
    limit = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT if limit[0] < 0 else min(limit[0], LIMIT), limit[1]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "compare", "measure"])
    parser.add_argument("--revision", help="Read revised files from a commit instead of the checkout")
    opts = parser.parse_args()
    if opts.action == "measure":
        print(json.dumps(_measure(Path.cwd().resolve())))
    elif opts.action == "compare":
        compare(json.loads(Path(__file__).with_name("results.json").read_bytes()))
        print("Snapshot, dispositions, gaps, counters and check counts match.")
    else:
        run(opts.revision)
