"""Immutable snapshot tables, paged once for both fixture readback and display.

The authority is the page list in the worker revision, never the display index.
A table is stored in manifest order, so independent verification can validate the
typed order across page boundaries without sorting a second tree of dictionaries.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from hashlib import sha256
from threading import local
from types import MappingProxyType
from typing import NamedTuple

from focus.codec import _reject_constant, _reject_float, encode_plain, require_hashes, strict_loads
from focus.data.connection import SqlError
from focus.data.fixture_display import _PAGE_LIMIT, _pages
from focus.ids import require_id

_TAG = "projection_pages"
_decoders = local()


def _require(ok):
    if not ok:
        raise SqlError("FIXTURE_CORRUPT")


class _Page(NamedTuple):
    sha: str
    bytes: int
    count: int


def _checked_batch(raw, count, sid):
    # Most SQL projections are flat ASCII dictionaries. Re-encoding the
    # complete decoded page before exposing a row detects duplicate keys
    # (a dict cannot reproduce them), whitespace, order and escaped aliases.
    # Use the general decoder for Unicode and nested fields, preserving its
    # recursive checks. In a canonical object a container value necessarily
    # starts with one of these two sequences after its field name.
    if raw.isascii() and b'":[' not in raw and b'":{' not in raw:
        decoder = getattr(_decoders, "decoder", None)
        if decoder is None:
            decoder = _decoders.decoder = json.JSONDecoder(
                parse_float=_reject_float, parse_constant=_reject_constant
            )
        batch = decoder.decode(raw.decode("ascii"))
    else:
        batch = strict_loads(raw)
    _require(type(batch) is list and len(batch) == count)
    _require(encode_plain(batch) == raw)
    _require(all(type(row) is dict and row.get("SnapshotId") == sid for row in batch))
    return batch


class SnapshotTable:
    """Rows are detached on every iteration. Neither pages nor rows are cached."""

    def __init__(self, folder, sid, refs):
        self.folder = folder
        self.sid = sid
        _require(type(refs) is list)
        count = 0
        for ref in refs:
            _require(type(ref) is dict and ref.keys() == {"bytes", "sha", "count"})
            require_hashes(ref["sha"])
            _require(type(ref["count"]) is int and 0 < ref["count"] <= 256)
            _require(type(ref["bytes"]) is int and 0 < ref["bytes"] <= _PAGE_LIMIT)
            count += ref["count"]
        self._pages = tuple(_Page(**ref) for ref in refs)
        self.count = count

    @property
    def refs(self):
        return [ref._asdict() for ref in self._pages]

    def __len__(self):
        return self.count

    def _read(self, ref):
        from focus.data.fixture_store import _read_limited

        try:
            raw = _read_limited(self.folder / (ref.sha + ".rows"), ref.bytes)
            _require(len(raw) == ref.bytes and sha256(raw).hexdigest() == ref.sha)
            return raw
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            raise SqlError("FIXTURE_CORRUPT") from None
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    def __iter__(self):
        for ref in self._pages:
            raw = self._read(ref)
            try:
                batch = _checked_batch(raw, ref.count, self.sid)
                yield from batch
            except (ValueError, TypeError, KeyError, RecursionError):
                raise SqlError("FIXTURE_CORRUPT") from None
            del batch, raw


class SnapshotPages(Mapping):
    def __init__(self, folder, slot, index):
        from focus.data.projections import _keys

        _require(slot.startswith("artifact:SNP-"))
        self.sid = require_id(slot.removeprefix("artifact:"), "SNP")
        self.folder = folder
        _require(type(index) is dict and index.keys() == {"schema_version", "tables"})
        _require(type(index["schema_version"]) is int and index["schema_version"] == 1)
        tables = index["tables"]
        _require(type(tables) is dict and tables.keys() <= _keys().keys())
        self._tables = MappingProxyType(
            {name: SnapshotTable(folder, self.sid, refs) for name, refs in tables.items()}
        )

    def __getitem__(self, key):
        return self._tables[key]

    def __len__(self):
        return len(self._tables)

    def __iter__(self):
        return iter(self._tables)

    def index(self):
        return {"schema_version": 1, "tables": {k: v.refs for k, v in self.items()}}

    def check_bytes(self):
        # A purge cannot turn a damaged revision into an apparently healthy one.
        for table in self.values():
            for ref in table._pages:
                table._read(ref)


def stage(folder, slot, state, rows, manifest):
    from focus.data.projections import _keys, _ordered_records, _plain_row, _typed, _wire_columns
    from focus.data.snapshot_store import _verify_fixture

    _require(slot.startswith("artifact:SNP-") and "rows" not in state)
    if rows.keys() - _keys().keys():
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    sid = require_id(slot.removeprefix("artifact:"), "SNP")

    def ordered(name, records):
        columns = _wire_columns(name)
        for row in _ordered_records(name, records):
            yield _plain_row(_typed(name, row, sid), columns)

    tables = {k: list(_pages(folder, ordered(k, records))) for k, records in rows.items()}
    result = dict(state, rows=SnapshotPages(folder, slot, {"schema_version": 1, "tables": tables}))
    _verify_fixture(result, sid, manifest)
    return result


def opened(folder, slot, state):
    if not slot.startswith("artifact:SNP-") or _TAG not in state:
        return state
    _require("rows" not in state)
    try:
        state["rows"] = SnapshotPages(folder, slot, state.pop(_TAG))
    except (KeyError, ValueError, TypeError):
        raise SqlError("FIXTURE_CORRUPT") from None
    return state


def stored(folder, slot, state):
    if slot.startswith("artifact:SNP-") and _TAG in state:
        raise SqlError("FIXTURE_INVALID_DATA")
    pages = state.get("rows")
    if not isinstance(pages, SnapshotPages):
        return state
    _require(pages.folder == folder and "artifact:" + pages.sid == slot)
    record = state.copy()
    del record["rows"]
    record[_TAG] = pages.index()
    return record
