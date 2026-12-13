"""A candidate can be shared only within a single private receipt check."""

from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
from datetime import UTC, date, datetime
from fractions import Fraction
from types import MappingProxyType, SimpleNamespace

import pytest

from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.publication import serializer, service
from focus.validation import publication
from tests.integration.test_plan_wire import dense
from tests.integration.test_publication_serializer import demo

__all__ = ["demo"]


@pytest.fixture(scope="module", params=["EXECUTABLE", "FORECAST"])
def group(demo, request):
    snapshot, stage_snapshot, results = demo
    source, raw, expected = results[request.param]
    # Exercise both codecs, including decodes of opaque nested fields.
    _immutable(serializer.read_document(raw)["plan"])
    plan, _ = dense(source)
    raw, expected = serializer.prepare_plan(plan, snapshot)
    stage = SimpleNamespace(id=digest_id("STG", expected.content_sha))
    final = publication.validate_final_artifact(
        raw, expected=expected, snapshot=snapshot, policy=snapshot.policy
    )
    detached = publication.validate_artifact(
        raw, kind="DETACHED", expected=expected, snapshot=snapshot, policy=snapshot.policy
    )
    readback = publication.validate_artifact(
        raw,
        kind="READBACK",
        expected=replace(expected, stage_id=stage.id),
        snapshot=stage_snapshot,
        policy=stage_snapshot.policy,
    )
    proofs = (final, detached, readback)
    assert all(p.valid and not p.violations and not p.required_skips for p in proofs)
    return raw, expected, stage, proofs


def _immutable(value):
    if type(value) in (str, bool, int, date, type(None), Fraction):
        return
    if type(value) is datetime:
        assert value.tzinfo is UTC
    elif type(value) is MappingProxyType:
        for key, item in value.items():
            assert type(key) is str
            _immutable(item)
    elif type(value) in (tuple, frozenset):
        for item in value:
            _immutable(item)
    else:
        assert is_dataclass(value) and type(value).__dataclass_params__.frozen
        assert not hasattr(value, "__dict__")
        for field in fields(value):
            _immutable(getattr(value, field.name))


def _reader(expected, proofs, seen):
    by_id = {p.id: p for p in proofs}

    def validation(scope, identity):
        assert scope == expected.scope
        seen.append(identity)
        return by_id[identity]

    return SimpleNamespace(validation=validation)


def test_fresh_digest_for_each_decoded_group_and_every_public_call(group, monkeypatch):
    raw, expected, stage, proofs = group
    seen = []
    plans = _reader(expected, proofs, seen)
    hashes = publication._hashes
    hashed = []

    def measured(candidate):
        hashed.append(candidate)
        return hashes(candidate)

    monkeypatch.setattr(publication, "_hashes", measured)
    for choice, count in ((None, 2), (stage, 3), (stage, 3)):
        plan = serializer.read_document(raw)["plan"]
        _immutable(plan)
        with pytest.raises(TypeError):
            plan.receipt["planning"]["mode"] = "tamper"
        with pytest.raises(FrozenInstanceError):
            plan.assignments[0].crew[0].person.native_id = "tamper"
        prior = len(hashed)
        seen.clear()
        service._require_receipts(plans, plan, expected, stage=choice)
        assert seen == [p.id for p in proofs[:count]]
        assert len(hashed) == prior + 1 and hashed[-1] is plan
    assert len({id(plan) for plan in hashed}) == 3
    for proof in proofs:
        bound = replace(expected, stage_id=proof.stage_id)
        assert not publication.publication_capability(plan, proof, kind=proof.kind, expected=bound)
    assert len(hashed) == 6


@pytest.mark.parametrize("index", [0, 1, 2])
@pytest.mark.parametrize("fault", ["missing", "stale", "skip", "wrong_kind", "read_error"])
def test_fail_closed_before_fetching_the_next_receipt(group, index, fault):
    raw, expected, stage, proofs = group
    plan = serializer.read_document(raw)["plan"]
    failure = (
        "NO_VALID_FINAL_VALIDATION_FOR_THESE_BYTES",
        "NO_VALID_DETACHED_VALIDATION_FOR_THESE_BYTES",
        "NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES",
    )[index]
    seen = []
    prior = _reader(expected, proofs, seen)

    def validation(scope, identity):
        proof = prior.validation(scope, identity)
        if proof != proofs[index]:
            return proof
        if fault == "missing":
            raise SqlError("VALIDATION_NOT_FOUND")
        if fault == "read_error":
            raise SqlError("SCOPED_RECEIPT_FAILURE")
        if fault == "wrong_kind":
            return proofs[(index + 1) % 3]
        if fault == "skip":
            coverage = dict(proof.coverage)
            coverage["V5"] = replace(coverage["V5"], status="SKIPPED", reason="test")
            return replace(proof, coverage=coverage, required_skips=1, valid=False)
        return replace(proof, content_sha="a" * 64)

    if fault == "read_error":
        failure = "SCOPED_RECEIPT_FAILURE"
    with pytest.raises(SqlError, match=f"^{failure}$"):
        service._require_receipts(SimpleNamespace(validation=validation), plan, expected, stage=stage)
    assert seen == [p.id for p in proofs[: index + 1]]


def test_stage_binding_and_candidate_are_never_cached_between_calls(group):
    raw, expected, stage, proofs = group
    plan = serializer.read_document(raw)["plan"]
    seen = []
    reader = _reader(expected, proofs, seen)
    service._require_receipts(reader, plan, expected, stage=stage)
    other = replace(proofs[2], stage_id=digest_id("STG", "another-stage"))
    seen.clear()
    altered = _reader(expected, (*proofs[:2], other), seen)
    with pytest.raises(SqlError, match="NO_CLEAN_READBACK"):
        service._require_receipts(altered, plan, expected, stage=stage)
    assert seen == [p.id for p in proofs]

    # Deliberately bypass Python's frozen setter *between* operations to test
    # that neither the public nor private API accepts a previous hash by ID.
    object.__setattr__(plan.assignments[0].crew[0], "qualification_sha", "f" * 64)
    assert publication.publication_capability(plan, proofs[0], kind="FINAL", expected=expected) == [
        "PLAN_HASH_MISMATCH"
    ]
    seen.clear()
    with pytest.raises(SqlError, match="NO_VALID_FINAL"):
        service._require_receipts(reader, plan, expected, stage=stage)
    assert seen == [proofs[0].id]
