"""Synthetic first-cut experiment. Reuse a start only if nothing can start earlier."""

import gc
import os
import resource
import sys
from collections import Counter
from dataclasses import replace
from functools import partial
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fullscale_fixture import build_fleet
from focus.data.snapshot_builder import build_snapshot
from focus.engine.benchmark import _hardware, _peak_rss_kib
from focus.engine.max.optimizer import greedy, sweep_trial
from focus.engine.max.optimizer.orchestrator import MaxOptimizer, _finalize
from focus.engine.max.optimizer.slots import Slot, SlotSearch, _fit
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import PURPOSES, fleet_counts
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..collection_next.compare import CASE, LIMIT, TRIAL
from ..horizon.parallel import verify

SPEC = replace(CASE, baseline_tasks=256, rework_tasks=160)
HERE = Path(__file__).parent
ORDER = ("ordinary", "first", "first", "ordinary")


class FirstOpening(SlotSearch):
    """A neutral time can avoid a second start sweep. Never reuse a crew or duty."""

    def __init__(self, *args, neutral, counts):
        super().__init__(*args)
        self.neutral = neutral
        self.counts = counts

    def opening(self, phase, bounds, assignment_id):
        old = self.neutral.get(phase.id)
        if (
            old is None
            or old.assignment_id != assignment_id
            or old.committed
            or old.start < bounds.start
            or old.end < bounds.end
            or (bounds.last is not None and old.start > bounds.last)
            or (bounds.latest is not None and old.end > bounds.latest)
        ):
            return None
        shifts = self.shifts(phase.line)
        index = self._first_shift(phase.line, shifts, bounds.start)
        if index >= len(shifts):
            return None
        shift = shifts[index]
        if (
            shift.id != old.shift_id
            or old.start > shift.cutoff_instant
            or old.start != shift.next_open(max(bounds.start, shift.start))
        ):
            return None
        pool = self.ctx.pool_for(phase.role_demands[0].team, shift)
        if pool is None or pool.id != old.pool_id:
            return None
        if _fit(shift, old.start, phase.elapsed_minutes) != (old.end, old.segments):
            return None
        return Slot(shift, pool.id, old.segments)

    def find(self, p, bounds, assignment_id, *, before=None):
        if before is None and p.kind == "WORK" and not p.retained_crew_from and not self.exhaustive:
            slot = self.opening(p, bounds, assignment_id)
            if slot is not None:
                booking, _ = self.book(p, slot, assignment_id)
                if booking is not None:
                    self.counts["same_time"] += 1
                    self.counts["different_crew"] += booking.crew != self.neutral[p.id].crew
                    return booking, ""
                self.counts["probe_failed"] += 1
        self.counts["ordinary_search"] += 1
        return super().find(p, bounds, assignment_id, before=before)


class Study(MaxOptimizer):
    def _admit(self, run, ev, path, move=None):
        accepted = super()._admit(run, ev, path, move)
        if (
            accepted
            and self.arm == "first"
            and path == "neutral_seed"
            and self.ctx.snapshot.namespace == "FIXTURE"
            and self.ctx.purpose in PURPOSES
            and not self.ctx.snapshot.sections["incumbent"].get(self.ctx.purpose)
            and not (self.defense or self.defended or self.committed or self.repair)
            and self.hints is None
        ):
            self.neutral = ev.decode.placements
        return accepted

    def decode(self, state, urgency=None):
        neutral, self.neutral = getattr(self, "neutral", None), None
        cpu, wall = process_time_ns(), perf_counter_ns()
        if urgency is not None and neutral is not None:
            factory = partial(FirstOpening, neutral=neutral, counts=self.counts)
            with patch.object(greedy, "SlotSearch", factory):
                result = super().decode(state, urgency)
        else:
            result = super().decode(state, urgency)
        self.times.append((process_time_ns() - cpu, perf_counter_ns() - wall))
        return result


def sample(snapshot, kernel, purpose, arm):
    gc.collect()
    cpu, wall = process_time_ns(), perf_counter_ns()
    with sweep_trial.enabled(kernel) as trial:
        ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
        opt = Study(
            ctx, clock=lambda: 0, solver_enabled=False, max_moves=0, max_repairs=0, seed=SPEC.seed
        )
        opt.arm, opt.times, opt.counts = arm, [], Counter()
        run, plan, proof = _finalize(opt, opt.run(), None)
    gc.collect()
    row = {
        "arm": arm,
        "cpu_ns": process_time_ns() - cpu,
        "wall_ns": perf_counter_ns() - wall,
        "decode_cpu_wall_ns": opt.times,
        "engine": trial.receipt(),
        "probes": dict(opt.counts),
        "attempts": run.best.decode.attempts,
        "peak_rss_kib": _peak_rss_kib(),
    }
    assert row["engine"]["used"] == "native" and not row["engine"]["fallbacks"]
    assert len(opt.times) == len(run.retained) == 2
    assert not run.best.decode.commitment_results and not run.best.decode.ledger.problems
    base, best = run.baseline, run.best
    profile = {
        "weights_sha": content_sha256(tuple(run.weights[k] for k in sorted(run.weights))),
        "improved": run.algorithm_status["baseline_comparison"]["improved_level"],
        "base_cents": base.summary.controllable_known_cents,
        "best_cents": best.summary.controllable_known_cents,
        "unknown_lines": sorted(best.summary.unknown_lines),
        "bookings": len(best.decode.ledger.bookings()),
        "changed_placements": sum(
            base.decode.placements.get(k) != best.decode.placements.get(k)
            for k in base.decode.placements.keys() | best.decode.placements.keys()
        ),
    }
    facts = verify(snapshot, purpose, run, plan, proof)
    print(purpose, arm, row, profile, file=sys.stderr, flush=True)
    return facts, profile, row


def main():
    assert __debug__ and os.environ["PYTHONHASHSEED"] == "42" and len(os.sched_getaffinity(0)) == 1
    assert os.getpriority(os.PRIO_PROCESS, 0) >= 12
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    kernel = _trial_kernel()
    assert kernel is not None and gc.isenabled()
    gc.set_threshold(TRIAL, 10, 10)
    source = strict_loads((HERE.parent / "collection_next/denser.json").read_bytes())
    with TemporaryDirectory() as tmp:
        snapshot = build_snapshot(_read_and_admit(build_fleet(SPEC), Path(tmp)))
    assert snapshot.namespace == "FIXTURE" and snapshot.id == source["snapshot"]
    data = {
        "synthetic": True,
        "published": False,
        "hardware": _hardware(),
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "optimizer_sha": {
            p.name: sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(greedy.__file__).parent.glob("*.py"))
        },
        "snapshot": snapshot.id,
        "policy": snapshot.policy_id,
        "cut": snapshot.cutoff,
        "spec": SPEC,
        "fleet": fleet_counts(snapshot),
        "gc_threshold": gc.get_threshold(),
        "address_limit": LIMIT,
        "max_moves": 0,
        "max_repairs": 0,
        "solver": False,
        "trials": [],
    }
    for purpose, reference in zip(PURPOSES, source["trials"], strict=True):
        group = {"purpose": purpose, "samples": []}
        for arm in ORDER:
            facts, profile, row = sample(snapshot, kernel, purpose, arm)
            assert group.setdefault("facts", facts) == facts
            assert group.setdefault("profile", profile) == profile
            assert facts["decision_digest"] == reference["facts"]["decision_digest"]
            group["samples"].append(row)
        data["trials"].append(group)
    return data


if __name__ == "__main__":
    sys.stdout.buffer.write(canonical_bytes(main()) + b"\n")
