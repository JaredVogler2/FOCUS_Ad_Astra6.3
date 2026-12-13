import hashlib
import importlib.util
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from focus import ids, timebase
from focus.codec import canonical_bytes

base = "c4c8b753462663aa942ef6c8c4c3d7532f33892a"


def old(name):
    path = f"focus-app/focus/{name}.py"
    body = subprocess.check_output(["git", "show", f"{base}:{path}"])
    with tempfile.TemporaryDirectory() as folder:
        module_path = Path(folder, f"{name}.py")
        module_path.write_bytes(body)
        spec = importlib.util.spec_from_file_location("focus._pre_memo_" + name, module_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod.__name__] = mod
        spec.loader.exec_module(mod)
    return mod


old_ids, old_time = old("ids"), old("timebase")
run = "RUN-" + "d" * 64


def keys(m, n):
    out = []
    for i in range(n):
        job = m.JobKey("DEMO", "787", 1000 + i, f"DEMO-{i:04d}", None, "10", date(2026, 3, 5), None)
        out.extend(
            (
                job,
                m.PhaseKey(job, "WORK", 0),
                m.PersonKey(str(i), "fixture-demo"),
                m.PoolKey("DEMO", f"T{i}", date(2026, 3, 5), 1, run),
            )
        )
    return out


def sample_keys(m, n, r):
    source = keys(m, n) * r
    return lambda: tuple(k.id for k in source)


def sample_clock(m, n, r):
    source = [
        (i + 29000000, datetime(2026, 3, 5, tzinfo=UTC) + timedelta(minutes=i, seconds=i % 2))
        for i in range(n)
    ] * r
    return lambda: tuple((m.from_minute(k), m.to_minute(d), m.ceil_minute(d)) for k, d in source)


def sample_days(m, n, r):
    source = [date(2025, 1, 1) + timedelta(days=i) for i in range(n)] * r
    return lambda: tuple(m.start_of_local_day(d, "America/New_York") for d in source)


def measure(a, b):
    before, after = [], []
    for i in range(5):
        for cache in [
            ids._transport_id,
            timebase._utc_minute,
            timebase._minute_start,
            timebase._cached_local,
        ]:
            cache.cache_clear()
        order = ((a, before), (b, after))
        values = []
        for fn, out in order if i % 2 == 0 else order[::-1]:
            start = time.process_time_ns()
            values.append(fn())
            out.append(round((time.process_time_ns() - start) / 1000000, 4))
        assert values[0] == values[1]
    return {
        "sample_size": len(values[0]),
        "sha256": hashlib.sha256(canonical_bytes(values[0])).hexdigest(),
        "before": before,
        "after": after,
        "median_ms": [statistics.median(before), statistics.median(after)],
    }


results = {
    "revision": base,
    "python": platform.python_version(),
    "file_sha256": {
        name: hashlib.sha256(Path(f"focus/{name}.py").read_bytes()).hexdigest()
        for name in ("ids", "timebase")
    },
}
for label, f, n, r, old, new in [
    ("keys-new", sample_keys, 1024, 1, old_ids, ids),
    ("keys-repeat", sample_keys, 128, 16, old_ids, ids),
    ("time-new", sample_clock, 4096, 1, old_time, timebase),
    ("time-repeat", sample_clock, 512, 16, old_time, timebase),
    ("dates-new", sample_days, 2048, 1, old_time, timebase),
    ("dates-repeat", sample_days, 128, 32, old_time, timebase),
]:
    results[label] = measure(f(old, n, r), f(new, n, r))
print(json.dumps(results, indent=2))
