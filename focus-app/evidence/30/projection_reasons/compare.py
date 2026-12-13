"""Compare three dense projection providers in isolated, alternating Linux processes."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
import traceback
from collections import Counter
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

BASE = "19e73a29c6b5f83c04fddebdebc1fb4f72c824e6"
APP = Path(__file__).resolve().parents[3]
MODULES = ("work_projection", "phase_projection", "graph_projection")
SEED = 2601027
PAIRS = 12
LIMIT = 550 * 1024 * 1024


def cut(root):
    """Force a real 7,500-job synthetic cut to V3. Stop before persistence."""
    paths = ["focus", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock"]
    data = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(root, filter="data")
    del data
    sys.path.insert(0, str(root))
    from focus.data import acquisition, dense_snapshot, snapshot_builder
    from focus.simulation.benchmark import load_production_cut

    class Built(Exception):
        pass

    def capture(admission, **kwargs):
        raise Built(snapshot_builder.build_snapshot(admission, **kwargs))

    with (
        TemporaryDirectory() as folder,
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(acquisition, "build_snapshot", capture),
    ):
        try:
            load_production_cut(Path(folder), 1, SEED, timings={})
        except Built as exc:
            snapshot = exc.args[0]
    assert dense_snapshot.wire_encoding(snapshot.payload.raw) == dense_snapshot.SHARED
    assert len(snapshot.census.jobs) == 7500
    return snapshot


def overlay(folder):
    from focus.data import graph_projection, phase_projection, work_projection

    def module(name):
        spec = spec_from_file_location("trial_" + name, folder / (name + ".py"))
        result = module_from_spec(spec)
        spec.loader.exec_module(result)
        return result

    work = module("work_projection")
    work_projection._reason_json = work._reason_json
    phase, graph = module("phase_projection"), module("graph_projection")
    work_projection.job_dispositions.iter_rows = work._job_dispositions_rows
    phase_projection._phases = phase._phases
    graph_projection._links = graph._links
    return work, phase, graph


def sample(folder, snapshot, variant, order, proof):
    from focus.data import projections
    from focus.engine.benchmark import _peak_rss_kib

    modules = overlay(folder) if variant == "trial" else ()
    rows = projections.projection_rows(snapshot)
    tables = [rows["focus.Snapshot" + name] for name in ("Job", "Phase", "ReworkLink")]
    assert all(isinstance(t, projections._DenseRows) for t in tables)
    counts = Counter()

    def count(value):
        counts["empty" if type(value) is tuple and not value else "other"] += 1
        return encoder(value)

    if proof:
        if modules:
            encoder = modules[0]._reason_json
            for module in modules:
                module._reason_json = count
        manifest = projections.projection_manifest(rows)
        # Also compare the SQL provider order independently of manifest order.
        digest = sha256()
        for table in tables:
            for row in table:
                digest.update(projections.canonical_bytes(tuple(row.values())) + b"\n")
        return {
            "manifest_sha256": manifest.sha256,
            "tables": len(manifest.tables),
            "rows": sum(t.rows for t in manifest.tables),
            "provider_order_sha256": digest.hexdigest(),
            "reason_calls_in_both_orders": dict(counts),
        }
    gc.collect()
    wall, cpu = monotonic_ns(), process_time_ns()
    n = sum(1 for t in tables for _ in t.iter_rows(ordered=order == "manifest"))
    return {
        "cpu_ns": process_time_ns() - cpu,
        "elapsed_ns": monotonic_ns() - wall,
        "peak_rss_kib": _peak_rss_kib(),
        "rows": n,
    }


def isolated(root, snapshot, variant, order, proof=False):
    # One active child at a time. The immutable cut stays shared by copy on write.
    result = root / "sample.json"
    pid = os.fork()
    if pid == 0:
        try:
            data = sample(root / "trial", snapshot, variant, order, proof)
            result.write_text(json.dumps(data))
        except BaseException:  # noqa: BLE001 - exit the isolated child without deleting the parent cut
            traceback.print_exc()
            os._exit(1)
        os._exit(0)
    _, status = os.waitpid(pid, 0)
    if status:
        raise RuntimeError("Sample failed")
    return json.loads(result.read_text())


def reason_replay(trial, snapshot):
    from focus.codec import canonical_bytes
    from focus.data import projections
    from focus.engine.benchmark import _peak_rss_kib

    modules = overlay(trial)
    encoder = modules[0]._reason_json
    calls = []

    def count(value):
        calls.append(value)
        return encoder(value)

    for module in modules:
        module._reason_json = count
    rows = projections.projection_rows(snapshot)
    assert projections.projection_manifest(rows).sha256 == (
        "8907ff87fa88190c8414cf8cec370ac7933bbbec9acbc675298cfab944c0eed3"
    )
    for name in ("Job", "Phase", "ReworkLink"):
        for _ in rows["focus.Snapshot" + name]:
            pass
    assert len(calls) == 93648
    del rows
    expected = [canonical_bytes(r).decode() for r in calls]
    assert [encoder(r) for r in calls] == expected
    digest = sha256(canonical_bytes(expected)).hexdigest()
    del expected
    samples = {"control": [], "trial": []}
    for i in range(PAIRS):
        for variant in reversed(samples) if i % 2 else samples:
            gc.collect()
            start = process_time_ns()
            if variant == "control":
                for item in calls:
                    canonical_bytes(item).decode()
            else:
                for item in calls:
                    encoder(item)
            samples[variant].append(process_time_ns() - start)
    return {
        "calls": len(calls),
        "sha256": digest,
        "peak_rss_kib_including_setup": _peak_rss_kib(),
        "cpu_ns": samples,
        "median_cpu_ns": {k: median(v) for k, v in samples.items()},
        "trial_cpu_wins": sum(b < a for a, b in zip(samples["control"], samples["trial"], strict=True)),
    }


def run(root):
    snapshot = cut(root)
    from focus.engine.benchmark import _hardware, _peak_rss_kib

    trial = root / "trial"
    trial.mkdir()
    for name in MODULES:
        path = Path("focus/data") / (name + ".py")
        (trial / path.name).write_bytes((APP / path).read_bytes())
    gc.collect()
    if sys.argv[1:] == ["--reasons-only"]:
        return reason_replay(trial, snapshot)
    proof = isolated(root, snapshot, "control", "", True)
    candidate = isolated(root, snapshot, "trial", "", True)
    calls = candidate.pop("reason_calls_in_both_orders")
    assert not proof.pop("reason_calls_in_both_orders")
    assert proof == candidate
    results = {}
    for order in ("manifest", "provider"):
        samples = {"control": [], "trial": []}
        for i in range(PAIRS):
            for variant in reversed(samples) if i % 2 else samples:
                row = isolated(root, snapshot, variant, order)
                assert row["rows"] == 24327
                samples[variant].append(row)
        stats = {
            name: {
                "median_cpu_ns": median(i["cpu_ns"] for i in series),
                "median_elapsed_ns": median(i["elapsed_ns"] for i in series),
                "peak_rss_kib": max(i["peak_rss_kib"] for i in series),
            }
            for name, series in samples.items()
        }
        wins = sum(
            b["cpu_ns"] < a["cpu_ns"] for a, b in zip(samples["control"], samples["trial"], strict=True)
        )
        results[order] = {"stats": stats, "trial_cpu_wins": wins, "samples": samples}
    return {
        "base": BASE,
        "scope": "Synthetic V3 job, phase and rework link provider iteration only",
        "synthetic": True,
        "snapshot": snapshot.id,
        "host": _hardware(),
        "seed": SEED,
        "pythonhashseed": 42,
        "pairs": PAIRS,
        "aircraft": 1,
        "jobs": len(snapshot.census.jobs),
        "peak_setup_rss_kib": _peak_rss_kib(),
        "address_limit": LIMIT,
        "proof": proof,
        "reason_calls_in_both_orders": calls,
        "trial_sha256": {
            name: sha256((trial / (name + ".py")).read_bytes()).hexdigest() for name in MODULES
        },
        "results": results,
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42" or not __debug__:
        raise SystemExit("Use PYTHONHASHSEED=42 with assertions enabled")
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    with TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), indent=2, sort_keys=True))
