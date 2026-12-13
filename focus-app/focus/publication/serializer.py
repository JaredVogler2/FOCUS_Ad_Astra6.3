"""Serialize a worker's completed plan and its checked read-model inputs.

Only the app constructs publication documents. The signer reads the exact bytes
covered by a successful READBACK receipt without opening a source snapshot.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from focus import plan_wire
from focus.calendar import site_timezone
from focus.codec import _convert, require_hashes
from focus.contracts.planning import CandidatePlan
from focus.economics.types import AircraftEconomics
from focus.ids import require_id
from focus.publication.goals import goal_drafts, tier_facts
from focus.validation.bindings import (
    ARTIFACT_TYPE,
    ArtifactBindings,
    lineage,
    projection_labels,
    wire_sha,
)
from focus.validation.decode import CandidateDecodeError
from focus.validation.publication import _MAX_BYTES, _decode, _findings
from focus.valuation.priority import unit_tiers

# Only new publications change format. Replay selects the stored version.
_GRAPH_REFERENCE_JOBS = 20_000


def obligation_dates(snapshot) -> tuple[date, ...]:
    """Use shift start dates, including overnight duty, at the site's local cutoff."""
    policy = snapshot.policy
    first = snapshot.cutoff.astimezone(ZoneInfo(site_timezone(policy))).date()
    return tuple(first + timedelta(days=i) for i in range(policy.int("goals.obligation_days")))


def _outgoing(candidate, snapshot):
    """Reuse the incumbent exporter's methods with just its read-only indexes.

    Rebuilding EngineContext here would also build calendars, eligibility,
    search costs and resource ledgers a second time. The verifier separately
    reconstructs the expected outgoing assignments without importing the engine.
    """
    from focus.engine.commitments import incumbent_from_candidate

    parts = snapshot.sections
    jobs = defaultdict(list)
    for p in parts["phases"]:
        jobs[p.job].append(p)
    for phases in jobs.values():
        phases.sort(key=lambda p: p.sequence_in_job)
    context = SimpleNamespace(
        snapshot=snapshot,
        policy=snapshot.policy,
        purpose=candidate.purpose,
        phases={p.id: p for p in parts["phases"]},
        job_phases=jobs,
        pools={pool.id: pool for pool in parts["pools"].book.pool_rows},
        shifts={shift.id: shift for shift in parts["calendars"].shifts},
        shift_policy=parts["calendars"].shift_policy,
    )
    return incumbent_from_candidate(context, candidate)


def _plan_document(candidate, snapshot, tiers, incumbent):
    from focus.engine.max.optimizer.orchestrator import ALGORITHM, VERSION
    from focus.engine.max.optimizer.planning import target_shift

    receipt = candidate.receipt
    if candidate.purpose not in ("EXECUTABLE", "FORECAST"):
        raise ValueError("PURPOSE_NOT_PUBLISHABLE")
    if "path" in receipt:
        raise ValueError("PATH_NOT_PUBLISHABLE")
    if (receipt.get("algorithm"), receipt.get("version")) != (ALGORITHM, VERSION):
        raise ValueError("WORKER_RECEIPT_MISMATCH")
    if wire_sha(receipt["planning"].get("target_shift")) != wire_sha(
        target_shift(snapshot.cutoff, snapshot.policy)
    ):
        raise ValueError("TARGET_SHIFT_MISMATCH")
    if not snapshot.source_manifest_sha:
        raise ValueError("MANIFEST_MISMATCH")
    worker = require_id(receipt.get("worker_run_id"), "WRK")
    executable = candidate.purpose == "EXECUTABLE"
    grading = snapshot.grading_policy if executable else None
    prior = snapshot.sections["incumbent"][candidate.purpose]
    drafts = goal_drafts(candidate, snapshot, tiers)
    version = (
        2
        if (
            plan_wire.is_dense(candidate.receipt)
            or len(candidate.dispositions) >= _GRAPH_REFERENCE_JOBS
        )
        else 1
    )
    return {
        **lineage(snapshot, snapshot.policy, candidate.purpose, version=version),
        "publication_version": version,
        "plan": candidate,
        "worker_run_id": worker,
        "prior_plan_id": prior,
        "incumbent": _outgoing(candidate, snapshot),
        "labels": projection_labels(candidate, snapshot, incumbent),
        "grading_policy_id": grading.policy_id if executable else None,
        "grading_policy_sha": grading.semantic_sha if executable else None,
        "goal_drafts": drafts,
        "goal_hashes": tuple(wire_sha(goal) for goal in drafts),
    }


def canonical_plan_bytes(candidate, tiers, *, snapshot, incumbent=None, _prepared=None) -> bytes:
    """Stream canonical UTF-8 with the same uncompressed limit used by READBACK.

    Snapshot is explicit because the worker candidate intentionally omits the
    source labels, station gates and calendar inputs required by the signer.
    """
    doc = _prepared if _prepared is not None else _plan_document(candidate, snapshot, tiers, incumbent)
    with BytesIO() as stream:
        for part in plan_wire.publication_chunks(doc, _MAX_BYTES):
            stream.write(part)
        return stream.getvalue()


def bindings_from_document(doc, content_sha: str, stage_id: str | None = None) -> ArtifactBindings:
    """Use only with a trusted content digest and its byte-exact checked document.

    A recovered document is authoritative only after matching the stored
    payload hash and the independent app's FINAL and DETACHED receipts.
    """
    plan = doc["plan"]
    return ArtifactBindings(
        candidate_id=plan.id,
        scope=doc["scope"],
        purpose=doc["purpose"],
        source_run_id=doc["source_run_id"],
        source_sha=doc["source_sha"],
        manifest_sha=doc["manifest_sha"],
        policy_id=doc["policy_id"],
        policy_sha=doc["policy_sha"],
        timezone=doc["timezone"],
        content_sha=content_sha,
        crew_sha=wire_sha(tuple(a.crew for a in plan.assignments)),
        goal_hashes=tuple(doc["goal_hashes"]),
        incumbent_sha=wire_sha(doc["incumbent"]),
        stage_id=stage_id,
        worker_run_id=doc["worker_run_id"],
        labels_sha=wire_sha(doc["labels"]),
    )


def prepare_plan(candidate, snapshot, *, incumbent=None) -> tuple[bytes, ArtifactBindings]:
    """Pin goal membership, dependency tiers and labels before serialization."""
    tiers = unit_tiers(candidate, snapshot) if candidate.purpose == "EXECUTABLE" else {}
    doc = _plan_document(candidate, snapshot, tiers, incumbent)
    expected = bindings_from_document(doc, "0" * 64)
    raw = canonical_plan_bytes(candidate, tiers, snapshot=snapshot, incumbent=incumbent, _prepared=doc)
    return raw, replace(expected, content_sha=sha256(raw).hexdigest())


def _read_labels(doc):
    """Type the fields used for projections. No lookup or recomputation on signer."""
    data = doc["labels"]
    if type(data) is not dict or data.keys() != {
        "jobs",
        "phases",
        "prior_lines",
        "synthetic",
        "economics",
        "cutoff",
    }:
        raise ValueError("INVALID_LABELS")
    for name in ("jobs", "phases", "prior_lines"):
        if type(data[name]) is not dict:
            raise ValueError("INVALID_LABELS")
    for job, row in data["jobs"].items():
        require_id(job, "JOB")
        if (
            type(row) is not dict
            or row.keys() != {"line", "soi", "team", "station"}
            or type(row["line"]) is not int
            or type(row["soi"]) is not str
            or any(row[key] is not None and type(row[key]) is not str for key in ("team", "station"))
        ):
            raise ValueError("INVALID_JOB_LABEL")
    for ident, row in data["phases"].items():
        require_id(ident, "PHS")
        if (
            type(row) is not dict
            or row.keys() != {"basis", "standard_person_minutes", "elapsed_minutes"}
            or type(row["basis"]) is not str
            or type(row["elapsed_minutes"]) is not int
            or row["elapsed_minutes"] <= 0
        ):
            raise ValueError("INVALID_PHASE_LABEL")
        row["standard_person_minutes"] = _convert(row["standard_person_minutes"], Fraction, True)
    for job, line in data["prior_lines"].items():
        require_id(job, "JOB")
        if type(line) is not int or job in data["jobs"]:
            raise ValueError("INVALID_PRIOR_LINE")
    synthetic = data["synthetic"]
    if type(synthetic) is not list or sorted(set(synthetic)) != synthetic:
        raise ValueError("INVALID_SYNTHETIC_PEOPLE")
    for person in synthetic:
        require_id(person, "PER")
    data["economics"] = list(_convert(data["economics"], tuple[AircraftEconomics, ...], True))
    data["cutoff"] = _convert(data["cutoff"], datetime, True)


def read_document(raw: bytes) -> dict:
    """Read a publication body without implying any signature or acceptance."""
    try:
        doc, malformed = _decode(raw, None)
        plan = doc["plan"]
        if (
            malformed
            or doc["artifact_type"] != ARTIFACT_TYPE
            or doc["purpose"] not in ("EXECUTABLE", "FORECAST")
            or doc["purpose"] != plan.purpose
            or plan.purpose != plan.receipt["purpose"]
            or plan.snapshot_id != plan.receipt["snapshot_id"]
            or plan.mode != plan.receipt["mode"]
            or "path" in plan.receipt
            or doc["source_sha"] != plan.snapshot_id[4:]
            or any(
                doc[k] != plan.receipt[k]
                for k in ("source_run_id", "scope", "policy_id", "policy_sha", "worker_run_id")
            )
        ):
            raise ValueError("ARTIFACT_BINDING_MISMATCH")
        require_id(doc["worker_run_id"], "WRK")
        require_id(doc["source_run_id"], "RUN")
        require_id(doc["policy_id"], "POL")
        if doc["prior_plan_id"] is not None:
            require_id(doc["prior_plan_id"], "PLN")
        require_hashes(doc["manifest_sha"], doc["policy_sha"])
        if tuple(doc["goal_hashes"]) != tuple(wire_sha(goal) for goal in doc["goal_drafts"]):
            raise ValueError("GOAL_HASH_MISMATCH")
        if plan.purpose == "EXECUTABLE":
            require_id(doc["grading_policy_id"], "POL")
            require_hashes(doc["grading_policy_sha"])
            tier_facts(doc["goal_drafts"])
        elif (
            doc["goal_drafts"]
            or doc["grading_policy_id"] is not None
            or doc["grading_policy_sha"] is not None
            or doc["obligation_dates"] != []
        ):
            raise ValueError("GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS")
        _read_labels(doc)
        return doc
    except CandidateDecodeError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise CandidateDecodeError("ARTIFACT_UNDECODABLE") from None


def decode_plan(raw: bytes, snapshot, *, incumbent=None, expected=None) -> CandidatePlan:
    """Resolve every current reference from the original admitted snapshot.

    Use validate_artifact for the durable independent receipt before signing.
    """
    doc = read_document(raw)
    digest = sha256(raw).hexdigest()
    if expected is None:
        expected = bindings_from_document(doc, digest)
    if expected.worker_run_id is None:
        raise CandidateDecodeError("ARTIFACT_BINDING_MISMATCH")
    findings = _findings(doc, (), digest, expected, snapshot, snapshot.policy, incumbent)
    if findings:
        raise CandidateDecodeError(findings[0].code)
    if expected.candidate_id != doc["plan"].id:
        raise CandidateDecodeError("CANDIDATE_MISMATCH")
    return doc["plan"]
