"""Synthetic key allocation only. Run PYTHONPATH=. python evidence/12/projection_identity.py.

Before uses the census_jobs and _CompleteProvider.items loops from 237755b3a8bf.
Build the same 30,000 synthetic jobs in each run and hash the results outside timing.
"""

import inspect
import json
import platform
import statistics
import sys
from hashlib import sha256
from time import perf_counter_ns, process_time_ns
from types import SimpleNamespace

from focus.codec import canonical_bytes
from focus.data.projections import _CompleteProvider
from focus.data.scope import CensusJob, StatusClass
from focus.data.snapshot_builder import JobFacts, Snapshot
from focus.data.work_projection import census_jobs
from focus.ids import JobKey

N = 30_000


class SyntheticCut:
    id = Snapshot.id
    master_dataset_id = Snapshot.master_dataset_id
    source_run_id = "RUN-" + "b" * 64
    payload = SimpleNamespace(content_sha="a" * 64)

    def __init__(self):
        jobs = {}
        self.job_facts = {}
        for i in range(N):
            key = JobKey("DEMO", "787", 1301 + i % 50, f"JOB-{i}", None, None, None, None)
            ident = key.transport_id
            jobs[key] = CensusJob(key, ident, 1, StatusClass.OPEN, "ADMITTED", (), ordinal=i)
            self.job_facts[ident] = JobFacts(None, (i,), None, None, None)
        self.census = SimpleNamespace(jobs=jobs)


def measure(fn, cut):
    data = fn(cut)
    counts = len({id(sid) for sid, _ in data})
    digest = sha256()
    for item in data.items():
        digest.update(canonical_bytes(item))
    del data
    wall, cpu = [], []
    for _ in range(7):
        start, used = perf_counter_ns(), process_time_ns()
        data = fn(cut)
        cpu.append(process_time_ns() - used)
        wall.append(perf_counter_ns() - start)
        assert len(data) == N
        del data
    return {
        "canonical_rows_sha256": digest.hexdigest(),
        "retained_snapshot_id_objects": counts,
        "retained_snapshot_id_bytes": counts * sys.getsizeof(cut.id),
        "median_cpu_ns": statistics.median(cpu),
        "median_wall_ns": statistics.median(wall),
    }


if __name__ == "__main__":
    cut = SyntheticCut()
    keys = tuple(((ident,), {}) for ident in cut.job_facts)
    provider = _CompleteProvider(lambda _: iter(keys), (), ())
    print(
        json.dumps(
            {
                "scope": "synthetic key creation and census projection only, excludes SQL and serialization",
                "python": platform.python_version(),
                "jobs": N,
                "lines": 50,
                "trials": 7,
                "source_sha256": {
                    f.__qualname__: sha256(inspect.getsource(f).encode()).hexdigest()
                    for f in (census_jobs, _CompleteProvider.items)
                },
                "census_jobs": measure(census_jobs, cut),
                "complete_table_keys": measure(provider, cut),
            },
            indent=2,
        )
    )
