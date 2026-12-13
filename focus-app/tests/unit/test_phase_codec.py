"""Phase and edge optimizations must preserve exact wire data and constructor checks."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256

import pytest

from focus import codec
from focus.contracts.runs import Edge, Phase, RoleDemand
from focus.ids import JobKey, PhaseKey, digest_id

_JOB = JobKey("DEMO", "787", 1301, 'line | 忍 "é"\n ', "", None, None, None)
_KEY = PhaseKey(_JOB, "WORK", 0)
_NEXT = PhaseKey(_JOB, "RELEASE", 0)
_RELATION = (_KEY.id, _NEXT.id, "FS", -5, "AND_RELEASE")


def _reference(payload):
    # The original exact canonical encoding, with no tuple specialization.
    return json.dumps(
        codec._plain(payload),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _work():
    return Phase(
        _KEY,
        _KEY.id,
        _JOB.id,
        _JOB.line,
        "WORK",
        0,
        0,
        33,
        66,
        33,
        (RoleDemand("PROD", "MECHANIC", 2, None),),
        "OPEN",
        None,
        None,
        False,
        None,
        None,
        None,
        None,
        "test",
    )


def _edge():
    return Edge(
        digest_id("EDG", _RELATION),
        _KEY.id,
        _NEXT.id,
        "FS",
        -5,
        True,
        "QA",
        "AND_RELEASE",
        None,
        None,
        None,
        None,
        (),
    )


@pytest.mark.parametrize(
    "payload",
    [
        (),
        (None, True, False, -5, 2**100, "a\\b", "\n", "e\u0301", "é", "\x00"),
        _KEY.identity_tuple(),
        _RELATION,
        replace(_JOB, effective_from=date(2026, 2, 1)).identity_tuple(),
        (("x", (Fraction(7, 3), Decimal("0.100"))), frozenset({"b", "a"})),
        ({"z": "last", "a": [True, None, 1]},),
        (_work(), _edge()),
    ],
)
def test_exact_identity_and_fallback_bytes(payload):
    expected = _reference(payload)
    assert codec.canonical_bytes(payload) == expected
    assert digest_id("EDG", payload) == "EDG-" + sha256(expected).hexdigest()


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (("bad", (1.2,)), "FLOAT_NOT_ALLOWED"),
        ((float("inf"),), "NONFINITE_NUMBER"),
        (("\ud800",), "INVALID_UNICODE"),
        (({1: "bad"},), "NON_STRING_KEY"),
        ((datetime(2026, 1, 1),), "NAIVE_DATETIME"),
    ],
)
def test_identity_rejects_invalid_tuple_values(value, reason):
    with pytest.raises(codec.CodecError, match=reason):
        digest_id("EDG", value)


@pytest.mark.parametrize(
    ("record", "edit", "reason"),
    [
        (_work(), {"elapsed_minutes": True}, "TYPE_MISMATCH"),
        (_work(), {"standard_person_minutes": 2.0}, "FLOAT_NOT_ALLOWED"),
        (_work(), {"line": False}, "TYPE_MISMATCH"),
        (_work(), {"status": "open"}, "TYPE_MISMATCH"),
        (_work(), {"kind": "RELEASE"}, "PHASE_IDENTITY_MISMATCH"),
        (_work(), {"role_demands": (None,)}, "TYPE_MISMATCH"),
        (_work(), {"actual_start": datetime(2026, 1, 1)}, "NAIVE_DATETIME"),
        (_work(), {"hold_after_work_minutes": False}, "TYPE_MISMATCH"),
        (_edge(), {"raw_type": 0}, "TYPE_MISMATCH"),
        (_edge(), {"hard": 1}, "TYPE_MISMATCH"),
        (_edge(), {"concurrency_mode": "UNKNOWN"}, "TYPE_MISMATCH"),
        (_edge(), {"id": "invalid"}, "INVALID_EDGE_IDENTITY"),
    ],
)
def test_validation_still_rejects_bad_values_after_warmup(record, edit, reason):
    assert codec.decode_canonical(codec.canonical_bytes(record), type(record)) == record
    with pytest.raises(ValueError, match=reason):
        replace(record, **edit)


def test_optional_datetime_still_normalized_to_utc():
    local = datetime(2026, 10, 28, 9, tzinfo=timezone(timedelta(hours=-7)))
    phase = replace(_work(), actual_start=local)
    assert phase.actual_start.tzinfo is UTC
    assert phase.actual_start == local.astimezone(UTC)
