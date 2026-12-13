"""Differential checks against the original typed converter on every stager path."""

from collections.abc import Mapping
from datetime import datetime
from typing import Literal

import pytest

from focus.codec import _convert, canonical_bytes, strict_loads
from focus.data.staging_snapshot import _BATCH_SCHEMA
from focus.data.typed_batches import batch_readers
from tests.unit import test_snapshot_replay


def _same(schema, fast, value):
    try:
        expected = _convert(value, schema, True)
    except (TypeError, ValueError, OverflowError) as exc:
        with pytest.raises(type(exc)) as raised:
            fast(value)
        assert type(raised.value) is type(exc)
        assert getattr(raised.value, "code", None) == getattr(exc, "code", None)
        assert str(raised.value) == str(exc)
    else:
        actual = fast(value)
        assert type(actual) is type(expected) and actual == expected
        assert canonical_bytes(actual) == canonical_bytes(expected)


admitted = test_snapshot_replay.admitted


@pytest.fixture(scope="module")
def document(request):
    return strict_loads(request.getfixturevalue("admitted")[2].payload.raw)


@pytest.mark.parametrize("path", list(_BATCH_SCHEMA), ids=[".".join(p) for p in _BATCH_SCHEMA])
def test_every_collection_and_malformed_fields_are_equivalent(document, path):
    reader = batch_readers(_BATCH_SCHEMA)[path]
    value = document
    for part in path:
        value = value[part]
    schema = _BATCH_SCHEMA[path]
    _same(schema, reader, value)
    _same(schema, reader, {} if isinstance(value, list) else [])
    for wrong in [False, 123, 1.5, None]:
        _same(schema, reader, wrong)
    if not value:
        return
    if isinstance(value, list):
        row = value[0]

        def single(v):
            return [v]
    else:
        ident, row = next(iter(value.items()))

        def single(v):
            return {ident: v}

    if type(row) is dict:
        _same(schema, reader, single(dict(row, extra_field=True)))
        for name in row:
            _same(schema, reader, single({k: v for k, v in row.items() if k != name}))
            for substitute in [False, 1, None, "unapproved", 1.0, {}]:
                _same(schema, reader, single({**row, name: substitute}))
    elif isinstance(row, list):
        _same(schema, reader, single(row[:-1]))


@pytest.mark.parametrize(
    ("schema", "items"),
    [
        (int, [1, True, 1.0, None]),
        (bool, [True, 1, False, 0]),
        (Literal["A", "B"], ["A", "b", "B", True, 1.0]),
        (Literal[1, False], [1, True, False, 0]),
        (tuple[int, str], [[1, "ok"], [True, "x"], [1], (1, "ok"), [1, False]]),
        (tuple[int, ...], [[0, 1], [], [False], (1, 2), [1.0], None]),
        (Mapping[str, int | None], [{"n": None}, {"n": 0}, {True: 0}, {"n": False}, None]),
    ],
)
def test_scalar_and_container_wire_types(schema, items):
    fast = batch_readers({"single": schema})["single"]
    for value in items:
        _same(schema, fast, value)


def test_timestamp_cache_requires_canonical_exact_text_and_is_private():
    class Stamp(str):
        pass

    valid = "2026-10-26T09:40:00Z"
    schema = {"x": datetime, "y": datetime | None}
    readers = batch_readers(schema)
    first = readers["x"](valid)
    assert readers["y"](valid) is first
    assert batch_readers(schema)["x"](valid) is not first
    for bad in (Stamp(valid), valid[:-1], valid[:-1] + "+00:00", valid.lower(), False, 0.0):
        _same(datetime, readers["x"], bad)
    assert readers["x"](valid) is first
