"""Restricted BCP without rewriting text. Unsafe text replays through checked JSON."""

import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import sql
from focus.simulation.benchmark_failures import error_code
from tools.benchmark_cycle import _require

from . import compare as first

FIELD = first.field
SAMPLE = first.sample


class UseArray(Exception):
    """Raised only during inspection, before the affected batch reaches BCP."""


def field(column):
    definition, expr, text = FIELD(column)
    if text:
        return f"{column.quoted} {column.sql_type}", column.quoted, text
    return definition, expr, text


def batches(layout, values, sid, *, limit=first.MAX_BYTES, count=first.MAX_ROWS):
    fields = layout.fields
    _require(layout.name in first._TABLES and fields == first.p._fields(layout.name))
    sql._converter(fields[0])(sid)
    fmt = [(c.name, c.nullable, sql._converter(c)) for c in fields[1:]]
    text = [i for i, c in enumerate(fields[1:]) if field(c)[2]]
    encode = json.JSONEncoder(ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode
    batch = []
    size = 2
    for row in sql._bulk_values(values, fields, layout.name, sid, fmt):
        length = len(encode(row))
        _require(length + 2 <= limit, "ROW_TOO_LARGE")
        if batch and (len(batch) == count or size + 1 + length > limit):
            yield batch, size
            batch = []
            size = 2
        for i in text:
            value = row[i]
            if value is not None and (not value or value[-1].isspace()):
                raise UseArray
        size += bool(batch) + length
        batch.append(row)
    if batch:
        yield batch, size


def sample(cur, catalog, entry, records, sid, mode, owner):
    try:
        row = SAMPLE(cur, catalog, entry, records, sid, mode, owner)
        return dict(row, fallback=False)
    except UseArray:
        _require(mode == "bcp")
        # Never catch a SQL error. This savepoint precedes both heap creation
        # and any prior batches. The original immutable source is repeatable.
        cur.execute("ROLLBACK TRANSACTION BcpTrial")
        _require(first.base.transaction(cur) == owner)
        row = SAMPLE(cur, catalog, entry, records, sid, "array", owner)
        return dict(row, fallback=True)


def compare(params):
    with (
        patch.object(first, "field", field),
        patch.object(first, "batches", batches),
        patch.object(first, "sample", sample),
    ):
        result = first.compare(params)
    return dict(result, guard_sha256=sha256(Path(__file__).read_bytes()).hexdigest())


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - withhold private errors
            result = {"error": error_code(exc)}
    else:
        result = first.run(module="evidence.30.bcp_sql.guarded")
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
