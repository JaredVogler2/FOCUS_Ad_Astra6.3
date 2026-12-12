from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

import pytest

from focus.codec import (
    CodecError,
    Envelope,
    NaiveDatetimeError,
    Record,
    SchemaRegistry,
    canonical_bytes,
    content_sha256,
    decode_canonical,
    strict_loads,
)
from focus.units import ElapsedMinutes, effort_from_elapsed_and_crew


@dataclass(frozen=True, slots=True)
class Example(Record):
    as_of: datetime
    job: str
    revision: str | None
    rate: Decimal
    value: Fraction
    dates: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class Evidence(Record):
    records: Mapping[str, tuple[Example, ...]]
    sha: str
    signature: str


REFERENCE = Example(
    datetime(2026, 3, 8, 10, 0, 0, 1, tzinfo=UTC),
    "Vérifié #野",
    None,
    Decimal("58282.4300"),
    Fraction(5828243, 1440),
    (date(2026, 3, 8),),
)
GOLDEN = "6be7045f437e905d8274b9a56cf9b362a1d55a9b8934870bcf0e3ba0fc5794c2"


def test_canonical_bytes_are_stable():
    expected = (
        '{"as_of":"2026-03-08T10:00:00.000001Z","dates":["2026-03-08"],'
        '"job":"Vérifié #野","rate":"58282.4300","revision":null,"value":{"den":1440,"num":5828243}}'
    ).encode()
    assert canonical_bytes(REFERENCE) == expected
    assert content_sha256(REFERENCE) == GOLDEN
    assert canonical_bytes(dict(reversed(strict_loads(expected).items()))) == expected
    assert decode_canonical(expected, Example) == REFERENCE
    assert canonical_bytes(frozenset({"c", "a", "b"})) == b'["a","b","c"]'
    assert len({content_sha256(v) for v in (None, (), 0)}) == 3


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ('{"x":1,"x":2}', "DUPLICATE_JSON_KEY"),
        ('{"x":{"a":1,"a":1}}', "DUPLICATE_JSON_KEY"),
        ('{"x":NaN}', "NONFINITE_NUMBER"),
        ('{"x":Infinity}', "NONFINITE_NUMBER"),
        ('{"x":-Infinity}', "NONFINITE_NUMBER"),
        ('{"x":1.0}', "FLOAT_NOT_ALLOWED"),
        ('{"x":2e3}', "FLOAT_NOT_ALLOWED"),
        ('{"x":1}', "UNKNOWN_FIELD"),
        ("{}", "MISSING_FIELD"),
        (b'"\xff"', "INVALID_JSON"),
        (r'"\ud800"', "INVALID_JSON"),
    ],
)
def test_decode_rejects_duplicates_unknown_fields_and_nan(payload, code):
    with pytest.raises(CodecError) as err:
        decode_canonical(payload, Example)
    assert err.value.code == code


def test_fraction_and_decimal_encoding():
    assert canonical_bytes(REFERENCE.value) == b'{"den":1440,"num":5828243}'
    assert canonical_bytes(REFERENCE.rate) == b'"58282.4300"'
    assert decode_canonical(b'"58282.4300"', Decimal).as_tuple() == REFERENCE.rate.as_tuple()
    assert decode_canonical(canonical_bytes(REFERENCE.value), Fraction) == REFERENCE.value


@pytest.mark.parametrize(
    ("data", "schema"),
    [
        ('{"num":0,"den":0}', Fraction),
        ('{"num":1,"den":-1}', Fraction),
        ('{"num":true,"den":1}', Fraction),
        ('{"num":2,"den":4}', Fraction),
        ('{"num":2,"den":5,"unit":"USD"}', Fraction),
        ("true", int),
        ("0", bool),
        ('" 1.2"', Decimal),
        ('"NaN"', Decimal),
        ('"1"', int),
        ('""', Decimal),
        ('"2026-02-29"', date),
        ('"20261212"', date),
        ('"2026-01-01T12:45:00.1234567Z"', datetime),
        ('"2026-01-01T12:45:00"', datetime),
        ("[1,1]", frozenset[int]),
        ("[1,2,3]", tuple[int, int]),
    ],
)
def test_exact_wire_contract(data, schema):
    with pytest.raises(CodecError):
        decode_canonical(data, schema)


@pytest.mark.parametrize(
    "bad", [float("nan"), float("-inf"), 3.4, Decimal("Infinity"), {2: "v"}, object()]
)
def test_invalid_numbers_and_types_cannot_be_hashed(bad):
    with pytest.raises(CodecError):
        content_sha256({"nested": (bad,)})


def test_records_normalize_instants_and_reject_naive():
    local = datetime(2026, 3, 8, 6, 0, 0, 1, tzinfo=timezone(-timedelta(hours=4)))
    assert replace(REFERENCE, as_of=local).as_of.tzinfo is UTC
    assert content_sha256(replace(REFERENCE, as_of=local)) == GOLDEN
    assert canonical_bytes(local.replace(microsecond=0)) == b'"2026-03-08T10:00:00Z"'
    with pytest.raises(NaiveDatetimeError):
        replace(REFERENCE, as_of=local.replace(tzinfo=None))
    with pytest.raises(CodecError):
        replace(REFERENCE, dates=list(REFERENCE.dates))


def test_hash_excludes_own_integrity_fields_and_keeps_nested_evidence():
    source = {"key": (REFERENCE,)}
    record = Evidence(source, "old", "previous")
    source.clear()
    assert record.records["key"] == (REFERENCE,)
    with pytest.raises(TypeError):
        record.records["key"] = ()
    assert decode_canonical(canonical_bytes(record), Evidence) == record
    edited = replace(record, sha="new", signature="new")
    assert content_sha256(record) == content_sha256(edited)
    assert content_sha256({"evidence": record}) != content_sha256({"evidence": edited})
    assert content_sha256(record) != content_sha256(replace(record, records={}))


def test_envelope_versions():
    schemas = SchemaRegistry()
    schemas.register("example", 1, Example)
    message = Envelope("example", 1, REFERENCE)
    assert content_sha256(message) == GOLDEN
    assert decode_canonical(canonical_bytes(message), schemas) == message
    for version in (True, 0, 2, "1", None):
        invalid = {**strict_loads(canonical_bytes(message)), "schema_version": version}
        with pytest.raises(CodecError, match="SCHEMA_VERSION_UNSUPPORTED"):
            decode_canonical(canonical_bytes(invalid), schemas)
    with pytest.raises(CodecError, match="DUPLICATE_SCHEMA"):
        schemas.register("example", 1, Example)


def test_person_minutes_require_explicit_crew_count():
    assert effort_from_elapsed_and_crew(ElapsedMinutes(30), 3) == 90
    for invalid in (0, False, -1, "1"):
        with pytest.raises(ValueError):
            effort_from_elapsed_and_crew(ElapsedMinutes(30), invalid)


def test_wire_registry_round_trips_fleet_keys_without_collapsing_across_lines():
    from focus.domain import SCHEMAS, JobKey, TransportIndex

    keys = tuple(
        JobKey("DEMO", "787", line, "DEMO-ORDER01", None, None, None, None)
        for line in range(1301, 1351)
    )
    index = TransportIndex.build(keys)
    restored = decode_canonical(canonical_bytes(Envelope("TransportIndex", 1, index)), SCHEMAS).payload
    assert len(restored.keys) == 50
    for key in keys:
        assert restored.key_for(key.transport_id) == key
    with pytest.raises(CodecError, match="UNKNOWN_FIELD"):
        decode_canonical(b'{"schema":"JobKey","schema_version":1,"payload":{"wrong":true}}', SCHEMAS)
