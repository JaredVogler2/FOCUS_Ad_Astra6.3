"""Timed synthetic SlotSearch.find probes against earlier and exhaustive implementations."""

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

from focus.codec import content_sha256
from focus.config import load_settings
from focus.engine.max.optimizer import slots
from focus.policy import load_policy_set
from focus.simulation.benchmark_receipts import provenance
from tests.unit.test_outgoing_transfer import trial_search

BASE = "6458d1f46970b186f2ca5b47adf25a5596eae632"
SOURCE = "focus/engine/max/optimizer/slots.py"
FILES = (
    SOURCE,
    "focus/engine/crew_selection.py",
    "focus/engine/ledger.py",
    "focus/calendar.py",
    "tests/unit/test_outgoing_transfer.py",
    "evidence/30/outgoing/compare.py",
)
PEOPLE = tuple(f"P{i:02d}" for i in range(24))
HISTORY = (55, 108, 162, 238, 286, 367, 419, 470)
DURATIONS = (10, 15, 20, 25, 30, 35)


def baseline():
    """Import just the previous slot module. Both cases use identical other dependencies."""
    code = subprocess.check_output(["git", "show", f"{BASE}:focus-app/{SOURCE}"])
    with TemporaryDirectory() as directory:
        path = Path(directory) / "old_slots.py"
        path.write_bytes(code)
        spec = importlib.util.spec_from_file_location("old_slots", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return module, sha256(code).hexdigest()


def sample(policy, module, exhaustive, starts, line):
    cpu = wall = 0
    probes = []
    outcomes = []
    for i, duration in enumerate(DURATIONS):
        setup, phase, bounds = trial_search(
            policy,
            count=1 + i % 3,
            duration=duration,
            line=line,
            exhaustive=exhaustive,
            people=PEOPLE,
            starts=starts,
        )
        search = module.SlotSearch(setup.ctx, setup.result, exhaustive)
        search._shifts = setup._shifts
        c, w = process_time_ns(), monotonic_ns()
        booking, reason = search.find(phase, bounds, "next")
        cpu += process_time_ns() - c
        wall += monotonic_ns() - w
        probes.append(search.result.attempts)
        ledger = search.ledger
        outcomes.append(
            (
                booking,
                reason,
                ledger.all_items(),
                ledger.bookings(),
                ledger.active("team"),
                ledger.tools.reservations(),
                tuple(ledger.duty_minutes(*key) for key in ledger.windows),
            )
        )
    return outcomes, probes, cpu // 1000, wall // 1000


def compare(policy, old, starts, line):
    expected, oracle_probes, _, _ = sample(policy, slots, True, starts, line)
    report = {
        "line": line,
        "history": starts,
        "exhaustive_probes": oracle_probes,
        "matched_sha256": content_sha256(expected, stream=True),
        "outcomes": [booking.segments if booking else reason for booking, reason, *_ in expected],
    }
    pair = (("before", old), ("after", slots))
    for i in range(5):
        for name, module in pair[:: 1 if i % 2 == 0 else -1]:
            result, probes, cpu, elapsed = sample(policy, module, False, starts, line)
            if result != expected:
                raise RuntimeError(f"Outcome mismatch in {name}")
            samples = report.setdefault(name, {"crew_probes": probes, "cpu_us": [], "elapsed_us": []})
            if probes != samples["crew_probes"]:
                raise RuntimeError("Unstable probe count")
            samples["cpu_us"].append(cpu)
            samples["elapsed_us"].append(elapsed)
    for name, _ in pair:
        for clock in ("cpu_us", "elapsed_us"):
            report[name]["median_" + clock] = median(report[name][clock])
    return report


def run():
    old, previous_sha = baseline()
    policy = load_policy_set(load_settings({})).planning
    output = {
        **provenance(),
        "scope": "Synthetic single-shift SlotSearch.find including ledger and crew. No fleet, publication or display.",
        "base": BASE,
        "baseline_slots_sha256": previous_sha,
        "source_sha256": {file: sha256(Path(file).read_bytes()).hexdigest() for file in FILES},
        "policy_sha": policy.semantic_sha,
        "people": len(PEOPLE),
        "durations": DURATIONS,
        "empty": compare(policy, old, (), 2),
        "same_line": compare(policy, old, HISTORY, 1),
        "different_line": compare(policy, old, HISTORY, 2),
    }
    output.update(
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        address_space_limit=resource.getrlimit(resource.RLIMIT_AS)[0],
    )
    return output


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
