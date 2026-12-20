"""Research-only producer and receiver for one complete master-order interval."""

import os
import secrets
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.datasets import _Rows
from focus.data.source_values import canonical_row, capture_converter, row_bytes
from tools import order_history, order_refresh
from tools.benchmark_cycle import _require
from tools.order_delta import _SPEC, _key, _records

from ..verified_refresh.study import _stamp, _write
from .scenario import CUTOFF, NEXT, REISSUED, RETRO, WITHDRAWN, Cut

GENERATION = "synthetic-shift-v1"
NORMAL = ("full", "changes", "reuse")
RECOVERY = "bad-delta"
ARMS = (*NORMAL, RECOVERY)
MODES = {"prior": "full", "changes": "changes", "reuse": "changes", RECOVERY: "full_recovery"}


def producer(size, scenario):
    """Regenerate the independent producer's state. Charge this even on a quiet cut."""
    convert = capture_converter()
    rows = {}
    for raw in Cut(size, scenario).iter_rows(_SPEC.name):
        row, issues = canonical_row(_SPEC, raw, convert=convert)
        key = _key(row["LINE_NUMBER"], row["SHOP_ORDER_IDENTIFIER"])
        _require(not issues and key not in rows, "AMBIGUOUS_ORDER")
        rows[key] = row
    _require(len(rows) == size, "INCOMPLETE_ORDER_CUT")
    return rows


def interval(prior, current):
    incoming = current.keys() - prior.keys()
    outgoing = prior.keys() - current.keys()
    matched = prior.keys() & current.keys()
    updates = {k for k in matched if prior[k] != current[k]}
    key = _key(*RETRO)
    _require(
        {k[0] for k in incoming} == {1201, 1250}
        and {k[0] for k in outgoing} == {1201, 1251}
        and _key(1201, WITHDRAWN) in outgoing
        and _key(1201, REISSUED) in incoming
        and key in updates
        and prior[key]["LOAD_TIMESTAMP"] == current[key]["LOAD_TIMESTAMP"]
        and prior[key]["SHOP_ORDER_DESCRIPTION"] != current[key]["SHOP_ORDER_DESCRIPTION"],
        "MISSING_CHANGE_CASE",
    )
    return {
        "inserted": len(incoming),
        "deleted": len(outgoing),
        "updated": len(updates),
        "unchanged": len(matched - updates),
        "new_line": 1250,
        "departed_line": 1251,
        "withdrawn": WITHDRAWN,
        "backdated": True,
    }


def _db(root, scope, base):
    return (
        root / content_sha256((scope, GENERATION, order_refresh.SCHEMA)) / (base.history_id + ".sqlite")
    )


def _write_state(path, content):
    with path.open("xb") as output:
        os.fchmod(output.fileno(), 0o600)
        output.write(content)
        output.flush()
        os.fsync(output.fileno())


def _rebuild(out, census, path):
    """Feed the actual reconstructed rows into admission, retaining SQL schema and source checks."""
    restored = _Rows(_SPEC)
    for (_, row), expected in zip(_records(path, census["content_sha"]), out.rows, strict=True):
        _require(row_bytes(row) == row_bytes(expected), "RECONSTRUCTION_MISMATCH")
        restored.add(row, ())
    _require(restored.hasher.hexdigest() == out.content_sha and restored.count == census["rows"])
    return replace(out, rows=tuple(restored.rows))


def refresh(out, *, scope, root, clock, first_pull, size, scenario, arm):
    """The live path never enters this experiment. Full uses the ordinary SQL capture."""
    prior = scenario == "prior"
    _require(
        out.dataset == _SPEC.name
        and out.status == "ROWS"
        and not out.errors
        and len(out.rows) == size
        and out.columns == _SPEC.projection
        and (arm == "prior" if prior else arm in ARMS and scenario in ("quiet", "high"))
        and clock.cut == (CUTOFF if prior else NEXT)
        and first_pull <= clock.now()
        and root.is_dir()
        and not root.is_symlink(),
        "INVALID_SHIFT",
    )
    if arm == "full":
        return out, {"mode": "direct_sql", "rows": size, "content_sha": out.content_sha}
    begin = perf_counter_ns()
    state = root / "base.json"
    secret = root / "exchange.key"
    if prior:
        _write_state(secret, secrets.token_bytes(32))
    _require(not secret.is_symlink() and secret.stat().st_mode & 0o077 == 0)
    key = secret.read_bytes()
    base = None if prior else order_refresh.Base(**strict_loads(state.read_bytes()))
    stamp = _stamp(clock.cut)
    frozen = {
        "scope": scope,
        "generation": GENERATION,
        "cutoff_utc": stamp,
        "revisions": dict.fromkeys(order_refresh.FEEDS, 1 if prior else 2),
    }
    census = {
        "scope": scope,
        "cutoff_utc": stamp,
        "dataset": _SPEC.name,
        "rows": len(out.rows),
        "content_sha": out.content_sha,
    }
    with TemporaryDirectory(dir=root) as directory:
        folder = Path(directory)
        transfer = folder / "exchange"
        rows = producer(size, scenario)
        before = None if prior else producer(size, "prior")
        changes = None if prior else interval(before, rows)
        digest = _write(transfer, rows, before)
        params = {"full": transfer} if prior else {"base": base, "changes": transfer}
        edits = {} if prior else {"changes_sha": digest, "prior": base.proof_sha, "lower_revision": 1}
        proof = order_refresh.confirm(
            key,
            **frozen,
            census=census,
            first_pull_utc=_stamp(first_pull),
            captured_at_utc=_stamp(clock.now()),
            **edits,
        )
        wire = transfer.stat().st_size
        if arm == RECOVERY:
            # Lose the last edit in transit. The entire attempt remains on this clock.
            with transfer.open("r+b") as stream:
                stream.truncate(wire - 1)
            params["full"] = folder / "fallback"
            _write(params["full"], rows)
            wire += params["full"].stat().st_size
        del before, rows
        sent = perf_counter_ns()
        current, receipt = order_refresh.refresh(root, key, proof, **frozen, **params)
        _require(receipt["mode"] == MODES[arm] and receipt["content_sha"] == out.content_sha)
        if prior:
            _write_state(state, canonical_bytes(asdict(current)))
        else:
            # Preserve the independent previous version even through exceptional recovery.
            check = order_history.reconcile(
                _db(root, scope, base), scope=scope, cutoff_utc=_stamp(CUTOFF)
            )
            _require(check["content_sha"] == producer_digest(root, scope, base, key))
        applied = perf_counter_ns()
        target = folder / "verified"
        result = order_history.export(_db(root, scope, current), target, scope=scope, cutoff_utc=stamp)
        _require(result["content_sha"] == out.content_sha and result["rows"] == size)
        captured = _rebuild(out, census, target)
        finished = perf_counter_ns()
        return captured, {
            **receipt,
            "changes": changes,
            "payload_bytes": wire,
            "proof_bytes": len(proof),
            "full_bytes": target.stat().st_size,
            "producer_us": (sent - begin) // 1000,
            "apply_and_check_us": (applied - sent) // 1000,
            "reconstruct_us": (finished - applied) // 1000,
        }


def producer_digest(root, scope, base, key):
    proof = _db(root, scope, base).with_name(base.proof_sha + ".cut").read_bytes()
    _require(sha256(proof).hexdigest() == base.proof_sha)
    body = order_refresh._authenticate(key, proof)
    _require(body["scope"] == scope and body["cutoff_utc"] == _stamp(CUTOFF))
    return body["census"]["content_sha"]
