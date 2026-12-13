"""Publication documents must survive role changes without trusting their own declarations."""

from dataclasses import replace
from fractions import Fraction
from hashlib import sha256

import pytest

from focus import plan_wire
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.data.staging_snapshot import load_staging_snapshot
from focus.engine.schedule_cli import _launch
from focus.ids import digest_id
from focus.publication.serializer import (
    bindings_from_document,
    canonical_plan_bytes,
    decode_plan,
    obligation_dates,
    prepare_plan,
    read_document,
)
from focus.publication.service import Publisher, prepare_publication
from focus.runtime import build_services
from focus.validation.bindings import artifact_bytes, wire_sha
from focus.validation.decode import CandidateDecodeError, decode_candidate
from focus.validation.plan import ARTIFACT_CHECKS
from focus.validation.publication import (
    publication_capability,
    validate_artifact,
    validate_final_artifact,
)
from focus.valuation.priority import unit_tiers
from tests.integration.test_economics_admission import _capture
from tests.integration.test_publication_service import role, schedule
from tests.integration.test_validation_artifact import _A48
from tests.integration.validator_cases import change, prepare


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    store = FixtureStore(tmp_path_factory.mktemp("publication-serializer"))
    snap, _, _ = _capture(store)
    repos = RuntimeRepositories(store)
    app = build_services(replace(load_settings({}), role="app"), repositories=repos)
    stager = build_services(replace(load_settings({}), role="stager"), repositories=repos)
    staging = load_staging_snapshot(stager, snap.id)
    results = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        result = _launch(
            app,
            {
                "source_run": snap.source_run_id,
                "purpose": purpose,
                "budget_seconds": 30,
                "max_moves": 0,
                "solver_enabled": False,
            },
        )
        assert result["status"] == "ok"
        plan = decode_candidate(repos.plans.read_candidate(snap.scope, result["candidate_id"]))
        results[purpose] = plan, *prepare_plan(plan, snap)
    return snap, staging, results


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_typed_roundtrip_from_worker_to_readback(demo, purpose):
    snap, staging, results = demo
    plan, raw, expected = results[purpose]
    assert raw == canonical_plan_bytes(plan, unit_tiers(plan, snap), snapshot=snap)
    doc = read_document(raw)
    assert canonical_bytes(doc) == raw
    assert bindings_from_document(doc, sha256(raw).hexdigest()) == expected
    assert decode_plan(raw, snap, expected=expected) == decode_plan(raw, staging) == plan
    assert expected.worker_run_id == plan.receipt["worker_run_id"]
    assert doc["prior_plan_id"] is None
    assert doc["incumbent"].id == ""
    assert tuple(a.assignment_id for a in doc["incumbent"].assignments) == tuple(
        a.id for a in plan.assignments
    )
    labels = doc["labels"]
    assert labels["cutoff"] == snap.cutoff
    assert labels["jobs"].keys() == snap.census.by_id.keys()
    assert labels["phases"].keys() == {a.phase.id for a in plan.assignments}
    assert all(
        isinstance(row["standard_person_minutes"], Fraction) for row in labels["phases"].values()
    )
    assert labels["economics"] == [
        snap.sections["economics"][line] for line in sorted(snap.sections["economics"])
    ]
    if purpose == "EXECUTABLE":
        assert doc["obligation_dates"] == [day.isoformat() for day in obligation_dates(snap)]
        assert doc["goal_drafts"] and expected.goal_hashes
        assert doc["grading_policy_sha"] == snap.grading_policy.semantic_sha
    else:
        assert doc["obligation_dates"] == doc["goal_drafts"] == []
        assert doc["grading_policy_sha"] is doc["grading_policy_id"] is None
    args = {"expected": expected, "snapshot": snap, "policy": snap.policy}
    final = validate_final_artifact(raw, **args)
    detached = validate_artifact(raw, kind="DETACHED", **args)
    staged = replace(expected, stage_id=digest_id("STG", expected.content_sha))
    readback = validate_artifact(
        raw, kind="READBACK", snapshot=staging, policy=staging.policy, expected=staged
    )
    for receipt in (final, detached, readback):
        assert receipt.valid and not receipt.required_skips and not receipt.violations
        assert receipt.coverage.keys() == set(ARTIFACT_CHECKS)
        trusted = staged if receipt.kind == "READBACK" else expected
        assert not publication_capability(plan, receipt, kind=receipt.kind, expected=trusted)


def _change_wire(doc, name):
    draft = doc["goal_drafts"][0]
    unit = draft["units"][0]
    labels = doc["labels"]
    match name:
        case "tier":
            # The alternative tier is legal in isolation and the membership digest is unchanged.
            if unit["tier"] == "MUST":
                unit.update(tier="FILL", tier_reason="NO_SUCCESSOR_IN_HORIZON")
            else:
                unit.update(tier="MUST", tier_reason="COMMITMENT")
        case "gate":
            unit["gate_date"] = "2042-12-31"
        case "missing":
            doc["goal_drafts"].pop()
        case "shift":
            draft["team"] += "-OTHER"
        case "job":
            next(iter(labels["jobs"].values()))["team"] = "OTHER"
        case "phase":
            next(iter(labels["phases"].values()))["basis"] = "OTHER"
        case "synthetic":
            labels["synthetic"].append(digest_id("PER", "unrelated"))
        case "cost":
            labels["economics"].pop()
        case "cutoff":
            labels["cutoff"] = "2030-01-01T00:00:00Z"
        case "worker":
            doc["worker_run_id"] = digest_id("WRK", "other")
        case "prior":
            doc["prior_plan_id"] = digest_id("PLN", "other")
        case "incumbent":
            doc["incumbent"]["positions"][0] += 1
        case "grading":
            doc["grading_policy_id"] = digest_id("POL", "other")
        case _:
            raise AssertionError(name)


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("tier", "GOALS_MISMATCH"),
        ("gate", "GOALS_MISMATCH"),
        ("missing", "GOALS_MISMATCH"),
        ("shift", "GOALS_MISMATCH"),
        ("job", "LABELS_MISMATCH"),
        ("phase", "LABELS_MISMATCH"),
        ("synthetic", "LABELS_MISMATCH"),
        ("cost", "LABELS_MISMATCH"),
        ("cutoff", "LABELS_MISMATCH"),
        ("worker", "WORKER_RECEIPT_MISMATCH"),
        ("prior", "INCUMBENT_MISMATCH"),
        ("incumbent", "INCUMBENT_MISMATCH"),
        ("grading", "GRADING_POLICY_MISMATCH"),
    ],
)
def test_resealed_claims_checked_against_source_at_both_boundaries(demo, name, code):
    snap, staging, results = demo
    _, raw, expected = results["EXECUTABLE"]
    doc = strict_loads(raw)
    _change_wire(doc, name)
    # Even a corrupted serializer that recomputes every related digest cannot
    # turn plausible but inaccurate content into a successful receipt.
    hashes = tuple(wire_sha(goal) for goal in doc["goal_drafts"])
    doc["goal_hashes"] = hashes
    damaged = canonical_bytes(doc)
    rebound = replace(
        expected,
        content_sha=sha256(damaged).hexdigest(),
        goal_hashes=hashes,
        labels_sha=wire_sha(doc["labels"]),
        incumbent_sha=wire_sha(doc["incumbent"]),
    )
    with pytest.raises(CandidateDecodeError):
        decode_plan(damaged, staging)
    for kind, source in (("DETACHED", snap), ("READBACK", staging)):
        stage = digest_id("STG", rebound.content_sha) if kind == "READBACK" else None
        receipt = validate_artifact(
            damaged,
            kind=kind,
            snapshot=source,
            policy=source.policy,
            expected=replace(rebound, stage_id=stage),
        )
        assert not receipt.valid
        assert ("E_ARTIFACT", code) in {(v.check, v.code) for v in receipt.violations}
        assert not receipt.required_skips


def test_publication_rejects_incomplete_and_legacy_validation_bytes(demo):
    snap, _, results = demo
    plan, raw, expected = results["EXECUTABLE"]
    doc = strict_loads(raw)
    missing = dict(doc)
    del missing["labels"]
    for data in (
        canonical_bytes(missing),
        canonical_bytes({**doc, "publication_version": True}),
        canonical_bytes({**doc, "unknown": 1}),
        raw + b" ",
        b'{"scope":"extra",' + raw[1:],
        artifact_bytes(snap, snap.policy, plan),
    ):
        with pytest.raises(CandidateDecodeError):
            read_document(data)
        receipt = validate_artifact(
            data,
            kind="DETACHED",
            snapshot=snap,
            policy=snap.policy,
            expected=replace(expected, content_sha=sha256(data).hexdigest()),
        )
        assert not receipt.valid


def test_publication_requires_worker_and_matching_target(demo):
    snap, _, results = demo
    plan, _, _ = results["EXECUTABLE"]
    receipt = dict(plan.receipt)
    with pytest.raises(ValueError):
        prepare_plan(change(plan, receipt={**receipt, "worker_run_id": None}), snap)
    planning = dict(receipt["planning"])
    planning["target_shift"] = {**planning["target_shift"], "number": 42}
    with pytest.raises(ValueError, match="TARGET_SHIFT_MISMATCH"):
        prepare_plan(change(plan, receipt={**receipt, "planning": planning}), snap)
    with pytest.raises(ValueError, match="PATH_NOT_PUBLISHABLE"):
        prepare_plan(change(plan, receipt={**receipt, "path": "test"}), snap)


@pytest.mark.parametrize("field", ["duty_shift", "availability", "release", "version", "target_shift"])
def test_resealed_worker_and_reference_errors(demo, field):
    snap, staging, results = demo
    plan, raw, _ = results["EXECUTABLE"]
    error = "UNKNOWN_REFERENCE"
    if field == "duty_shift":
        duty, *other = plan.duties
        altered = change(plan, duties=(replace(duty, shift_id="unknown"), *other))
    elif field in ("availability", "release"):
        assignment, *other = plan.assignments
        if field == "availability":
            seat, *crew = assignment.crew
            seat = replace(seat, availability_id=digest_id("AVL", "other"))
            assignment = replace(assignment, crew=(seat, *crew))
        else:
            assignment = replace(assignment, release_ids=(digest_id("PHS", "other"),))
        altered = change(plan, assignments=(assignment, *other))
    else:
        error = "WORKER_RECEIPT_MISMATCH"
        receipt = dict(plan.receipt)
        if field == "version":
            receipt["version"] = "unknown"
        else:
            planning = dict(receipt["planning"])
            planning["target_shift"] = {**planning["target_shift"], "number": 42}
            receipt["planning"] = planning
        altered = change(plan, receipt=receipt)
    doc = read_document(raw)
    doc["plan"] = altered
    damaged = canonical_bytes(doc)
    with pytest.raises(CandidateDecodeError, match=error):
        decode_plan(damaged, staging)
    rebound = bindings_from_document(doc, sha256(damaged).hexdigest())
    receipt = validate_artifact(
        damaged, kind="DETACHED", snapshot=snap, policy=snap.policy, expected=rebound
    )
    assert not receipt.valid and ("E_ARTIFACT", error) in {
        (v.check, v.code) for v in receipt.violations
    }
    assert not receipt.required_skips


def check_prior_tampering(app, stager, prepared, stage_id):
    """Challenge the second cut's independent receipts before its head can move.

    Use copies only. The genuine private stage and durable receipts are never
    overwritten or attached to the invalid candidate.
    """
    from focus.publication.service import _prior
    from focus.validation.stored import load_cut

    expected = prepared.expected
    snap_id = "SNP-" + expected.source_sha
    snap = load_cut(app, snap_id, expected.purpose).snapshot
    staging = load_staging_snapshot(stager, snap_id)
    back = stager.repositories.plans.read_stage(expected.scope, stage_id)
    assert back == prepared.raw
    rejected = {}
    for principal, kind, data, source in (
        (app, "DETACHED", prepared.raw, snap),
        (stager, "READBACK", back, staging),
    ):
        prior = _prior(principal, source, expected.purpose)
        doc = read_document(data)
        assert prior and prior.id == doc["prior_plan_id"]
        plan = doc["plan"]
        rows = plan.commitment_results
        assert rows
        altered = replace(rows[0], day_offset=rows[0].day_offset + 1)
        misreported = replace(rows[0], outcome="CREW_CHANGED" if rows[0].outcome == "KEPT" else "KEPT")
        for name, body, check, code in (
            (
                "foreign_prior",
                {**doc, "prior_plan_id": digest_id("PLN", "foreign")},
                "E_ARTIFACT",
                "INCUMBENT_MISMATCH",
            ),
            (
                "missing_commitment",
                {**doc, "plan": change(plan, commitment_results=rows[1:])},
                "E_COMMITMENT",
                "COMMITMENT_RESULT_MISSING",
            ),
            (
                "offset",
                {**doc, "plan": change(plan, commitment_results=(altered, *rows[1:]))},
                "E_COMMITMENT",
                "COMMITMENT_OFFSET_MISMATCH",
            ),
            (
                "misreported_commitment",
                {**doc, "plan": change(plan, commitment_results=(misreported, *rows[1:]))},
                "E_COMMITMENT",
                "COMMITMENT_MISREPORTED",
            ),
        ):
            damaged = b"".join(plan_wire.publication_chunks(body, 512 << 20))
            bound = bindings_from_document(
                body, sha256(damaged).hexdigest(), stage_id if kind == "READBACK" else None
            )
            receipt = validate_artifact(
                damaged,
                kind=kind,
                snapshot=source,
                policy=source.policy,
                incumbent=prior,
                expected=bound,
            )
            assert not receipt.valid and not receipt.required_skips
            assert receipt.coverage["E_COMMITMENT"].status == "CHECKED"
            assert (check, code) in {(v.check, v.code) for v in receipt.violations}
            rejected[kind, name] = code
        assert _prior(principal, source, expected.purpose).id == prior.id
    return rejected


@pytest.fixture(scope="module")
def a48(tmp_path_factory):
    app, snap = prepare(tmp_path_factory.mktemp("a48"))
    args = schedule(app, snap)
    ready = prepare_publication(app, *args[:2])
    stager = role(app, "stager")
    return snap, stager, role(app, "signer"), ready, load_staging_snapshot(stager, snap.id)


@pytest.mark.parametrize("name,mutate,code", _A48, ids=[r[0] for r in _A48])
def test_a48_serialization_and_readback_tampering_rejected(
    a48, name, mutate, code, monkeypatch, capsys
):
    snap, stager, signer, ready, staging = a48
    plans = stager.repositories.plans
    expected = ready.expected
    args = expected.candidate_id, expected.purpose, "a48-" + name
    signed = Publisher(signer, accepted_by="fixture-acceptor")

    def no_sign(*args):
        pytest.fail("A corrupt plan reached signing")

    monkeypatch.setattr("focus.publication.signing.sign", no_sign)

    def damage(raw, kind, source, bound):
        body = strict_loads(raw)
        mutate(body)
        changed = canonical_bytes(body)
        verdict = validate_artifact(
            changed, kind=kind, expected=bound, snapshot=source, policy=source.policy
        )
        assert not verdict.valid and not verdict.required_skips
        assert verdict.coverage.keys() == set(ARTIFACT_CHECKS)
        assert {("E_ARTIFACT", code), ("E_ARTIFACT", "ARTIFACT_HASH_MISMATCH")} <= {
            (v.check, v.code) for v in verdict.violations
        }
        return changed

    bad = damage(ready.raw, "DETACHED", snap, expected)
    corrupted = Publisher(stager, prepared=replace(ready, raw=bad))
    with pytest.raises(SqlError, match="STAGE_PAYLOAD_SHA_MISMATCH"):
        corrupted.publish(*args, until="readback")
    with pytest.raises(SqlError, match="STAGE_NOT_FOUND"):
        signed.publish(*args, until="accepted")

    read_stage = type(plans).read_stage
    observed = []

    def damaged_readback(repo, scope, stage_id):
        raw = read_stage(repo, scope, stage_id)
        assert raw == ready.raw
        observed.append(stage_id)
        return damage(raw, "READBACK", staging, replace(expected, stage_id=stage_id))

    monkeypatch.setattr(type(plans), "read_stage", damaged_readback)
    with pytest.raises(SqlError, match="READBACK_BYTES_DIFFER"):
        Publisher(stager, prepared=ready).publish(*args, until="readback")
    assert observed == [digest_id("STG", (snap.scope, args[2]))]
    with pytest.raises(SqlError, match="NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES"):
        signed.publish(*args, until="accepted")
    assert plans.head(snap.scope, expected.purpose) is None
    with capsys.disabled():
        print("S19 A48", name, code, "DETACHED and READBACK rejected, unsigned")
