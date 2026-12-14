"""Isolate the parser by replaying authenticated blocks, without domain conversion."""

import json
import os
import resource
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from focus import plan_wire
from focus.codec import canonical_bytes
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
from focus.simulation.benchmark_receipts import fleet_counts
from tests.integration.test_plan_wire import dense
from tests.unit.test_decoder import _admit

from .compare import SPEC, arm, paired, require


def measure(plan, cut):
    candidate, _ = dense(plan)
    raw, expected = serializer.prepare_plan(candidate, cut)
    reference = serializer.read_document(raw)
    require(reference["plan"] == candidate)
    start = plan_wire.PUBLICATION_START
    blocks = tuple(dense_snapshot.framed_blocks(raw, start, plan_wire._FRAME_BYTES))
    logical = b"".join(blocks)
    require(logical == canonical_bytes(reference))

    def replay(*args):
        require(args == (raw, start, plan_wire._FRAME_BYTES))
        return iter(blocks)

    def read():
        return plan_wire.read_framed(raw, publication=True)

    with arm("individual"):
        body = read()
        require(canonical_bytes(body) == logical)
    with patch.object(plan_reader, "framed_blocks", replay):
        samples = paired(read, body)
    return {
        "candidate": candidate.id,
        "wire_sha": expected.content_sha,
        "wire_bytes": len(raw),
        "logical_bytes": len(logical),
        "logical_sha": sha256(logical).hexdigest(),
        "samples": samples,
    }


def run():
    require(os.environ.get("PYTHONHASHSEED") == "42")
    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    data = {
        "synthetic": True,
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "plans": {},
    }
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        cut = _admit(root, build_fleet(SPEC)).snapshot
        data.update(snapshot=cut.id, fleet=fleet_counts(cut))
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
            data["plans"][purpose] = measure(plan, cut)
    return data


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
