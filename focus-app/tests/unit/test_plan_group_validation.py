"""Compare the exact bytes and rejection behavior of both bounded plan readers."""

from base64 import b64decode, b64encode
from unittest.mock import patch
from zlib import compress, decompress

import pytest

from focus import framing, plan_wire
from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data import dense_snapshot as dense
from focus.data.plan_reader import _PlanReader

ROW = {"checks": ["😀", "a,b", 'quote"\\', True, None, False], "id": "JOB-" + "a" * 64}
ROWS = [dict(ROW, index=i) for i in range(620)]
LABELS = {f"{i:04d}": row for i, row in enumerate(ROWS)}


def wire(raw, publication=True, width=None):
    start = plan_wire.PUBLICATION_START if publication else plan_wire.CANDIDATE_START
    return b"".join(framing.framed_parts((raw,), start, width or plan_wire._FRAME_BYTES))


def parse(raw, *, grouped, publication=True, incumbent_only=False):
    with patch.object(_PlanReader, "_group_plan_rows", grouped):
        try:
            result = plan_wire.read_framed(raw, publication=publication, incumbent_only=incumbent_only)
            return "ok", canonical_bytes(result)
        except CodecError as exc:
            return "error", exc.code


def assert_rejection(raw, *, incumbent_only=False):
    expected = parse(raw, grouped=False, incumbent_only=incumbent_only)
    assert expected == ("error", "INVALID_PLAN_FRAME")
    assert parse(raw, grouped=True, incumbent_only=incumbent_only) == expected


@pytest.mark.parametrize("publication,lookup", [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize("width,read", [(8191, 8191), (32767, 4095), (262144, 262144)])
def test_ordered_groups_and_split_utf8_retain_exact_json(monkeypatch, publication, lookup, width, read):
    monkeypatch.setattr(plan_wire, "_FRAME_BYTES", width)
    monkeypatch.setattr(dense, "_READ", read)
    obj = {"assignments": ROWS, "receipt": {"assignment_commitments": LABELS}}
    if publication:
        obj = {"incumbent": {"assignments": ROWS}, "labels": {"jobs": LABELS}, "plan": obj}
    payload = canonical_bytes(obj)
    raw = wire(payload, publication)
    sizes = []
    original = dense.encode_plain

    def counted(value):
        if type(value) in (list, dict):
            sizes.append(len(value))
        return original(value)

    expected = b'{"incumbent":' + canonical_bytes(obj["incumbent"]) + b"}" if lookup else payload
    assert parse(raw, grouped=False, publication=publication, incumbent_only=lookup) == ("ok", expected)
    monkeypatch.setattr(dense, "encode_plain", counted)
    assert parse(raw, grouped=True, publication=publication, incumbent_only=lookup) == ("ok", expected)
    if read < 4096:
        assert max(sizes) == 3  # Each fragment is too small for grouping.
    else:
        assert 4 < max(sizes) <= dense._BATCH


@pytest.mark.parametrize("size", [1, 255, 256, 257, 511, 512, 619])
def test_item_limits_count_each_row_in_discarded_and_kept_groups(monkeypatch, size):
    monkeypatch.setattr(plan_wire, "_MAX_ITEMS", size)
    for field in ("items", "rows"):
        good = ROWS[:size] if field == "items" else dict(list(LABELS.items())[:size])
        payload = canonical_bytes({field: good})
        assert parse(wire(payload), grouped=True) == ("ok", payload)
        bad = ROWS[: size + 1] if field == "items" else dict(list(LABELS.items())[: size + 1])
        for lookup in (False, True):
            assert_rejection(wire(canonical_bytes({field: bad})), incumbent_only=lookup)


@pytest.mark.parametrize("lookup", [False, True])
@pytest.mark.parametrize(
    "bad",
    [
        b'{"k":0,"k":1}',
        b'{"k":0,"\\u006b":1}',
        b'{"z":0,"a":2}',
        b'{"x":-0}',
        b'{"x": 0}',
        b'{"x":1e5}',
        b'{"x":NaN}',
        b'{"x":"\\u00ff"}',
        b'{"x":"\\udfff"}',
        b'{"x":"\xff"}',
        b'{"x":0,}',
    ],
)
def test_authenticated_malformed_row_after_full_group_rejected_even_on_lookup(bad, lookup):
    rows = [canonical_bytes(row) for row in ROWS]
    rows[dense._BATCH + 3] = bad
    payload = b'{"incumbent":{},"plan":{"duties":[' + b",".join(rows) + b"]}}"
    assert_rejection(wire(payload), incumbent_only=lookup)


@pytest.mark.parametrize("key", [b'"0255"', b'"0254"', b'"\\u0030256"'])
def test_order_and_spelling_across_groups(key):
    payload = canonical_bytes({"labels": {"jobs": LABELS}})
    damaged = payload.replace(b'"0256":', key + b":", 1)
    assert damaged != payload
    assert_rejection(wire(damaged))


def test_oversize_row_fails_in_complete_group_and_across_fragments(monkeypatch):
    payload = canonical_bytes({"plan": {"duties": ROWS}})
    monkeypatch.setattr(dense, "_MAX_ROW", 96)
    for width in (4095, dense._READ):
        monkeypatch.setattr(dense, "_READ", width)
        assert_rejection(wire(payload))


def test_equal_logical_document_cannot_be_repackaged(monkeypatch):
    monkeypatch.setattr(plan_wire, "_FRAME_BYTES", 65536)
    payload = canonical_bytes({"plan": {"duties": ROWS}})
    raw = wire(payload)
    differently_packed = strict_loads(raw)
    last = differently_packed["frames"][-1]
    stream = decompress(b64decode(last["packed"]))
    last["packed"] = b64encode(compress(stream, 9)).decode()
    assert decompress(b64decode(last["packed"])) == stream
    assert len(differently_packed["frames"]) > 1
    for damaged in (
        canonical_bytes(differently_packed),
        wire(payload, width=65432),
        raw + b"x",
        raw[:-1],
        raw.replace(b'"schema_version":2', b'"schema_version":3'),
        raw.replace(b'"offset":65536', b'"offset":65537'),
    ):
        assert damaged != raw
        assert_rejection(damaged)


def test_discarded_plan_never_delegates_to_snapshot_experiment(monkeypatch):
    def forbidden(*args):
        pytest.fail("The snapshot discard experiment cannot verify discarded plan rows")

    raw = wire(canonical_bytes({"incumbent": {}, "plan": {"assignments": ROWS}}))
    monkeypatch.setattr(dense, "_discard_prefix", forbidden)
    token = dense._DISCARD_TRIAL.set((forbidden, {}, None))
    try:
        assert parse(raw, grouped=True, incumbent_only=True) == ("ok", b'{"incumbent":{}}')
    finally:
        dense._DISCARD_TRIAL.reset(token)
