"""Bounded cross-cut copy experiment. Only usable in the disposable two-cut study."""

from hashlib import sha256
from time import perf_counter_ns

from focus.codec import encode_plain, strict_loads
from focus.data import projections as p
from focus.data import snapshot_progress, sql
from tools.benchmark_cycle import _require

from ..set_insert.compare import _owner

TABLES = frozenset(p._STREAM_TABLES)
MODES = ("direct", "reuse", "reuse", "direct")
_LIMIT = 32768


def layout(name):
    fields = p._fields(name)
    keys = p._key_fields(name)
    _require(
        name in TABLES
        and fields[: len(keys)] == keys
        and keys[0].name == "SnapshotId"
        and all(not c.nullable and c.sql_type in ("varchar(80)", "int", "smallint") for c in keys)
    )
    return fields, keys[1:]


def index(path, source, entry):
    """Keep only the previous cut's ordered keys and hashes inside the test directory."""
    begin = perf_counter_ns()
    _, keys = layout(entry.table)
    checked = p._CheckedStream(source, entry)
    digest = sha256()
    with path.open("xb") as out:
        for row in checked.rows():
            line = (
                encode_plain((row[1 : 1 + len(keys)], sha256(encode_plain(row[1:])).hexdigest()))
                + b"\n"
            )
            digest.update(line)
            out.write(line)
    _require(checked.verified)
    return {
        "table": entry.table,
        "sha256": entry.sha256,
        "rows": entry.rows,
        "index_sha": digest.hexdigest(),
        "bytes": path.stat().st_size,
        "index_ns": perf_counter_ns() - begin,
    }


def prior(path, proof):
    digest = sha256()
    count = 0
    last = None
    with path.open("rb") as stream:
        for line in stream:
            digest.update(line)
            key, value = strict_loads(line)
            key = tuple(key)
            _require(last is None or last < key)
            last = key
            count += 1
            yield key, value
    _require(count == proof["rows"] and digest.hexdigest() == proof["index_sha"], "INDEX_MISMATCH")


def changes(old, current, width, excluded, stats):
    """Merge two sorted streams. The checked application stream owns the entire new cut."""

    def exclude(key, reason):
        _require(len(excluded) < _LIMIT, "TRIAL_LIMIT")
        excluded.append(key)
        stats[reason] += 1

    left = next(old, None)
    for row in current:
        key = row[1 : 1 + width]
        while left and left[0] < key:
            exclude(left[0], "removed")
            left = next(old, None)
        if not left or key < left[0]:
            stats["added"] += 1
        else:
            same = left[1] == sha256(encode_plain(row[1:])).hexdigest()
            left = next(old, None)
            if same:
                stats["copied"] += 1
                continue
            exclude(key, "changed")
        yield row
    while left:
        exclude(left[0], "removed")
        left = next(old, None)


class _Exclusions:
    """Temporary primary-key columns have the destination types and collation."""

    def __init__(self, table, keys):
        self.table = table
        self.keys = keys

    def bulk_columns(self, name, columns=None):
        _require(name == self.table and columns is None)
        return self.keys

    def resolve(self, name):
        _require(name == self.table)
        return "[#Exclude]"


def copy(cur, catalog, name, previous, sid, excluded, rows, owner):
    fields, keys = layout(name)
    target = catalog.resolve(name)
    predicate = ""
    if excluded:
        cols = ",".join(c.quoted for c in keys)
        cur.execute(f"SELECT TOP (0) {cols} INTO [#Exclude] FROM {target}")
        cur.execute(f"CREATE UNIQUE CLUSTERED INDEX excluded ON [#Exclude] ({cols})")
        values = (dict(zip((c.name for c in keys), key, strict=True)) for key in excluded)
        sent = sql.bulk_insert(cur, _Exclusions(name, keys), name, values, batch_rows=10000)
        _require(sent.rows == len(excluded))
        match = " AND ".join(f"e.{k.quoted}=src.{k.quoted}" for k in keys)
        predicate = f" AND NOT EXISTS (SELECT 1 FROM [#Exclude] e WHERE {match})"
    cols = ",".join(f.quoted for f in fields)
    select = ",".join("src." + f.quoted for f in fields[1:])
    cur.execute(
        f"INSERT INTO {target} ({cols}) SELECT %s,{select} FROM {target} src "
        f"WHERE src.SnapshotId=%s{predicate}; SELECT @@ROWCOUNT,@@SPID,@@TRANCOUNT,XACT_STATE()",
        (sid, previous),
    )
    _require(cur.fetchall() == [(rows, *owner)] and not cur.nextset(), "COPY_MISMATCH")


def sample(cur, catalog, entry, records, sid, mode, owner, previous, path):
    name = entry.table
    fields, keys = layout(name)
    proof = previous["index"][name]
    _require(mode in MODES and proof["table"] == name and previous["sid"] != sid)

    def count():
        cur.execute(f"SELECT COUNT_BIG(*) FROM {catalog.resolve(name)} WHERE SnapshotId=%s", (sid,))
        (row,) = cur.fetchall()
        return row[0]

    _require(_owner(cur) == owner and not count())
    cur.execute("SAVE TRANSACTION ReuseTrial")
    stats = {"added": 0, "changed": 0, "removed": 0, "copied": 0}
    excluded = []
    with snapshot_progress.observe(None), sql.observe_bulk_inserts(), sql.binary_insert_trial() as rpc:
        start = perf_counter_ns()
        check = p._CheckedStream(records, entry)
        values = check.rows()
        if mode == "reuse":
            values = changes(prior(path, proof), values, len(keys), excluded, stats)
        sent = sql.bulk_insert(
            cur, catalog, name, sql._ScalarRows(name, fields, values), common_id=sid, batch_rows=10000
        )
        if mode == "reuse":
            _require(
                sent.rows == stats["changed"] + stats["added"]
                and proof["rows"] == len(excluded) + stats["copied"]
            )
            if stats["copied"]:
                copy(cur, catalog, name, previous["sid"], sid, excluded, stats["copied"], owner)
        elapsed = perf_counter_ns() - start
        _require(check.verified and sent.rows + stats["copied"] == entry.rows and _owner(cur) == owner)
    start = perf_counter_ns()
    p._verify_projection_table(cur, catalog, sid, entry)
    verify = perf_counter_ns() - start
    start = perf_counter_ns()
    cur.execute("ROLLBACK TRANSACTION ReuseTrial")
    rollback = perf_counter_ns() - start
    _require(not count() and _owner(cur) == owner)
    return {
        "mode": mode,
        "wall_ns": elapsed,
        "verify_ns": verify,
        "rollback_ns": rollback,
        "rows": entry.rows,
        "sha256": entry.sha256,
        "transferred_bytes": rpc["batch_bytes"],
        "sent": sent.rows,
        "delta": stats if mode == "reuse" else None,
    }
