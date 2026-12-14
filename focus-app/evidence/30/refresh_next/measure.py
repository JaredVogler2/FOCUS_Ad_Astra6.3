"""Compare two local SQLite refresh paths against a separately generated full cut."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from hashlib import file_digest, sha256
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.data.fullscale_fixture import build_fleet
from focus.data.source_values import row_bytes
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance

from ..delta_next import mixed
from ..delta_next.measure import NAME, SPEC, timer

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def _fingerprints():
    files = (
        "tools/order_history.py",
        "tools/order_delta.py",
        "evidence/30/delta_next/mixed.py",
        "evidence/30/delta_next/measure.py",
        "evidence/30/refresh_next/measure.py",
    )
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in files}


def _full_file(path, source, later):
    """Build full import bytes without reading the change file, cache or either export.

    Use original order numbers to preserve clocks, independently of the station
    release arithmetic in mixed._reference. Keep one line's keys at a time.
    """
    previous = groupby(source.iter_rows(NAME), lambda row: row["LINE_NUMBER"])
    current = mixed._by_line(later.iter_rows(NAME))
    with path.open("xb") as out:
        for (old_line, old_rows), (line, records) in zip(previous, current, strict=True):
            if old_line != line:
                raise ValueError("AIRCRAFT_ORDER_CHANGED")
            clocks = {r["SHOP_ORDER_IDENTIFIER"]: r["LOAD_TIMESTAMP"] for r in old_rows}
            for key in sorted(records):
                item = records[key]
                clock = clocks.get(item["SHOP_ORDER_IDENTIFIER"])
                # The raw demo prior has second precision. Mixed orders use milliseconds.
                item["LOAD_TIMESTAMP"] = clock + ".000" if clock else mixed.NEW
                if (row := mixed._edit(item)) is not None:
                    out.write(row_bytes(row) + b"\n")


def _readback(path):
    with path.open("rb") as src:
        return file_digest(src, "sha256").hexdigest()


def _prepare(folder, aircraft):
    elapsed = {}
    with timer(elapsed, "setup"):
        spec = replace(SPEC, aircraft=aircraft)
        source = build_fleet(spec)
        later = build_fleet(spec, cutoff=source.cutoff + timedelta(days=1))
        inventory = source.inventory_summary()
        stations = {line["line"]: line["stations"] for line in inventory["lines"]}
    with timer(elapsed, "prior_and_changes"):
        releases = source.iter_arrivals(source.cut_date, later.cut_date)
        prior_sha, changes_sha = mixed._prepare(
            folder, source.iter_rows(NAME), (r for n, r in releases if n == NAME)
        )
    with timer(elapsed, "independent_confirmation"):
        rows, expected = mixed._reference(later, stations)
    with timer(elapsed, "generate_full_import"):
        _full_file(folder / "full", source, later)
    with timer(elapsed, "check_full_import"):
        if _readback(folder / "full") != expected:
            raise ValueError("BAD_INDEPENDENT_IMPORT")
    shared = {"dataset": NAME, "scope": mixed.SCOPE}
    base = dict(
        shared,
        rows=inventory["all_jobs"],
        cutoff_utc=source.cutoff.isoformat().replace("+00:00", "Z"),
        content_sha=prior_sha,
    )
    full = dict(
        shared,
        rows=rows,
        cutoff_utc=later.cutoff.isoformat().replace("+00:00", "Z"),
        content_sha=expected,
    )
    changes = dict(
        full, base_cutoff_utc=base["cutoff_utc"], base_sha=prior_sha, changes_sha=changes_sha
    )
    sizes = {name: (folder / name).stat().st_size for name in ("prior", "changes", "full")}
    return {"base": base, "changes": changes, "full": full, "bytes": sizes, "timings": elapsed}


def _trial(root, inputs, *, full_first):
    from tools.order_history import apply, export, initialize, reconcile

    timings, results, sizes, hashes = {}, {}, {}, {}
    with TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp)
        history, fresh = folder / "history.db", folder / "fresh.db"

        def step(key, operation, db, expected, path=None):
            confirmation = inputs[expected]
            options = {"cutoff_utc": confirmation["cutoff_utc"], "scope": mixed.SCOPE}
            if operation in (apply, initialize, reconcile):
                options["confirmation"] = confirmation
            with timer(timings, key):
                result = operation(db, *([path] if path else []), **options)
            if (
                result["approved_stage_receipt"] is not False
                or result["rows"] != confirmation["rows"]
                or result["content_sha"] != confirmation["content_sha"]
            ):
                raise ValueError("UNCONFIRMED_RESULT")
            results[key] = result
            sizes[key] = (path if operation is export else db).stat().st_size
            if operation is export:
                with timer(timings, key + "_readback"):
                    hashes[key] = _readback(path)
                if hashes[key] != confirmation["content_sha"]:
                    raise ValueError("STORED_BYTES_CHANGED")

        def updated_history():
            step("apply", apply, history, "changes", root / "changes")
            step("export_changed", export, history, "full", folder / "changed")

        def full_import():
            step("reimport", initialize, fresh, "full", root / "full")
            step("export_fresh", export, fresh, "full", folder / "fresh")

        step("initialize", initialize, history, "base", root / "prior")
        for exercise in (
            (full_import, updated_history) if full_first else (updated_history, full_import)
        ):
            exercise()
        # Separate checks after both paths. Time an extra reconciliation to expose
        # full-database scan cost, and verify the previous cut remains exportable.
        step("reconcile", reconcile, history, "full")
        step("export_prior", export, history, "base", folder / "old")
        with closing(sqlite3.connect(history.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            total, active = db.execute(
                "SELECT count(*), sum(valid_to_utc IS NULL) FROM versions"
            ).fetchone()
    return {
        "full_first": full_first,
        "timings": timings,
        "result": results,
        "bytes": sizes,
        "readback_sha": hashes,
        "versions": {"retained": total, "active": active},
    }


def run(folder, *, aircraft=50, repeats=3):
    before = _fingerprints()
    inputs = _prepare(folder, aircraft)
    trials = [_trial(folder, inputs, full_first=bool(i % 2)) for i in range(repeats)]
    if before != _fingerprints():
        raise ValueError("BENCHMARK_CODE_CHANGED")
    return dict(
        synthetic=True,
        aircraft=aircraft,
        sqlite=sqlite3.sqlite_version,
        fingerprints=before,
        inputs=inputs,
        trials=trials,
        peak_rss_mib=peak_rss_mb(),
        **provenance(),
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), sort_keys=True, indent=2))
