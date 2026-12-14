"""Bounded OPENJSON trial sharing repeated evidence within a single batch."""

import json
import os
import re
import sys
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, sql
from focus.data.phase_projection import EDGE
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools.benchmark_cycle import _require, _worker

from ..transport_next.compare import run
from ..typed_sql import compare as base

ORDER = ("direct", "shared", "ordered", "shared_ordered")
MODES = ORDER + ORDER[::-1] + ORDER[2:] + ORDER[:2] + ORDER[1::-1] + ORDER[:1:-1]
NUMBER = re.compile(r',"ordinal":(0|[1-9][0-9]{0,17}),')
ENCODE = json.JSONEncoder(ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode
LIMIT = 256


def split(text):
    """Only substitute one exact unsigned decimal. All other text is opaque."""
    found = NUMBER.search(text)
    if found is None or NUMBER.search(text, found.end() - 1):
        return None
    a, b = found.span(1)
    return (text[:a], text[b:]), int(text[a:b])


def batches(values, batch_rows, max_json_bytes, overhead, stop, *, trace):
    """Emit [[templates],[edges]] with local zero-based indexes and strict size bounds."""
    _require(overhead is None and 0 < batch_rows <= 10000 and max_json_bytes <= 4 << 20)
    pending, templates, index = [], [], {}
    used, matched = 7, 0  # [[],[]]

    def finish():
        text = "[[" + ",".join(templates) + "],[" + ",".join(pending) + "]]"
        _require(len(text) == used and len(text) <= max_json_bytes and text.isascii())
        trace.append((len(pending), matched, len(index), used))
        return len(pending), used, text

    for row in values:
        if stop is not None and stop.is_set():
            return
        _require(len(row) == 15 and type(row[-1]) is str)
        pair = split(row[-1])
        while True:
            new = None
            if pair and (pair[0] in index or len(index) < LIMIT):
                key, ordinal = pair
                group = index.get(key, len(index))
                if group == len(index):
                    new = ENCODE((group, *key))
                line = ENCODE((*row[:-1], None, group, ordinal))
            else:
                group = None
                line = ENCODE((*row, None, None))
            delta = len(line) + bool(pending) + (len(new) + bool(templates) if new else 0)
            if len(pending) < batch_rows and used + delta <= max_json_bytes:
                break
            if not pending:
                raise sql.SqlError("ROW_TOO_LARGE")
            yield finish()
            pending.clear()
            templates.clear()
            index.clear()
            used, matched = 7, 0
        if new:
            templates.append(new)
            index[key] = group
        matched += group is not None
        pending.append(line)
        used += delta
    if pending:
        yield finish()


def variant(layout, mode):
    _require(layout.name == EDGE and mode in ORDER and layout.fields == p._fields(EDGE))
    _require(layout.fields[-1].name == "EvidenceRefsJson")

    def statement(target, fields, *, shared=False, compressed=False):
        _require(target == layout.target and fields == layout.fields and shared and not compressed)
        command = base.BASE(target, fields, shared=True)
        end = "; SELECT @@ROWCOUNT;"
        _require(command.endswith(end))
        command = command.removesuffix(end)
        if mode.startswith("shared"):
            # The sole parameter is the authenticated varbinary(max) RPC body.
            # Parse only the tiny template array on the build side of the join.
            _require(sql.sql_binary.enabled())
            marker = "[EvidenceRefsJson] FROM OPENJSON(%s) WITH ("
            _require(command.count(marker) == 1 and command.endswith(")"))
            command = command[:-1].replace(
                marker,
                "CASE WHEN [Slot] IS NULL THEN [EvidenceRefsJson] "
                "ELSE [Prefix]+CONVERT(nvarchar(18),[RowOrdinal])+[Suffix] END "
                "FROM OPENJSON(%s,'strict $[1]') WITH (",
            ) + (
                ",[Slot] int 'strict $[15]',[RowOrdinal] bigint 'strict $[16]') AS e "
                "LEFT HASH JOIN OPENJSON(CONVERT(varchar(max),@data),'strict $[0]') "
                "WITH ([TemplateId] int 'strict $[0]',[Prefix] nvarchar(max) 'strict $[1]',"
                "[Suffix] nvarchar(max) 'strict $[2]') AS t ON e.[Slot]=t.[TemplateId]"
            )
        if mode.endswith("ordered"):
            command += " ORDER BY [EdgeId]"
        return command + end

    return statement, base.VALUES, 10000


def sample(cur, cat, entry, records, sid, mode, owner):
    trace = []
    normal = sql._json_batches

    def encode(*args):
        if mode.startswith("shared"):
            return batches(*args, trace=trace)
        return normal(*args)

    with patch.object(sql, "_json_batches", encode), patch.object(base, "variant", variant):
        row = base.sample(cur, cat, entry, records, sid, mode, owner)
    _require(base.transaction(cur) == owner)
    return dict(row, templates=trace)


def compare(params):
    _require(params["step"] == "acquire_admit" and params["role"] == "source")
    original = p.write_projections
    trials = []

    def write(cursor, sid, rows, manifest, catalog):
        _require(p.projection_manifest(rows) == manifest)
        entry = next(e for e in manifest.tables if e.table == EDGE)
        owner = base.transaction(cursor)

        def insert(cur, cat, name, values, **kwargs):
            if name == EDGE:
                _require(cur is cursor and cat is catalog and not trials)
                _require(kwargs == {"batch_rows": 10000, "common_id": sid})
                for mode in MODES:
                    trials.append(sample(cur, cat, entry, rows[EDGE], sid, mode, owner))
            return sql.bulk_insert(cur, cat, name, values, **kwargs)

        with patch.object(p, "bulk_insert", insert):
            original(cursor, sid, rows, manifest, catalog)
        _require(base.transaction(cursor) == owner)

    params["options"].update(binary_source=True, engine="native")
    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(p, "write_projections", write),
    ):
        start = perf_counter_ns()
        data, inserts = _worker(params)
        elapsed = perf_counter_ns() - start
    (committed,) = [item for item in inserts if item["table"] == EDGE]
    _require(len(trials) == len(MODES) and committed["rows"] == 22004)
    return {
        "trials": trials,
        "fleet": data["fleet_counts"],
        "committed_binary": data["binary_source"],
        "committed_edges": committed,
        "peak_mib": peak_rss_mb(),
        "study_ns": elapsed,
        "study_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "base_sha256": sha256(Path(base.__file__).read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - no SQL values or login details
            result = {"error": error_code(exc)}
    else:
        result = run(module="evidence.30.edge_sql.compare")
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
