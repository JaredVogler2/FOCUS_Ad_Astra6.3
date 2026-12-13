"""Synthetic construction microbenchmark. Run PYTHONPATH=. python evidence/12/phase_codec.py.

For the baseline, run this same script with focus/codec.py and focus/ids.py
from 237755b3a8bf45d10efa17c7d2f7d2ac7e6a5b1e. No SQL or pipeline timing.
"""

import json
import platform
import statistics
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns, process_time_ns

from focus import codec, ids
from focus.contracts.runs import Edge, Phase, RoleDemand
from focus.ids import JobKey, PhaseKey, digest_id

N = 10_000
REPEATS = 7
JOBS = tuple(
    JobKey("DEMO", "787", 1300 + i % 50, f"demo-{i}", None, None, None, None) for i in range(N)
)
JOB_IDS = tuple(job.transport_id for job in JOBS)
DEMAND = (RoleDemand("DEMO", "MECHANIC", 2, None),)


def phase(i):
    key = PhaseKey(JOBS[i], "WORK", 0)
    return Phase(
        key,
        key.transport_id,
        JOB_IDS[i],
        key.job.line,
        "WORK",
        0,
        0,
        40,
        80,
        40,
        DEMAND,
        "OPEN",
        None,
        None,
        False,
        None,
        None,
        None,
        None,
        "work",
    )


PHASE_IDS = tuple(PhaseKey(job, "WORK", 0).transport_id for job in JOBS)


def edge(i):
    pred, succ = PHASE_IDS[i - 1], PHASE_IDS[i]
    identifier = digest_id("EDG", (pred, succ, "FS", 0, "SOURCE_PNET"))
    return Edge(
        identifier, pred, succ, "FS", 0, True, "TEMPLATE", "SOURCE_PNET", "FS", "Y", None, None, ()
    )


def identities(i):
    key = PhaseKey(JOBS[i], "WORK", 0)
    return (
        key.job.transport_id,
        key.transport_id,
        digest_id("EDG", (PHASE_IDS[i - 1], PHASE_IDS[i], "FS", 0, "SOURCE_PNET")),
    )


def measure(build):
    payload = sha256()
    for i in range(N):
        payload.update(codec.canonical_bytes(build(i)))
    wall, cpu = [], []
    for _ in range(REPEATS):
        start, used = perf_counter_ns(), process_time_ns()
        for i in range(N):
            build(i)
        cpu.append(process_time_ns() - used)
        wall.append(perf_counter_ns() - start)
    return {
        "ordered_canonical_sha256": payload.hexdigest(),
        "wall_ns": wall,
        "cpu_ns": cpu,
        "median_wall_ns": statistics.median(wall),
        "median_cpu_ns": statistics.median(cpu),
    }


if __name__ == "__main__":
    print(
        json.dumps(
            {
                "scope": "synthetic construction only, ordered canonical hash outside timed runs",
                "python": platform.python_version(),
                "source_sha256": {
                    module.__name__: sha256(Path(module.__file__).read_bytes()).hexdigest()
                    for module in (codec, ids)
                },
                "count_per_trial": N,
                "repeats": REPEATS,
                "measurements": {fn.__name__: measure(fn) for fn in (identities, phase, edge)},
            },
            indent=2,
        )
    )
