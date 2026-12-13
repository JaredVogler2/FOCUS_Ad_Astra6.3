"""Evaluate the Stage 21 fleet cuts using only synthetic signed inputs."""

import argparse
import json
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.clock import FixedClock
from focus.codec import content_sha256
from focus.performance import history
from focus.performance.evaluation import evaluate_cut
from focus.performance.registry import load_registry

fleet = import_module("evidence.21.fleet.replay")
dashboard = import_module("docs.execution.dashboard.performance_data")


def run(root, existing):
    svc, cold = fleet.setup(root, existing)
    if existing:
        # Older file bundles predate registration of the second fixture policy.
        svc.repositories.sources.register(svc.policies.grading)
    observations = fleet.trial(svc, cold)
    original = load_registry(svc, fleet.AFTER).goals
    scope = svc.settings.scope_key
    head = svc.repositories.plans.head(scope, "EXECUTABLE")
    cuts = []
    for at in (fleet.MID, fleet.AFTER, fleet.REPEAT):
        svc = replace(svc, clock=FixedClock(at))
        start = perf_counter_ns()
        rows, orphan = evaluate_cut(svc, at)
        elapsed = (perf_counter_ns() - start) // 1_000_000
        assert orphan == 0
        if at == fleet.MID:
            assert not rows
        else:
            (row,) = rows
            e = row.evaluation
            assert e.team == fleet.TEAM and e.shift_id == fleet.SHIFT and e.revision == 1
            assert row.appended == (at == fleet.AFTER)
            assert e.status == "demonstration" and str(e.score) == "100.0"
            assert e.components.B0 == e.components.Cp == 1248
        cuts.append(
            {
                "as_of": fleet.stamp(at),
                "elapsed_ms": elapsed,
                "evaluated": len(rows),
                "appended": sum(r.appended for r in rows),
            }
        )
    assert svc.repositories.plans.head(scope, "EXECUTABLE") == head
    assert load_registry(svc, fleet.REPEAT).goals == original
    jobs = tuple(history.jobs(svc, None, None))
    frozen = original[e.goal_id]
    assert len(jobs) == len(frozen.units) == 14
    assert {r.job.unit_id: r.job.priority_tier for r in jobs} == {u.id: u.tier for u in frozen.units}
    lines = {r.job.line_number for r in jobs}
    assert len(lines) == 12
    assert all(r.job.outcome == "done" for r in jobs)
    ledger = history.rebuild(svc)
    assert ledger["reviewed"] == ledger["unchanged"] == 1 and ledger["jobs_inserted"] == 0
    archive = dashboard.export(svc, 50)
    reference = json.loads(Path(__file__).with_name("dashboard-fleet.json").read_text())
    assert archive == reference
    return {
        "synthetic": True,
        "aircraft": 50,
        "jobs": 800,
        "team": e.team,
        "shift": e.shift_id,
        "lines_with_assignments": len(lines),
        "units": len(jobs),
        "verified_minutes": int(e.components.Cp),
        "status": e.status,
        "demo_score": str(e.score),
        "observations": observations["cuts"],
        "evaluation_cuts": cuts,
        "plan_id": frozen.plan_id,
        "goals_sha": content_sha256(original),
        "evaluation_id": e.evaluation_id,
        "unit_tiers_match": True,
        "unchanged_frozen_plan": True,
        "archive_sha": content_sha256(archive),
        "ledger": ledger,
        "fixture_source": "pristine copy" if existing else "fresh pipeline",
        "process_peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--copy-plan", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as work:
        result = run(Path(work), args.copy_plan)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print("Verified the fleet shift at three cuts, all 14 tier records and a matching archive.")
