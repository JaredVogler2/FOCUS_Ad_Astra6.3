"""The common empty reason array cannot suppress a nonempty or invalid row."""

import pytest

from focus.codec import CodecError, canonical_bytes
from focus.data import work_projection as work


def test_only_the_empty_plain_tuple_reuses_constant(monkeypatch):
    class FalsyTuple(tuple):
        def __bool__(self):
            return False

    observed = []

    def encode(reasons):
        observed.append(reasons)
        return canonical_bytes(reasons)

    monkeypatch.setattr(work, "canonical_bytes", encode)
    assert work._reason_json(()) == canonical_bytes(()).decode()
    assert not observed
    for value in (
        [],
        None,
        {},
        False,
        FalsyTuple(("PART_CONDITIONAL",)),
        ("line α", "line β", "line α"),
        ("unknown", "a\nb", "\\", '"', "😃"),
        (1, True, None),
    ):
        assert work._reason_json(value) == canonical_bytes(value).decode()
        assert observed.pop() is value
    with pytest.raises(CodecError, match="FLOAT_NOT_ALLOWED"):
        work._reason_json((1.0,))
    with pytest.raises(CodecError, match="INVALID_UNICODE"):
        work._reason_json(("\ud800",))


def test_reason_changes_never_reuse_mutable_input():
    values = ["PREDECESSOR_CONDITIONAL"]
    assert work._reason_json(values) == '["PREDECESSOR_CONDITIONAL"]'
    values.clear()
    assert work._reason_json(values) == "[]"
    values.append("PREDECESSOR_NOT_EXECUTABLE")
    assert work._reason_json(values) == '["PREDECESSOR_NOT_EXECUTABLE"]'
