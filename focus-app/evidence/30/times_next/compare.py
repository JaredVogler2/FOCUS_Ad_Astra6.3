"""Compare candidate and validator hashing on an archived Python application."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from contextlib import chdir
from datetime import datetime, timedelta
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

BASE = "e3553520b9f8233a4eb72787017ef192f6d949c0"
APP = Path(__file__).resolve().parents[3]
SPEC = {
    "aircraft": 5,
    "baseline_tasks": 96,
    "rework_tasks": 64,
    "team_count": 1,
    "horizon_days": 40,
    "open_rework_percent": 100,
    "etrac_dates": "complete",
    "rework_weights": (1, 1, 4, 4),
    "cs722_profile": True,
    "seed": 2601027,
}
ORDER = ("original", "revised", "revised", "original")


def require(test):
    if not test:
        raise RuntimeError("HASH_PARITY_FAILED")


def compare(function, codecs, repeats=3):
    samples = []
    hashes = {}
    for label in ORDER * repeats:
        gc.collect()
        result, values = function(codecs[label])
        require(result == hashes.setdefault("value", result))
        samples.append({"version": label, **values})
    return {
        "hashes": hashes["value"],
        "samples": samples,
        "median": {
            arm: {k: median(s[k] for s in samples if s["version"] == arm) for k in values}
            for arm in codecs
        },
    }


def timing(action):
    cpu, wall = process_time_ns(), monotonic_ns()
    result = action()
    return result, {"cpu_ns": process_time_ns() - cpu, "elapsed_ns": monotonic_ns() - wall}


def profile(rows, module):
    method = "_utc_text" if hasattr(module, "_utc_text") else "_plain"
    normal = getattr(module, method)
    counter = 0

    def observe(value):
        nonlocal counter
        if type(value) is datetime:
            counter += 1
        return normal(value)

    with patch.object(module, method, observe):
        for _ in module.canonical_chunks(rows):
            pass
    return counter


def measure(snapshot, codecs, purpose):
    from focus import codec, plan_wire
    from focus.engine.max.optimizer.orchestrator import solve
    from focus.engine.model import EngineContext
    from focus.validation import plan as validator

    ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
    with patch.object(plan_wire, "MIN_JOBS", 1):
        run, plan, proof = solve(
            ctx, clock=lambda: 0, max_moves=0, max_repairs=0, solver_enabled=False, seed=SPEC["seed"]
        )
    require(
        run.validated == 2 and not run.validator_rejections and proof.valid and not proof.required_skips
    )
    require(plan_wire.is_dense(plan.receipt) and len(plan.dispositions) == 800)
    require(purpose != "FORECAST" or all(d["disposition"] == "CONDITIONAL" for d in plan.dispositions))
    full = sha256(codec.canonical_bytes(plan)).hexdigest()
    expected = (plan.sha, full)
    counts = {}
    for label, mod in codecs.items():
        counts[label] = profile(plan, mod)
        with patch.object(validator, "canonical_chunks", mod.canonical_chunks):
            check = validator.validate(snapshot, snapshot.policy, plan, kind="FINAL")
            require(check == proof)
    require(0 < counts["revised"] < counts["original"])

    def hashes(mod):
        with patch.object(validator, "canonical_chunks", mod.canonical_chunks):
            result, times = timing(lambda: validator._hashes(plan))
            require(result == expected)
            return result, times

    return {
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "checks": dict(proof.check_counts),
        "violations": len(proof.violations),
        "required_skips": proof.required_skips,
        "proof": codec.content_sha256(proof),
        "decision": plan.receipt["decision_digest"],
        "utc_conversions": counts,
        **compare(hashes, codecs, 4),
    }


def main():
    require(os.environ.get("PYTHONHASHSEED") == "42" and __debug__)
    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        data = subprocess.check_output(
            [
                "git",
                "archive",
                BASE,
                "focus",
                "fixtures",
                "tests",
                "sql",
                "schema",
                "pyproject.toml",
                "requirements.lock",
            ],
            cwd=APP,
        )
        with tarfile.open(fileobj=io.BytesIO(data)) as files:
            files.extractall(folder, filter="data")
        sys.path.insert(0, tmp)
        with chdir(folder):
            from focus import codec
            from focus.data.fullscale_fixture import FleetSpec, build_fleet
            from focus.data.snapshot_builder import build_snapshot
            from focus.engine.benchmark import _hardware, _peak_rss_kib
            from tests.unit.test_fullscale_fixture import _read_and_admit

            require(Path(codec.__file__).resolve() == folder / "focus/codec.py")
            updated = (APP / "focus/codec.py").read_bytes()
            spec = spec_from_file_location("revised_codec", APP / "focus/codec.py")
            revised = module_from_spec(spec)
            sys.modules[revised.__name__] = revised
            spec.loader.exec_module(revised)
            codecs = {"original": codec, "revised": revised}
            snapshot = build_snapshot(
                _read_and_admit(build_fleet(FleetSpec(**SPEC)), folder / "fixture")
            )
            report = {
                "hardware": _hardware(),
                "base": BASE,
                "driver": sha256(Path(__file__).read_bytes()).hexdigest(),
                "codecs": {
                    "original": sha256(Path(codec.__file__).read_bytes()).hexdigest(),
                    "revised": sha256(updated).hexdigest(),
                },
                "limit": revised._TIME_LIMIT,
                "spec": SPEC,
                "snapshot": snapshot.id,
                "hashseed": 42,
                "hashes": {
                    purpose: measure(snapshot, codecs, purpose)
                    for purpose in ("EXECUTABLE", "FORECAST")
                },
                "controls": {},
            }
            for distinct in (256, 16384):
                rows = tuple(snapshot.cutoff + timedelta(minutes=i % distinct) for i in range(16384))

                def timestamps(mod, rows=rows):
                    def digest():
                        h = sha256()
                        for chunk in mod.canonical_chunks(rows):
                            h.update(chunk)
                        return h.hexdigest()

                    return timing(digest)

                data = compare(timestamps, codecs)
                require(data["hashes"] == sha256(codec.canonical_bytes(rows)).hexdigest())
                report["controls"][distinct] = data
            report["peak_rss_kib"] = _peak_rss_kib()
            print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
