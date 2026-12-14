"""Synthetic producer experiment. No workplace data, SQL writes or planning authority."""

import json
from datetime import timedelta
from hashlib import file_digest, sha256
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes
from focus.data.fullscale_fixture import build_fleet
from focus.data.registry import REGISTRY
from focus.data.source_values import canonical_row, capture_converter, row_bytes
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tools.order_delta import rebuild

from .measure import NAME, SPEC, timer

SCOPE = "SITE=DEMO;PROGRAM=787"
NEW = "2026-10-27T05:35:00.000"


def _by_line(rows):
    """Buffer at most one aircraft. Inputs have distinct keys and arrive in line order."""
    convert = capture_converter()
    for line, group in groupby(rows, lambda row: row["LINE_NUMBER"]):
        records = {}
        for raw in group:
            item, issues = canonical_row(REGISTRY[NAME], raw, convert=convert)
            key = item["SHOP_ORDER_IDENTIFIER"].encode("utf-16-le")
            if issues or key in records:
                raise ValueError("BAD_SYNTHETIC_ORDER")
            records[key] = item
        yield line, records


def _edit(row):
    # Exercise two complete-row event types on orders known to be visible at the first cut.
    if row["LINE_NUMBER"] > 1210:
        return row
    ordinal = (row["RECORD_KEY"] - 1) % 7500
    if ordinal == 4499 and row["LINE_NUMBER"] <= 1203:
        return None
    if ordinal < 50:
        return dict(
            row,
            LOAD_TIMESTAMP=NEW,
            ACT_START="2026-10-26T06:15:00",
            ACT_COMP="2026-10-26T08:45:00",
            SHOP_ORDER_STATUS="COMPLETE",
        )
    return row


def _prepare(folder, prior, new_rows):
    prior_hash, changes_hash = sha256(), sha256()
    additions = iter(_by_line(new_rows))
    extra = next(additions, None)
    with (folder / "prior").open("xb") as base, (folder / "changes").open("xb") as edits:
        for line, old in _by_line(prior):
            incoming = {}
            if extra and extra[0] == line:
                incoming = extra[1]
                extra = next(additions, None)
            if incoming.keys() & old.keys():
                raise ValueError("DUPLICATE_RELEASE")
            for key in sorted(old.keys() | incoming.keys()):
                if key in old:
                    row = old[key]
                    data = row_bytes(row)
                    base.write(data + b"\n")
                    prior_hash.update(data + b"\n")
                    after = _edit(row)
                    if after == row:
                        continue
                    operation = "DELETE" if after is None else "UPDATE"
                    before = sha256(data).hexdigest()
                else:
                    row = incoming[key]
                    operation, before, after = "INSERT", None, dict(row, LOAD_TIMESTAMP=NEW)
                change = (
                    canonical_bytes(
                        {
                            "op": operation,
                            "line": line,
                            "soi": row["SHOP_ORDER_IDENTIFIER"],
                            "before_sha": before,
                            "row": after,
                        }
                    )
                    + b"\n"
                )
                edits.write(change)
                changes_hash.update(change)
        if extra:
            raise ValueError("MISSING_RELEASE_GROUP")
    return prior_hash.hexdigest(), changes_hash.hexdigest()


def _reference(source, old):
    # Generate an independent full list. In this test the producer retains the actual
    # load timestamp on unchanged orders and stamps new orders at the new load.
    ref = sha256()
    total = 0
    for line, records in _by_line(source.iter_rows(NAME)):
        slots = old[line]
        for key in sorted(records):
            item = records[key]
            ordinal = (item["RECORD_KEY"] - 1) % 7500
            if ordinal < 4500:
                existed = bool(slots[ordinal // 1125]["baseline_jobs"])
            else:
                offset = ordinal - 4500
                for position, size in enumerate((300, 300, 1200, 1200)):
                    if offset < size:
                        existed = offset % 4 < slots[position]["rework_jobs"] * 4 // size
                        break
                    offset -= size
            row = _edit(dict(item, LOAD_TIMESTAMP="2026-10-26T05:35:00.000" if existed else NEW))
            if row:
                ref.update(row_bytes(row) + b"\n")
                total += 1
    return total, ref.hexdigest()


def run(folder):
    timings = {}
    with timer(timings, "setup"):
        source = build_fleet(SPEC)
        later = build_fleet(SPEC, cutoff=source.cutoff + timedelta(days=1))
        prior = {r["line"]: r["stations"] for r in source.inventory_summary()["lines"]}
    with timer(timings, "prepare_local_inputs"):
        releases = source.iter_arrivals(source.cut_date, later.cut_date)
        base, changes = _prepare(folder, source.iter_rows(NAME), (r for n, r in releases if n == NAME))
    with timer(timings, "independent_full"):
        rows, expected = _reference(later, prior)
    confirmation = {
        "dataset": NAME,
        "scope": SCOPE,
        "base_cutoff_utc": "2026-10-26T09:40:00Z",
        "cutoff_utc": "2026-10-27T09:40:00Z",
        "base_sha": base,
        "changes_sha": changes,
        "rows": rows,
        "content_sha": expected,
    }
    output = folder / "orders"
    with timer(timings, "verify_and_write"):
        result = rebuild(
            folder / "prior",
            folder / "changes",
            output,
            scope=SCOPE,
            cutoff_utc=confirmation["cutoff_utc"],
            confirmation=confirmation,
        )
    with timer(timings, "readback"), output.open("rb") as stored:
        if file_digest(stored, "sha256").hexdigest() != expected:
            raise ValueError("STORED_BYTES_CHANGED")
    return dict(
        synthetic=True,
        timings=timings,
        confirmation=confirmation,
        result=result,
        sizes={f.name: f.stat().st_size for f in folder.iterdir()},
        implementation_sha=sha256(Path("tools/order_delta.py").read_bytes()).hexdigest(),
        experiment_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
        peak_rss_mib=peak_rss_mb(),
        **provenance(),
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), sort_keys=True, indent=2))
