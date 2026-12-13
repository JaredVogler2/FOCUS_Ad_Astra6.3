"""Run from focus-app with PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/exact3/compare.py.

One archived synthetic source cut, fresh contexts, four alternating pairs per
purpose plus one profiled pair. Times cover Decoder.run only. No search moves,
economic redispatch, final validation or publication are timed by this probe.
"""

import cProfile
import gc
import io
import json
import os
import pstats
import resource
import subprocess
import sys
import tarfile
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

BASE = "38c7ef232da0e9f0bbb269e5c51abbff5b470ff7"
APP = Path(__file__).resolve().parents[3]
FILES = (
    "focus/engine/ledger.py",
    "focus/engine/crew_selection.py",
    "focus/engine/max/optimizer/slots.py",
)
SEED = 2601027


def inputs(temp):
    paths = ["focus", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock"]
    data = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(temp, filter="data")
    if not (temp / "focus/__init__.py").is_file():
        raise RuntimeError("Missing Git archive")
    sys.path.insert(0, str(temp))
    for path in FILES:
        dest = temp / "after" / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((APP / path).read_bytes())


def modules(root, variant):
    def load(path):
        spec = spec_from_file_location(variant + "_" + Path(path).stem, root / path)
        module = module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    duty, crew, slots = map(load, FILES)
    slots.choose_crew = crew.choose_crew
    return duty.DutyLedger, slots.SlotSearch


def profile_counts(profiler):
    stats = pstats.Stats(profiler)
    fields = {
        "ledger": {"plan", "_insert", "_budget", "person_conflict", "fits_without_transfer"},
        "slots": {"_possible", "free", "intervals"},
        "crew_selection": {"choose_crew"},
    }
    return {
        "total_calls": stats.total_calls,
        "calls": {
            f"{Path(source).stem}.{name}": count
            for (source, _, name), (_, count, *_) in stats.stats.items()
            if name in fields.get(Path(source).stem, ())
        },
    }


def measure(snap, purpose, classes):
    from focus.codec import content_sha256
    from focus.engine import ledger
    from focus.engine.max.optimizer import greedy
    from focus.engine.max.optimizer.neighborhoods import PriorityState
    from focus.engine.model import EngineContext

    result = {variant: {"cpu_s": [], "elapsed_s": []} for variant in classes}
    reference = None
    for i in range(5):
        for variant in reversed(classes) if i % 2 else classes:
            target, search = classes[variant]
            record = result[variant]
            with patch.object(ledger, "DutyLedger", target), patch.object(greedy, "SlotSearch", search):
                ctx = EngineContext.from_snapshot(snap, purpose)
                decoder = greedy.Decoder(ctx, PriorityState().priority(ctx))
                gc.collect()
                if i == 4:
                    profiler = cProfile.Profile()
                    r = profiler.runcall(decoder.run)
                    record["profile"] = profile_counts(profiler)
                else:
                    cpu, elapsed = process_time_ns(), monotonic_ns()
                    r = decoder.run()
                    record["cpu_s"].append((process_time_ns() - cpu) / 1e9)
                    record["elapsed_s"].append((monotonic_ns() - elapsed) / 1e9)
                if type(decoder.search) is not search or type(decoder.result.ledger) is not target:
                    raise RuntimeError("Wrong decoder implementation")
                decision = {
                    "fingerprint": content_sha256(
                        [
                            r.placements,
                            r.deferred,
                            r.satisfied,
                            r.milestones,
                            r.waits,
                            r.ledger.all_items(),
                            r.commitment_results,
                        ]
                    ),
                    "attempts": r.attempts,
                    "placements_including_release": len(r.placements),
                    "deferrals": len(r.deferred),
                }
                if reference is None:
                    reference = decision
                if reference != decision:
                    raise RuntimeError(f"{purpose} decoder parity failure")
                del decoder, r, ctx
    for data in result.values():
        data.update(median_cpu_s=median(data["cpu_s"]), median_elapsed_s=median(data["elapsed_s"]))
    return {"identical": reference, **result}


def run(tmp):
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from focus.simulation.benchmark import load_production_cut
    from focus.simulation.benchmark_receipts import fleet_counts

    if Path(sys.modules["focus"].__file__).resolve().parent.parent != tmp:
        raise RuntimeError("Not using the archived cut source")
    roots = {"before": tmp, "after": tmp / "after"}
    classes = {variant: modules(path, variant) for variant, path in roots.items()}
    with TemporaryDirectory() as scratch:
        snap = load_production_cut(Path(scratch), 1, SEED, timings={})
    plans = {p: measure(snap, p, classes) for p in ("EXECUTABLE", "FORECAST")}
    return {
        "scope": "SYNTHETIC_OWNER_SINGLE_AIRCRAFT_NEUTRAL_DECODER_ONLY",
        "base": BASE,
        "sha256": {
            variant: {f: sha256((path / f).read_bytes()).hexdigest() for f in FILES}
            for variant, path in roots.items()
        },
        "host": _hardware(),
        "process_peak_rss_kib_including_setup": _peak_rss_kib(),
        "config": {
            "fixture_seed": SEED,
            "pythonhashseed": 42,
            "moves": 0,
            "repairs": 0,
            "solver": "off",
            "timed_pairs": 4,
            "profile_pairs": 1,
        },
        "snapshot": snap.id,
        "policy_sha": snap.policy.semantic_sha,
        "inventory": fleet_counts(snap),
        "plans": plans,
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    resource.setrlimit(resource.RLIMIT_AS, (2**31, 2**31))
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        inputs(root)
        print(json.dumps(run(root), indent=2, sort_keys=True))
