"""Compare released-job streams to the previous full traversal, before any scheduling."""

import json
from collections import Counter
from hashlib import sha256
from statistics import median
from time import process_time_ns

from focus.codec import canonical_bytes
from focus.data.fullscale_fixture import build_staggered_fixture
from focus.simulation.benchmark_receipts import provenance


def previous(fleet, line, repairs_only):
    for i, job in enumerate(fleet.workload.iter_jobs(line)):
        if fleet._visible(i, job, fleet._release) and (job.rework or not repairs_only):
            yield i, job


def selected(fleet, line, repairs_only):
    return fleet.workload.iter_released_jobs(line, fleet._release[line], repairs_only=repairs_only)


def measure():
    fleet = build_staggered_fixture(50)
    records = []
    for repairs_only in (False, True):
        digest = sha256()
        seen = Counter()
        for line in fleet.aircraft:
            pairs = zip(
                previous(fleet, line, repairs_only), selected(fleet, line, repairs_only), strict=True
            )
            for (i, old), (j, new) in pairs:
                assert i == j and new == old
                seen["repairs" if new.rework else "baseline"] += 1
                digest.update(canonical_bytes((line, i, new.native_id, new.template.ordinal, new.open)))
                digest.update(b"\n")
        assert seen == Counter(repairs=25697, baseline=0 if repairs_only else 189000)
        times = {"previous": [], "selected": []}
        for rep in range(6):
            for fn in (selected, previous) if rep % 2 else (previous, selected):
                started = process_time_ns()
                count = sum(1 for line in fleet.aircraft for _ in fn(fleet, line, repairs_only))
                times[fn.__name__].append(process_time_ns() - started)
                assert count == seen.total()
        records.append(
            {
                "repairs_only": repairs_only,
                "rows": seen,
                "identity_sha256": digest.hexdigest(),
                "cpu_ns": times,
                "median_cpu_ns": {k: median(v) for k, v in times.items()},
            }
        )
    print(
        json.dumps(
            {
                **provenance(),
                "synthetic": True,
                "profiles": records,
                "scope": "Iterate synthetic task objects only. Excludes roster, materials, source serialization, acquisition, scheduling and display.",
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    measure()
