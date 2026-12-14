"""Real Flask and Chromium, private synthetic data, no intercepted requests."""

import argparse
import json
import logging
import os
import subprocess
import sys
from contextlib import contextmanager
from hashlib import sha256
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

from history_seed import seed

from focus.engine.benchmark import _hardware
from tests.ui.check_workflows import app_for_demo
from tests.ui.test_shell import _serve, browser

HERE = Path(__file__).resolve().parent
ROUTES = {
    "board": "team-lead?team=PROD-A&date=2026-10-26&shift=1",
    "quarter": "rollups?level=team&node=PROD-A&period=quarter&date=2026-09-30&by=week",
}


def measure(page, view, second=False):
    sample = page.evaluate("() => window.sample")
    assert sample["transfer_bytes"] > 0 and sample["api_body_bytes"] > 0
    assert 0 < sample["useful_ms"] <= sample["rows_ms"]
    board = view == "board"
    if board:
        rows = page.get_by_test_id("ranked-actions").locator("tbody tr")
        assert rows.count() == sample["rows"] == 4
        assert rows.evaluate_all(
            "rows=>rows.every(r=>r.dataset.assignmentId && r.querySelector('time'))"
        )
    else:
        rollup = page.locator('[data-view="rollups"]')
        assert rollup.get_attribute("data-revision-stamp")
        assert rollup.locator(".period-value").inner_text() == "90.0"
        assert "75 team-shifts" in rollup.get_by_test_id("period-result").inner_text()
        nav = rollup.get_by_role("navigation", name="Job pages")
        assert f"Page {1 + int(second)} of 150" in nav.inner_text()
        rows = page.get_by_test_id("performance-jobs").locator("tbody tr")
        assert sample["rows"] == 50
        assert rows.evaluate_all("""rows => rows.map(r => [
          r.querySelector("strong").textContent, r.cells[1].textContent.replace(",", "")
        ])""") == [[f"WORK-{int(second):03}", str(i)] for i in range(1201, 1251)]
    return sample


def run(directory, pairs):
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    raw = {f"{view}_{state}": [] for view in ROUTES for state in ("fresh", "repeat")}
    raw["next_jobs"] = []
    app = app_for_demo(directory)
    with (
        contextmanager(_serve)(app) as site,
        contextmanager(browser.__wrapped__)() as chromium,
    ):
        for _ in range(pairs):
            app.extensions.pop("focus_projections", None)

            for key, route in ROUTES.items():
                page = chromium.new_page(
                    reduced_motion="reduce", viewport={"width": 1280, "height": 900}
                )
                errors = []
                page.on("pageerror", lambda err, errors=errors: errors.append(str(err)))
                page.on(
                    "response",
                    lambda r, errors=errors: errors.append(r.status) if r.status >= 400 else None,
                )
                page.add_init_script(path=HERE / "observe.js")
                login = page.request.post(
                    site + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
                )
                assert login.status == 303
                page.goto(site + "/dashboard#" + route)
                raw[key + "_fresh"].append(measure(page, key))
                if key == "quarter":
                    cache = app.extensions["focus_projections"]
                    assert (cache.hits, cache.misses) == (0, 2)
                page.reload()
                raw[key + "_repeat"].append(measure(page, key))
                if key == "quarter":
                    assert (cache.hits, cache.misses) == (2, 2)
                    page.get_by_role("link", name="Next jobs").click()
                    raw["next_jobs"].append(measure(page, key, True))
                    assert (cache.hits, cache.misses) == (3, 3)
                    raw["next_jobs"][-1]["cache_retained_bytes"] = cache.retained
                page.close()
                assert not errors, errors
        version = chromium.version
    return {
        "synthetic": True,
        "pairs": pairs,
        "routes": ROUTES,
        "chromium": version,
        "raw": raw,
        "summary": summary(raw),
    }


def summary(raw):
    def stats(rows):
        return {
            name: {
                label: sorted(r[name] for r in rows)[ceil(q * len(rows)) - 1]
                for label, q in (("p50", 0.5), ("p95", 0.95))
            }
            for name in rows[0]
        }

    return {name: stats(rows) for name, rows in raw.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=20)
    args = parser.parse_args()
    if args.pairs < 1 or not __debug__:
        parser.error("use at least one pair and enable assertions")
    with TemporaryDirectory() as directory:
        env = {k: v for k, v in os.environ.items() if not k.startswith("FOCUS_")}
        env.update(FOCUS_MODE="fixture", FOCUS_RUNTIME_DIR=directory)
        subprocess.run(
            [sys.executable, "-m", "focus.cli", "demo-run"],
            env=env,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        seed(directory)
        inputs = {
            p.name: sha256(p.read_bytes()).hexdigest()
            for p in (
                HERE / "benchmark.py",
                HERE / "history_seed.py",
                HERE / "observe.js",
                Path("focus/web/static/js/views/rollups.js"),
                Path("focus/web/static/js/views/team-lead.js"),
                Path("focus/web/static/js/views/registry.js"),
                Path("focus/data/performance_store.py"),
                Path("focus/performance/rollup.py"),
            )
        }
        report = run(directory, args.pairs)
        report["hardware"] = _hardware()
        report["sha256"] = inputs
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
