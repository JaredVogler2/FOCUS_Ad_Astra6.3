"""Rebuild a prior solve, seed its accepted fixture and admit the next pre-shift cut.

Run from the application folder with an empty runtime directory. The JSON output
contains the arguments needed by a separate schedule worker using that directory.
"""

import argparse
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from focus.calendar import ShiftPolicy, build_shift
from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.contracts.planning import CandidatePlan
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.registry import REGISTRY
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_builder import Snapshot, rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.commitments import (
    IncumbentPlan,
    defended_tasks,
    incumbent_from_candidate,
    record_accepted_incumbent,
    repair_hints,
)
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.policy import load_policy_set
from focus.runtime import Services, build_services
from focus.timebase import from_minute

TARGET_DAY = date(2026, 10, 27)
BASE_ECD = "2026-10-29"
LATE_ECD = "2026-11-02"
PART_JOB = "DEMO-1301-A1"


def _inputs(source, target, cutoff, zone, late_part):
    import_module("evidence.14.fleet_costs").expand(source, target, 6)
    stamp = cutoff.isoformat().replace("+00:00", "Z")
    refresh = (cutoff - timedelta(minutes=5)).astimezone(zone).replace(tzinfo=None).isoformat()
    for path in sorted(target.glob("*.json")):
        doc = strict_loads(path.read_bytes())
        spec = REGISTRY[path.stem]
        receipt = doc["receipt"]
        rows = doc["rows"]
        receipt["captured_at_utc"] = stamp
        # Synthetic full snapshots refresh five minutes before each cut. Never
        # advance a business event's timestamp or infer attendance from a roster.
        if spec.layer == "SOURCE" and spec.row_clock_column and not spec.cutoff_column:
            for row in rows:
                row[spec.row_clock_column] = refresh
        if "covered_through_utc" in receipt:
            receipt["covered_through_utc"] = stamp
        if spec.name == "attendance_shift":
            rows.clear()
        elif spec.name == "master_task_list":
            for row in rows:
                # Keep the same work open at both cuts. A start floor on the
                # next day avoids inventing progress for already elapsed slots.
                if row["SHOP_ORDER_IDENTIFIER"] == "DEMO-1302-B1":
                    row["FIRST_AVAILABLE"] = "2026-10-30T06:00:00"
                elif row["LINE_NUMBER"] in (1303, 1306) or row["SHOP_ORDER_IDENTIFIER"].endswith(
                    "-FGI"
                ):
                    row["FIRST_AVAILABLE"] = "2026-10-28T06:00:00"
                elif row["SHOP_ORDER_IDENTIFIER"] == "DEMO-1304-PRE4":
                    row["FIRST_AVAILABLE"] = "2026-10-28T00:00:00"
        elif spec.name == "etracs_active":
            rows.append(
                dict(
                    rows[0],
                    RECORD_ID=50101,
                    LINE_NUMBER=1301,
                    USED_ON=PART_JOB,
                    ETRAC_ECD=LATE_ECD if late_part else BASE_ECD,
                )
            )
        receipt["certified_empty"] = not rows
        path.write_bytes(canonical_bytes(doc))


def _admit(cfg, policies, store, cutoff, key, *, late_part=False, change=None, prior=None):
    sources = Sources(store, clock=FixedClock(cutoff))
    with TemporaryDirectory() as tmp:
        relative = Path("fixtures/inputs") / cfg.scenario_id
        target = Path(tmp) / relative
        zone = ZoneInfo(ShiftPolicy.from_policy(policies.planning).timezone)
        _inputs(cfg.app_root / relative, target, cutoff, zone, late_part)
        if change is not None:
            change(target, prior)
        # Different shifts or changed facts must not share an idempotency key
        # merely because separate test processes used empty stores.
        files = {p.name: sha256(p.read_bytes()).hexdigest() for p in target.glob("*.json")}
        digest = content_sha256((cutoff, files, prior.id if prior else None))
        req = AcquireRequest(
            "fixture", cfg.scope_key, cutoff, f"{key}-{digest}", scenario=cfg.scenario_id
        )
        deps = Dependencies(replace(cfg, app_root=Path(tmp)), policies, sources, Snapshots(store))
        result = acquire_admit(req, deps)
    if result.outcome != "PROMOTED":
        raise ValueError((result.outcome, result.reject_code, result.reject_detail))
    cut = rebuild_from_run(
        result.run_id, sources, deps.policy, req.code_ref, settings=cfg, policy_set=policies
    )
    assert cut.id == result.snapshot_id and cut.payload.raw == deps.snapshots.get(cut.id).payload.raw
    if change is None:
        assert not cut.sections["workforce"].attendance
    assert not [
        g.code for g in cut.gaps if g.scope in ("DATASET", "RUN") and g.effect.startswith("BLOCKS_")
    ]
    return cut


@dataclass(frozen=True)
class ShiftTrial:
    services: Services
    prior: IncumbentPlan
    cut: Snapshot
    previous_cut: Snapshot
    candidate: CandidatePlan
    previous_accepted_at: datetime


def trial(root: Path, purpose="FORECAST", *, shift=2, late_part=False, age_hours=None, change=None):
    """Two genuine, separate captures. The optional change edits only new synthetic inputs."""
    if root.exists() and any(root.iterdir()):
        raise ValueError("An empty fixture directory is required")
    if purpose not in ("FORECAST", "EXECUTABLE"):
        raise ValueError("Invalid fixture purpose")
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(root.resolve()), "FOCUS_ROLE": "app"})
    policies = load_policy_set(cfg)
    shifts = ShiftPolicy.from_policy(policies.planning)
    start = build_shift(TARGET_DAY, shift, shifts, cfg.site)
    before = build_shift(
        TARGET_DAY - timedelta(days=int(shift == 1)), 3 if shift == 1 else shift - 1, shifts, cfg.site
    )
    cutoff = from_minute(start.start) - timedelta(minutes=20)
    previous = from_minute(before.start) - timedelta(minutes=20)
    if age_hours is not None:
        previous = cutoff - timedelta(hours=age_hours)
    acceptance = previous + timedelta(minutes=10)
    if not (import_module("evidence.13.crew_cut").CUT <= previous and acceptance < cutoff):
        raise ValueError(
            "Prior cut must follow the start of synthetic evidence and precede the new cut"
        )
    store = FixtureStore(root / cfg.scenario_id)
    prior_cut = _admit(cfg, policies, store, previous, "s17-prior")
    ctx = EngineContext.from_snapshot(prior_cut, purpose)
    _, candidate, validation = solve(ctx, max_moves=0, solver_enabled=False)
    assert validation.valid and not validation.required_skips and not validation.violations
    prior = incumbent_from_candidate(ctx, candidate)
    services = build_services(
        cfg, repositories=RuntimeRepositories(store), clock=FixedClock(acceptance)
    )
    assert defended_tasks(services, ctx).status == "NO_INCUMBENT"
    accepted = record_accepted_incumbent(services, prior)
    prior = replace(prior, id=accepted)
    current = _admit(
        cfg, policies, store, cutoff, "s17-current", late_part=late_part, change=change, prior=prior
    )
    assert current.sections["incumbent"][purpose] == accepted
    next_shift = replace(services, clock=FixedClock(cutoff))
    return ShiftTrial(next_shift, prior, current, prior_cut, candidate, acceptance)


def prepare(root: Path, purpose="FORECAST", *, shift=2, late_part=False, age_hours=None, change=None):
    """Same public return convention as the stage 16 demonstration."""
    run = trial(root, purpose, shift=shift, late_part=late_part, age_hours=age_hours, change=change)
    return run.services, run.prior, run.cut


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--purpose", choices=("FORECAST", "EXECUTABLE"), default="FORECAST")
    parser.add_argument("--shift", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--age-hours", type=int)
    parser.add_argument("--late-part", action="store_true")
    args = parser.parse_args()
    run = trial(
        args.root, args.purpose, shift=args.shift, late_part=args.late_part, age_hours=args.age_hours
    )
    services, prior, cut = run.services, run.prior, run.cut
    ctx = EngineContext.from_snapshot(cut, args.purpose)
    defense = defended_tasks(services, ctx)
    assert defense.status == "LOADED" and defense.plan == prior
    hints = repair_hints(ctx, defense.plan, defense.defended)
    print(
        canonical_bytes(
            {
                "synthetic": True,
                "purpose": args.purpose,
                "shift": args.shift,
                "source_run": cut.source_run_id,
                "policy": cut.policy_id,
                "snapshot_id": cut.id,
                "previous_source_run": run.previous_cut.source_run_id,
                "previous_snapshot_id": run.previous_cut.id,
                "previous_decision_digest": run.candidate.receipt["decision_digest"],
                "previous_cutoff": prior.previous_cutoff,
                "previous_accepted_at": run.previous_accepted_at,
                "accepted": prior.id,
                "cutoff": cut.cutoff,
                "assignments": len(prior.assignments),
                "defended": len(defense.defended),
                "hints": len(hints),
                "late_part": args.late_part,
                "aircraft": len(cut.census.lines),
                "jobs": len(cut.census.jobs),
            }
        ).decode()
    )


if __name__ == "__main__":
    main()
