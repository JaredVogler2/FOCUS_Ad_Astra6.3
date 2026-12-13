"""Source revisions require exact bytes even after a forged hash and HEAD."""

import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes
from focus.data import fixture_store as store
from focus.data.sql import SqlError

SLOT = "source:RUN-" + "e" * 64
VALID = {"gaps": [{"code": "A", "detail": "é ⚙"}], "nested": {"a": True, "b": 1}}


def _raw():
    return store._revision(SLOT, 1, None, VALID)


def _install(folder, raw, *, summary=None):
    digest = sha256(raw).hexdigest()
    path = folder / (digest + ".json")
    path.write_bytes(raw)
    (folder / "HEAD").write_bytes(store._pointer(SLOT, 1, digest, summary))
    return path


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b'"payload":', b'"payload":{},"payload":'),
        (b'"state":', b'"state":null,"state":'),
        (b'"state":', b'"s\\u0074ate":null,"state":'),
        (b'"code":"A"', b'"code":"A","code":"A"'),
        (b'"code":"A"', b'"code":0,"\\u0063ode":"A"'),
        (b'"code":"A"', b'"code":"\\u0041"'),
        (b'"a":true,"b":1', b'"b":1,"a":true'),
        (b'"a":true', b'"a":true '),
        (b'"b":1', b'"b":-0'),
        (b'"b":1', b'"b":1.0'),
        (b'"b":1', b'"b":4e-20'),
        (b'"b":1', b'"b":NaN'),
        (b'"b":1', b'"b":Infinity'),
        (b'"b":1', b'"b":-Infinity'),
        (b'"b":1', b'"b":"\\ud800"'),
        (b'"b":1', b'"\\udfff":1'),
        (b'"b":1', b'"b":"\xff"'),
        (b'"b":1', b'"b":"\x00"'),
        (b'"b":1', b'"b":"\\ud83d\\ude00"'),
        (b'"b":1', b'"b":1,"x":{},"x":{}'),
        (b'"schema_version":1', b'"schema_version":true'),
        (b'"version":1', b'"version":true'),
        (b'"previous":null', b'"previous":false'),
        (SLOT.encode(), SLOT.lower().encode()),
    ],
)
def test_rehashed_noncanonical_or_invalid_source_is_corrupt(tmp_path, old, new):
    raw = _raw()
    assert raw.count(old) == 1
    _install(tmp_path, raw.replace(old, new))
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store._load(tmp_path, SLOT)


@pytest.mark.parametrize("kind", ["array", "object"])
def test_too_deep_even_when_rehashed(tmp_path, kind):
    n = sys.getrecursionlimit() + 50
    left, right = (b"[", b"]") if kind == "array" else (b'{"item":', b"}")
    raw = _raw().replace(b'"b":1', b'"b":' + left * n + b"1" + right * n)
    _install(tmp_path, raw)
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store._load(tmp_path, SLOT)


def test_source_holds_strict_unicode_and_recursion_gate(tmp_path, monkeypatch):
    _install(tmp_path, _raw())
    seen = []

    def depth(value):
        seen.append(value)
        raise RecursionError

    monkeypatch.setattr(store, "_check_strings", depth)
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store._load(tmp_path, SLOT)
    assert len(seen) == 1 and canonical_bytes(seen[0]) == _raw()


def test_hash_before_decode_summary_after_validation(tmp_path, monkeypatch):
    path = _install(tmp_path, _raw())
    path.write_bytes(path.read_bytes() + b" ")

    def forbidden(*args):
        pytest.fail("damaged source passed a trust boundary")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_source_revision", forbidden)
        with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
            store._load(tmp_path, SLOT)
    _install(tmp_path, _raw().replace(b'"b":1', b'"b":1,"b":1'), summary={"bytes": 1})
    with monkeypatch.context() as patch:
        patch.setattr(store, "_summary", forbidden)
        with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
            store._load(tmp_path, SLOT)
    _install(tmp_path, _raw(), summary={"bytes": 1})
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store._load(tmp_path, SLOT)


def test_concurrent_detached_valid_rows_and_strict_non_source_path(tmp_path, monkeypatch):
    _install(tmp_path, _raw())

    def read(_):
        state = store._load(tmp_path, SLOT)[2]
        assert state["nested"]["a"] is True and type(state["nested"]["b"]) is int
        assert state == VALID
        state["gaps"].clear()

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(read, range(25)))
    fixture = store.FixtureStore(tmp_path / "fixture")
    with fixture.transaction("capture:42") as record:
        record.update(VALID)
    monkeypatch.setattr(store, "_source_revision", lambda *_: pytest.fail("wrong decoder"))
    assert fixture.get("capture:42") == VALID
