"""Compare exact free ranges over many aircraft and one shared team. See README.md."""

import gc
import importlib
import importlib.util
import json
import os
import resource
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from types import FunctionType
from unittest.mock import patch

from focus.codec import content_sha256
from focus.config import load_settings
from focus.engine.max.optimizer import slots
from focus.policy import load_policy_set
from focus.simulation.benchmark_receipts import provenance

BASE = "19e73a29c6b5f83c04fddebdebc1fb4f72c824e6"
SOURCE = "focus/engine/max/optimizer/slots.py"
FILES = (
    SOURCE,
    "focus/engine/ledger.py",
    "focus/engine/travel.py",
    "focus/engine/crew_selection.py",
    "tests/unit/test_outgoing_transfer.py",
    "tests/unit/test_saturated_slots.py",
    "evidence/30/saturated/compare.py",
    "evidence/30/free_geometry/compare.py",
)
cases = importlib.import_module("evidence.30.saturated.compare")
SEED = 991


def reference():
    code = subprocess.check_output(["git", "show", f"{BASE}:focus-app/{SOURCE}"])
    with TemporaryDirectory() as folder:
        path = Path(folder) / "control.py"
        path.write_bytes(code)
        spec = importlib.util.spec_from_file_location("control", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        # Both implementations use the same _free, including the call counter.
        free = FunctionType(module._SlotReuse.free.__code__, vars(slots))
        return free, sha256(code).hexdigest()


def fixed(policy, active, packed):
    requests = cases.setup(policy, active, packed)
    ctx, ledger = requests[0][:2]
    cache = slots._SlotReuse(ctx.eligibility, ledger)

    def sample():
        cpu, wall = process_time_ns(), monotonic_ns()
        answers = [tuple(slots._possible(*request, cache)) for request in requests]
        elapsed = process_time_ns() - cpu, monotonic_ns() - wall
        return elapsed, {
            "starts_sha": content_sha256(answers, stream=True),
            "requests": len(answers),
            "nonempty": sum(map(bool, answers)),
            "start_minutes": sum(map(len, answers)),
        }

    return sample


def changing(policy, count):
    """One 30-person shift. Allow SlotSearch.find to make all actual ledger mutations."""
    rng = Random(SEED)
    people = tuple(f"P{i:02d}" for i in range(30))
    search, phase, _ = cases.trial_search(
        policy, count=1, duration=20, line=1301, exhaustive=False, people=people, starts=()
    )
    shift = search.shifts(1301)[0]
    ledger = search.ledger
    ledger.pool_caps = {"team": 25}
    search._shifts = {line: (shift,) for line in cases.LINES}
    roles = {n: (cases._role(n),) for n in (1, 2, 3)}
    jobs = []
    for i in range(count):
        first = shift.start + rng.randrange(125)
        jobs.append(
            (
                rng.choice(cases.LINES),
                rng.choice((10, 15, 20, 25, 30, 35, 52)),
                roles[rng.choice((1, 1, 1, 2, 2, 3))],
                slots.Bounds(first, first, None, None),
                f"A{i}",
            )
        )

    def sample():
        answers = []
        cpu, wall = process_time_ns(), monotonic_ns()
        for phase.line, phase.elapsed_minutes, phase.role_demands, bounds, assignment in jobs:
            answers.append(search.find(phase, bounds, assignment))
        elapsed = process_time_ns() - cpu, monotonic_ns() - wall
        # Include all duty rows in each immutable booking, plus every failure reason.
        return elapsed, {
            "requests": len(answers),
            "placed": sum(b is not None for b, _ in answers),
            "crew_probes": search.result.attempts,
            "decision_sha": content_sha256(answers, stream=True),
            "duty_sha": content_sha256(ledger.all_items(), stream=True),
            "resources_sha": content_sha256(
                (sorted(ledger.active("team")), {p: ledger.duty_minutes(p, shift.id) for p in people})
            ),
        }

    return sample


def profiled(sample):
    original = slots._free
    choose = slots.choose_crew
    walks = 0
    trace = sha256()

    def counted(*args):
        nonlocal walks
        walks += 1
        return original(*args)

    def observed(*args, **kwargs):
        choice, reason = choose(*args, **kwargs)
        rows = tuple(choice.booking.new_shift_items.items()) if choice else None
        trace.update(repr((choice, reason, rows)).encode() + b"\n")
        return choice, reason

    with patch.object(slots, "_free", counted), patch.object(slots, "choose_crew", observed):
        _, decision = sample()
    if "crew_probes" in decision:
        decision["crew_trace_sha"] = trace.hexdigest()
    return decision, walks


def compare(old, factory, *params):
    pair = (("control", old), ("cached", slots._SlotReuse.free))
    results = {}
    for i in range(6):
        for label, free in pair[:: 1 if i % 2 == 0 else -1]:
            with patch.object(slots._SlotReuse, "free", free):
                sample = factory(*params)
                gc.collect()
                if not i:
                    decision, walks = profiled(sample)
                    if not walks:
                        raise RuntimeError("Missing _free profile")
                    results[label] = {"walks": walks, "cpu_us": [], "elapsed_us": []}
                else:
                    (cpu, wall), decision = sample()
                    results[label]["cpu_us"].append(cpu // 1000)
                    results[label]["elapsed_us"].append(wall // 1000)
            if results.setdefault("decision", decision) != decision:
                raise RuntimeError("Mismatched decision, walk or ledger")
        if not i and "crew_trace_sha" in results["decision"]:
            results["crew_trace_sha"] = results["decision"].pop("crew_trace_sha")
    for label, _ in pair:
        for clock in ("cpu_us", "elapsed_us"):
            results[label]["median_" + clock] = median(results[label][clock])
    return results


def main():
    if os.environ.get("PYTHONHASHSEED") != "0":
        raise SystemExit("Set PYTHONHASHSEED=0")
    policy = load_policy_set(load_settings({})).planning
    old, digest = reference()
    data = {
        **provenance(),
        "scope": "Synthetic one-shift start streams and SlotSearch.find. No fleet acceptance.",
        "base": BASE,
        "control_slots_sha": digest,
        "policy_sha": policy.semantic_sha,
        "source_sha256": {f: sha256(Path(f).read_bytes()).hexdigest() for f in FILES},
        "seed": SEED,
        "fixed": [
            {"active": a, "packed": p, **compare(old, fixed, policy, a, p)}
            for a, p in ((0, 0), (8, 0), (8, 6), (8, 8))
        ],
        "changing": [compare(old, changing, policy, n) for n in (50, 200, 500, 1000)],
    }
    data.update(
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        address_space_limit=resource.getrlimit(resource.RLIMIT_AS)[0],
    )
    print(json.dumps(data, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
