"""Measure one verified source journal read on the synthetic single-aircraft cut."""

import gc
import json
import os
import resource
import sys
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

# Share just the pinned archive and journal builder with the fixture seal trial.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixture_seal"))
from compare import BASE, LIMIT, SEED, inputs, journal, module

PAIRS = 16


def compare(root):
    from focus.codec import encode_plain
    from focus.data import fixture_store
    from focus.engine.benchmark import _hardware, _peak_rss_kib

    control_store, run_id, content_sha, projection_sha = journal(root)
    scope = "source:" + run_id
    folder = control_store._folder(scope)
    new, trial_sha = module("fixture_store")
    methods = {"control": fixture_store._load, "trial": new._load}
    version, digest, state = fixture_store._load(folder, scope)
    assert state["run"]["status"] == "COMPLETE"
    counts = {
        "state_bytes": len(encode_plain(state)),
        "gap_bytes": len(encode_plain(state["gaps"])),
        "gaps": len(state["gaps"]),
        "datasets": len(state["datasets"]),
    }
    del state
    series = {key: [] for key in methods}
    gc.collect()
    for pair in range(PAIRS + 1):
        for name in methods if pair % 2 else reversed(methods):
            wall, cpu = monotonic_ns(), process_time_ns()
            seq, sha, loaded = methods[name](folder, scope)
            elapsed_cpu, elapsed = process_time_ns() - cpu, monotonic_ns() - wall
            assert (seq, sha) == (version, digest)
            if not pair:
                canonical = encode_plain(loaded)
                if name == "trial":
                    expected = canonical
                else:
                    assert canonical == expected
                    del expected
                del canonical
            else:
                series[name].append({"cpu_ns": elapsed_cpu, "elapsed_ns": elapsed})
            del loaded
    return {
        "scope": "One verified source revision read including file I/O, hashes and canonical comparison",
        "synthetic": True,
        "base": BASE,
        "aircraft": 1,
        "jobs": 7500,
        "seed": SEED,
        "pythonhashseed": 42,
        "pairs": PAIRS,
        "peak_rss_kib_including_setup": _peak_rss_kib(),
        "address_limit_bytes": LIMIT,
        "host": _hardware(),
        "fixture": counts,
        "content_sha": content_sha,
        "projection_sha": projection_sha,
        "revision_sha": digest,
        "control_source_sha": sha256(Path(fixture_store.__file__).read_bytes()).hexdigest(),
        "trial_source_sha": trial_sha,
        "samples": series,
        "medians": {
            variant: {k: median(row[k] for row in rows) for k in ("cpu_ns", "elapsed_ns")}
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
        destination = Path(tmp).resolve()
        inputs(destination)
        print(json.dumps(compare(destination), indent=2, sort_keys=True))
