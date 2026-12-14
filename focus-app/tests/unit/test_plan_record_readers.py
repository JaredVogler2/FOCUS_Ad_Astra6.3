"""Differential wire checks against the generic strict record converter."""

import pytest

from focus.codec import _convert, canonical_bytes, strict_loads
from focus.contracts.planning import Assignment, Duty
from focus.validation import decode
from tests.unit import test_validation_coverage

demo = test_validation_coverage.demo


def _control(field, rows):
    if field == "duties":
        return _convert(rows, tuple[Duty, ...], True)
    if type(rows) is not list:
        raise decode.CandidateDecodeError("ARTIFACT_UNDECODABLE", "TYPE_MISMATCH")
    checked = []
    for row in rows:
        try:
            checked.append(_convert(row, Assignment, True))
        except ValueError as exc:
            if str(exc) == "CREW_SIZE_MISMATCH" and row["crew"]:
                raise decode.CandidateDecodeError(
                    "ARTIFACT_UNDECODABLE", "CREW_DUPLICATE_PERSON"
                ) from None
            raise
    return tuple(checked)


def _stream(field, rows):
    reader = decode.PlanBatches(("plan",))
    path = ("plan", field)
    if type(rows) is list and len(rows) > 1:
        reader(path, rows[:-1])
        rows = rows[-1:]
    reader(path, rows)
    checked = reader.finish_collection(path, [])
    return checked.take(field, decode._FULL[field])


def _outcome(fn, *args):
    try:
        result = fn(*args)
    except (ValueError, OverflowError, TypeError) as exc:
        error = exc if isinstance(exc, decode.CandidateDecodeError) else decode._decode_error(exc)
        return error.code, error.reason
    return result, canonical_bytes(result)


def _changes(value):
    """Mutate each enclosing key, scalar and nested crew, phase or pool field."""
    if type(value) is dict:
        yield {**value, "unexpected": True}
        for key, item in value.items():
            yield {name: v for name, v in value.items() if name != key}
            for bad in (False, 1, -1, None, "", "invalid", {}, [], 1.25):
                yield {**value, key: bad}
            for bad in _changes(item):
                yield {**value, key: bad}
    elif type(value) is list and value:
        for bad in _changes(value[0]):
            yield [bad, *value[1:]]


@pytest.mark.parametrize("field", ["assignments", "duties"])
def test_bound_readers_match_generic_conversion_through_late_bad_rows(demo, field):
    records = getattr(demo[3], field)
    rows = strict_loads(canonical_bytes(records))
    first = rows[0]

    def compare(items):
        expected = _outcome(_control, field, items)
        assert _outcome(decode._FULL[field], items) == expected
        assert _outcome(_stream, field, items) == expected

    compare(rows)
    for invalid in [False, None, 1, {}, [], [None], [first, 0.5]]:
        compare(invalid)
    for changed in _changes(first):
        compare([first, changed])
    compare([first, dict(first, start=first["start"].replace("Z", "+00:00"))])
    if field == "assignments":
        compare([first, dict(first, crew=[first["crew"][0]] * 2)])
    else:
        compare([first, dict(first, kind="TRAVEL", from_line=1301, to_line=1301)])


@pytest.mark.parametrize("field", ["assignments", "duties"])
def test_readers_keep_checked_timestamps_local_to_one_array(demo, field):
    row = strict_loads(canonical_bytes(getattr(demo[3], field)[0]))
    a, b = decode._FULL[field]([row, row])
    (again,) = decode._FULL[field]([row])
    assert a.start is b.start
    assert again == a and again.start is not a.start
