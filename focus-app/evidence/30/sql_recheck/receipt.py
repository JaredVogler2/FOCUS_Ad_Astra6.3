"""Join trusted private JUnit files to an explicit, clean synthetic checkout."""

import json
import sys
from collections import Counter
from pathlib import Path

from ..recheck.summarize import summary

PHASES = ("rehearsal", "league", "reads", "analytics")


def collect(checkout, folder):
    source = json.loads((folder / "source.json").read_text())
    compare = json.loads((folder / "comparison.log").read_text())
    if source["dirty"] is not False or compare != {
        "matching_tables": 7,
        "matching_projection_rows": 56021,
    }:
        raise ValueError("Unexpected SQL comparison")
    results = {}
    totals = Counter()
    seen = set()
    for phase in PHASES:
        if (folder / f"{phase}.exit").read_text().strip() != "0":
            raise ValueError("Incomplete SQL phase", phase)
        reports = [summary(checkout, p) for p in (folder / phase).glob("*.xml")]
        if not reports:
            raise ValueError("Missing SQL results", phase)
        for item in reports:
            digest = item["junit_sha256"]
            if item["commit"] != source["commit"] or digest in seen:
                raise ValueError("Unmatched checkout or repeated report")
            seen.add(digest)
            totals.update(item["totals"])
        results[phase] = sorted(reports, key=lambda r: r["junit_sha256"])
    return {"checkout": source["commit"], "results": results, "totals": totals, "compare": compare}


if __name__ == "__main__":
    print(json.dumps(collect(*map(Path, sys.argv[1:])), sort_keys=True, indent=2))
