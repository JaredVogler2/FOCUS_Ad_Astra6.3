"""A18. A new estimate can change only the next plan or scenario."""

from base64 import b64encode
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.contracts.planning import EarningUnit, FrozenGoal, PublishedPlan
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit, readback
from focus.data.fixture_store import FixtureStore
from focus.data.plan_store import Plans
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.data.sql import encode_payload
from focus.ids import PhaseKey, digest_id
from focus.policy import load_policy_set
from focus.timebase import Interval
from tests.sql.test_plan_store import _receipt


def _accept(plans, snapshot, estimate, policies):
    """Exercise real fixture acceptance with synthetic validation receipts and a test key."""
    scope, now = snapshot.scope, snapshot.cutoff
    fields = {
        "SnapshotId": snapshot.id,
        "PolicyId": snapshot.policy_id,
        "Purpose": "EXECUTABLE",
        "Mode": "FULL_SOLVE",
        "AlgorithmVersion": "test-duration",
        "StopReason": "MOVE_LIMIT",
        "SolverStatus": "DISABLED",
        "GlobalOptimalityProven": False,
        "Seed": 1,
        "BudgetSeconds": 60,
        "ElapsedMs": 1,
        "AircraftTotal": len(snapshot.census.lines),
        "CostKnownAircraft": 0,
        "CostUnknownAircraft": len(snapshot.census.lines),
        "NvaMinutes": 0,
        "OvertimeMinutes": 0,
        "CrewChanges": 0,
        "UnplacedForCapacity": 0,
        "DefendedCommitments": 0,
        "ExactCommitments": 0,
        "CostSteering": "none",
    }
    payload = encode_payload({"snapshot": snapshot.id, "estimate": estimate})
    candidate = plans.put_candidate(scope, payload, fields)
    for kind in ("FINAL", "DETACHED"):
        plans.record_validation(scope, _receipt(candidate, fields, payload, kind), now)
    stage = plans.stage(
        scope,
        candidate,
        fields["Purpose"],
        policies.planning.semantic_sha,
        "duration-a18",
        payload.raw,
        now,
    )
    assert plans.read_stage(scope, stage) == payload.raw
    readback_receipt = _receipt(candidate, fields, payload, "READBACK", stage)
    plans.record_validation(scope, readback_receipt, now)
    plan = PublishedPlan(
        digest_id("PLN", (stage, payload.content_sha, "TEST-duration")),
        stage,
        candidate,
        readback_receipt.id,
        scope,
        fields["Purpose"],
        payload.content_sha,
        "TEST-duration",
        b64encode(b"test").decode(),
        content_sha256({}),
        "fixture",
        now,
    )
    job = snapshot.census.by_id[estimate.job_id]
    phase = PhaseKey(job.key, "WORK", 0)
    shift = f"{snapshot.site}:{now.date()}:S1"
    goal_id = digest_id("GOAL", (plan.id, job.team, shift))
    unit = EarningUnit(
        digest_id("UNIT", (goal_id, phase.id, 1)),
        job.key,
        phase,
        1,
        Fraction(estimate.standard_person_minutes),
        None,
        None,
        None,
        None,
        "PLAN",
        "fixture",
        "v1",
    )
    goal = FrozenGoal(
        goal_id,
        plan.id,
        job.team,
        shift,
        Interval(now, now + timedelta(hours=8)),
        None,
        (unit,),
        unit.standard_person_minutes,
        content_sha256([unit.id]),
        policies.grading.policy_id,
    )
    plans.accept(plan, (goal,))
    return plan, goal


def test_statistic_toggle_creates_new_policy_and_keeps_old_goals(tmp_path):
    settings = load_settings({})
    scope = settings.scope_key
    policies = load_policy_set(settings)
    store = FixtureStore(tmp_path / "cut")
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(settings, policies, repo, Snapshots(store))
    request = AcquireRequest("fixture", scope, FIXTURE_CLOCK.now(), "duration-a18")
    cut = acquire_admit(request, deps)
    assert cut.status == "COMPLETE"
    run = repo.read_run(cut.run_id)
    captures = readback(run, repo)
    zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone}
    tz = TimezonePolicy.from_settings(zones, site_timezone(deps.policy))
    ctx = AdmissionContext(run, captures, deps.policy, policies, settings, tz, run.cutoff, run.mode)
    original = build_snapshot(admit(ctx))
    assert original.id == cut.snapshot_id
    before = original.sections["durations"]
    job = original.census.job_index[1303, "DEMO-1303-NC3"]
    assert before.estimates[job].elapsed_minutes == 52
    plans = Plans(store)
    plan, goal = _accept(plans, original, before.estimates[job], policies)
    packed = plans.read_stage(scope, plan.stage_id)
    frozen = canonical_bytes(plans.goal(scope, goal.id))
    assert packed == plans.read_candidate(scope, plan.candidate_id)
    assert frozen == canonical_bytes(goal) and goal.b0 == 104

    policy = deps.policy.with_overrides({"duration.default_statistic": "P90"})
    scenario = replace(ctx, policy=policy, policy_set=replace(policies, planning=policy))
    changed = build_snapshot(admit(scenario))
    after = changed.sections["durations"]
    assert policy.revision == deps.policy.revision + 1 and policy.policy_id != original.policy_id
    assert changed.source_run_id == original.source_run_id and changed.id != original.id
    assert after.episodes == before.episodes
    assert {stat.id for stat in before.statistics}.isdisjoint(stat.id for stat in after.statistics)
    assert after.estimates[job].statistic == "P90"
    assert after.estimates[job].precise_elapsed == Fraction("56.1")
    assert after.estimates[job].elapsed_minutes == 57
    assert after.estimates[job].standard_person_minutes == 114
    assert plans.read_stage(scope, plan.stage_id) == packed
    assert plans.read_candidate(scope, plan.candidate_id) == packed
    assert canonical_bytes(plans.goal(scope, goal.id)) == frozen
    assert plans.read_snapshot(scope, original.id) == original.payload.raw
    plans.accept(plan, (goal,))  # Replay must also agree with the persisted acceptance receipt.
