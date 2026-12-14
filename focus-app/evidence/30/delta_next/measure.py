"""Append-only synthetic master-order experiment. No admission or schedule authority."""

import json
import sys
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
from heapq import merge
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from zoneinfo import ZoneInfo

from focus.codec import encode_plain
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.registry import REGISTRY
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance

NAME = "master_task_list"
CLOCK = REGISTRY[NAME].row_clock_column
SPEC = FleetSpec(
    aircraft=50,
    release_lead_days=30,
    cs722_profile=True,
    rework_weights=(1, 1, 4, 4),
    etrac_dates="complete",
)


@contextmanager
def timer(timings, name):
    wall, cpu = perf_counter_ns(), process_time_ns()
    yield
    timings[name] = {"wall_ns": perf_counter_ns() - wall, "cpu_ns": process_time_ns() - cpu}


def digest(rows, clock, out=None):
    """Strict order by the generator's lifetime record number, not the business key."""
    h = sha256()
    n = size = repairs = last = 0
    lines = set()
    for row in rows:
        k = row["RECORD_KEY"]
        if type(k) is not int or k <= last or row[CLOCK] != clock:
            raise ValueError("ORDER_OR_CLOCK")
        last = k
        data = encode_plain(row) + b"\n"
        h.update(data)
        n += 1
        size += len(data)
        repairs += row["IS_REWORK"]
        lines.add(row["LINE_NUMBER"])
        if out is not None:
            out.write(data)
    return {
        "sha256": h.hexdigest(),
        "rows": n,
        "bytes": size,
        "repairs": repairs,
        "aircraft": len(lines),
        "clock": clock,
    }


def read(path, seal):
    """Check the stream through EOF. Nothing can be accepted from a prefix."""
    h = sha256()
    count = 0
    with path.open("rb") as src:
        for line in src:
            h.update(line)
            count += 1
            row = json.loads(line)
            if row[CLOCK] != seal["clock"]:
                raise ValueError("CACHE_CLOCK_MISMATCH")
            yield row
    if h.hexdigest() != seal["sha256"] or count != seal["rows"]:
        raise ValueError("CACHE_MISMATCH")


def replay(base, additions, clock, independent):
    # Only this fixture has a producer guarantee of one identical refreshed clock per row.
    rows = merge(read(*base), read(*additions), key=lambda row: row["RECORD_KEY"])
    result = digest((dict(row, **{CLOCK: clock}) for row in rows), clock)
    if result != independent:
        raise ValueError("CENSUS_MISMATCH")
    return result


def encoded_rows(pair, clock):
    """Index canonical flat records only. Reject unknown formats and recheck all bytes."""
    path, seal = pair
    h, count, size, last = sha256(), 0, 0, 0
    marker = b'"RECORD_KEY":'
    prefix = encode_plain(CLOCK) + b":"
    before = prefix + encode_plain(seal["clock"])
    after = prefix + encode_plain(clock)
    with path.open("rb") as src:
        for line in src:
            h.update(line)
            count += 1
            size += len(line)
            if line.count(marker) != 1 or line.count(before) != 1:
                raise ValueError("FORMAT_OR_CLOCK")
            start = line.index(marker) + len(marker)
            k = int(line[start : line.index(b",", start)])
            if k <= last:
                raise ValueError("RECORD_ORDER")
            last = k
            yield k, line.replace(before, after, 1)
    if (count, size, h.hexdigest()) != (seal["rows"], seal["bytes"], seal["sha256"]):
        raise ValueError("CACHE_MISMATCH")


def fast_check(base, additions, clock, independent):
    """Check reconstructed bytes without building objects. No trust in the changed-row count."""
    h, count, size, last = sha256(), 0, 0, 0
    for k, line in merge(encoded_rows(base, clock), encoded_rows(additions, clock)):
        if k <= last:
            raise ValueError("RECORD_ORDER")
        last = k
        count += 1
        size += len(line)
        h.update(line)
    result = {"clock": clock, "bytes": size, "rows": count, "sha256": h.hexdigest()}
    if any(independent[k] != v for k, v in result.items()):
        raise ValueError("CENSUS_MISMATCH")
    return result


def run(folder, spec=SPEC):
    timings = {}
    with timer(timings, "initial_setup"):
        source = build_fleet(spec)
        old = next(source.iter_rows(NAME))[CLOCK]
        tomorrow = source.cutoff + timedelta(days=1)
        local = tomorrow.astimezone(ZoneInfo("America/New_York")).replace(tzinfo=None)
        new = local.isoformat()
    base, delta = folder / "prior", folder / "new"
    with timer(timings, "initial_capture"), base.open("xb") as out:
        prior = digest(source.iter_rows(NAME), old, out)
    with timer(timings, "capture_arrivals"), delta.open("xb") as out:
        arrived = source.iter_arrivals(source.cut_date, local.date())
        added = digest((row for name, row in arrived if name == NAME), old, out)
    with timer(timings, "next_setup"):
        check = build_fleet(spec, cutoff=tomorrow)
    with timer(timings, "independent_full"):
        full = digest(check.iter_rows(NAME), new)
    with timer(timings, "verify_and_merge"):
        result = replay((base, prior), (delta, added), new, full)
    with timer(timings, "encoded_check"):
        checked = fast_check((base, prior), (delta, added), new, full)
    return {
        "checked": checked,
        "prior": prior,
        "added": added,
        "full": full,
        "reconstructed": result,
        "timings": timings,
        "interval": [source.cutoff.isoformat(), tomorrow.isoformat()],
    }


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        receipt = run(Path(tmp))
    print(
        json.dumps(
            {
                **provenance(),
                "synthetic": True,
                "dataset": NAME,
                **receipt,
                "source_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
                "peak_rss_mib": peak_rss_mb(),
                "python": sys.version.split()[0],
            },
            sort_keys=True,
            indent=2,
        )
    )
