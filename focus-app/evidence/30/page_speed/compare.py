"""Read-only paired timings for checked fixture pages and projection manifests.

Run with a synthetic SnapshotPages revision directory or omit it to generate
a small, deterministic sample of the same layouts in a temporary directory.
The control tree is the focus-app directory of the aa2143e checkout.
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections
from focus.data.fixture_display import _pages

_CONTROL = {
    "fixture_pages": "22c3bb9fd8abffccddeedb4bc1d04316cc83f6871701a3254f4515005479bf33",
    "projections": "19000f9f391b85583a7d492cf8293bf2f899f9e7b70b74690bd64e673e36854d",
}
_TABLES = ("Edge", "Phase", "Job", "RoleDemand", "ReworkLink", "JobRequirement", "PoolMember")
_PAIRS = 10


def _baseline(app):
    modules = {}
    for name, digest in _CONTROL.items():
        path = app / "focus" / "data" / (name + ".py")
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Expected aa2143e version of {name}")
        spec = spec_from_file_location("_baseline_" + name, path)
        module = module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        modules[name] = module
    old = modules["projections"]
    old.SnapshotPages = modules["fixture_pages"].SnapshotPages
    return old


def _existing(folder):
    # No fixture transaction or locks. Recheck the exact worker revision
    # and page references, sample full pages at each quarter of the table.
    head = strict_loads((folder / "HEAD").read_bytes())
    raw = (folder / (head["sha"] + ".json")).read_bytes()
    assert sha256(raw).hexdigest() == head["sha"]
    payload = strict_loads(raw)["payload"]
    state = payload["state"]
    assert state["fields"]["Namespace"] == "FIXTURE"
    tables = state["projection_pages"]["tables"]
    selected = {}
    for suffix in _TABLES:
        name = "focus.Snapshot" + suffix
        refs = tables[name]
        selected[name] = [refs[i * len(refs) // 4] for i in range(4)]
    return (
        payload["scope"],
        selected,
        {
            "kind": "synthetic_snapshot",
            "revision": head["sha"],
            "pages": sum(len(t) for t in tables.values()),
            "page_bytes": sum(r["bytes"] for t in tables.values() for r in t),
            "jobs": sum(r["count"] for r in tables["focus.SnapshotJob"]),
        },
    )


def _generated(folder):
    from tests.unit.test_fixture_projection_fastpath import SID, _scalar

    selected = {}
    for suffix in _TABLES:
        name = "focus.Snapshot" + suffix
        row = {field.name: _scalar(field) for field in projections._fields(name)}
        # These layouts have a leading digest identifier after SnapshotId.
        first = projections._keys()[name][1]
        assert type(row[first]) is str
        rows = {name: [row | {first: f"SYN-{i:064x}"} for i in range(1024)]}
        selected[name] = list(_pages(folder, projections.projection_fixture_rows(rows)[name]))
    return "artifact:" + SID, selected, {"kind": "generated_layouts"}


def _prepare(module, name, records, sid):
    columns = module._wire_columns(name)
    for row in module._ordered_records(name, records):
        yield module._plain_row(module._typed(name, row, sid), columns)


def _time(operations):
    # Alternate execution order. The first pair is a warm-up for both.
    cpu = {variant: [] for variant in operations}
    wall = {variant: [] for variant in operations}
    for pair in range(_PAIRS + 1):
        for variant in operations if pair % 2 else reversed(operations):
            start, clock = process_time_ns(), monotonic_ns()
            output = operations[variant]()
            elapsed = monotonic_ns() - clock
            consumed = process_time_ns() - start
            if pair:
                cpu[variant].append(consumed)
                wall[variant].append(elapsed)
            del output
    return {
        "cpu_ns": cpu,
        "wall_ns": wall,
        "median_cpu_ns": {variant: median(vals) for variant, vals in cpu.items()},
        "median_wall_ns": {variant: median(vals) for variant, vals in wall.items()},
        "candidate_cpu_wins": sum(x > y for x, y in zip(cpu["control"], cpu["candidate"], strict=True)),
    }


def run(folder, old, generated):
    slot, selected, origin = _generated(folder) if generated else _existing(folder)
    index = {"schema_version": 1, "tables": selected}
    modules = {"control": old, "candidate": projections}
    builds = {k: mod.SnapshotPages(folder, slot, index) for k, mod in modules.items()}
    current = builds["candidate"]
    sid = current.sid
    materialized = {name: list(rows) for name, rows in current.items()}
    assert all(len(rows) == 1024 for rows in materialized.values())
    manifest = projections.projection_manifest(materialized)
    proof = canonical_bytes(manifest)
    for variant, pages in builds.items():
        mod = modules[variant]
        assert pages.index() == index
        assert canonical_bytes(mod.projection_manifest(pages)) == proof
        typed = mod.projection_manifest(materialized)
        assert canonical_bytes(typed) == proof
        mod.verify_projections(pages, sid, typed)
        for name, records in materialized.items():
            written = list(_prepare(mod, name, records, sid))
            assert (
                canonical_bytes(written)
                == canonical_bytes(records)
                == canonical_bytes(list(pages[name]))
            )
            for i, ref in enumerate(selected[name]):
                raw = canonical_bytes(written[i * 256 : (i + 1) * 256])
                assert sha256(raw).hexdigest() == ref["sha"] and len(raw) == ref["bytes"]
    reads = _time(
        {
            k: lambda pages=v: sum(1 for table in pages.values() for _ in table)
            for k, v in builds.items()
        }
    )
    verify = _time(
        {k: lambda mod=modules[k], pages=v: mod.projection_manifest(pages) for k, v in builds.items()}
    )
    prepare = _time(
        {
            k: lambda mod=mod: sum(
                1 for name, rows in materialized.items() for _ in _prepare(mod, name, rows, sid)
            )
            for k, mod in modules.items()
        }
    )
    return {
        "synthetic": True,
        "origin": origin,
        "pairs": _PAIRS,
        "first_variant_in_timed_pairs": "control",
        "sample_rows": sum(len(rows) for rows in materialized.values()),
        "sample_bytes": sum(r["bytes"] for refs in selected.values() for r in refs),
        "sample_page_count": sum(map(len, selected.values())),
        "table_names": sorted(selected),
        "sample_manifest_sha256": manifest.sha256,
        "sample_index_sha256": sha256(canonical_bytes(index)).hexdigest(),
        "canonical_bytes_verified": True,
        "page_read_only": reads,
        "page_read_and_manifest": verify,
        "prepare_sql_rows_for_writer_only": prepare,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "address_limit": resource.getrlimit(resource.RLIMIT_AS)[0],
        "python": sys.version.split()[0],
        "control": _CONTROL,
        "sources": {
            name: sha256(Path(name).read_bytes()).hexdigest()
            for name in (
                "focus/codec.py",
                "focus/data/fixture_store.py",
                "focus/data/fixture_display.py",
                "focus/data/fixture_pages.py",
                "focus/data/projections.py",
                "focus/data/sql.py",
                "evidence/30/page_speed/compare.py",
            )
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("--snapshot-directory", type=Path)
    args = parser.parse_args()
    baseline = _baseline(args.control)
    if args.snapshot_directory:
        result = run(args.snapshot_directory, baseline, False)
    else:
        with TemporaryDirectory() as tmp:
            result = run(Path(tmp), baseline, True)
    print(json.dumps(result, sort_keys=True, indent=2))
