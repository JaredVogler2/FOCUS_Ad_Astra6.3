"""Synthetic transport stress test with counts from the schema, no real jobs."""

import json
import resource
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.pnet_export import export_rows
from tools.pnet_preload import check, prepare

from .compare import CUT, REVISION, SCOPE, measure

COUNTS = {
    "FINISH <= START": 290118,
    "FINISH <= FINISH": 1929,
    "START <= START": 1747,
    "START <= FINISH": 5,
    "CONCURRENT": 581,
    "NON-CONCURRENT": 561,
}


def stream():
    n = sum(COUNTS.values())
    i = 0
    for relation, count in COUNTS.items():
        for _ in range(count):
            # Interleave models, hardness and sort order. These are opaque IDs,
            # not a graph intended for aircraft scheduling.
            j = (i * 37) % n
            yield {
                "MINOR_MODEL": str(8 + j % 3),
                "PREDECESSOR_SOI": f"SYNTH-{j:010}",
                "SUCCESSOR_SOI": f"SYNTH-{j + 3:010}",
                "RELATIONSHIP_TYPE": relation,
                "IS_HARD": "Y" if j < 96690 else "N",
                "OFFSET_MINUTES": 0,
                "LOAD_TIMESTAMP": "2026-10-26T05:35:00",
            }
            i += 1


def main():
    with TemporaryDirectory() as tmp:
        out = Path(tmp) / "export"
        doc, export = measure(
            export_rows,
            stream(),
            out,
            source_timezone="America/New_York",
            captured_at_utc="2026-10-26T09:40:00Z",
            expected_rows=sum(COUNTS.values()),
        )
        pin, cold = measure(
            prepare,
            out,
            manifest_sha=sha256((out / "manifest.json").read_bytes()).hexdigest(),
            scope=SCOPE,
            upstream_revision=REVISION,
        )
        # Simulated upstream answer only. Never use a local artifact to certify itself in production.
        confirmation = {
            "scope": SCOPE,
            "upstream_revision": REVISION,
            "confirmed_at_utc": CUT,
            "rows": doc["rows"],
            "content_sha": doc["content_sha"],
        }
        checks = []
        for _ in range(5):
            marker, sample = measure(
                check, out, binding_sha=pin, scope=SCOPE, cutoff_utc=CUT, confirmation=confirmation
            )
            checks.append(sample)
        print(
            json.dumps(
                {
                    "synthetic": True,
                    "benchmark": "schema volume only, generated pairs and simulated confirmation",
                    "relation_counts": COUNTS,
                    "rows": doc["rows"],
                    "marker": marker,
                    "file_bytes": {p.name: p.stat().st_size for p in out.iterdir()},
                    "export": export,
                    "prepare_after_export": cold,
                    "checks": checks,
                    "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                },
                sort_keys=True,
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
