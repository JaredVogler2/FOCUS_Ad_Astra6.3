"""Bounded synthetic _possible parity and timing. No concurrent workers or fleet simulation."""

import importlib.util
import json
import resource
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from types import SimpleNamespace

from focus.codec import content_sha256
from focus.config import load_settings
from focus.engine.max.optimizer import slots
from focus.policy import load_policy_set
from focus.simulation.benchmark_receipts import provenance
from tests.unit.test_outgoing_transfer import trial_search
from tests.unit.test_saturated_slots import _role

BASE = "b402d180621e0eb8a5f47f1d29d48d8e3817bcb9"
SOURCE = "focus/engine/max/optimizer/slots.py"
FILES = (
    SOURCE,
    "focus/engine/ledger.py",
    "focus/engine/travel.py",
    "focus/calendar.py",
    "tests/unit/test_outgoing_transfer.py",
    "tests/unit/test_saturated_slots.py",
    "evidence/30/saturated/compare.py",
)
PEOPLE = tuple(f"P{i:02d}" for i in range(10))
CAP = 8
DURATIONS = 10, 20, 30, 35, 40, 45, 50, 55, 60, 100
LINES = tuple(range(1301, 1351))


def baseline():
    """Import only the previous slot code. Share all other dependencies."""
    code = subprocess.check_output(["git", "show", f"{BASE}:focus-app/{SOURCE}"])
    with TemporaryDirectory() as directory:
        path = Path(directory) / "old_slots.py"
        path.write_bytes(code)
        spec = importlib.util.spec_from_file_location("old_slots", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return module, sha256(code).hexdigest()


def setup(policy, active, packed):
    search, phase, _ = trial_search(
        policy, count=1, duration=30, line=1301, exhaustive=False, people=PEOPLE, starts=()
    )
    shift = search.shifts(phase.line)[0]
    ledger = search.ledger
    ledger.pool_caps = {"team": CAP}
    for i in range(0, active, 2):
        crew = PEOPLE[i : i + 2]
        for j, (a, b) in enumerate(shift.regular_windows):
            if i >= packed and j > 0:
                break
            # Each adjacent pair of work windows uses a different aircraft.
            # Leave time after the first two windows' duties for a transfer.
            line = LINES[i + j]
            stop = b - (15 if j < 2 else 0)
            for start in range(a, stop, 50):
                ledger.book(
                    f"{i}-{j}-{start}",
                    crew,
                    line,
                    shift.id,
                    "team",
                    ((start, min(stop, start + 45), False),),
                )
                if i >= packed:
                    break
    requests = []
    for i, line in enumerate(LINES):
        for n, duration in enumerate(DURATIONS):
            count = 1 + (n + i) % 2
            phase = SimpleNamespace(line=line, role_demands=(_role(count),), elapsed_minutes=duration)
            first = shift.start + 15 + (i + n) % 31
            requests.append((search.ctx, ledger, phase, shift, "team", first, shift.cutoff_instant))
    return requests


def sample(module, requests, instrument=False):
    ctx, ledger = requests[0][:2]
    cache = module._SlotReuse(ctx.eligibility, ledger)
    probes = 0
    if instrument:
        original = cache.free

        def counted(*args):
            nonlocal probes
            probes += 1
            return original(*args)

        cache.free = counted
    cpu, wall = process_time_ns(), monotonic_ns()
    answers = [tuple(module._possible(*request, cache)) for request in requests]
    return answers, probes, (process_time_ns() - cpu) // 1000, (monotonic_ns() - wall) // 1000


def compare(old, requests):
    expected = [tuple(old._possible(*request)) for request in requests]
    report = {
        "start_vectors": len(expected),
        "nonempty": sum(map(bool, expected)),
        "starts": sum(map(len, expected)),
        "matched_sha256": content_sha256(expected, stream=True),
    }
    pair = (("before", old), ("after", slots))
    for name, module in pair:
        actual, free, _, _ = sample(module, requests, instrument=True)
        if expected != actual:
            raise RuntimeError(f"Instrumented start sequence changed in {name}")
        report[name] = {"free_lookups": free, "cpu_us": [], "wall_us": []}
    for i in range(5):
        for name, module in pair[:: 1 if i % 2 == 0 else -1]:
            actual, _, cpu, wall = sample(module, requests)
            if expected != actual:
                raise RuntimeError(f"Start sequence changed in {name}")
            report[name]["cpu_us"].append(cpu)
            report[name]["wall_us"].append(wall)
    for name, _ in pair:
        for clock in ("cpu_us", "wall_us"):
            report[name]["median_" + clock] = median(report[name][clock])
    return report


def run():
    old, previous_sha = baseline()
    policy = load_policy_set(load_settings({})).planning
    output = {
        **provenance(),
        "scope": "Synthetic _possible only. No crew probes, schedule, validation or publication.",
        "base": BASE,
        "baseline_slots_sha256": previous_sha,
        "source_sha256": {f: sha256(Path(f).read_bytes()).hexdigest() for f in FILES},
        "policy_sha": policy.semantic_sha,
        "people": len(PEOPLE),
        "cap": CAP,
        "durations": DURATIONS,
        "lines": len(LINES),
        "cases": [
            {"active": active, "packed": packed, **compare(old, setup(policy, active, packed))}
            for active, packed in ((0, 0), (8, 0), (8, 6), (8, 8))
        ],
    }
    output.update(
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        address_space_limit=resource.getrlimit(resource.RLIMIT_AS)[0],
    )
    return output


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
