"""Immutable task-defense input from the accepted publication head (R16.1)."""

from base64 import b64encode
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from hashlib import sha256

from focus.codec import content_sha256
from focus.contracts.planning import CheckCoverage, PublishedPlan, ValidationReceipt
from focus.contracts.runs import SourceDataset, SourceRun
from focus.data.fixture_store import FixtureStore
from focus.data.incumbent_lookup import (
    IncumbentAssignment,
    IncumbentLookup,
    IncumbentPlan,
    _decode,
    lookup_incumbent,
)
from focus.data.payloads import encode_payload
from focus.data.plan_store import projection_sha
from focus.ids import digest_id
from focus.runtime import Services

__all__ = [
    "IncumbentAssignment",
    "IncumbentLookup",
    "IncumbentPlan",
    "lookup_incumbent",
    "record_accepted_incumbent",
]


def _fixture_snapshot(services: Services, plan: IncumbentPlan, key: str, aircraft: int) -> str:
    """Isolated synthetic lineage for fixture seeding. Do not advance the source head."""
    repos = services.repositories
    sources = repos.sources
    policy = services.policies.planning
    sources.register(policy)
    run = SourceRun(
        digest_id("RUN", (plan.scope, key)),
        plan.scope,
        key,
        "FIXTURE",
        "CAPTURING",
        plan.previous_cutoff,
        services.clock.now(),
        None,
        (),
        None,
    )
    opened = sources.begin(
        run, policy_id=policy.policy_id, code_ref="fixture-incumbent", actor="fixture"
    )
    if opened.status == "CAPTURING":
        dataset = SourceDataset(
            digest_id("DS", (run.id, "cs_windows")),
            run.id,
            "cs_windows",
            "FIXTURE.INCUMBENT_CS_WINDOWS",
            True,
            "CERTIFIED_EMPTY",
            0,
            content_sha256("fixture-incumbent"),
            content_sha256("cs_windows"),
            sha256(b"").hexdigest(),
            plan.previous_cutoff,
            "UTC",
            None,
        )
        sources.put_dataset(dataset, None, receipt=b'{"certified":true,"fixture":true}')
        sources.complete(run.id, b'{"fixture_incumbent":true}', Decimal(0))
    jobs = sorted({(a.line, a.soi) for a in plan.assignments})
    return repos.plans.put_snapshot(
        plan.scope,
        encode_payload({"run": run.id, "policy": policy.policy_id, "jobs": jobs}),
        {
            "SourceRunId": run.id,
            "PolicyId": policy.policy_id,
            "Namespace": "FIXTURE",
            "CensusAircraft": aircraft,
            "CensusJobs": len(jobs),
            "AdmittedJobs": len(jobs),
            "BlockedJobs": 0,
            "QuarantinedJobs": 0,
            "ExcludedJobs": 0,
        },
    )


def record_accepted_incumbent(
    services: Services, plan: IncumbentPlan, *, origin: str = "FIXTURE"
) -> str:
    """Seed a prior accepted fixture via the publication repository, never live.

    Synthetic receipts attest only to the incumbent artifact round trip. No crew
    feasibility, frozen goals, display rows or production signatures are claimed.
    """
    if services.settings.mode != "fixture" or plan.origin != "FIXTURE" or origin != "FIXTURE":
        raise ValueError("FIXTURE_ONLY")
    plans = services.repositories.plans
    if not isinstance(plans.store, FixtureStore):
        raise TypeError("FIXTURE_ONLY")
    policy = services.policies.planning
    if plan.policy_id != policy.policy_id or plan.policy_sha not in (None, policy.semantic_sha):
        raise ValueError("FIXTURE_POLICY_MISMATCH")
    if plan.purpose not in ("EXECUTABLE", "FORECAST"):
        raise ValueError("FIXTURE_PURPOSE_INVALID")
    plan = replace(plan, policy_sha=policy.semantic_sha)
    scope, purpose, now = plan.scope, plan.purpose, services.clock.now()
    prior = plans.head(scope, purpose)
    key = "incumbent-" + content_sha256(plan)
    aircraft = len({a.line for a in plan.assignments})
    snapshot_id = _fixture_snapshot(services, plan, key, aircraft)
    fields = {
        "SnapshotId": snapshot_id,
        "PolicyId": policy.policy_id,
        "Purpose": purpose,
        "Mode": "FULL_SOLVE",
        "AlgorithmVersion": "fixture-incumbent",
        "StopReason": "MOVE_LIMIT",
        "SolverStatus": "DISABLED",
        "GlobalOptimalityProven": False,
        "Seed": 0,
        "BudgetSeconds": 1,
        "ElapsedMs": 0,
        "AircraftTotal": aircraft,
        "CostKnownAircraft": 0,
        "CostUnknownAircraft": aircraft,
        "NvaMinutes": 0,
        "OvertimeMinutes": 0,
        "CrewChanges": 0,
        "UnplacedForCapacity": 0,
        "DefendedCommitments": 0,
        "ExactCommitments": 0,
        "CostSteering": "none",
    }
    payload = encode_payload({"snapshot": snapshot_id, "incumbent": plan})
    candidate = plans.put_candidate(scope, payload, fields)

    def check(kind: str, raw: bytes, stage_id: str | None = None) -> str:
        if raw != payload.raw or _decode(raw) != plan:
            raise ValueError("INCUMBENT_ROUNDTRIP_FAILED")
        receipt = ValidationReceipt(
            digest_id("VAL", (candidate, kind, stage_id)),
            candidate,
            stage_id,
            kind,
            snapshot_id[4:],
            policy.semantic_sha,
            candidate[4:],
            payload.content_sha,
            "fixture-incumbent",
            {"INCUMBENT_ARTIFACT": 1},
            {"INCUMBENT_ARTIFACT": CheckCoverage(1, "CHECKED", True, "")},
            (),
            0,
            True,
        )
        plans.record_validation(scope, receipt, now)
        return receipt.id

    check("FINAL", payload.raw)
    check("DETACHED", plans.read_candidate(scope, candidate))
    stage = plans.stage(scope, candidate, purpose, policy.semantic_sha, key, payload.raw, now)
    readback = check("READBACK", plans.read_stage(scope, stage), stage)
    key_id = "TEST-incumbent"
    plan_id = digest_id("PLN", (stage, payload.content_sha, key_id))
    # Preserve the immutable acceptance time on retries after accept or finalize.
    existing = plans.store.get("publication:" + scope).get("plans", {}).get(plan_id)
    accepted_at = datetime.fromisoformat(existing["accepted_at"]) if existing else now
    fixture_marker = b"fixture-incumbent"
    published = PublishedPlan(
        plan_id,
        stage,
        candidate,
        readback,
        scope,
        purpose,
        payload.content_sha,
        key_id,
        b64encode(fixture_marker).decode(),
        projection_sha(plan_id, {}),
        "fixture",
        accepted_at,
    )
    plans.accept(published)
    plans.write_read_model(scope, plan_id, {}, key_id, fixture_marker, now)
    plans.finalize(scope, plan_id, prior.version if prior else 0, now)
    return plan_id
