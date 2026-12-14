"""Measure a 50-line signed-in dashboard and check filtered results against the full history."""

import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from unittest.mock import patch

from focus.web import serializers

from ..browser_sql import measure as browser
from ..browser_sql import trial
from ..browser_sql.measure import measure
from ..dashboard_jobs import compare as jobs

CASES = (
    ("job_aircraft", "unexplained_must", 1),
    ("job_aircraft", "missed", 1500),
    ("job", "missed", 2),
    ("job_aircraft", "out_of_sequence", 375),
)


def filters(svc, stamp):
    results = []
    for i, (group, outcome, page) in enumerate(CASES):
        modes = jobs.MODES if i % 2 == 0 else jobs.MODES[::-1]
        params = {"outcome": outcome, "group": group, "limit": jobs.SIZE, "job_page": page}
        timings = {}
        for mode in modes:
            data, timings[mode] = jobs.read(svc, mode, "jobs", params)
            rows = data["jobs"]
            assert len(rows) == jobs.SIZE
            assert data["team_shifts"] == jobs.SHIFTS and data["revision_stamp"] == stamp
            if group == "job":
                assert all(j["done"]["num"] > 0 and j["missed"]["num"] > 0 for j in rows)
            elif outcome == "out_of_sequence":
                assert all(j["out_of_sequence"]["num"] == 30 for j in rows)
            else:
                assert all(j["missed"]["num"] == 30 for j in rows)
        assert timings["stream"]["sha"] == timings["sql_page"]["sha"]
        results.append(dict(params, order=modes, measurements=timings, totals=data["totals"]))
    return results


def run(out):
    assert __debug__ and os.environ.get("FOCUS_CONTRACT_SQL") == "1"

    def visits(svc, study, pairs):
        # In each arm, use the same seeded history and clear the application
        # cache on every cold load. Reverse order to distribute warmup costs.
        readings = {"single": [], "paired": []}
        for mode in ("single", "paired", "paired", "single"):
            fn = serializers._job_window if mode == "paired" else lambda ctx, p: (p, None)
            with patch.object(serializers, "_job_window", fn):
                row = measure(svc, study, pairs)
            assert all(r["cache_misses"] == (2 if mode == "paired" else 3) for r in row["raw"]["next"])
            readings[mode].append(row)
            assert row["checked"] == readings["single"][0]["checked"]
        (out / "browser.json").write_text(json.dumps(readings, indent=2) + "\n")
        result = filters(svc, row["checked"]["cold"]["stamp"])
        return {"browser": readings, "filters": result}

    with patch.object(browser, "measure", visits):
        result = trial.run(5)
    result["driver_sha"] = sha256(Path(__file__).read_bytes()).hexdigest()
    result["process_peak_kib"] = getrusage(RUSAGE_SELF).ru_maxrss
    return result


if __name__ == "__main__":
    dest = Path(sys.argv[1])
    (dest / "receipt.json").write_text(json.dumps(run(dest), indent=2) + "\n")
