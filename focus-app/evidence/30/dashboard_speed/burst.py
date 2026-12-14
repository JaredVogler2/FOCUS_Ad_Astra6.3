"""Paired, synthetic, same-subject quarter reads through loopback Waitress."""

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
from hashlib import sha256
from http.client import HTTPConnection
from math import ceil
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from history_seed import seed
from waitress import create_server

from focus.engine.benchmark import _hardware
from focus.web.serializers import ProjectionCache
from tests.ui.check_workflows import app_for_demo

HERE = Path(__file__).resolve().parent
QUERY = "?level=team&period=quarter&node=PROD-A&date=2026-09-30"
PATHS = ("rollup" + QUERY + "&by=week", "jobs" + QUERY + "&group=job_aircraft&outcome=all")


def server(pipe, directory, grouped):
    app = app_for_demo(directory)
    http = create_server(app, host="127.0.0.1", port=0, threads=4)
    bypass = patch.object(ProjectionCache, "coalesce", lambda self, key: nullcontext(False))
    with nullcontext() if grouped else bypass:
        Thread(target=http.run, daemon=True).start()
        pipe.send(int(http.effective_port))
        try:
            while (op := pipe.recv()) != "stop":
                if op == "reset":
                    app.extensions.pop("focus_projections", None)
                cache = app.extensions.get("focus_projections")
                pipe.send(
                    dict(
                        cpu=process_time_ns(),
                        peak_kib=getrusage(RUSAGE_SELF).ru_maxrss,
                        **{k: getattr(cache, k, 0) for k in ("hits", "misses", "waiters", "retained")},
                    )
                )
        finally:
            http.task_dispatcher.shutdown()
            http.close()


@contextmanager
def serve(directory, grouped):
    from multiprocessing import get_context

    ctx = get_context("spawn")
    local, remote = ctx.Pipe()
    proc = ctx.Process(target=server, args=(remote, directory, grouped))
    proc.start()
    remote.close()
    try:
        port = local.recv()

        def sample(op="stats"):
            local.send(op)
            return local.recv()

        yield port, sample
    finally:
        if proc.is_alive():
            local.send("stop")
        proc.join(5)
        if proc.is_alive():
            proc.terminate()
            proc.join()
        local.close()


def request(port, path, cookie=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        if cookie:
            conn.request("GET", "/api/v1/performance/" + path, headers={"Cookie": cookie})
        else:
            conn.request(
                "POST",
                "/auth/demo-login",
                "persona=manager",
                {"Content-Type": "application/x-www-form-urlencoded"},
            )
        resp = conn.getresponse()
        data = resp.read()
        assert resp.status == (200 if cookie else 303), resp.status
        return data if cookie else resp.getheader("Set-Cookie").split(";", 1)[0]
    finally:
        conn.close()


def read(port, cookie, barrier):
    barrier.wait(10)
    start = perf_counter_ns()
    summary = request(port, PATHS[0], cookie)
    first = perf_counter_ns()
    jobs = request(port, PATHS[1], cookie)
    end = perf_counter_ns()
    a, b = json.loads(summary), json.loads(jobs)
    assert a["status"] == b["status"] == "ready" and a["policy_id"] == b["policy_id"]
    x, y = a["data"], b["data"]
    assert x["team_shifts"] == y["team_shifts"] == 75 and x["official"]["score"] == "90.0"
    assert x["revision_stamp"] == y["revision_stamp"] and y["totals"]["groups"] == 7500
    assert [(j["soi"], j["line"]) for j in y["jobs"]] == [("WORK-000", i) for i in range(1201, 1251)]
    return start, first, end, sha256(summary + jobs).hexdigest()


def burst(pool, port, sample, cookies, cold):
    gate = Barrier(len(cookies) + 1)
    tasks = [pool.submit(read, port, cookie, gate) for cookie in cookies]
    before = sample("reset" if cold else "stats")
    gate.wait(10)
    results = [f.result() for f in tasks]
    after = sample()
    starts, first, ends, digests = zip(*results)
    assert len(set(digests)) == 1
    return dict(
        wall_ms=round((max(ends) - min(starts)) / 1e6, 2),
        first_ms=[round((f - s) / 1e6, 2) for f, s in zip(first, starts, strict=True)],
        pair_ms=[round((e - s) / 1e6, 2) for e, s in zip(ends, starts, strict=True)],
        arrival_spread_ms=round((max(starts) - min(starts)) / 1e6, 2),
        cpu_ms=round((after["cpu"] - before["cpu"]) / 1e6, 2),
        peak_kib=after["peak_kib"],
        retained=after["retained"],
        digest=digests[0],
        **{k: after[k] - before[k] for k in ("hits", "misses", "waiters")},
    )


def run(directory, pairs):
    raw = {}
    with ExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(4))
        modes = {}
        for name in ("control", "grouped"):
            port, sample = stack.enter_context(serve(directory, name == "grouped"))
            cookies = [request(port, None) for _ in range(4)]
            assert len(set(cookies)) == 4
            modes[name] = (port, sample, cookies)
        for i in range(pairs):
            for name in list(modes) if i % 2 == 0 else list(reversed(modes)):
                port, sample, cookies = modes[name]
                for n in (1, 4) if i % 2 == 0 else (4, 1):
                    for state in ("cold", "repeat"):
                        row = burst(pool, port, sample, cookies[:n], state == "cold")
                        raw.setdefault(f"{name}_{n}_{state}", []).append(row)
    assert len({row["digest"] for rows in raw.values() for row in rows}) == 1

    def stats(rows):
        result = {}
        for k in ("wall_ms", "first_ms", "pair_ms", "cpu_ms", "arrival_spread_ms"):
            values = sorted(
                v for row in rows for v in (row[k] if isinstance(row[k], list) else [row[k]])
            )
            result[k] = [values[ceil(q * len(values)) - 1] for q in (0.5, 0.95)]
        return dict(
            result,
            peak_kib=max(row["peak_kib"] for row in rows),
            **{k: sum(row[k] for row in rows) for k in ("hits", "misses", "waiters")},
        )

    return {
        "synthetic": True,
        "pairs": pairs,
        "paths": PATHS,
        "hardware": _hardware(),
        "sha256": {
            p.name: sha256(p.read_bytes()).hexdigest()
            for p in (Path(__file__), HERE / "history_seed.py", Path("focus/web/serializers.py"))
        },
        "summary": {k: stats(rows) for k, rows in raw.items()},
        "raw": raw,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=20)
    args = parser.parse_args()
    if not __debug__ or sys.platform != "linux" or args.pairs < 1:
        parser.error("Linux, assertions and positive pair count required")
    with TemporaryDirectory() as directory:
        env = {k: v for k, v in os.environ.items() if not k.startswith("FOCUS_")}
        env.update(FOCUS_RUNTIME_DIR=directory, FOCUS_MODE="fixture")
        subprocess.run(
            [sys.executable, "-m", "focus.cli", "demo-run"],
            env=env,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        seed(directory)
        print(json.dumps(run(directory, args.pairs), indent=2))
