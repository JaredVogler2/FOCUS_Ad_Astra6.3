"""Compare two complete framed readers on identical synthetic scheduler outputs."""

import gc
import json
import os
import resource
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus import frame_kernel, native, plan_wire
from focus.config import load_settings
from focus.data import dense_snapshot, plan_reader
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import build_fleet
from focus.data.runtime_store import RuntimeRepositories
from focus.engine.max.optimizer.orchestrator import run_plan
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.publication import serializer
from focus.runtime import build_services
from focus.simulation.benchmark_receipts import fleet_counts, provenance
from focus.validation import publication
from focus.validation.decode import decode_candidate
from tests.integration.test_plan_wire import dense
from tests.unit.test_decoder import _admit

from ..receipt_next.compare import SPEC

PAIRS = 8
ARMS = ("individual", "grouped")


def require(ok):
    if not ok:
        raise RuntimeError("Framed document comparison failed")


def arm(name):
    return patch.object(plan_reader._PlanReader, "_group_plan_rows", name == "grouped")


def paired(invoke, expected):
    samples = {key: {"cpu_ns": [], "elapsed_ns": []} for key in ARMS}
    for i in range(1 + PAIRS):
        for label in ARMS[:: 1 if i % 2 == 0 else -1]:
            with arm(label):
                gc.collect()
                start, cpu = perf_counter_ns(), process_time_ns()
                actual = invoke()
                duration = process_time_ns() - cpu
                elapsed = perf_counter_ns() - start
                require(actual == expected)
                del actual
            if i:
                samples[label]["cpu_ns"].append(duration)
                samples[label]["elapsed_ns"].append(elapsed)
    for row in samples.values():
        for key in ("cpu_ns", "elapsed_ns"):
            row["median_" + key] = int(median(row[key]))
    return samples


def proofs(raw, expected, cut):
    args = {"snapshot": cut, "policy": cut.policy}
    staged = replace(expected, stage_id=digest_id("STG", expected.content_sha))
    results = (
        publication.validate_final_artifact(raw, expected=expected, **args),
        publication.validate_artifact(raw, kind="DETACHED", expected=expected, **args),
        publication.validate_artifact(raw, kind="READBACK", expected=staged, **args),
    )
    for check in results:
        require(
            check.valid
            and not check.violations
            and check.content_sha == expected.content_sha
            and check.candidate_id == expected.candidate_id
            and not check.required_skips
        )
    return results


def measure(plan, cut, kernel):
    candidate, unsigned = dense(plan)
    raw, expected = serializer.prepare_plan(candidate, cut)
    require(
        raw.startswith(plan_wire.PUBLICATION_START)
        and candidate.receipt["decision_digest"] == plan.receipt["decision_digest"]
        and sha256(raw).hexdigest() == expected.content_sha
        and sha256(unsigned).hexdigest() == candidate.sha
    )
    with arm("individual"):
        doc, malformed = publication._decode(raw, expected)
        require(not malformed and doc["plan"] == candidate)
        require(b"".join(plan_wire.publication_chunks(doc, len(raw))) == raw)
        reference = proofs(raw, expected, cut)
    result = {
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "decision_digest": plan.receipt["decision_digest"],
        "candidate": candidate.id,
        "candidate_bytes": len(unsigned),
        "wire_bytes": len(raw),
        "logical_bytes": sum(
            len(b)
            for b in dense_snapshot.framed_blocks(
                raw, plan_wire.PUBLICATION_START, plan_wire._FRAME_BYTES
            )
        ),
        "wire_sha": expected.content_sha,
        "validation_ids": {r.kind: r.id for r in reference},
        "required_skips": sum(r.required_skips for r in reference),
        "violations": sum(len(r.violations) for r in reference),
    }
    for mode, context in (("python", nullcontext()), ("native", frame_kernel.enabled(kernel))):
        with context as counters:
            with arm("grouped"):
                require(proofs(raw, expected, cut) == reference)
            samples = {
                "publication": paired(lambda: publication._decode(raw, expected), (doc, [])),
                "candidate": paired(
                    lambda: decode_candidate(unsigned, candidate_id=candidate.id), candidate
                ),
            }
            if counters is not None:
                require(counters["restore"] > 0 and counters["encode"] > 0)
                require(not counters["python_restore"] and not counters["python_encode"])
                samples["calls"] = dict(counters)
            result[mode] = samples
    return result


def run():
    require(os.environ.get("PYTHONHASHSEED") == "42")
    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    kernel = native._trial_kernel()
    require(kernel is not None)
    data = {
        **provenance(),
        "synthetic": True,
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "source": {
            module.__name__: sha256(Path(module.__file__).read_bytes()).hexdigest()
            for module in (plan_reader, dense_snapshot, publication, plan_wire)
        },
        "seed": SPEC.seed,
        "engine": "python",
        "solver_enabled": False,
        "max_moves": 0,
        "native_protocol": native.PROTOCOL,
        "frame_bytes": plan_wire._FRAME_BYTES,
        "batch": dense_snapshot._BATCH,
        "plans": {},
    }
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        cut = _admit(root, build_fleet(SPEC)).snapshot
        data.update(snapshot=cut.id, fleet=fleet_counts(cut), policy=cut.policy_id)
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
            data["plans"][purpose] = measure(plan, cut, kernel)
    data["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return data


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
