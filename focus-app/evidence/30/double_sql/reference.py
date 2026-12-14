"""Independent file-only scheduling reference for the doubled CS722 workload.

Run with PYTHONHASHSEED=42 nice -n 10 python -m evidence.30.double_sql.reference.
The native sweep runs once per purpose. Timing excludes fixture setup, subsequent
receipt checks, publication, database transfers and browser reads.
"""

import gc
import json
import os
import resource
import sys
from dataclasses import replace
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, strict_loads
from focus.data.fullscale_fixture import build_fleet
from focus.data.snapshot_builder import build_snapshot
from focus.simulation.benchmark_receipts import PURPOSES, fleet_counts, provenance
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..collection_next import compare
from ..horizon import parallel

PROFILE = replace(compare.CASE, baseline_tasks=512, rework_tasks=320)
LIMIT = 6 << 30
TIMEOUT_SECONDS = 900


def measure(snapshot, purpose, root):
    parallel.require(len(os.listdir("/proc/self/task")) == 1)
    path = root / purpose
    proc = get_context("fork").Process(target=compare.sample, args=(snapshot, purpose, 700, path))
    proc.start()
    try:
        proc.join(TIMEOUT_SECONDS)
        parallel.require(proc.exitcode == 0)
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join()
        proc.close()
    row = strict_loads(path.read_bytes())
    print(purpose, row["facts"], file=sys.stderr, flush=True)
    return row


def run():
    parallel.require(
        sys.platform == "linux"
        and sys.version_info[:2] == (3, 12)
        and os.environ.get("PYTHONHASHSEED") == "42"
        and gc.isenabled()
        and gc.get_threshold() == (700, 10, 10)
        and PROFILE.seed == compare.CASE.seed
    )
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    data = provenance()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        snapshot = build_snapshot(_read_and_admit(build_fleet(PROFILE), root))
        fleet = fleet_counts(snapshot)
        print(fleet, file=sys.stderr, flush=True)
        parallel.require(
            snapshot.namespace == "FIXTURE"
            and fleet["aircraft"] == 50
            and fleet["open_jobs"] == fleet["all_jobs"] == 23176
        )
        gc.collect()
        data.update(
            synthetic=True,
            published=False,
            setup_timed=False,
            limit=LIMIT,
            timeout_seconds=TIMEOUT_SECONDS,
            pythonhashseed=os.environ["PYTHONHASHSEED"],
            collector=gc.get_threshold(),
            driver_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
            sample_sha=sha256(Path(compare.__file__).read_bytes()).hexdigest(),
            verifier_sha=sha256(Path(parallel.__file__).read_bytes()).hexdigest(),
            fleet=fleet,
            spec=PROFILE,
            snapshot=snapshot.id,
            cut=snapshot.cutoff,
            policy=snapshot.policy_id,
            max_moves=0,
            max_repairs=0,
            solver=False,
            results={p: measure(snapshot, p, root) for p in PURPOSES},
        )
    return strict_loads(canonical_bytes(data))


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True, indent=2))
