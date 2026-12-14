"""Compare SQL connection reuse and overlapping HTTP reads against one published history."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from threading import Lock
from unittest.mock import patch

from flask import Flask

from focus.data.connection import SqlConnectionFactory
from focus.web import routes

from ..browser_sql import measure as browser
from ..browser_sql import trial
from ..browser_sql.measure import measure

ORDER = ("fresh", "serial", "parallel", "parallel", "serial", "fresh")
HERE = Path(__file__).resolve().parent
OVERLAP = HERE / "overlap.js"
original = Flask.send_static_file
verify = browser.verify
open_sql = SqlConnectionFactory.connect


def parallel(self, filename):
    response = original(self, filename)
    if filename == "js/views/rollups.js":
        response.direct_passthrough = False
        response.set_data(OVERLAP.read_bytes())
        response.add_etag(overwrite=True)
    return response


def timed(*args):
    sample, check = verify(*args)
    page = args[0]
    sample["overlap_ms"] = page.evaluate("""() => {
        const r = performance.getEntriesByType('resource').filter(e=>e.name.includes('/api/v1/performance/'));
        if (r.length !== 2) throw new Error('expected two reads');
        return +(Math.min(...r.map(e=>e.responseEnd))-Math.max(...r.map(e=>e.startTime))).toFixed(1);
    }""")
    return sample, check


def observe(svc, study, pairs, mode):
    lock = Lock()
    opened = 0

    def count(factory):
        nonlocal opened
        with lock:
            opened += 1
        return open_sql(factory)

    fn = parallel if mode == "parallel" else original
    reads = frozenset() if mode == "fresh" else routes._DASHBOARD_READS
    with (
        patch.object(Flask, "send_static_file", fn),
        patch.object(routes, "_DASHBOARD_READS", reads),
        patch.object(browser, "verify", timed),
        patch.object(SqlConnectionFactory, "connect", count),
    ):
        row = measure(svc, study, pairs)
    assert all((r["overlap_ms"] > 0) == (mode == "parallel") for r in row["raw"]["cold"])
    return dict(row, sql_connections=opened)


def run(out, count):
    def visits(svc, study, pairs):
        readings = {mode: [] for mode in ORDER}
        for mode in ORDER:
            print(mode, flush=True)
            row = observe(svc, study, pairs, mode)
            readings[mode].append(row)
            assert row["checked"] == readings["fresh"][0]["checked"]
            (out / "partial.json").write_text(json.dumps(readings, indent=2) + "\n")
        return {"browser": readings}

    with patch.object(browser, "measure", visits):
        result = trial.run(count)
    for file in (Path(__file__), OVERLAP, Path("focus/data/sql_store.py"), Path("focus/web/routes.py")):
        result["sha256"]["overlap/" + file.name] = sha256(file.read_bytes()).hexdigest()
    return result


if __name__ == "__main__":
    dest = Path(sys.argv[1])
    (dest / "receipt.json").write_text(json.dumps(run(dest, int(sys.argv[2])), indent=2) + "\n")
