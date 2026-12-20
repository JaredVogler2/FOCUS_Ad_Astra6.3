"""Observe the unmodified sweep on synthetic cuts. No start minute or crew is selected here."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.data.scale_fixture import SEED
from focus.engine.benchmark import _schedule
from focus.engine.max.optimizer import neighborhoods, repair, slots, sweep_trial
from focus.engine.max.optimizer.orchestrator import MaxOptimizer, _budget
from focus.simulation.benchmark import load_production_cut
from focus.simulation.benchmark_receipts import PURPOSES, fleet_counts, peak_rss_mb, provenance
from focus.simulation.scheduler_benchmark import load_cut


@dataclass(slots=True)
class _Scan:
    seats: int = 0
    members: int = 0
    inspected: int = 0
    partial: bool = False
    cpu_ns: int = 0
    emitted: int = 0


class Opportunity:
    """Only calls reaching the reference event sweep count. Observe its own intervals."""

    def __init__(self):
        self.calls = Counter()
        self.totals = Counter()
        self.running = None

    def attempt(
        self, ctx, ledger, phase, shift, people, active, room, first, last, window, cache, free
    ):
        role = phase.role_demands[0]
        if (
            len(phase.role_demands) == 1
            and isinstance(cache, slots._SlotReuse)
            and cache.ledger is ledger
            and role.count in (2, 3)
            and phase.elapsed_minutes > 0
            and 0 < room < role.count
            and window[0] <= first <= last
            and last - first < 4096
        ):
            self.running.seats = role.count
            self.running.members = len(people)
        # Preserve the reference Python path, including its empty cache.

    def record(self, scan):
        t = self.totals
        t["scans"] += 1
        t["emitted"] += scan.emitted
        t["sweep_ns"] += scan.cpu_ns
        if scan.seats:
            t["mixed"] += 1
            if scan.inspected != scan.members:
                raise ValueError("INCOMPLETE_QUALIFICATION_OBSERVATION")
            if scan.partial:
                t["partial"] += 1
            else:
                t["eligible"] += 1
                t[f"seats_{scan.seats}"] += 1
                t["eligible_sweep_ns"] += scan.cpu_ns
                t["eligible_emitted"] += scan.emitted


@contextmanager
def observe():
    """Exclude the consumer's time between consecutive yielded minutes."""
    if sweep_trial.current.get() is not None:
        raise ValueError("SYNTHETIC_PYTHON_CONTROL_REQUIRED")
    study = Opportunity()
    possible, intervals, find = slots._possible, slots._SlotReuse.intervals, slots.SlotSearch.find
    clock = process_time_ns

    def classify(cache, person, bundle, window):
        result = intervals(cache, person, bundle, window)
        scan = study.running
        if scan and scan.seats:
            scan.inspected += 1
            if result and result != (window,):
                scan.partial = True
        return result

    def measured(*args, **kwargs):
        starts = possible(*args, **kwargs)
        scan = _Scan()
        try:
            while True:
                if study.running is not None:
                    raise ValueError("NESTED_SEARCH")
                study.running = scan
                start = clock()
                try:
                    value = next(starts)
                except StopIteration:
                    return
                finally:
                    scan.cpu_ns += clock() - start
                    study.running = None
                scan.emitted += 1
                yield value
        finally:
            starts.close()
            study.record(scan)

    def search(*args, **kwargs):
        start = clock()
        result = find(*args, **kwargs)
        study.totals["find_ns"] += clock() - start
        study.totals["find"] += 1
        return result

    token = sweep_trial.current.set(study)
    try:
        with (
            patch.object(slots._SlotReuse, "intervals", classify),
            patch.object(slots, "_possible", measured),
            patch.object(slots.SlotSearch, "find", search),
        ):
            yield study
    finally:
        sweep_trial.current.reset(token)


def _measure(snap, purpose, template):
    decode = MaxOptimizer.decode
    passes = []

    def count(self, *args, **kwargs):
        start = process_time_ns()
        with observe() as measured:
            result = decode(self, *args, **kwargs)
        stats = measured.totals
        passes.append(dict(stats, early=dict(measured.calls), decode_ns=process_time_ns() - start))
        return result

    with patch.object(MaxOptimizer, "decode", count):
        plan = _schedule(
            snap,
            purpose,
            False,
            neighborhoods.max_moves(snap.policy),
            SEED,
            template=template,
            max_repairs=repair.max_repairs(snap.policy),
            audit_trace=True,
        )
    if not (
        plan["valid"]
        and plan["coverage_nonzero"]
        and plan["inventory_complete"]
        and plan["violations"] == plan["required_skips"] == 0
        and len(passes) == plan["validated"]
    ):
        raise ValueError("INVALID_OBSERVATION")
    return {"plan": plan, "passes": passes}


def run(folder, case):
    origin = provenance()
    if origin["dirty"]:
        raise ValueError("CLEAN_REFERENCE_REQUIRED")
    started = perf_counter_ns()
    stages = {}
    with TemporaryDirectory() as tmp:
        if case == "template":
            snap = load_cut(Path(tmp), 50, SEED, timings=stages)
        elif case == "production-1":
            snap = load_production_cut(Path(tmp), 1, SEED, timings=stages)
        elif case == "released-135000":
            snap = load_production_cut(Path(tmp), 50, SEED, timings=stages, released_jobs=135000)
        else:
            raise ValueError("INVALID_WORKLOAD")
    header = dict(
        origin,
        synthetic=True,
        seed=SEED,
        case=case,
        engine="python",
        acquisition_ms=stages,
        script_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
        snapshot_sha=snap.content_sha,
        cutoff=snap.cutoff,
        inventory=fleet_counts(snap),
        policies={
            p.policy_key: [p.policy_id, p.semantic_sha] for p in (snap.policy, snap.grading_policy)
        },
        config={
            "max_moves": neighborhoods.max_moves(snap.policy),
            "max_repairs": repair.max_repairs(snap.policy),
            "budget_seconds": {p: int(_budget(snap.policy, p)) for p in PURPOSES},
            "solver": "off",
        },
    )
    (folder / "input.json").write_bytes(canonical_bytes(header))
    for purpose in PURPOSES:
        study = _measure(snap, purpose, case == "template")
        study.update(peak_mib=peak_rss_mb(), through_ns=perf_counter_ns() - started)
        (folder / (purpose.lower() + ".json")).write_bytes(canonical_bytes(study))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("template", "production-1", "released-135000"))
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir()
    run(args.out, args.case)
