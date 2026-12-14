"""Opt-in synthetic source capacity diagnostic. Never a shift acceptance result."""

import json
import os
import shutil
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import strict_loads
from focus.orchestration import lease_seconds
from focus.simulation.benchmark import _child as isolated
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require
from tools.benchmark_replica import _target

from . import compare

LEASE, TIMEOUT = 1860, 1800
MODULE = "evidence.30.storage_sql.capacity"


class _CapacitySource(cycle._TimedSource):
    """Change only the acquisition lease for this disposable worker."""

    def __init__(self, services, request, **kwargs):
        _require(
            services.settings.mode == "fixture"
            and services.settings.role == "source"
            and lease_seconds(services.policies.planning) == 900
        )
        super().__init__(services, request, **kwargs, lease_seconds=LEASE)


def _worker():
    _require(os.environ["FOCUS_ROLE"] == "source")
    with patch.object(cycle, "_TimedSource", _CapacitySource):
        cycle._main()


def measure(size):
    _require(size in (1, 50) and "VmHWM:" in Path("/proc/self/status").read_text())
    minimum = 12 << 30 if size == 50 else compare.MIN_FREE
    settings = replace(_target(), sql_read_timeout_seconds=30)
    start = perf_counter_ns()
    diag = {
        "synthetic": True,
        "aircraft": size,
        "capacity_only": True,
        "deadline_accepted": False,
        "policy_lease_s": 900,
        "trial_lease_s": LEASE,
        "timeout_s": TIMEOUT,
        "monitor_read_timeout_s": settings.sql_read_timeout_seconds,
        "capacity_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
    }

    def monitored(request, tmpdir, timeout, observe, *, module, env):
        _require(
            module == "tools.benchmark_cycle"
            and request["step"] == compare.STEP
            and request["role"] == env["FOCUS_ROLE"] == "source"
            and request["options"]["size"] == size
        )
        if request.get("replay"):
            return isolated(request, tmpdir, timeout, observe, module=module, env=env)
        diag["free_at_pull"] = shutil.disk_usage(tmpdir).free
        _require(diag["free_at_pull"] >= minimum, "INSUFFICIENT_CAPACITY")
        diag["preparation_ms"] = (perf_counter_ns() - start) // 1_000_000
        _require(timeout == TIMEOUT)
        try:
            status, stdout = isolated(request, tmpdir, timeout, observe, module=MODULE, env=env)
            _require(status == 0 and "error" not in strict_loads(stdout), "SOURCE_FAILED")
            return status, stdout
        except Exception:
            elapsed = (perf_counter_ns() - request["start"]) // 1_000_000
            detail = cycle._interrupted_source(tmpdir, elapsed)
            # Preserve only bounded public counters. Never serialize role parameters.
            print(json.dumps(dict(diag, stopped_ms=elapsed, observed=detail)), flush=True)
            raise

    with (
        patch.object(compare, "_target", return_value=settings),
        patch.object(cycle, "_child", monitored),
    ):
        result = compare.measure(size, "PAGE")
    return dict(result, capacity=diag)


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        _worker()
    else:
        _require(sys.argv[1:] in (["1"], ["50"]))
        print(json.dumps(measure(int(sys.argv[1])), indent=2, sort_keys=True))
