"""Measure strict incumbent and whole-document reads on the same verified publications."""

import gc
import json
import os
import resource
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus import plan_wire
from focus.codec import _convert, canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import build_fleet
from focus.data.incumbent_lookup import IncumbentPlan
from focus.data.runtime_store import RuntimeRepositories
from focus.engine.max.optimizer.orchestrator import run_plan
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.publication import serializer
from focus.runtime import build_services
from focus.simulation.benchmark_receipts import fleet_counts, provenance
from focus.validation import publication
from focus.validation.decode import decode_candidate
from tests.integration.test_plan_wire import dense, unsigned
from tests.unit.test_decoder import _admit

from ..receipt_next.compare import SPEC, require

READERS = ("generic", "bound")
PAIRS = 8


def generic(value):
    return _convert(value, IncumbentPlan, True)


def paired(invoke, expected, *, repeat=1):
    """Alternate order, omit the warm-up, compare each output outside its timer."""
    results = {label: {"elapsed_ns": [], "cpu_ns": []} for label in READERS}
    for i in range(PAIRS + 1):
        for label in READERS[:: 1 if i % 2 == 0 else -1]:
            reader = generic if label == "generic" else publication._read_incumbent
            with patch.object(publication, "_read_incumbent", reader):
                gc.collect()
                elapsed_ns = cpu_ns = 0
                for _ in range(repeat):
                    start, cpu = perf_counter_ns(), process_time_ns()
                    result = invoke()
                    cpu_ns += process_time_ns() - cpu
                    elapsed_ns += perf_counter_ns() - start
                    require(result == expected)
                    del result
            if i:
                results[label]["elapsed_ns"].append(elapsed_ns // repeat)
                results[label]["cpu_ns"].append(cpu_ns // repeat)
    for item in results.values():
        for clock in ("elapsed_ns", "cpu_ns"):
            item["median_" + clock] = int(median(item[clock]))
    return {**results, "reads_per_sample": repeat}


def measure(plan, snapshot, *, framed):
    candidate = (
        dense(plan)[0]
        if framed
        else decode_candidate(canonical_bytes(unsigned(plan)), candidate_id=plan.id)
    )
    raw, expected = serializer.prepare_plan(candidate, snapshot)
    require(
        raw.startswith(plan_wire.PUBLICATION_START) is framed
        and sha256(raw).hexdigest() == expected.content_sha
        and candidate.receipt["decision_digest"] == plan.receipt["decision_digest"]
    )
    typed, malformed = publication._decode(raw, expected)
    require(not malformed)
    require(typed["plan"] == candidate)
    require(b"".join(plan_wire.publication_chunks(typed, len(raw))) == raw)
    proof = publication.validate_final_artifact(
        raw, expected=expected, snapshot=snapshot, policy=snapshot.policy
    )
    with patch.object(publication, "_read_incumbent", generic):
        control = publication.validate_final_artifact(
            raw, expected=expected, snapshot=snapshot, policy=snapshot.policy
        )
    require(
        control == proof
        and proof.valid
        and not proof.violations
        and not proof.required_skips
        and proof.content_sha == expected.content_sha
    )
    incumbent = typed["incumbent"]
    body = canonical_bytes(incumbent)
    value = strict_loads(body)
    require(
        sha256(body).hexdigest() == expected.incumbent_sha
        and len(incumbent.assignments) == len(candidate.assignments)
        and canonical_bytes(generic(value)) == body
    )
    return {
        "framed": framed,
        "bytes": len(raw),
        "incumbent_bytes": len(body),
        "incumbent_sha": expected.incumbent_sha,
        "wire_sha": expected.content_sha,
        "validation_id": proof.id,
        "required_skips": proof.required_skips,
        "violations": len(proof.violations),
        "incumbent": paired(lambda: publication._read_incumbent(value), incumbent, repeat=3),
        "whole_document": paired(lambda: publication._decode(raw, expected), (typed, [])),
    }


def run():
    require(os.environ.get("PYTHONHASHSEED") == "42")
    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    result = {
        **provenance(),
        "synthetic": True,
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "publication_sha": sha256(Path(publication.__file__).read_bytes()).hexdigest(),
        "seed": SPEC.seed,
        "engine": "python",
        "max_moves": 0,
        "solver_enabled": False,
        "plans": {},
    }
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        cut = _admit(root, build_fleet(SPEC)).snapshot
        result.update(snapshot=cut.id, policy=cut.policy_id, fleet=fleet_counts(cut))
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
            result["plans"][purpose] = {
                "assignments": len(plan.assignments),
                "duties": len(plan.duties),
                "jobs": len(plan.dispositions),
                "decision_digest": plan.receipt["decision_digest"],
                "samples": [measure(plan, cut, framed=d) for d in (False, True)],
            }
    result["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
