"""Can the normal repair solver reproduce the AC forecast on the original unrestricted cut?"""

import json
from fractions import Fraction
from pathlib import Path
from time import perf_counter_ns, process_time_ns
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.engine.max.optimizer.comparator import better, improved_level
from focus.engine.max.optimizer.greedy import DefendedTask
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from focus.timebase import from_minute, to_minute
from focus.validation.plan import REQUIRED_CHECKS, validate

from ..horizon.compare import require
from ..horizon.parallel import verify
from .impact import SPEC, bookings, capture, outcomes, plan


def hints_for(candidate, day):
    """Supply only time and crew suggestions. No commitment, duty or approval is imported."""
    require(candidate.purpose == "FORECAST" and not candidate.commitment_results)
    return {
        a.phase.id: DefendedTask(
            a.phase.id,
            a.id,
            a.shift_id,
            to_minute(a.start),
            tuple(r.person.id for r in a.crew),
            (a.pool.shift_date - day).days,
        )
        for a in candidate.assignments
        if a.segment == 1
    }


def replay():
    start, cpu = perf_counter_ns(), process_time_ns()
    prior = json.loads(Path(__file__).with_name("impact.json").read_bytes())
    restricted = prior["runs"]["AC"]
    original, signature = capture("", None)
    zone = ZoneInfo(site_timezone(original.policy))
    shift2 = from_minute(prior["shift2_start"]).astimezone(zone)
    held, check = capture("AC", shift2.replace(tzinfo=None).isoformat())
    require(signature == check == prior["source"] and held.cutoff == original.cutoff)
    require(all(j.earliest is None for j in original.job_facts.values()))
    require(sum(j.earliest is not None for j in held.job_facts.values()) == 2)
    _, base, _, base_receipt = plan(original, "FORECAST")
    _, ac, donor, held_receipt = plan(held, "FORECAST")
    for receipt, expected in ((base_receipt, prior["forecast"]), (held_receipt, restricted["proof"])):
        require(all(receipt[k] == expected[k] for k in receipt if k != "solve_ns"))

    # Directly passing the AC document to the original validator must fail lineage.
    rejected = validate(
        original, original.policy, donor, purpose="FORECAST", kind="FINAL", required=REQUIRED_CHECKS
    )
    reasons = sorted({v.code for v in rejected.violations})
    require(not rejected.valid and "SNAPSHOT_MISMATCH" in reasons)
    hints = hints_for(donor, original.cutoff.astimezone(zone).date())
    before = perf_counter_ns()
    run, repaired, proof = solve(
        EngineContext.from_snapshot(original, "FORECAST"),
        repair=True,
        hints=hints,
        solver_enabled=False,
        max_moves=0,
        max_repairs=0,
        seed=SPEC.seed,
        clock=lambda: 0,
    )
    elapsed = perf_counter_ns() - before
    facts = verify(original, "FORECAST", run, repaired, proof)
    # Recompute using a fresh validation input built from the original snapshot.
    require(
        proof
        == validate(
            original,
            original.policy,
            repaired,
            purpose="FORECAST",
            kind="FINAL",
            required=REQUIRED_CHECKS,
        )
    )
    require(repaired.mode == "REPAIR" and donor.snapshot_id != repaired.snapshot_id == original.id)
    require(not repaired.commitment_results and not repaired.global_optimality_proven)
    require(
        facts["decision_digest"] == held_receipt["decision_digest"]
        and bookings(donor) == bookings(repaired)
    )
    planning = dict(repaired.receipt["planning"])
    require(planning["hints"] == planning["kept"] == len(hints))
    require(planning["rehomed"] == planning["deferred"] == planning["deferred_phases"] == 0)
    require(outcomes(ac) == outcomes(run.best))
    require(
        ac.key == run.best.key and better(run.best.key, base.key) and not better(base.key, run.best.key)
    )
    level = improved_level(run.best.key, base.key)
    require(level == "controllable_known_cents")
    delta = run.best.summary.controllable_known_cents - base.summary.controllable_known_cents
    require(delta == Fraction(restricted["net_cents"]) < 0)
    return {
        "synthetic": True,
        "economic_grade": "WITHHELD",
        "purpose": "FORECAST",
        "source": signature,
        "policy": original.policy.semantic_sha,
        "unrestricted": base_receipt,
        "restricted": held_receipt,
        "wrong_snapshot_rejected": reasons,
        "replay": {
            **facts,
            "checks": dict(facts["checks"]),
            "known_cents": str(facts["known_cents"]),
            "snapshot": repaired.snapshot_id,
            "planning": planning,
            "validation_id": proof.id,
            "kind": proof.kind,
            "validator": proof.validator_version,
            "coverage": {k: r.status for k, r in proof.coverage.items()},
            "solve_ns": elapsed,
        },
        "level": level,
        "net_cents": str(delta),
        "runtime": {
            "wall_ns": perf_counter_ns() - start,
            "cpu_ns": process_time_ns() - cpu,
            "peak_mib": peak_rss_mb(),
            **provenance(),
        },
    }


if __name__ == "__main__":
    print(json.dumps(replay(), sort_keys=True, indent=2))
