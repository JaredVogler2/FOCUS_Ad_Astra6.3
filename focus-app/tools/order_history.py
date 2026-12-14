"""Opt-in SQLite order history experiment. Synthetic exchanges only, never stage receipts."""

import argparse
import os
import sqlite3
import sys
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, strict_loads
from focus.data.pnet_generation import digest, identity
from focus.data.source_values import row_bytes
from tools.order_delta import _CONFIRM, _MAX, _SPEC, _cut, _records, _require

_BASE = {"dataset", "scope", "cutoff_utc", "rows", "content_sha"}
_SCHEMA = """
CREATE TABLE cuts (
    cutoff_utc TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    rows INTEGER NOT NULL CHECK(rows >= 0),
    content_sha TEXT NOT NULL,
    base_cutoff_utc TEXT REFERENCES cuts(cutoff_utc),
    base_sha TEXT,
    changes_sha TEXT,
    manifest_sha TEXT NOT NULL
) STRICT;
CREATE TABLE versions (
    line INTEGER NOT NULL,
    soi BLOB NOT NULL,
    valid_from_utc TEXT NOT NULL REFERENCES cuts(cutoff_utc),
    valid_to_utc TEXT REFERENCES cuts(cutoff_utc),
    payload BLOB NOT NULL,
    PRIMARY KEY (line, soi, valid_from_utc),
    CHECK(valid_to_utc IS NULL OR valid_to_utc > valid_from_utc)
) STRICT, WITHOUT ROWID;
CREATE UNIQUE INDEX one_active_version ON versions(line, soi) WHERE valid_to_utc IS NULL;
"""


def _stamp(value):
    # Fixed-width UTC gives exact ordering including fractional seconds.
    return _cut(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _check(c, scope, cutoff, *, delta):
    _require(
        type(c) is dict
        and c.keys() == (_CONFIRM if delta else _BASE)
        and c["dataset"] == _SPEC.name
        and identity(scope)
        and c["scope"] == scope
        and c["cutoff_utc"] == cutoff
        and type(c["rows"]) is int
        and 0 <= c["rows"] < 2**63
        and digest(c["content_sha"]),
        "INVALID_CONFIRMATION",
    )
    stamp = _stamp(cutoff)
    if delta:
        _require(
            digest(c["base_sha"]) and digest(c["changes_sha"]) and _stamp(c["base_cutoff_utc"]) < stamp,
            "INVALID_CONFIRMATION",
        )
    return stamp


@contextmanager
def _open(path, *, write=False):
    _require(path.is_file() and not path.is_symlink(), "INVALID_HISTORY")
    uri = path.resolve().as_uri() + ("?mode=rw" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA cache_size=-16384")
        if write:
            conn.execute("PRAGMA synchronous=FULL")
        with conn:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn


def _record(conn, stamp, c):
    fields = (
        stamp,
        c["scope"],
        c["rows"],
        c["content_sha"],
        _stamp(c["base_cutoff_utc"]) if "base_sha" in c else None,
        c.get("base_sha"),
        c.get("changes_sha"),
    )
    conn.execute(
        "INSERT INTO cuts VALUES (?,?,?,?,?,?,?,?)",
        (*fields, sha256(canonical_bytes(fields)).hexdigest()),
    )


def _head(conn, scope):
    previous = (None, None)
    count = None
    for row in conn.execute("SELECT * FROM cuts ORDER BY cutoff_utc"):
        stamp, owner, rows, content, base, before, changes, seal = row
        _require(
            owner == scope
            and identity(scope)
            and digest(content)
            and sha256(canonical_bytes(row[:-1])).hexdigest() == seal
            and (base, before) == previous
            and (digest(changes) if base else changes is None),
            "INVALID_HISTORY_CHAIN",
        )
        previous = (stamp, content)
        count = rows
    _require(count is not None, "EMPTY_HISTORY")
    return *previous, count


def _verify(conn, stamp, rows, content, dest=None):
    # SQLite stores canonical bytes, so a full SHA check needs no JSON parsing
    # or new full file. The primary key supplies signed numeric / UTF-16LE order.
    stream = conn.execute(
        "SELECT payload FROM versions WHERE valid_from_utc<=? "
        "AND (valid_to_utc IS NULL OR valid_to_utc>?) ORDER BY line,soi,valid_from_utc",
        (stamp, stamp),
    )
    checksum = sha256()
    count = 0
    for (raw,) in stream:
        checksum.update(raw)
        checksum.update(b"\n")
        count += 1
        if dest is not None:
            dest.write(raw + b"\n")
    _require(count == rows and checksum.hexdigest() == content, "CENSUS_MISMATCH")


def _result(cutoff, rows, content, **stats):
    return dict(
        approved_stage_receipt=False, cutoff_utc=cutoff, rows=rows, content_sha=content, **stats
    )


_INSERT = "INSERT INTO versions VALUES (?,?,?,NULL,?)"


def initialize(db: Path, prior: Path, *, scope: str, cutoff_utc: str, confirmation: dict):
    """Create a new history from a trusted full-cut manifest. Never replace a database."""
    c = confirmation
    stamp = _check(c, scope, cutoff_utc, delta=False)
    with TemporaryDirectory(dir=db.parent) as tmp:
        staged = Path(tmp) / "history.sqlite"
        staged.touch(mode=0o600, exist_ok=False)
        with _open(staged, write=True) as conn:
            for statement in _SCHEMA.strip().split(";"):
                if statement.strip():
                    conn.execute(statement)
            _record(conn, stamp, c)
            with closing(_records(prior, c["content_sha"])) as source:
                cursor = conn.executemany(
                    _INSERT, ((*key, stamp, row_bytes(row)) for key, row in source)
                )
            _require(cursor.rowcount == c["rows"], "CENSUS_MISMATCH")
            _verify(conn, stamp, c["rows"], c["content_sha"])
        os.link(staged, db)
    return _result(cutoff_utc, c["rows"], c["content_sha"], inserted=c["rows"], updated=0, deleted=0)


def apply(db: Path, changes: Path, *, scope: str, cutoff_utc: str, confirmation: dict):
    """Atomically apply a producer-confirmed, sorted and complete change interval."""
    c = confirmation
    stamp = _check(c, scope, cutoff_utc, delta=True)
    stats = {"inserted": 0, "updated": 0, "deleted": 0}
    with _open(db, write=True) as conn:
        base, before, rows = _head(conn, scope)
        _require((_stamp(c["base_cutoff_utc"]), c["base_sha"]) == (base, before), "BASE_MISMATCH")
        _record(conn, stamp, c)
        with closing(_records(changes, c["changes_sha"], changes=True)) as edits:
            for key, edit in edits:
                raw = row_bytes(edit["row"]) if edit["row"] is not None else None
                old = conn.execute(
                    "SELECT payload FROM versions WHERE line=? AND soi=? AND valid_to_utc IS NULL",
                    key,
                ).fetchone()
                op = edit["op"]
                if op == "INSERT":
                    _require(old is None and edit["before_sha"] is None, "INSERT_CONFLICT")
                    stats["inserted"] += 1
                else:
                    _require(old is not None, "MISSING_PRIOR_ORDER")
                    _require(sha256(old[0]).hexdigest() == edit["before_sha"], "STALE_ORDER")
                    if op == "UPDATE" and old[0] == raw:
                        continue
                    conn.execute(
                        "UPDATE versions SET valid_to_utc=? WHERE line=? AND soi=? AND valid_to_utc IS NULL",
                        (stamp, *key),
                    )
                    stats["deleted" if op == "DELETE" else "updated"] += 1
                if op != "DELETE":
                    conn.execute(_INSERT, (*key, stamp, raw))
        _require(rows + stats["inserted"] - stats["deleted"] == c["rows"], "CENSUS_MISMATCH")
        _verify(conn, stamp, c["rows"], c["content_sha"])
    return _result(cutoff_utc, c["rows"], c["content_sha"], **stats)


def _read(db, scope, cutoff, dest=None):
    stamp = _stamp(cutoff)
    with _open(db) as conn:
        head, _, _ = _head(conn, scope)
        _require(stamp <= head, "FUTURE_CUTOFF")
        cut = conn.execute(
            "SELECT cutoff_utc,rows,content_sha FROM cuts WHERE cutoff_utc<=? "
            "ORDER BY cutoff_utc DESC LIMIT 1",
            (stamp,),
        ).fetchone()
        _require(cut is not None, "BEFORE_BASELINE")
        _verify(conn, *cut, dest)
    return _result(cutoff if stamp == cut[0] else cut[0], cut[1], cut[2])


def reconcile(db: Path, *, scope: str, cutoff_utc: str, confirmation: dict | None = None):
    """Verify stored evidence and optionally match an independent full census."""
    result = _read(db, scope, cutoff_utc)
    if confirmation is not None:
        _check(confirmation, scope, cutoff_utc, delta=False)
        _require(
            all(result[k] == confirmation[k] for k in ("cutoff_utc", "rows", "content_sha")),
            "CENSUS_MISMATCH",
        )
    return result


def export(db: Path, output: Path, *, scope: str, cutoff_utc: str):
    """Write a verified as-of cut in the exchange format. Never overwrite an existing file."""
    with TemporaryDirectory(dir=output.parent) as tmp:
        candidate = Path(tmp) / "orders"
        with candidate.open("xb") as dest:
            os.fchmod(dest.fileno(), 0o600)
            result = _read(db, scope, cutoff_utc, dest)
            dest.flush()
            os.fsync(dest.fileno())
        os.link(candidate, output)
    return result


def _confirmation(args):
    path = args.confirmation
    _require(path.is_file() and not path.is_symlink(), "INVALID_INPUT")
    with path.open("rb") as src:
        raw = src.read(_MAX + 1)
    _require(
        len(raw) <= _MAX and sha256(raw).hexdigest() == args.confirmation_sha,
        "UNTRUSTED_CONFIRMATION",
    )
    return strict_loads(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name, option in (
        ("initialize", "prior"),
        ("apply", "changes"),
        ("export", "output"),
        ("reconcile", None),
    ):
        sub = commands.add_parser(name)
        sub.add_argument("--db", type=Path, required=True)
        sub.add_argument("--scope", required=True)
        sub.add_argument("--cutoff-utc", required=True)
        if option:
            sub.add_argument("--" + option, type=Path, required=True)
        if name != "export":
            sub.add_argument("--confirmation", type=Path, required=True)
            sub.add_argument(
                "--confirmation-sha", required=True, help="Independent trusted producer digest"
            )
    args = parser.parse_args(argv)
    params = {"scope": args.scope, "cutoff_utc": args.cutoff_utc}
    try:
        if args.action == "export":
            result = export(args.db, args.output, **params)
        else:
            params["confirmation"] = _confirmation(args)
            if args.action == "initialize":
                result = initialize(args.db, args.prior, **params)
            elif args.action == "apply":
                result = apply(args.db, args.changes, **params)
            else:
                result = reconcile(args.db, **params)
    except (ValueError, TypeError, OSError, OverflowError, sqlite3.Error):
        print("ORDER_HISTORY_REJECTED", file=sys.stderr)
        return 2
    print(canonical_bytes(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
