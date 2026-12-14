"""Synthetic CS722 sensitivity. No decision, staffing reserve or invented order reaches production."""

import gc
import sys
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from focus.codec import canonical_bytes, content_sha256
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.snapshot_builder import build_snapshot
from focus.engine.max.optimizer import sweep_trial
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import fleet_counts, peak_rss_mb, provenance
from focus.timebase import to_minute
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..dated.reduced import SPEC
from .compare import boundary, differences, require, starts
from .parallel import verify

RATIOS = ((1, 1, 1, 1), (2, 2, 3, 3), (1, 1, 4, 4), (1, 1, 9, 9))
PROFILE = replace(SPEC, cs722_profile=True, rework_weights=RATIOS[2])
SCENARIOS = ("control", "damage", "kit", "duration", "combined")
KIT = "KIT-2-2-03"


def census(weights):
    """Count actual releases. Independently project cumulative future arrivals for research only."""
    spec = FleetSpec(
        cs722_profile=True, rework_weights=weights, release_lead_days=30, etrac_dates="complete"
    )
    source = build_fleet(spec)
    actual = source.inventory_summary()
    positions = spec.profile.rework_split()
    require(actual["visible_aircraft"] == 50 and actual["baseline_jobs"] == 189000)
    offsets = (0, 1, 3, 7, 14, 21, 28, 60)
    totals = {days: [0] * 4 for days in offsets}
    for line in actual["lines"]:
        for i, group in enumerate(line["stations"]):
            require(group["station"] == spec.stations[i])
            day = date.fromisoformat(group["load_date"])
            # Independent weekday count. The fixture assigns repair ordinals round-robin to 4 days.
            for cohort in range(4):
                while day.weekday() >= 5:
                    day += timedelta(days=1)
                count = (positions[i] + 3 - cohort) // 4
                for days in offsets:
                    if day <= source.cut_date + timedelta(days=days):
                        totals[days][i] += count
                day += timedelta(days=1)
    released = [sum(r["stations"][p]["rework_jobs"] for r in actual["lines"]) for p in range(4)]
    require(totals[0] == released and totals[60] == [n * spec.aircraft for n in positions])
    return {
        "weights": weights,
        "lifetime_per_aircraft": positions,
        "baseline": actual["baseline_jobs"],
        "released": actual["all_jobs"],
        "written": released,
        "unwritten": spec.aircraft * spec.rework_tasks - sum(released),
        "future_cumulative_additions": {
            str(k): [a - b for a, b in zip(v, released, strict=True)] for k, v in totals.items() if k
        },
    }


def source_case(name):
    require(name in SCENARIOS)
    source = build_fleet(PROFILE)
    orders = source.datasets["master_task_list"]["rows"]
    late = {
        (o["LINE_NUMBER"], o["SHOP_ORDER_IDENTIFIER"])
        for o in orders
        if not o["IS_REWORK"] and o["CURRENT_CONTROL_STATION"] in ("722", "9903")
    }
    changed = Counter()
    if name in ("damage", "combined"):
        # Additional written NC defects on every other existing late repair root.
        # Carry the same line, qualification, parent and buyoff evidence, with fresh identifiers.
        for line, (code, _) in source.aircraft.items():
            for i, task in source.workload.iter_released_jobs(
                line, source._release[line], repairs_only=True
            ):
                if task.position < 2 or i % 2:
                    continue
                require((line, task.parent_soi) in late)
                new = replace(task, native_id=f"EXTRA-{line}-{i}")
                for dataset in (
                    "master_task_list",
                    "flow_budget",
                    "neo_graph_rework",
                    "rework_classification",
                    "buyoff_plan",
                    "soi_cert_requirements",
                ):
                    rows = source.datasets[dataset]["rows"]
                    for row in source._job_rows(dataset, i, new, code):
                        if dataset == "master_task_list":
                            row["RECORD_KEY"] += 1_000_000_000
                        rows.append(row)
                changed["extra_nc"] += 1
    if name in ("kit", "combined"):
        for row in source.datasets["etracs_active"]["rows"]:
            if row["ITEM_NUMBER"] == KIT:
                require((row["LINE_NUMBER"], row["USED_ON"]) in late or row["USED_ON"].startswith("R-"))
                require(row["ETRAC_ECD"] == "2026-10-30")
                row["ETRAC_ECD"] = "2026-11-06"
                changed["kit_rows"] += 1
        require(changed["kit_rows"] == 4)
    if name in ("duration", "combined"):
        for row in source.datasets["flow_budget"]["rows"]:
            if (row["LINE_NUMBER"], row["JOB_NUMBER"]) in late:
                row["CRITICAL_FLOW_MINUTES"] = (6 * row["CRITICAL_FLOW_MINUTES"] + 4) // 5
                row["TOTAL_LABOR_MINUTES"] = row["CRITICAL_FLOW_MINUTES"] * row["TOTAL_MECHANICS"]
                changed["longer_baseline"] += 1
        require(changed["longer_baseline"] == len(late))
    return source, dict(changed)


def forecast(name, kernel):
    gc.collect()
    wall = perf_counter_ns()
    source, changes = source_case(name)
    with TemporaryDirectory() as tmp:
        snapshot = build_snapshot(_read_and_admit(source, Path(tmp)))
    admission = perf_counter_ns() - wall
    require(snapshot.namespace == "FIXTURE" and not snapshot.sections["incumbent"].get("FORECAST"))
    wall, cpu = perf_counter_ns(), process_time_ns()
    ctx = EngineContext.build(snapshot, snapshot.policy, "FORECAST")
    with sweep_trial.enabled(kernel) as trial:
        run, plan, proof = solve(
            ctx, solver_enabled=False, max_moves=0, max_repairs=0, seed=SPEC.seed, clock=lambda: 0
        )
    elapsed, used = perf_counter_ns() - wall, process_time_ns() - cpu
    facts = verify(snapshot, "FORECAST", run, plan, proof)
    require(trial.receipt()["used"] == "native" and not trial.receipt()["fallbacks"])
    roster = {p.key for p in snapshot.sections["workforce"].people.values()}
    require(all(m.person in roster for a in plan.assignments for m in a.crew))
    require(all(r["disposition"] == "CONDITIONAL" for r in plan.dispositions))
    outcomes = []
    for line, c in sorted(run.best.costs.items()):
        finish = run.best.completions[line].finish_minute
        require(c.status == "CONDITIONAL" and c.delay_minutes == max(0, finish - c.due_minute))
        require(c.penalty_cents == c.daily_rate_cents * c.delay_minutes / 1440)
        outcomes.append([line, c.due_minute, finish, c.daily_rate_cents, c.penalty_cents])
    require(len(outcomes) == 50 and sum(row[4] for row in outcomes) == facts["known_cents"])
    duty = Counter()
    for a in plan.assignments:
        duty[a.phase.job.id] += len(a.crew) * (to_minute(a.end) - to_minute(a.start))
    repairs = [j for j, v in ctx.jobs.items() if v.is_rework]
    limits = {
        "first_shift": min(s.end for s in ctx.shifts.values() if s.start >= ctx.cutoff_minute),
        **{str(n): boundary(snapshot, n) for n in (3, 14, 21)},
    }
    return (
        {
            "case": name,
            "snapshot": snapshot.id,
            "cut": snapshot.cutoff,
            "policy": snapshot.policy_id,
            "fleet": fleet_counts(snapshot),
            "input_changes": changes,
            "repairs": len(repairs),
            "repair_person_minutes": sum(duty[j] for j in repairs),
            "all_person_minutes": sum(duty.values()),
            "facts": facts,
            "outcomes": outcomes,
            "late_aircraft": sum(r[2] > r[1] for r in outcomes),
            "late_minutes": sum(c.delay_minutes for c in run.best.costs.values()),
            "admission_ns": admission,
            "solve_ns": elapsed,
            "cpu_ns": used,
            "engine": trial.receipt(),
            "roster_sha": content_sha256(sorted(roster, key=canonical_bytes)),
            "shortages": len(snapshot.sections["parts"].shortages),
        },
        starts(run),
        limits,
    )


def main():
    data = provenance()
    kernel = _trial_kernel()
    results = []
    for name in SCENARIOS:
        row, slots, limits = forecast(name, kernel)
        if not results:
            control = slots
        else:
            base = results[0]
            require(all(row[k] == base[k] for k in ("policy", "cut", "shortages", "roster_sha")))
            require(
                row["fleet"]["all_jobs"]
                == base["fleet"]["all_jobs"] + row["input_changes"].get("extra_nc", 0)
            )
            require(
                [x[:2] + x[3:4] for x in row["outcomes"]] == [x[:2] + x[3:4] for x in base["outcomes"]]
            )
        row["starts"] = {key: differences(control, slots, end) for key, end in limits.items()}
        results.append(row)
        print(
            name,
            row["input_changes"],
            row["late_aircraft"],
            float(Fraction(row["facts"]["known_cents"]) / 100),
            file=sys.stderr,
            flush=True,
        )
    counts = [census(weights) for weights in RATIOS]
    return {
        **data,
        "synthetic": True,
        "published": False,
        "spec": PROFILE,
        "max_moves": 0,
        "max_repairs": 0,
        "solver": False,
        "census": counts,
        "scenarios": results,
        "peak_mib": peak_rss_mb(),
    }


if __name__ == "__main__":
    sys.stdout.buffer.write(canonical_bytes(main()) + b"\n")
