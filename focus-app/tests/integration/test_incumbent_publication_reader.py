"""Outgoing assignment rows must remain exact under schema-bound conversion."""

from dataclasses import replace
from hashlib import sha256

import pytest

from focus import plan_wire
from focus.codec import _convert, canonical_bytes, strict_loads
from focus.data.incumbent_lookup import IncumbentPlan
from focus.publication import serializer
from focus.validation import publication
from focus.validation.bindings import wire_sha
from tests.integration.test_plan_wire import dense, frame
from tests.integration.test_publication_serializer import demo
from tests.unit.test_plan_record_readers import _changes

__all__ = ["demo"]


def _generic(value):
    return _convert(value, IncumbentPlan, True)


def _outcome(read, value):
    try:
        result = read(value)
    except (ValueError, TypeError, OverflowError) as exc:
        return type(exc), str(exc)
    return result, canonical_bytes(result)


def test_bound_incumbent_reader_matches_generic_with_malformed_rows(demo):
    _, _, results = demo
    doc = strict_loads(results["EXECUTABLE"][1])
    value = doc["incumbent"]
    # Keep a valid first row to ensure a bad later row can't escape conversion.
    value["assignments"] = value["assignments"][:2]
    value["positions"] = value["positions"][:2]
    first, second = value["assignments"]

    def check(changed):
        assert _outcome(publication._read_incumbent, changed) == _outcome(_generic, changed)

    check(value)
    for change in _changes(value):
        check(change)
    for change in _changes(second):
        check(dict(value, assignments=[first, change]))
    for change in [
        {"day": second["day"].replace("-", "")},
        {"start_utc_minute": 2**90},
        {"start_local": "24:00"},
        {"crew": ["duplicate", "duplicate"]},
        {"assignment_id": first["assignment_id"]},
    ]:
        check(dict(value, assignments=[first, {**second, **change}]))
    check(dict(value, positions=[None, 1]))
    check(dict(value, positions=[0, True]))
    check(dict(value, positions=[1, 2, 3]))
    check(dict(value, assignments=[], positions=[]))
    left = publication._read_incumbent(value)
    right = publication._read_incumbent(value)
    assert left == right and left is not right and left.assignments[0] is not right.assignments[0]


@pytest.mark.parametrize("framed", [False, True])
def test_resealed_incumbent_keeps_both_malformed_and_independent_checks(demo, framed, monkeypatch):
    snapshot, _, results = demo
    plan, raw, expected = results["FORECAST"]
    if framed:
        monkeypatch.setattr(plan_wire, "_FRAME_BYTES", 4096)
        plan = dense(plan)[0]
        raw, expected = serializer.prepare_plan(plan, snapshot)
        doc = plan_wire.read_framed(raw, publication=True)
    else:
        doc = strict_loads(raw)
    doc["incumbent"]["assignments"][-1]["line"] = False
    doc["timezone"] = "invalid"
    damaged = frame(doc, plan_wire.PUBLICATION_START) if framed else canonical_bytes(doc)
    rebound = replace(
        expected,
        content_sha=sha256(damaged).hexdigest(),
        incumbent_sha=wire_sha(doc["incumbent"]),
    )

    def check():
        converted, malformed = publication._decode(damaged, rebound)
        assert malformed == ["incumbent"] and converted["plan"] == plan
        assert converted["incumbent"] == doc["incumbent"]
        proof = publication.validate_artifact(
            damaged, kind="DETACHED", expected=rebound, snapshot=snapshot, policy=snapshot.policy
        )
        assert not proof.valid and not proof.required_skips
        assert {"ARTIFACT_UNDECODABLE", "INCUMBENT_MISMATCH", "TIMEZONE_MISMATCH"} <= {
            error.code for error in proof.violations
        }
        return proof

    current = check()
    monkeypatch.setattr(publication, "_read_incumbent", _generic)
    assert check() == current
