"""Reconstruct a local master-order exchange from an independently confirmed change set.

Only for a producer with unique line/order keys and complete, protected cut evidence.
Never issues an approved stage receipt, updates SQL or authorizes scheduling.
"""

import argparse
import os
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, strict_loads
from focus.data.pnet_generation import digest, identity
from focus.data.registry import REGISTRY
from focus.data.source_values import canonical_row, capture_converter, row_bytes
from focus.data.sourcetime import parse_datetime

_SPEC = REGISTRY["master_task_list"]
_MAX = 16_384
_CONFIRM = {
    "dataset",
    "scope",
    "base_cutoff_utc",
    "cutoff_utc",
    "base_sha",
    "changes_sha",
    "content_sha",
    "rows",
}


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _cut(value):
    _require(type(value) is str and value.endswith("Z"), "INVALID_CUTOFF")
    return parse_datetime(value)


def _key(line, soi):
    # The first two columns of the registered source order. Reject duplicate
    # keys instead of silently discarding corrections or line-specific variants.
    _require(type(line) is int and type(soi) is str and soi.strip(), "INVALID_ORDER_KEY")
    return line, soi.encode("utf-16-le")


def _typed(row, convert):
    _require(type(row) is dict, "INVALID_ORDER")
    typed, issues = canonical_row(_SPEC, row, convert=convert)
    _require(not issues and typed == row, "NONCANONICAL_ORDER")
    return _key(typed["LINE_NUMBER"], typed["SHOP_ORDER_IDENTIFIER"])


def _records(path, expected, *, changes=False):
    _require(not path.is_symlink() and path.is_file(), "INVALID_INPUT")
    hasher = sha256()
    previous = None
    convert = capture_converter()
    with path.open("rb") as src:
        while raw := src.readline(_MAX + 1):
            _require(len(raw) <= _MAX and raw.endswith(b"\n"), "INVALID_RECORD")
            hasher.update(raw)
            item = strict_loads(raw)
            if changes:
                _require(
                    type(item) is dict
                    and item.keys() == {"op", "line", "soi", "before_sha", "row"}
                    and item["op"] in ("INSERT", "UPDATE", "DELETE")
                    and raw == canonical_bytes(item) + b"\n",
                    "INVALID_CHANGE",
                )
                key = _key(item["line"], item["soi"])
                if item["op"] == "DELETE":
                    _require(item["row"] is None, "INVALID_DELETE")
                else:
                    _require(_typed(item["row"], convert) == key, "ORDER_KEY_MISMATCH")
            else:
                key = _typed(item, convert)
                _require(raw == row_bytes(item) + b"\n", "NONCANONICAL_ORDER")
            _require(previous is None or previous < key, "DUPLICATE_OR_UNORDERED")
            previous = key
            yield key, item
    _require(hasher.hexdigest() == expected, "INPUT_DIGEST_MISMATCH")


def _merged(base, changes, stats):
    current = next(base, None)
    for key, change in changes:
        while current and current[0] < key:
            yield current[1]
            current = next(base, None)
        found = current is not None and current[0] == key
        op = change["op"]
        if op == "INSERT":
            _require(not found and change["before_sha"] is None, "INSERT_CONFLICT")
            stats["inserted"] += 1
        else:
            _require(found, "MISSING_PRIOR_ORDER")
            _require(sha256(row_bytes(current[1])).hexdigest() == change["before_sha"], "STALE_ORDER")
            current = next(base, None)
            if op == "DELETE":
                stats["deleted"] += 1
                continue
            stats["updated"] += 1
        yield change["row"]
    if current:
        yield current[1]
    for _, row in base:
        yield row


def rebuild(
    prior: Path, changes: Path, output: Path, *, scope: str, cutoff_utc: str, confirmation: dict
) -> dict:
    """Merge two sorted streams. Only link the new file after all three digests match."""
    c = confirmation
    _require(
        type(c) is dict
        and c.keys() == _CONFIRM
        and c["dataset"] == _SPEC.name
        and identity(scope)
        and c["scope"] == scope
        and c["cutoff_utc"] == cutoff_utc
        and _cut(c["base_cutoff_utc"]) < _cut(cutoff_utc)
        and type(c["rows"]) is int
        and c["rows"] >= 0
        and all(digest(c[k]) for k in ("base_sha", "changes_sha", "content_sha")),
        "INVALID_CONFIRMATION",
    )
    result = {"approved_stage_receipt": False, "inserted": 0, "updated": 0, "deleted": 0}
    count = 0
    hasher = sha256()
    with TemporaryDirectory(dir=output.parent) as tmp:
        candidate = Path(tmp) / "orders"
        with (
            closing(_records(prior, c["base_sha"])) as base,
            closing(_records(changes, c["changes_sha"], changes=True)) as edits,
            candidate.open("xb") as dest,
        ):
            os.fchmod(dest.fileno(), 0o600)
            for row in _merged(base, edits, result):
                data = row_bytes(row) + b"\n"
                hasher.update(data)
                dest.write(data)
                count += 1
            _require(count == c["rows"] and hasher.hexdigest() == c["content_sha"], "CENSUS_MISMATCH")
            dest.flush()
            os.fsync(dest.fileno())
        os.link(candidate, output)  # Atomic create, including when a concurrent writer wins.
    return dict(result, rows=count, content_sha=hasher.hexdigest())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("prior", "changes", "output", "confirmation"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--cutoff-utc", required=True)
    args = parser.parse_args(argv)
    try:
        _require(args.confirmation.is_file() and not args.confirmation.is_symlink(), "INVALID_INPUT")
        with args.confirmation.open("rb") as src:
            raw = src.read(_MAX + 1)
        _require(len(raw) <= _MAX, "INVALID_CONFIRMATION")
        result = rebuild(
            args.prior,
            args.changes,
            args.output,
            scope=args.scope,
            cutoff_utc=args.cutoff_utc,
            confirmation=strict_loads(raw),
        )
    except (ValueError, OSError, TypeError, OverflowError):
        print("ORDER_REFRESH_REJECTED", file=sys.stderr)
        return 2
    print(canonical_bytes(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
