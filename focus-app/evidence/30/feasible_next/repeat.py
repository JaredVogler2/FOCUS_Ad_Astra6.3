"""Repeated economic placements on the same verified neutral seed, offline only."""

import gc
import os
import resource
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fullscale_fixture import build_fleet
from focus.data.snapshot_builder import build_snapshot
from focus.engine.benchmark import _peak_rss_kib
from focus.engine.max.optimizer import sweep_trial
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import MaxRun
from focus.engine.max.optimizer.urgency import cost_of_delay
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..crew_next.compare import state
from .compare import HERE, LIMIT, ORDER, SPEC, TRIAL, Study


def replay(snapshot, kernel, reference):
    purpose = reference["purpose"]
    ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
    opt = Study(ctx, clock=lambda: 0, solver_enabled=False, max_moves=0, max_repairs=0, seed=SPEC.seed)
    opt.arm, opt.times, opt.counts = "first", [], Counter()
    initial = PriorityState()
    with sweep_trial.enabled(kernel):
        base = opt.evaluate(opt.decode(initial))
    weights = opt.registry.derive_priority_weights(base.completions)
    urgency = cost_of_delay(ctx, opt.registry, base.decode, weights)
    run = MaxRun(base, base, weights)
    assert opt._admit(run, base, "neutral_seed")
    assert opt.neutral is base.decode.placements
    assert run.retained[0][0].sha == reference["facts"]["retained"][0][0]
    rows, control = [], None
    for arm in ORDER * 3:
        opt.neutral = base.decode.placements if arm == "first" else None
        opt.counts.clear()
        gc.collect()
        with sweep_trial.enabled(kernel) as trial:
            result = opt.decode(initial, urgency)
        cpu, wall = opt.times[-1]
        facts = state(result)
        assert facts.pop("attempts") == next(
            item["attempts"] for item in reference["samples"] if item["arm"] == arm
        )
        if control is None:
            control = facts
            candidate, _ = opt._gate(run, opt.evaluate(result), "economic_redispatch")
            assert candidate.sha == reference["facts"]["retained"][1][0]
        assert facts == control
        assert trial.receipt()["used"] == "native" and not trial.receipt()["fallbacks"]
        rows.append({"arm": arm, "cpu_ns": cpu, "wall_ns": wall})
        print(purpose, arm, cpu, wall, file=sys.stderr, flush=True)
        del result, facts
    return {"purpose": purpose, "state_sha": content_sha256(control, stream=True), "samples": rows}


def main():
    assert __debug__ and os.environ["PYTHONHASHSEED"] == "42" and len(os.sched_getaffinity(0)) == 1
    assert os.getpriority(os.PRIO_PROCESS, 0) >= 12
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    gc.set_threshold(TRIAL, 10, 10)
    kernel = _trial_kernel()
    assert kernel is not None and gc.isenabled()
    raw = (HERE / "results.json").read_bytes()
    reference = strict_loads(raw)
    with TemporaryDirectory() as tmp:
        snapshot = build_snapshot(_read_and_admit(build_fleet(SPEC), Path(tmp)))
    assert snapshot.namespace == "FIXTURE" and snapshot.id == reference["snapshot"]
    return {
        "paired_sha": sha256(raw).hexdigest(),
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "trials": [replay(snapshot, kernel, group) for group in reference["trials"]],
        "peak_rss_kib": _peak_rss_kib(),
    }


if __name__ == "__main__":
    sys.stdout.buffer.write(canonical_bytes(main()) + b"\n")
