"""Immutable task-defense input from the accepted publication head (R16.1)."""

import re
from base64 import b64encode
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Literal

from focus.codec import Record, canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.contracts.planning import CheckCoverage, PublishedPlan, ValidationReceipt
from focus.contracts.runs import SourceDataset, SourceRun
from focus.data.fixture_store import FixtureStore
from focus.data.incumbent_store import accepted_artifact
from focus.data.payloads import encode_payload
from focus.data.plan_store import projection_sha
from focus.ids import digest_id, require_id
from focus.runtime import Services
from focus.timebase import as_utc, from_minute


@dataclass(frozen=True, slots=True)
class IncumbentAssignment(Record):
    assignment_id: str
    line: int
    soi: str
    phase_kind: Literal["WORK", "IP_QA", "FINAL_QA", "OTHER_BUYOFF"]
    ordinal: int
    day: date
    shift: int
    start_local: str
    crew: tuple[str, ...] = field(repr=False)
    start_utc_minute: int | None = None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        require_id(self.assignment_id, "ASG")
        if (
            not self.soi.strip()
            or len(self.soi) > 40
            or not -(2**31) <= self.line < 2**31
            or not 0 <= self.ordinal < 2**31
            or self.shift not in (1, 2, 3)
        ):
            raise ValueError("INVALID_INCUMBENT_ASSIGNMENT")
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", self.start_local):
            raise ValueError("INVALID_INCUMBENT_START")
        if self.start_utc_minute is not None:
            try:
                from_minute(self.start_utc_minute)
            except OverflowError as exc:
                raise ValueError("INVALID_INCUMBENT_START") from exc
        if (
            not self.crew
            or any(not member.strip() or len(member) > 64 for member in self.crew)
            or len(set(self.crew)) != len(self.crew)
        ):
            raise ValueError("INVALID_INCUMBENT_CREW")


@dataclass(frozen=True, slots=True)
class IncumbentPlan(Record):
    id: str
    scope: str
    purpose: str
    policy_id: str
    previous_cutoff: datetime
    namespace: str
    origin: str
    assignments: tuple[IncumbentAssignment, ...]
    positions: tuple[int | None, ...] = ()
    policy_sha: str | None = None

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        size = len(self.assignments)
        if len({a.assignment_id for a in self.assignments}) != size:
            raise ValueError("DUPLICATE_INCUMBENT_ASSIGNMENT")
        if (self.positions and len(self.positions) != size) or any(
            pos is not None and pos < 0 for pos in self.positions
        ):
            raise ValueError("INVALID_INCUMBENT_POSITIONS")


@dataclass(frozen=True, slots=True)
class IncumbentLookup(Record):
    plan: IncumbentPlan | None
    status: str
    detail: str
    head_id: str | None = None


def _decode(raw: bytes) -> IncumbentPlan:
    # A plan ID hashes the final bytes, so the authority for it is the publication
    # header. The id embedded by fixture builders is never used for defense.
    doc = strict_loads(raw)
    block = canonical_bytes(doc["incumbent"])
    plan = decode_canonical(block, IncumbentPlan)
    if canonical_bytes(plan) != block:
        raise ValueError("NON_CANONICAL_INCUMBENT")
    return plan


def lookup_incumbent(
    services: Services,
    scope: str,
    purpose: str,
    *,
    policy_id: str,
    cutoff: datetime,
    namespaces: Iterable[str],
    policy_sha: str | None = None,
) -> IncumbentLookup:
    """Return no assignments unless all R16.1 checks pass, in order."""
    plans = services.repositories.plans
    artifact = accepted_artifact(plans.store, scope, purpose, max_bytes=plans.limit)
    if artifact is None:
        return IncumbentLookup(None, "NO_INCUMBENT", "No accepted head for this scope and purpose.")

    def reject(status, detail):
        return IncumbentLookup(None, status, detail, artifact.plan_id)

    try:
        if artifact.raw is None:
            raise ValueError("MISSING_BYTES")
        plan = _decode(artifact.raw)
    except (TypeError, ValueError, KeyError, RecursionError):
        return reject("ARTIFACT_MISSING", "Accepted assignment artifact unavailable or invalid.")
    if (artifact.scope, artifact.purpose) != (scope, purpose) or (plan.scope, plan.purpose) != (
        scope,
        purpose,
    ):
        return reject("INCOMPATIBLE_SCOPE", "Accepted scope or purpose differs.")
    # Revision IDs may change for text-only edits. PolicySha is the semantic
    # authority, including when replaying with the snapshot's original policy.
    active_sha = services.policies.planning.semantic_sha if policy_sha is None else policy_sha
    if artifact.policy_sha != active_sha:
        return reject("INCOMPATIBLE_POLICY", "Planning policy values changed.")
    if plan.policy_sha not in (None, active_sha) or artifact.policy_id not in (None, plan.policy_id):
        return reject("ARTIFACT_MISSING", "Accepted policy metadata does not match its artifact.")
    if plan.previous_cutoff > as_utc(cutoff):
        return reject("INCOMPATIBLE_SOURCE", "Accepted cutoff is after the snapshot cutoff.")
    if (
        plan.namespace.startswith("virtual:")
        or plan.namespace not in namespaces
        or plan.origin not in ("FIXTURE", "LIVE")
        or plan.origin != services.settings.mode.upper()
    ):
        return reject("INCOMPATIBLE_SOURCE", "Person namespace or origin differs.")
    accepted = replace(plan, id=artifact.plan_id, policy_sha=active_sha)
    return IncumbentLookup(accepted, "LOADED", "Compatible accepted plan.", artifact.plan_id)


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
