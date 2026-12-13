"""Acquire a sealed benchmark snapshot through the normal synthetic source journal."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.clock import FixedClock
from focus.config import load_settings
from focus.contracts.planning import CandidatePlan
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.projections import projection_manifest, projection_rows
from focus.data.scale_fixture import SEED, build_scale_fixture
from focus.data.snapshot_builder import Snapshot, rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.policy import load_policy_set

# A new SQL benchmark scope always starts with an unsealed cut.
ACQUISITION_STAGES = (
    "capture",
    "readback",
    "admission",
    "snapshot",
    "projection_rows",
    "complete",
    "store_snapshot",
    "verify",
)


def acquisition_progress(progress):
    """Report the active stage and only the elapsed times already measured."""
    if progress is None:
        return None
    following = dict(zip(ACQUISITION_STAGES, (*ACQUISITION_STAGES[1:], "promote"), strict=True))

    def observed(step, ms):
        progress(stage=following.get(step, "acquire_admit"), stages_ms={step: ms})

    return observed


def load_cut(
    root: Path, aircraft: int, seed: int = SEED, *, timings: dict[str, int] | None = None, progress=None
) -> Snapshot:
    """Make the cut with a fixed synthetic clock. Rebuild it after removing the source directory."""
    started = perf_counter_ns()
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    fixture = build_scale_fixture(aircraft, seed)
    store = FixtureStore(root)
    sources = Sources(store, clock=FixedClock(fixture.cutoff))
    snapshots = Snapshots(store)
    request = AcquireRequest(
        "fixture",
        cfg.scope_key,
        fixture.cutoff,
        f"template-v1-{aircraft}-{seed}",
        scenario=f"scale_{aircraft}",
    )
    with TemporaryDirectory() as tmp:
        fixture.write(Path(tmp) / "fixtures" / "inputs" / request.scenario)
        del fixture
        deps = Dependencies(
            replace(cfg, app_root=Path(tmp)),
            policies,
            sources,
            snapshots,
            timing_callback=acquisition_progress(progress),
        )
        pull = perf_counter_ns()
        if progress:
            progress(stage="capture", stages_ms={"fixture_setup": (pull - started) // 1_000_000})
        result = acquire_admit(request, deps)
        replay = perf_counter_ns()
    if result.outcome not in ("PROMOTED", "ALREADY_ADMITTED"):
        raise ValueError(
            "TEMPLATE_ACQUISITION_FAILED", result.outcome, result.reject_code, result.reject_detail
        )
    if progress:
        progress(stage="replay", stages_ms={"acquire_admit": (replay - pull) // 1_000_000})
    snapshot = rebuild_from_run(
        result.run_id, sources, deps.policy, request.code_ref, settings=cfg, policy_set=policies
    )
    original = snapshots.get(snapshot.id)
    if (
        original is None
        or snapshot.id != result.snapshot_id
        or snapshot.payload.raw != original.payload.raw
    ):
        raise ValueError("TEMPLATE_REPLAY_MISMATCH")
    # Snapshots.get already binds the stored projection SHA to the sealed
    # source manifest. Recompute it from the replay and recheck stored rows.
    original_projection = original.projection_manifest_sha
    del original
    manifest = projection_manifest(projection_rows(snapshot))
    if manifest.sha256 != original_projection:
        raise ValueError("TEMPLATE_MANIFEST_MISMATCH")
    snapshots.verify(snapshot.id, manifest)
    if len(snapshot.census.lines) != aircraft or len(snapshot.census.jobs) != 14 * aircraft:
        raise ValueError("TEMPLATE_CENSUS_MISMATCH")
    if any(e.status != "KNOWN" for e in snapshot.sections["economics"].values()):
        raise ValueError("TEMPLATE_RATE_UNAVAILABLE")
    if snapshot.sections["workforce"].attendance:
        raise ValueError("TEMPLATE_POST_CUT_ATTENDANCE")
    for reason in ("STATUS_ON_HOLD", "STANDARD_MISSING"):
        if snapshot.gaps_summary.get(reason) != 14:
            raise ValueError("TEMPLATE_EXPECTED_BLOCKER_MISSING", reason)
    if (
        snapshot.counts["QuarantinedJobs"]
        or snapshot.counts["ExcludedJobs"]
        or "SOURCE_ROW_INVALID" in snapshot.gaps_summary
    ):
        raise ValueError("TEMPLATE_INPUT_INVALID")
    if timings is not None:
        timings.update(result.timings_ms)
        timings["fixture_setup"] = (pull - started) // 1_000_000
        timings["acquire_admit"] = (replay - pull) // 1_000_000
        timings["rebuild_and_verify"] = (perf_counter_ns() - replay) // 1_000_000
    return snapshot


def assert_template_plan(snapshot: Snapshot, plan: CandidatePlan) -> None:
    """Additional A70 workload checks, separate from plan validation.

    Preserve the two fully blocked lines, part holds and all propagated blocks.
    A missing charge for work without an achievable delivery cannot be reported as zero.
    """
    if plan.snapshot_id != snapshot.id:
        raise ValueError("TEMPLATE_SNAPSHOT_MISMATCH")
    inventory = {row["job"]: row for row in plan.dispositions}
    if len(inventory) != len(plan.dispositions) or inventory.keys() != snapshot.census.by_id.keys():
        raise ValueError("TEMPLATE_JOB_INVENTORY_MISMATCH")
    outcomes = {row["line"]: row for row in plan.aircraft_outcomes}
    if len(outcomes) != len(plan.aircraft_outcomes) or outcomes.keys() != set(snapshot.census.lines):
        raise ValueError("TEMPLATE_AIRCRAFT_INVENTORY_MISMATCH")
    assigned = {a.phase.job.id for a in plan.assignments}
    blocked_lines = set()
    for job, entry in inventory.items():
        if snapshot.dispositions[job] != "BLOCKED":
            continue
        if (
            job in assigned
            or entry["disposition"] != "BLOCKED"
            or entry["release_minute"] is not None
            or not entry["reason"]
            or entry["reason"] not in snapshot.dispositions.reasons(job)
        ):
            raise ValueError("TEMPLATE_BLOCKER_LOST", job)
        blocked_lines.add(snapshot.census.by_id[job].key.line)
    for line in blocked_lines:
        outcome = outcomes[line]
        if outcome["completion"].state != "UNKNOWN" or outcome["cost"].penalty_cents is not None:
            raise ValueError("TEMPLATE_UNKNOWN_DELIVERY_PRICED", line)
    if not any(a.phase.kind == "FINAL_QA" for a in plan.assignments):
        raise ValueError("TEMPLATE_QA_NOT_EXERCISED")
    if len(outcomes) >= 50 and not any(d.kind == "TRAVEL" for d in plan.duties):
        raise ValueError("TEMPLATE_TRAVEL_NOT_EXERCISED")
    if any(a.pool.team == "TST" for a in plan.assignments) != (plan.purpose == "FORECAST"):
        raise ValueError("TEMPLATE_SUPPORT_MISMATCH", plan.purpose)
