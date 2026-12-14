"""Compare full and bounded starts within each CS722 scenario. Synthetic runs only."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, strict_loads
from focus.data.snapshot_builder import build_snapshot
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from focus.timebase import to_minute
from tests.unit.test_fullscale_fixture import _read_and_admit

from .compare import boundary, differences, measure, require
from .cs722 import SCENARIOS, source_case

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "windows.json"


def measure_case(name):
    archived = strict_loads((HERE / "cs722.json").read_bytes())
    control = next(record for record in archived["scenarios"] if record["case"] == name)
    info = provenance()
    kernel = _trial_kernel()
    begin = perf_counter_ns()
    source, changes = source_case(name)
    with TemporaryDirectory() as tmp:
        snapshot = build_snapshot(_read_and_admit(source, Path(tmp)))
    admission_ns = perf_counter_ns() - begin
    require(snapshot.id == control["snapshot"] and changes == control["input_changes"])
    first = min(
        s.end for s in snapshot.sections["calendars"].shifts if s.start >= to_minute(snapshot.cutoff)
    )
    results = {}
    for purpose in ("FORECAST", "EXECUTABLE"):
        results[purpose] = []
        for days in (None, 14, 21):
            result, phases = measure(snapshot, purpose, days, kernel)
            if days is None:
                base = phases
                if purpose == "FORECAST":
                    require(result["decision_digest"] == control["facts"]["decision_digest"])
            for scope, end in (
                ("first_shift", first),
                ("first_three_dates", boundary(snapshot, 3)),
                ("window", boundary(snapshot, days or 90)),
            ):
                result[scope] = differences(base, phases, end)
            results[purpose].append(result)
            print(name, purpose, days, result["first_shift"], file=sys.stderr, flush=True)
    return dict(
        **info,
        synthetic=True,
        published=False,
        case=name,
        source_changes=changes,
        snapshot=snapshot.id,
        admission_ns=admission_ns,
        results=results,
        peak_mib=peak_rss_mb(),
    )


def comparison(case):
    """Compare inputs, outputs and checks across revisions with the same Python source tree."""
    return {
        key: value
        for key, value in case.items()
        if key not in ("hardware", "peak_mib", "admission_ns", "dirty", "commit", "results")
    } | {
        "packages_sha": case["hardware"]["packages_sha"],
        "results": {
            purpose: [
                {k: v for k, v in row.items() if k not in ("wall_ns", "cpu_ns", "validation_id")}
                for row in rows
            ]
            for purpose, rows in case["results"].items()
        },
    }


if __name__ == "__main__":
    reference = strict_loads(ARCHIVE.read_bytes())
    names = sys.argv[1:] or SCENARIOS
    require(len(set(names)) == len(names) and set(names) <= set(SCENARIOS))
    output = {}
    for name in names:
        case = measure_case(name)
        require(canonical_bytes(comparison(case)) == canonical_bytes(comparison(reference[name])))
        output[name] = case
    sys.stdout.buffer.write(canonical_bytes(output) + b"\n")
