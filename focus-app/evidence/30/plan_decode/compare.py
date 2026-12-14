"""Compare strict candidate readers on both representations of the same decisions."""

import gc
import json
import os
import resource
import subprocess
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from focus import plan_wire
from focus.codec import content_sha256
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import build_fleet
from focus.data.runtime_store import RuntimeRepositories
from focus.engine.max.optimizer.orchestrator import run_plan
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.runtime import build_services
from focus.simulation.benchmark_receipts import provenance
from focus.validation import decode
from tests.integration.test_plan_wire import unsigned
from tests.unit.test_decoder import _admit

from ..receipt_next.compare import SPEC, require

BASE = "2cdd65a2fb727b917e931dea1e5e3b3b020ce221"
CONTROL = "6740855c73044cb019549d752b372f93b291551afe324d0881aa72774de71c45"


def previous(root):
    code = subprocess.check_output(["git", "show", BASE + ":focus-app/focus/validation/decode.py"])
    require(sha256(code).hexdigest() == CONTROL)
    path = root / "prior.py"
    path.write_bytes(code)
    spec = spec_from_file_location("prior", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def measure(plan, readers, dense):
    payload = unsigned(plan)
    if dense:
        payload["receipt"] = dict(plan.receipt, candidate_encoding=plan_wire.CANDIDATE)
    raw = b"".join(plan_wire.candidate_chunks(payload))
    require(raw.startswith(plan_wire.CANDIDATE_START) == dense)
    digest = sha256(raw).hexdigest()
    expected = readers[0][1].decode_candidate(raw)
    require(
        expected.sha == digest
        and expected.receipt["decision_digest"] == plan.receipt["decision_digest"]
        and expected.assignments == plan.assignments
        and expected.duties == plan.duties
    )
    result = {"framed": dense, "size": len(raw), "sha": digest}
    for i in range(7):
        for name, module in readers[:: 1 if i % 2 == 0 else -1]:
            gc.collect()
            wall, cpu = perf_counter_ns(), process_time_ns()
            decoded = module.decode_candidate(raw, candidate_id=expected.id)
            used, elapsed = process_time_ns() - cpu, perf_counter_ns() - wall
            require(decoded == expected and content_sha256(decoded) == digest)
            del decoded
            row = result.setdefault(name, {"wall_ns": [], "cpu_ns": []})
            if i:
                row["wall_ns"].append(elapsed)
                row["cpu_ns"].append(used)
    for name, _ in readers:
        for clock in ("wall_ns", "cpu_ns"):
            result[name]["median_" + clock] = int(median(result[name][clock]))
    return result


def run():
    require(os.environ.get("PYTHONHASHSEED") == "42")
    resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
    report = dict(
        **provenance(),
        base=BASE,
        previous_sha=CONTROL,
        current_sha=sha256(Path(decode.__file__).read_bytes()).hexdigest(),
        driver_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
        synthetic=True,
        plans={},
    )
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        readers = (("previous", previous(root)), ("current", decode))
        cut = _admit(root, build_fleet(SPEC)).snapshot
        report["snapshot"] = cut.id
        services = build_services(
            load_settings({"FOCUS_ROLE": "app"}),
            repositories=RuntimeRepositories(FixtureStore(root / "journal")),
        )
        for purpose in ("EXECUTABLE", "FORECAST"):
            _, plan, check, _ = run_plan(
                EngineContext.build(cut, cut.policy, purpose),
                services,
                max_moves=0,
                solver_enabled=False,
                clock=lambda: 0,
                worker_run_id=digest_id("WRK", (purpose, cut.id)),
            )
            require(check.valid and not check.required_skips and not check.violations)
            report["plans"][purpose] = {
                "assignments": len(plan.assignments),
                "duties": len(plan.duties),
                "jobs": len(plan.dispositions),
                "decision_digest": plan.receipt["decision_digest"],
                "samples": [measure(plan, readers, d) for d in (False, True)],
            }
    report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
