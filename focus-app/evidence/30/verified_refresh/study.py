"""Synthetic order exchange, followed by the same independently seeded SQL source."""

import argparse
import os
import secrets
import sys
import traceback
from contextlib import nullcontext
from dataclasses import asdict
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data import sql_capture
from focus.data.fullscale_fixture import build_staggered_fixture
from focus.data.scale_fixture import CUTOFF, SEED
from focus.data.source_store import Sources
from focus.data.source_values import canonical_row, capture_converter, row_bytes
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools import order_history, order_refresh
from tools.benchmark_cycle import _require, _worker
from tools.order_delta import _SPEC, _key

from ..transport_next import compare

MODES = ("full", "changes", "stream", "both")


def _orders(cut):
    fixture = build_staggered_fixture(1, SEED, cutoff=cut, etrac_dates="complete")
    convert = capture_converter()
    rows = {}
    for raw in fixture.iter_rows(_SPEC.name):
        row, issues = canonical_row(_SPEC, raw, convert=convert)
        key = _key(row["LINE_NUMBER"], row["SHOP_ORDER_IDENTIFIER"])
        _require(not issues and key not in rows)
        rows[key] = row
    return rows


def _stamp(cut):
    return cut.isoformat().replace("+00:00", "Z")


def _write(path, rows, prior=None):
    delta = prior is not None
    with path.open("xb") as stream:
        for key in sorted(rows.keys() | prior.keys() if delta else rows):
            if not delta:
                stream.write(row_bytes(rows[key]) + b"\n")
                continue
            before, after = prior.get(key), rows.get(key)
            if before == after:
                continue
            stream.write(
                canonical_bytes(
                    {
                        "line": key[0],
                        "soi": key[1].decode("utf-16-le"),
                        "before_sha": sha256(row_bytes(before)).hexdigest() if before else None,
                        "op": "INSERT" if before is None else "DELETE" if after is None else "UPDATE",
                        "row": after,
                    }
                )
                + b"\n"
            )
    return sha256(path.read_bytes()).hexdigest()


def producer(folder, scope, delta):
    """The full confirmation regenerates the target, independently of the edit stream."""
    key = secrets.token_bytes(32)
    before = CUTOFF - timedelta(days=1)

    def frozen(cut, upper):
        return {
            "scope": scope,
            "generation": "study-v1",
            "cutoff_utc": _stamp(cut),
            "revisions": dict.fromkeys(order_refresh.FEEDS, upper),
        }

    def census(cut, rows, sha):
        return {
            "scope": scope,
            "dataset": _SPEC.name,
            "cutoff_utc": _stamp(cut),
            "rows": len(rows),
            "content_sha": sha,
        }

    started = perf_counter_ns()
    base = None
    if delta:
        prior = _orders(before)
        full = folder / "prior"
        digest = _write(full, prior)
        first = frozen(before, 1)
        history = order_refresh.confirm(
            key,
            **first,
            first_pull_utc=_stamp(before),
            captured_at_utc=_stamp(before),
            census=census(before, prior, digest),
        )
        base, _ = order_refresh.refresh(folder, key, history, **first, full=full)
    pull = perf_counter_ns()
    current = _orders(CUTOFF)
    exchange = folder / "exchange"
    digest = _write(exchange, current, prior if delta else None)
    produced = perf_counter_ns()
    # No use of the exchange, edit program or local database to confirm this census.
    independent = _orders(CUTOFF)
    h = sha256()
    for k in sorted(independent):
        h.update(row_bytes(independent[k]) + b"\n")
    expected = census(CUTOFF, independent, h.hexdigest())
    target = frozen(CUTOFF, 2)
    proof = order_refresh.confirm(
        key,
        **target,
        first_pull_utc=_stamp(CUTOFF),
        captured_at_utc=_stamp(CUTOFF),
        census=expected,
        lower_revision=1 if delta else None,
        prior=base.proof_sha if delta else None,
        changes_sha=digest if delta else None,
    )
    confirmed = perf_counter_ns()
    value, report = order_refresh.refresh(
        folder,
        key,
        proof,
        **target,
        base=base,
        changes=exchange if delta else None,
        full=None if delta else exchange,
    )
    read = perf_counter_ns()
    (db,) = folder.rglob(value.history_id + ".sqlite")
    order_history.export(db, folder / "result", scope=scope, cutoff_utc=_stamp(CUTOFF))
    _require(sha256((folder / "result").read_bytes()).hexdigest() == expected["content_sha"])
    exported = perf_counter_ns()
    return {
        "mode": report["mode"],
        "content_sha": expected["content_sha"],
        "rows": len(current),
        "bytes": exchange.stat().st_size,
        "full_bytes": (folder / "result").stat().st_size,
        "history_bytes": db.stat().st_size,
        "prior_setup_ns": pull - started,
        "extract_ns": produced - pull,
        "confirm_ns": confirmed - produced,
        "refresh_ns": read - confirmed,
        "export_ns": exported - read,
        "wall_ns": exported - pull,
    }


def worker(params):
    mode = params.pop("mode")
    _require(mode in MODES and params["role"] == "source" and params["step"] == "acquire_admit")
    with TemporaryDirectory(dir=params["runtime_dir"]) as tmp:
        exchange = producer(Path(tmp), params["scope"], mode in ("changes", "both"))
    original = Sources.put_dataset
    captures = {}

    def observe(self, ds, payload, **kwargs):
        _require(ds.name not in captures)
        receipt = strict_loads(kwargs["receipt"])
        captures[ds.name] = {
            "rows": ds.rows_captured,
            "status": ds.receipt_status,
            "content_sha": ds.content_sha,
            "schema_sha": ds.schema_sha,
            "query_sha": ds.query_sha,
            "hours": ds.freshness_hours,
            "maximum": kwargs["source_max_load_utc"],
            "errors": content_sha256(receipt["errors"]),
            "gzip_sha": sha256(payload).hexdigest() if payload else None,
        }
        if ds.name == _SPEC.name:
            _require((ds.rows_captured, ds.content_sha) == (exchange["rows"], exchange["content_sha"]))
        return original(self, ds, payload, **kwargs)

    enabled = mode in ("stream", "both")
    start = perf_counter_ns()
    with (
        patch.object(Sources, "put_dataset", observe),
        sql_capture.trial(spool_bytes=65536) if enabled else nullcontext() as trial,
    ):
        data, _ = _worker(params)
    end = perf_counter_ns()
    _require(set(captures) == order_refresh.FEEDS | {"team_inference"})
    _require(data["fleet_counts"]["all_jobs"] == exchange["rows"] == 4688)
    if enabled:
        _require(trial.rows == sum(captures[name]["rows"] for name in order_refresh.FEEDS))
    return {
        "mode": mode,
        "orders": exchange,
        "trial": asdict(trial) if enabled else None,
        "source_ns": end - start,
        "combined_ns": end - start + exchange["wall_ns"],
        "stages_ms": data["acquisition_stages_ms"],
        "inventory": data["fleet_counts"],
        "peak_mib": peak_rss_mb(),
        "feeds": captures,
    }


def run(mode):
    launch = compare._child

    def bound(request, *args, **kwargs):
        status, output = launch({**request, "mode": mode}, *args, **kwargs)
        if status == 0:
            result = strict_loads(output)
            if "error" in result:
                # Only the sanitized error code and frame names survive the source boundary.
                raise RuntimeError(result["error"], result["frames"])
        return status, output

    with patch.object(compare, "_child", bound):
        return compare.run(module="evidence.30.verified_refresh.study")


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = worker(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - redact all SQL and dataset values
            result = {
                "error": error_code(exc),
                "frames": [
                    (Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)
                ],
            }
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("mode", choices=MODES)
        result = run(parser.parse_args().mode)
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
