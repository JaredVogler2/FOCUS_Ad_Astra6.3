"""Measure one complete 50-line synthetic source journal, including verified readback.

No admission, publication or schedule. The incomplete journal remains private for profiling.
"""

import argparse
import json
import os
import resource
import sys
from collections import Counter
from dataclasses import replace
from datetime import datetime
from hashlib import file_digest
from pathlib import Path
from time import perf_counter_ns, process_time_ns

from focus.calendar import site_timezone
from focus.clock import FixedClock
from focus.codec import content_sha256
from focus.config import load_settings
from focus.data import acquisition as acq
from focus.data.capture_journal import read_journal
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy_set

MANIFEST = Path(__file__).resolve().parents[1] / "dynamic" / "source-only.json"


class Timing:
    def __init__(self):
        self.steps = []
        self.start()

    def start(self):
        self.cpu = process_time_ns()
        self.wall = perf_counter_ns()

    def mark(self, name):
        row = {
            "stage": name,
            "wall_ns": perf_counter_ns() - self.wall,
            "cpu_ns": process_time_ns() - self.cpu,
            "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
        self.steps.append(row)
        print(name, round(row["wall_ns"] / 1e9, 3), row["peak_kib"], file=sys.stderr, flush=True)
        self.start()


class ProfiledSources(Sources):
    def __init__(self, store, clock, timer):
        super().__init__(store, clock=clock)
        self.timer = timer

    def put_dataset(self, ds, *args, **kwargs):
        super().put_dataset(ds, *args, **kwargs)
        self.timer.mark(ds.name)


def run(root, journal):
    source = root / "fixtures/inputs/dynamic"
    meta = json.loads(MANIFEST.read_bytes())
    assert meta["synthetic"] and len(meta["files"]) == 45
    paths = [source / (name + ".json") for name in meta["files"]]
    for p in paths:
        record = meta["files"][p.stem]
        with p.open("rb") as f:
            assert (
                p.stat().st_size == record["bytes"]
                and file_digest(f, "sha256").hexdigest() == record["sha256"]
            )
    assert not journal.exists()
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    cutoff = datetime.fromisoformat(meta["cutoff"])
    request = acq.AcquireRequest(
        "fixture",
        cfg.scope_key,
        cutoff,
        content_sha256(("dynamic-pull", meta["files"])),
        scenario="dynamic",
    )
    store = FixtureStore(journal)
    timer = Timing()
    sources = ProfiledSources(store, FixedClock(cutoff), timer)
    deps = acq.Dependencies(replace(cfg, app_root=root), policies, sources, Snapshots(store))
    start = perf_counter_ns()
    handle = acq.begin_or_replay(request, cutoff, sources, deps=deps)
    assert not handle.replayed
    zone = site_timezone(deps.policy)
    handle.tz = TimezonePolicy.from_settings(cfg.source_timezone_map_json, zone, zone)
    timer.mark("begin")
    expected = acq.capture_all(
        handle, acq._reader(handle), acq.REGISTRY, None, handle.tz, retain_rows=False
    )
    handle.run = sources.read_run(handle.run_id)
    timer.mark("read_source_header")
    checked = read_journal(handle.run, sources)
    timer.mark("decode_and_verify_journal")
    assert expected == {k: (c.content_sha, c.status) for k, c in checked.captures.items()}
    assert len(checked.entries) == 46 and not acq.run_rejection(handle, checked.captures, None)
    assert all(c.captured and not c.errors for c in checked.captures.values())
    master = checked.captures["master_task_list"].rows
    counts = Counter(r["LINE_NUMBER"] for r in master)
    assert len(counts) == 50 and set(counts.values()) == {7500}
    assert handle.run.status == "CAPTURING" and not sources.head(cfg.scope_key)
    elapsed = perf_counter_ns() - start
    return {
        "synthetic": True,
        "stage": "source journal only",
        "sealed": False,
        "input_bytes": sum(p.stat().st_size for p in paths),
        "cutoff": meta["cutoff"],
        "wall_ns": elapsed,
        "cpu_ns": sum(r["cpu_ns"] for r in timer.steps),
        "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "journal_bytes": sum(p.stat().st_size for p in journal.rglob("*") if p.is_file()),
        "jobs": len(master),
        "lines": len(counts),
        "rows": sum(ds["rows"] for ds in checked.entries),
        "statuses": dict(Counter(ds["status"] for ds in checked.entries)),
        "run_id": handle.run_id,
        "journal_sha": content_sha256(checked.entries),
        "datasets": {r["name"]: [r["rows"], r["content_sha"]] for r in checked.entries},
        "timings": timer.steps,
    }


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("Checks required")
    os.nice(10)
    resource.setrlimit(resource.RLIMIT_AS, (4_000_000_000, 4_000_000_000))
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("journal", type=Path)
    options = parser.parse_args()
    print(json.dumps(run(options.root, options.journal), indent=2))
