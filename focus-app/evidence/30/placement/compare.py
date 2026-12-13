"""PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/placement/compare.py

Two dense synthetic aircraft share one demand-sized production team. Measure
Python Decoder.run on the same in-memory cut with a neutral priority and
fresh contexts. Three alternating pairs plus an instrumented parity pair
per purpose. No candidate search, independent validation or publication.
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
from collections import Counter
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

BASE = "7d742ac76e29f0650886bb48b05c121ebe5ab256"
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
    return duty.DutyLedger, slots


def cut():
    """Stop after normal typed snapshot construction, before persistence or scheduling."""
    from focus.data import acquisition, fullscale_fixture, snapshot_builder
    from focus.simulation.benchmark import load_production_cut

    class Built(Exception):
        pass

    def source(size, seed):
        spec = fullscale_fixture.FleetSpec(aircraft=size, seed=seed, team_count=1)
        return fullscale_fixture.build_fleet(spec)

    def captured(admission, **kwargs):
        snapshot = snapshot_builder.build_snapshot(admission, **kwargs)
        if (
            len(snapshot.census.jobs) != 15000
            or snapshot.counts["QuarantinedJobs"]
            or snapshot.counts["ExcludedJobs"]
        ):
            raise RuntimeError("Synthetic inventory mismatch")
        raise Built(snapshot)

    with (
        TemporaryDirectory() as folder,
        patch.object(fullscale_fixture, "build_production_fixture", source),
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(acquisition, "build_snapshot", captured),
    ):
        try:
            load_production_cut(Path(folder), 2, SEED, timings={})
        except Built as exc:
            return exc.args[0]
    raise RuntimeError("Missing measured cut")


def profiled(decoder, slots):
    """Hash exact rejection messages and crew choices outside timing samples."""
    probe = slots.choose_crew
    digest, reasons = sha256(), Counter()
    index = 0
    batches = []

    def observed(*args, **kwargs):
        choice, reason = probe(*args, **kwargs)
        # Include the new_shift_items field suppressed by the booking repr.
        rows = tuple(choice.booking.new_shift_items.items()) if choice else None
        digest.update(repr((choice, reason, rows)).encode())
        digest.update(b"\n")
        reasons[reason.partition(":")[0]] += 1
        batches[-1]["crew_probes"] += 1
        return choice, reason

    original = decoder._place

    def placed(phase, info):
        nonlocal index
        if index % 1000 == 0:
            batches.append(Counter())
        index += 1
        batches[-1]["phases"] += 1
        if phase.kind != "RELEASE":
            batches[-1]["work_or_qa"] += 1
        return original(phase, info)

    profile = cProfile.Profile()
    with patch.object(slots, "choose_crew", observed), patch.object(decoder, "_place", placed):
        decoded = profile.runcall(decoder.run)
    fields = {
        "ledger": {"_derive", "_insert", "plan", "cap_problem", "person_conflict"},
        "slots": {"_free", "_possible", "free", "qualified"},
        "crew_selection": {"choose_crew", "preference_key"},
        "model": {"qualifies_within", "usable_applicable"},
    }
    calls = {
        f"{Path(source).stem}.{name}": count
        for (source, _, name), (_, count, *_) in pstats.Stats(profile).stats.items()
        if name in fields.get(Path(source).stem, ())
    }
    return decoded, calls, {"choice_sha256": digest.hexdigest(), "reasons": reasons, "batches": batches}


def measure(snap, purpose, classes):
    from focus.codec import content_sha256
    from focus.engine import ledger
    from focus.engine.max.optimizer import greedy
    from focus.engine.max.optimizer.neighborhoods import PriorityState
    from focus.engine.model import EngineContext

    result = {variant: {"cpu_s": [], "elapsed_s": []} for variant in classes}
    reference = trace = None
    for i in range(4):
        for variant in reversed(classes) if i % 2 else classes:
            target, slots = classes[variant]
            record = result[variant]
            with (
                patch.object(ledger, "DutyLedger", target),
                patch.object(greedy, "SlotSearch", slots.SlotSearch),
            ):
                ctx = EngineContext.from_snapshot(snap, purpose)
                decoder = greedy.Decoder(ctx, PriorityState().priority(ctx))
                gc.collect()
                if i == 3:
                    r, calls, current = profiled(decoder, slots)
                    record["calls"] = calls
                    if trace is not None and trace != current:
                        raise RuntimeError("Changed crew choices, reasons or attempts")
                    trace = current
                else:
                    cpu, elapsed = process_time_ns(), monotonic_ns()
                    r = decoder.run()
                    record["cpu_s"].append((process_time_ns() - cpu) / 1e9)
                    record["elapsed_s"].append((monotonic_ns() - elapsed) / 1e9)
                if type(decoder.search) is not slots.SlotSearch or type(r.ledger) is not target:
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
                            r.ledger.tools.reservations(),
                        ]
                    ),
                    "attempts": r.attempts,
                    "placements_including_release": len(r.placements),
                    "deferrals": len(r.deferred),
                }
                if reference is not None and reference != decision:
                    raise RuntimeError("Changed decoder result")
                reference = decision
                del r, decoder, ctx
    for row in result.values():
        row["median_cpu_s"] = median(row["cpu_s"])
        row["median_elapsed_s"] = median(row["elapsed_s"])
    return {"decision": reference, "trace": trace, "variants": result}


def run(tmp):
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from focus.simulation.benchmark_receipts import fleet_counts

    if Path(sys.modules["focus"].__file__).resolve().parent.parent != tmp:
        raise RuntimeError("Not using the archived cut source")
    roots = {"before": tmp, "after": tmp / "after"}
    classes = {variant: modules(path, variant) for variant, path in roots.items()}
    snap = cut()
    gc.collect()
    plans = {p: measure(snap, p, classes) for p in ("EXECUTABLE", "FORECAST")}
    return {
        "scope": "SYNTHETIC_TWO_AIRCRAFT_SHARED_TEAM_NEUTRAL_PYTHON_DECODER_ONLY",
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
            "timed_pairs": 3,
            "profile_pairs": 1,
            "production_teams": 1,
            "dense_jobs": 1,
            "shared_jobs": 1,
        },
        "snapshot": snap.id,
        "policy_sha": snap.policy.semantic_sha,
        "inventory": fleet_counts(snap),
        "plans": plans,
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    resource.setrlimit(resource.RLIMIT_AS, (900 << 20, 900 << 20))
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        inputs(root)
        print(json.dumps(run(root), indent=2, sort_keys=True))
