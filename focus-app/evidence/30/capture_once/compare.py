"""Compare fixture capture through the checked journal write, then read each stored dataset."""

import argparse
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import capture_once
from focus.data.acquisition import AcquireRequest, Dependencies, begin_or_replay, capture_all
from focus.data.capture_journal import read_inputs
from focus.data.datasets import REGISTRY, FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy_set
from focus.simulation.benchmark_receipts import provenance

_NAME = "master_task_list"
_SCENARIO = "capture_once"


def seed(root, count):
    path = Path("fixtures/inputs/manufacturing_demo") / f"{_NAME}.json"
    document = strict_loads(path.read_bytes())
    first = document["rows"][0]
    document["rows"] = [
        dict(first, LINE_NUMBER=1200 + i % 50, SHOP_ORDER_IDENTIFIER=f"FX-{i}", RECORD_KEY=i)
        for i in reversed(range(count))
    ]
    directory = root / "fixtures" / "inputs" / _SCENARIO
    directory.mkdir(parents=True)
    (directory / path.name).write_bytes(canonical_bytes(document))


def sample(root, folder, count, once):
    settings = load_settings({})
    cfg = replace(settings, app_root=root)
    policies = load_policy_set(settings)
    sources = Sources(FixtureStore(folder), clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, policies, sources, Snapshots(sources.store))
    cut = FIXTURE_CLOCK.now()
    request = AcquireRequest("fixture", cfg.scope_key, cut, _SCENARIO, scenario=_SCENARIO)
    handle = begin_or_replay(request, cut, sources, deps=deps)
    reader = FixtureDatasetReader(clock=FIXTURE_CLOCK)
    zone = site_timezone(policies.planning)
    tz = TimezonePolicy.from_settings(cfg.source_timezone_map_json, zone, zone)
    start = perf_counter_ns()
    with capture_once.trial() if once else nullcontext() as trial:
        captured = capture_all(handle, reader, [REGISTRY[_NAME]], None, tz)
    elapsed = perf_counter_ns() - start
    if trial and trial.receipt() != {"datasets": 1, "rows": count}:
        raise RuntimeError("TRIAL_NOT_USED")
    run = sources.read_run(handle.run_id)
    if read_inputs(run, sources, {_NAME}) != captured or len(captured[_NAME].rows) != count:
        raise RuntimeError("READBACK_FAILED")
    (stored,) = sources.read_datasets(run.id)
    return elapsed, {
        "raw_sha": stored.dataset.content_sha,
        "gzip_sha": sha256(stored.rows_gz).hexdigest(),
        "receipt_sha": sha256(stored.receipt).hexdigest(),
    }


def compare(count, pairs):
    if not 1 <= count <= 200_000 or not 1 <= pairs <= 100:
        raise ValueError("INVALID_CAPTURE_TRIAL")
    origin = provenance()
    samples = []
    controls = []
    evidence = None
    with TemporaryDirectory() as temp:
        root = Path(temp)
        seed(root, count)

        def measure(index, arms):
            nonlocal evidence
            times = {}
            for arm in arms:
                elapsed, digests = sample(root, root / f"{index}-{arm}", count, arm == "once")
                if evidence is not None and digests != evidence:
                    raise RuntimeError("CAPTURE_MISMATCH")
                evidence = digests
                times[arm] = elapsed
            return times

        warmup = measure("warmup", ("once", "control"))
        for i in range(pairs):
            controls.append(measure(i, ("first", "second")))
        for i in range(pairs):
            arms = ("control", "once") if i % 2 == 0 else ("once", "control")
            samples.append(measure(i, arms))
    return {
        **origin,
        "synthetic": True,
        "scope": "SINGLE_FIXTURE_MASTER_CAPTURE_AND_PERSIST",
        "rows": count,
        "digests": evidence,
        "warmup_once_first_ns": warmup,
        "control_pairs_ns": controls,
        "median_control_gap_ns": int(median(abs(s["first"] - s["second"]) for s in controls)),
        "alternating_control_first_ns": samples,
        "median_ns": {arm: int(median(s[arm] for s in samples)) for arm in ("control", "once")},
        "wins": sum(s["once"] < s["control"] for s in samples),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=20_000)
    parser.add_argument("--pairs", type=int, default=5)
    args = parser.parse_args()
    print(canonical_bytes(compare(args.rows, args.pairs)).decode("utf-8"))
