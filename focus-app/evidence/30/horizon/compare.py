"""Isolated synthetic research. Compare a hard stop on new phase starts with a complete plan."""

import gc
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch
from zoneinfo import ZoneInfo

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fullscale_fixture import build_fleet
from focus.engine.max.optimizer import greedy, sweep_trial
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import fleet_counts, peak_rss_mb, provenance
from focus.timebase import start_of_local_day, to_minute
from focus.validation.plan import REQUIRED_CHECKS
from tests.unit.test_decoder import _admit

from ..dated.reduced import SPEC

REFERENCE = Path(__file__).resolve().parents[1] / "dated/reduced.json"


def require(ok):
    if not ok:
        raise ValueError("HORIZON_TRIAL_MISMATCH")


def boundary(snapshot, days):
    if type(days) is not int or days < 1:
        raise ValueError("INVALID_WINDOW")
    zone = ZoneInfo(snapshot.sections["calendars"].timezone)
    first = snapshot.cutoff.astimezone(zone).date()
    return to_minute(start_of_local_day(first + timedelta(days=days), zone))


class WindowSlots(greedy.SlotSearch):
    """First-cut test only. Leave RELEASE milestones and the full valuation calendar intact."""

    def find(self, p, bounds, assignment_id, *, before=None):
        end = self.ctx.end_minute
        if end is None:
            return super().find(p, bounds, assignment_id, before=before)
        if bounds.start >= end:
            return None, "BEYOND_WINDOW"
        limit = min(before, end) if before is not None else end
        booking, reason = super().find(p, bounds, assignment_id, before=limit)
        # Lack of an in-window slot proves nothing about later capacity.
        return (booking, reason) if booking else (None, "WINDOW_LIMIT: " + reason)


def starts(run, limit=None):
    """Compare whole phases, including a break or shift crossing a window boundary."""
    return {
        key: (p.start, p.end, p.segments, p.crew, p.shift_id, p.pool_id)
        for key, p in run.best.decode.placements.items()
        if p.kind != "RELEASE" and (limit is None or p.start < limit)
    }


def differences(reference, observed, end):
    earlier = {key for key, value in reference.items() if value[0] < end}
    current = {key for key, value in observed.items() if value[0] < end}
    shared = earlier & current
    return {
        "control": len(earlier),
        "trial": len(current),
        "missing": len(earlier - current),
        "added": len(current - earlier),
        "changed": sum(reference[k] != observed[k] for k in shared),
        "crew_changed": sum(reference[k][3] != observed[k][3] for k in shared),
        "time_changed": sum(reference[k][:3] != observed[k][:3] for k in shared),
    }


def measure(snapshot, purpose, days, kernel):
    require(snapshot.namespace == "FIXTURE" and not snapshot.sections["incumbent"].get(purpose))
    end = boundary(snapshot, days) if days else None
    gc.collect()
    wall, cpu = perf_counter_ns(), process_time_ns()
    ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
    ctx.end_minute = end
    with patch.object(greedy, "SlotSearch", WindowSlots), sweep_trial.enabled(kernel) as trial:
        run, plan, proof = solve(ctx, solver_enabled=False, max_moves=0, max_repairs=0, seed=SPEC.seed)
    cpu_ns = process_time_ns() - cpu
    elapsed = perf_counter_ns() - wall
    require(
        proof.kind == "FINAL"
        and proof.valid
        and not proof.violations
        and not proof.required_skips
        and proof.candidate_id == plan.id
        and proof.plan_sha == plan.sha
        and proof.snapshot_sha == snapshot.content_sha
        and run.validated == 2
        and not run.validator_rejections
        and plan.snapshot_id == snapshot.id
        and proof.check_counts["V2"] == len(snapshot.sections["graph"].edges)
        and len(plan.dispositions) == len(ctx.jobs) == proof.check_counts["E_INVENTORY"]
        and {row["job"] for row in plan.dispositions} == ctx.jobs.keys()
        and all(proof.coverage[k].status in ("CHECKED", "VACUOUS") for k in REQUIRED_CHECKS)
    )
    slots = starts(run)
    require(end is None or all(row[0] < end for row in slots.values()))
    require(all(a.phase.id in slots for a in plan.assignments))
    roster = {p.key for p in snapshot.sections["workforce"].people.values()}
    people = {member.person for a in plan.assignments for member in a.crew}
    require(people <= roster)
    if purpose == "FORECAST" and not days:
        require(not run.best.summary.unknown_lines and not run.best.decode.deferred)
    completed = {r["job"] for r in plan.dispositions if r["release_minute"] is not None}
    began = {a.phase.job.id for a in plan.assignments}
    costs = run.best.summary
    return {
        "days": days,
        "exclusive_end_minute": end,
        "cpu_ns": cpu_ns,
        "wall_ns": elapsed,
        "named": len(people),
        "phases_started": len(slots),
        "segments": len(plan.assignments),
        "started_jobs": len(began),
        "unfinished_started_jobs": len(began - completed),
        "crossing_phases": sum(x[1] > end for x in slots.values()) if end else 0,
        "dispositions": dict(Counter(r["disposition"] for r in plan.dispositions)),
        "deferred_phases": plan.receipt["deferred_by_reason"],
        "unpriced_finishes": sorted(costs.unknown_lines),
        "priced_subtotal_cents": costs.controllable_known_cents + costs.unavoidable_known_cents,
        "checks": proof.check_counts,
        "validation_id": proof.id,
        "violations": len(proof.violations),
        "required_skips": len(proof.required_skips),
        "decision_digest": plan.receipt["decision_digest"],
        "calls": dict(trial.calls),
        "assignment_sha": content_sha256(slots),
    }, slots


def main():
    data = provenance()
    kernel = _trial_kernel()
    control = strict_loads(REFERENCE.read_bytes())
    fleet = build_fleet(SPEC)
    start = perf_counter_ns()
    with TemporaryDirectory() as tmp:
        snapshot = _admit(Path(tmp), fleet).snapshot
    admission = perf_counter_ns() - start
    require(fleet_counts(snapshot) == control["fleet"])
    output = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        results = []
        hashes = {}
        base = None
        for days in (None, 14, 21, 21, 14, None):
            row, slots = measure(snapshot, purpose, days, kernel)
            signature = row["decision_digest"], row["assignment_sha"]
            require(hashes.setdefault(days, signature) == signature)
            if days is None:
                require(row["decision_digest"] == control[purpose.lower()]["decision_digest"])
                base = slots
            row["first_three_dates"] = differences(base, slots, boundary(snapshot, 3))
            row["first_shift"] = differences(
                base,
                slots,
                min(
                    s.end
                    for s in snapshot.sections["calendars"].shifts
                    if s.start >= to_minute(snapshot.cutoff)
                ),
            )
            if days:
                row["window"] = differences(base, slots, boundary(snapshot, days))
            results.append(row)
            print(
                purpose,
                days,
                "jobs",
                row["started_jobs"],
                row["first_three_dates"],
                file=sys.stderr,
                flush=True,
            )
        output[purpose] = results
    return {
        **data,
        "synthetic": True,
        "published": False,
        "spec": SPEC,
        "cut": snapshot.cutoff,
        "snapshot": snapshot.id,
        "fleet": fleet_counts(snapshot),
        "policy": snapshot.policy_id,
        "max_moves": 0,
        "max_repairs": 0,
        "solver": False,
        "admit_replay_ns": admission,
        "purpose": output,
        "process_peak_mib": peak_rss_mb(),
    }


if __name__ == "__main__":
    sys.stdout.buffer.write(canonical_bytes(main()) + b"\n")
