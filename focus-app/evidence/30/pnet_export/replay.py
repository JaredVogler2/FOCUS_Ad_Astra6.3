"""Measure only local synthetic PNET export, verification and fixture readback."""

import json
import platform
import resource
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

from focus.data.datasets import FixtureDatasetReader
from focus.simulation.production_workload import build_workload
from tools.pnet_export import SPEC, export_rows

CUT = "2026-10-26T09:40:00Z"


def pairs(workload):
    for row in workload.iter_pnet_rows():
        model = row.pop("PRED_MINOR_MODEL")
        if model != row.pop("SUC_MINOR_MODEL"):
            raise RuntimeError("Synthetic workload requires equal endpoint models")
        yield row | {"MINOR_MODEL": model}


def main():
    # Only the three PNET templates are generated. There is no scheduling here.
    workload = build_workload({1201 + i: (8, 9, 10)[i % 3] for i in range(50)})
    counts = Counter(str(model) for model in workload.templates for _ in workload.iter_network(model))
    with TemporaryDirectory() as directory:
        out = Path(directory) / "local"
        cpu, start = process_time_ns(), monotonic_ns()
        result = export_rows(
            pairs(workload),
            out,
            source_timezone="America/New_York",
            captured_at_utc=CUT,
            expected_rows=sum(counts.values()),
        )
        export_seconds = {
            "cpu": (process_time_ns() - cpu) / 1e9,
            "wall": (monotonic_ns() - start) / 1e9,
        }
        export_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        capture = FixtureDatasetReader().capture(SPEC, out, datetime.fromisoformat(CUT))
        if (
            capture.status != "ROWS"
            or capture.errors
            or capture.content_sha != result["content_sha"]
            or len(capture.rows) != result["rows"]
            or result["model_counts"] != counts
        ):
            raise RuntimeError("Fixture capture differs from producer")
        report = {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "synthetic": True,
            "benchmark": "one local PNET export including replay, excluding generation of the initial network and subsequent fixture reader",
            "source_sha": sha256(Path("tools/pnet_export.py").read_bytes()).hexdigest(),
            "workload_sha": sha256(
                Path("focus/simulation/production_workload.py").read_bytes()
            ).hexdigest(),
            "manifest": result,
            "fixture_reader_sha": capture.content_sha,
            "file_bytes": {p.name: p.stat().st_size for p in out.iterdir()},
            "export_seconds": export_seconds,
            "peak_rss_through_export_kib": export_rss,
            "peak_rss_through_readback_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
        print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
