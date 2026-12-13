"""Time adjacent checks with the same scoped receipts, independent of SQL transport."""

import gc
import importlib.util
import json
import os
import resource
import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from types import SimpleNamespace
from unittest.mock import patch

from focus import plan_wire
from focus.codec import content_sha256
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.engine.max.optimizer.orchestrator import run_plan
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.publication import serializer, service
from focus.runtime import build_services
from focus.simulation.benchmark_receipts import provenance
from focus.validation import publication
from tests.unit.test_decoder import _admit

BASE = "75c69905e493f8f57f6a60a62092d65e063b01d5"
CONTROL = {
    "focus/publication/service.py": "d962aa2264a7bf3a83dfdf101af26cef27ed4ab3faea79a922bbacea23cee5f4",
    "focus/validation/publication.py": "abec5c5ae29b3e8d8839b3bb4422106a9197472b0419168a6357586568600f72",
}
SPEC = FleetSpec(
    aircraft=2,
    baseline_tasks=480,
    rework_tasks=320,
    release_lead_days=30,
    etrac_dates="complete",
    horizon_days=60,
)
ROOT = Path(__file__).resolve().parents[3]


def require(cond):
    if not cond:
        raise RuntimeError("Receipt equivalence failed")


def baseline(source):
    code = subprocess.check_output(["git", "show", f"{BASE}:focus-app/{source}"])
    require(sha256(code).hexdigest() == CONTROL[source])
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / ("control_" + Path(source).name)
        path.write_bytes(code)
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return module


def sample(method, module, plans, artifact, stage):
    candidate = serializer.read_document(artifact[0])["plan"]
    calls = []
    original = module._hashes

    def count(plan):
        hashes = original(plan)
        require(plan is candidate and hashes[0] == candidate.sha)
        calls.append(hashes)
        return hashes

    gc.collect()
    with patch.object(module, "_hashes", count):
        cpu, wall = process_time_ns(), monotonic_ns()
        try:
            method(plans, candidate, artifact[1], stage=stage)
        except SqlError as exc:
            outcome = exc.code
        else:
            outcome = "OK"
        cpu, wall = (process_time_ns() - cpu) // 1000, (monotonic_ns() - wall) // 1000
    require(len(set(calls)) == 1)
    return (outcome, calls[0]), len(calls), cpu, wall


def compare(pair, artifact, receipts, stage):
    ids = [p.id for p in receipts]
    scoped = {(artifact[1].scope, p.id): p for p in receipts}
    reads = []

    def lookup(scope, key):
        reads.append(key)
        return scoped[scope, key]

    plans = SimpleNamespace(validation=lookup)
    result = {}
    for i in range(7):
        for name, method, module in pair[:: 1 if i % 2 == 0 else -1]:
            reads.clear()
            outcome, calls, cpu, wall = sample(method, module, plans, artifact, stage)
            require(reads == ids and outcome[0] == "OK")
            require(outcome == result.setdefault("decision_and_hashes", outcome))
            require(calls == (len(ids) if name == "previous" else 1))
            if not i:
                result[name] = {"passes": calls, "cpu_us": [], "wall_us": []}
            else:
                result[name]["cpu_us"].append(cpu)
                result[name]["wall_us"].append(wall)
    for name, _, _ in pair:
        for clock in ("cpu_us", "wall_us"):
            result[name]["median_" + clock] = median(result[name][clock])
    result["receipt_ids_in_order"] = ids
    result["rejections"] = {}
    for i, receipt in enumerate(receipts):
        key = (artifact[1].scope, receipt.id)
        scoped[key] = replace(receipt, content_sha="a" * 64)
        for _, method, module in pair:
            reads.clear()
            outcome, *_ = sample(method, module, plans, artifact, stage)
            require(reads == ids[: i + 1] and outcome[0] != "OK")
            require(outcome[0] == result["rejections"].setdefault(receipt.kind, outcome[0]))
        scoped[key] = receipt
    return result


def measure(pair, cut, services, purpose):
    with patch.object(plan_wire, "MIN_JOBS", 1):
        _, plan, check, _ = run_plan(
            EngineContext.build(cut, cut.policy, purpose),
            services,
            max_moves=0,
            solver_enabled=False,
            clock=lambda: 0,
            worker_run_id=digest_id("WRK", (purpose, cut.id)),
        )
    raw, expected = serializer.prepare_plan(plan, cut)
    require(raw.startswith(plan_wire.PUBLICATION_START))
    stage = SimpleNamespace(id=digest_id("STG", expected.content_sha))
    options = {"snapshot": cut, "policy": cut.policy}
    proofs = (
        publication.validate_final_artifact(raw, expected=expected, **options),
        publication.validate_artifact(raw, kind="DETACHED", expected=expected, **options),
        publication.validate_artifact(
            raw, kind="READBACK", expected=replace(expected, stage_id=stage.id), **options
        ),
    )
    require(all(p.valid and not p.violations and not p.required_skips for p in (check, *proofs)))
    return {
        "purpose": purpose,
        "dispositions": len(plan.dispositions),
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "publication_bytes": len(raw),
        "content_sha": expected.content_sha,
        "proofs_sha": content_sha256(proofs),
        "stage": compare(pair, (raw, expected), proofs[:2], None),
        "sign": compare(pair, (raw, expected), proofs, stage),
    }


def main():
    require(os.environ.get("PYTHONHASHSEED") == "42")
    resource.setrlimit(resource.RLIMIT_AS, (384 << 20, 384 << 20))
    old, validator = map(baseline, CONTROL)
    old.publication_capability = validator.publication_capability

    def previous(plans, plan, binding, *, stage):
        kinds = ("FINAL", "DETACHED") if stage is None else ("FINAL", "DETACHED", "READBACK")
        for kind in kinds:
            bound = replace(binding, stage_id=stage.id) if kind == "READBACK" else binding
            old._receipt(plans, plan, bound, kind)

    pair = (("previous", previous, validator), ("group", service._require_receipts, publication))
    report = {
        **provenance(),
        "base": BASE,
        "control_sha256": CONTROL,
        "current_sha256": {
            path: sha256((ROOT / path).read_bytes()).hexdigest()
            for path in (*CONTROL, "evidence/30/receipt_next/compare.py", "tests/unit/test_decoder.py")
        },
        "scope": "Synthetic, pre-decoded plans and in-memory validation receipts, no SQL or signing",
        "seed": SPEC.seed,
    }
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        cut = _admit(root, build_fleet(SPEC)).snapshot
        report["snapshot_id"] = cut.id
        services = build_services(
            load_settings({"FOCUS_ROLE": "app"}),
            repositories=RuntimeRepositories(FixtureStore(root / "journal")),
        )
        report["plans"] = [measure(pair, cut, services, p) for p in ("EXECUTABLE", "FORECAST")]
    report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
