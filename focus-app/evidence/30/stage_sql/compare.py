"""One bounded paired-stager trial with a restricted replica, readbacks and signed publication."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.simulation.benchmark_failures import Progress, config
from focus.simulation.benchmark_receipts import provenance
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require

from ..denser_sql import compare as base
from ..repeat_sql.compare import evidence

OPTIONS = dict(base.OPTIONS, resident_stager=True)


def run(out):
    progress = Progress(out / "progress.json")
    start = perf_counter_ns()
    with TemporaryDirectory() as tmp, base.replica(Path(tmp)) as replica:
        cfg, policies, stores, cut, empty, release, shortages = replica
        setup = perf_counter_ns() - start
        seals = []

        def launch(request, home, timeout, observe, *, module, env):
            result = base.isolated(request, home, timeout, observe, module=module, env=env)
            if request["role"] == "source" and (home / "source-sealed").is_file():
                seals.append(request["step"])
            return result

        with patch.object(cycle, "_child", launch):
            sample = cycle.execute(
                cfg, policies, stores, cut, empty, runtime_limit=900, progress=progress, options=OPTIONS
            )
        _require(seals == ["acquire_admit"])
        doc = {
            "synthetic": True,
            "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
            "setup_ns": setup,
            "trial": OPTIONS,
            "release": release,
            "shortages": shortages,
            "config": config(SimpleNamespace(**OPTIONS, max_repairs=None), policies.planning),
            "seal_observed": True,
            "sample": sample,
            **provenance(),
        }
        doc = strict_loads(canonical_bytes(doc))
        (out / "raw.json").write_bytes(canonical_bytes(doc))
        base.verify(doc)
        doc["external_readback"] = evidence(stores["reader"], cfg.scope_key, sample)
        return doc


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2, sort_keys=True))
