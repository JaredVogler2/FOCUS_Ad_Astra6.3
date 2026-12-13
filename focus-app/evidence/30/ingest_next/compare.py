"""Replay the same sealed single-line dated cut on archived and trial readers."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from collections import Counter
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

APP = Path(__file__).resolve().parents[3]
BASE = "8ea0a68695eac9fbde5766109148cc60de69f990"
SEED = 2601027
PAIRS = 10
LIMIT = 716 * 1024 * 1024


def inputs(tmp):
    paths = ["focus", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock"]
    raw = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        archive.extractall(tmp, filter="data")
    sys.path.insert(0, str(tmp))


def journal(folder):
    from focus.data import snapshot_builder, snapshot_store
    from focus.simulation.benchmark import load_production_cut

    class Complete(Exception):
        pass

    def stop(self, snapshot, rows, manifest):
        assert len(snapshot.census.jobs) == 4688 and len(snapshot.census.lines) == 1
        raise Complete(self.store, snapshot.source_run_id, snapshot.content_sha, manifest.sha256)

    # Identical to the larger dated profile through durable source completion.
    # Force its dense encoding even though only a single released line is present.
    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(snapshot_store.Snapshots, "insert_with_projections", stop),
    ):
        try:
            load_production_cut(folder, 1, SEED, timings={}, dated=True)
        except Complete as exc:
            return exc.args
    raise RuntimeError("Missing synthetic seal")


def module(name):
    path = APP / "focus/data" / (name + ".py")
    spec = spec_from_file_location("trial_" + name, path)
    result = module_from_spec(spec)
    sys.modules[spec.name] = result
    spec.loader.exec_module(result)
    return result, sha256(path.read_bytes()).hexdigest()


def run(folder):
    from focus.codec import canonical_bytes, encode_plain
    from focus.config import load_settings
    from focus.data import snapshot_builder, source_store
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from focus.policy import load_policy_set

    store, run_id, content, projection = journal(folder)
    slot = "source:" + run_id
    state = store.get(slot)
    assert state["run"]["status"] == "COMPLETE"
    code_ref = state["code_ref"]
    blobs = {
        "capture:" + entry["dataset"]["id"] + ":" + entry["gzip_sha"]
        for entry in state["datasets"].values()
        if entry["gzip_sha"]
    }
    assert blobs
    counts = {
        "state_bytes": len(encode_plain(state)),
        "gaps": len(state["gaps"]),
        "gap_bytes": len(encode_plain(state["gaps"])),
        "datasets": len(state["datasets"]),
        "capture_blobs": len(blobs),
    }
    del state
    trial_source, source_hash = module("source_store")
    with patch.dict(sys.modules, {"focus.data.source_store": trial_source}):
        trial_builder, builder_hash = module("snapshot_builder")
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    methods = {
        "control": (snapshot_builder, source_store.Sources(store)),
        "trial": (trial_builder, trial_source.Sources(store)),
    }
    original = store.get
    calls = Counter()
    times = Counter()
    series = {variant: [] for variant in methods}

    def counted(key):
        start = process_time_ns()
        value = original(key)
        times["metadata_cpu_ns" if key == slot else "blob_cpu_ns"] += process_time_ns() - start
        calls[key] += 1
        return value

    def rebuild(builder, repo):
        return builder.rebuild_from_run(
            run_id, repo, policies.planning, code_ref, settings=cfg, policy_set=policies
        )

    # Verify a complete reconstruction per variant outside the timed region.
    for builder, repo in methods.values():
        snap = rebuild(builder, repo)
        assert snap.content_sha == content and snap.source_run_id == run_id
        assert len(snap.census.jobs) == 4688 and len(snap.gaps) == counts["gaps"]
        del snap
        gc.collect()

    class Ready(Exception):
        pass

    def stop(ctx, observer):
        raise Ready(ctx)

    expected = None
    with patch.object(store, "get", counted):
        for i in range(PAIRS + 1):
            for name in methods if i % 2 else reversed(methods):
                builder, repo = methods[name]
                calls.clear()
                times.clear()
                gc.collect()
                with patch.object(builder, "_admit_readback", stop):
                    wall, cpu = monotonic_ns(), process_time_ns()
                    try:
                        rebuild(builder, repo)
                    except Ready as exc:
                        elapsed_cpu = process_time_ns() - cpu
                        elapsed = monotonic_ns() - wall
                        (ctx,) = exc.args
                    else:
                        raise AssertionError("Missing input readback")
                assert calls == Counter(
                    {**dict.fromkeys(blobs, 1), slot: 3 if name == "control" else 1}
                )
                assert len(ctx.captures) == counts["datasets"]
                # Include all decoded rows, their order, receipts and manifest settings.
                digest = sha256(
                    canonical_bytes(
                        (
                            ctx.run,
                            ctx.admission_revision,
                            ctx.incumbent_references,
                            ctx.dense,
                            ctx.shared_digests,
                        )
                    )
                )
                for capture in ctx.captures.values():
                    digest.update(canonical_bytes(capture))
                    digest.update(b"\n")
                if expected is None:
                    expected = digest.hexdigest()
                assert digest.hexdigest() == expected
                del capture, ctx
                if i:
                    series[name].append(
                        {
                            "cpu_ns": elapsed_cpu,
                            "elapsed_ns": elapsed,
                            "metadata_reads": calls[slot],
                            **times,
                        }
                    )

    return {
        "base": BASE,
        "scope": "rebuild_from_run through verified source readback, stopping before admission",
        "synthetic": True,
        "aircraft": 1,
        "profile": "dated",
        "jobs": 4688,
        "seed": SEED,
        "pythonhashseed": 42,
        "pairs": PAIRS,
        "peak_rss_kib_including_setup": _peak_rss_kib(),
        "address_limit_bytes": LIMIT,
        "host": _hardware(),
        "fixture": counts,
        "content_sha": content,
        "projection_sha_at_setup": projection,
        "input_sha": expected,
        "trial_sources": {"source_store": source_hash, "snapshot_builder": builder_hash},
        "samples": series,
        "medians": {
            variant: {k: median(row[k] for row in rows) for k in rows[0]}
            for variant, rows in series.items()
        },
        "trial_cpu_wins": sum(
            b["cpu_ns"] < a["cpu_ns"] for a, b in zip(series["control"], series["trial"], strict=True)
        ),
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42" or not __debug__:
        raise SystemExit("Use PYTHONHASHSEED=42 and enable assertions")
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        inputs(root)
        print(json.dumps(run(root), indent=2, sort_keys=True))
