"""Instrument visible rows at both signed-in displays in a complete 50-aircraft cut."""

import json
import os
import sys
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Lock
from unittest.mock import patch

from focus.data.connection import SqlConnectionFactory
from tools import benchmark_board as board
from tools import benchmark_cycle as cycle
from tools import benchmark_display as display
from tools.benchmark_cycle import _require

from ..stage_sql import compare as stage

HERE = Path(__file__).resolve().parent
WATCH = """
(() => {
    const expected = EXPECTED_ROWS;
    function frame() {
        const table = document.querySelector('[data-testid="ranked-actions"],[data-testid="fleet"]');
        const rows = table?.querySelectorAll('tbody tr');
        if (rows?.length !== expected || !rows[0].checkVisibility()) return requestAnimationFrame(frame);
        requestAnimationFrame(() => {
            const api = performance.getEntriesByType('resource').filter(
                e => new URL(e.name).pathname.startsWith('/api/v1/'));
            window.measuredBoard = {visible_us: Math.round(performance.now()*1000),
                     table: table.dataset.testid, rows: rows.length,
                     requests: api.length,
                     calls: api.map(r => [new URL(r.name).pathname, Math.round(r.duration*1000)]),
                     body_bytes: api.reduce((n,r) => n + r.decodedBodySize,0)};
        });
    }
    requestAnimationFrame(frame);
})();
"""


def worker():
    launch = display._browser
    original = cycle._work
    connect = SqlConnectionFactory.connect
    lock = Lock()
    metrics = {}
    logins = 0
    expected = 0

    def count(factory):
        nonlocal logins
        with lock:
            logins += 1
        return connect(factory)

    @contextmanager
    def measured(services):
        with launch(services) as (page, origin, api):
            page.add_init_script(script=WATCH.replace("EXPECTED_ROWS", str(expected)))
            with patch.object(SqlConnectionFactory, "connect", count):
                yield page, origin, api
                page.wait_for_function("() => window.measuredBoard", timeout=15000)
                metrics.update(page.evaluate("() => window.measuredBoard"))
            metrics["reader_connections"] = logins

    def observe(services, params, **kwargs):
        _require(params["role"] == "reader" and params["step"] in ("board_display", "display"))
        nonlocal expected
        size = (
            params["expected"]["checked"]
            if params["step"] == "board_display"
            else params["options"]["size"]
        )
        _require(type(size) is int and size > 0)
        expected = min(50, size)
        result = original(services, params, **kwargs)
        _require(metrics["rows"] == min(50, result.get("checked", result.get("rows"))))
        _require(metrics["body_bytes"] > 0 and metrics["reader_connections"] > 0)
        return dict(result, navigation=metrics)

    with (
        patch.object(display, "_browser", measured),
        patch.object(board, "_browser", measured),
        patch.object(cycle, "_work", observe),
    ):
        cycle._main()


def run(out):
    launch = stage.base.isolated

    def measured(request, home, timeout, observe, *, module, env):
        if request["role"] == "reader" and request["step"] in ("board_display", "display"):
            _require(module == "tools.benchmark_cycle")
            module = "evidence.30.board_time.compare"
        return launch(request, home, timeout, observe, module=module, env=env)

    with patch.object(stage.base, "isolated", measured):
        doc = stage.run(out)
    for name in ("compare.py", "run.sh"):
        doc.setdefault("display_sha", {})[name] = sha256((HERE / name).read_bytes()).hexdigest()
    for mod in (board, cycle, display):
        path = Path(mod.__file__)
        doc["display_sha"][path.name] = sha256(path.read_bytes()).hexdigest()
    return doc


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "web":
        worker()
    else:
        print(json.dumps(run(Path(sys.argv[1])), indent=2, sort_keys=True))
