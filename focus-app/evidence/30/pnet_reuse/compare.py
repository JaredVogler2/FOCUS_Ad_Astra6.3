"""Local producer only. Independent confirmation is simulated, with no network I/O."""

import json
import platform
import resource
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

from focus.simulation.production_workload import build_workload
from tools.pnet_export import export_rows
from tools.pnet_preload import check, prepare

SCOPE = "SITE=DEMO;PROGRAM=787"
REVISION = "synthetic-1"
CUT = "2026-10-26T17:40:00Z"


def source():
    workload = build_workload({1201 + i: (8, 9, 10)[i % 3] for i in range(50)})
    for row in workload.iter_pnet_rows():
        model = row.pop("PRED_MINOR_MODEL")
        if model != row.pop("SUC_MINOR_MODEL"):
            raise ValueError("Expected matching template endpoints")
        yield row | {"MINOR_MODEL": model}


def measure(fn, *args, **kwargs):
    cpu, start = process_time_ns(), monotonic_ns()
    value = fn(*args, **kwargs)
    return value, {"wall_ms": (monotonic_ns() - start) / 1e6, "cpu_ms": (process_time_ns() - cpu) / 1e6}


def main():
    # Use an independently recorded source digest from the cold export benchmark.
    reference = json.loads(Path("evidence/30/pnet_export/results.json").read_text())
    confirmation = {
        "scope": SCOPE,
        "upstream_revision": REVISION,
        "confirmed_at_utc": CUT,
        "rows": reference["manifest"]["rows"],
        "content_sha": reference["fixture_reader_sha"],
    }
    with TemporaryDirectory() as tmp:
        out = Path(tmp) / "exchange"
        doc = export_rows(
            source(),
            out,
            source_timezone="America/New_York",
            captured_at_utc="2026-10-26T09:40:00Z",
            expected_rows=confirmation["rows"],
        )
        pin, cold = measure(
            prepare,
            out,
            manifest_sha=sha256((out / "manifest.json").read_bytes()).hexdigest(),
            scope=SCOPE,
            upstream_revision=REVISION,
        )
        checks = []
        for _ in range(11):
            marker, sample = measure(
                check, out, binding_sha=pin, scope=SCOPE, cutoff_utc=CUT, confirmation=confirmation
            )
            if (
                marker["content_sha"] != doc["content_sha"]
                or marker["latest_load_utc"] != doc["latest_load_utc"]
            ):
                raise RuntimeError("Changed payload or load clock")
            checks.append(sample)
        report = {
            "scope": "synthetic producer, local files, repeated warm checks, simulated confirmation",
            "python": platform.python_version(),
            "sources": {
                p: sha256(Path(p).read_bytes()).hexdigest()
                for p in (
                    "focus/data/pnet_generation.py",
                    "tools/pnet_preload.py",
                    "tools/pnet_export.py",
                )
            },
            "rows": doc["rows"],
            "model_counts": doc["model_counts"],
            "marker": marker,
            "file_bytes": {p.name: p.stat().st_size for p in out.iterdir()},
            "prepare_once_after_export": cold,
            "checks": checks,
            "check_median": {k: median(c[k] for c in checks) for k in ("cpu_ms", "wall_ms")},
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
        print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
