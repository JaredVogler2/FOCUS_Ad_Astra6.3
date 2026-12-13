"""Replay the stage 20 synthetic line through the integrated dense snapshot and stager."""

import json
import resource
import zlib
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.config import load_settings
from focus.data import dense_snapshot
from focus.data.snapshot_builder import admit, build_snapshot
from focus.data.staging_snapshot import _census, _StagerBatches
from focus.policy import load_policy_set
from focus.simulation.benchmark_receipts import provenance


def measure():
    fleet = import_module("evidence.20.scale.fleet")
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    line = 1301
    with TemporaryDirectory() as folder:
        sources = fleet.line_sources(fleet.prepare(), line)
        ctx = fleet.capture(sources, Path(folder), (cfg, policies), line)
    del sources
    facts = admit(ctx)
    legacy = build_snapshot(facts)
    assert not legacy.payload.raw.startswith(dense_snapshot.START)
    facts.ctx.dense = True
    started = perf_counter_ns()
    cut = build_snapshot(facts)
    encoded = perf_counter_ns()
    assert cut.counts == legacy.counts and cut.sections == legacy.sections
    v1, wire = legacy.payload.raw, cut.payload.raw
    offset = 0
    parts = []
    for block in dense_snapshot.blocks(wire):
        assert block == memoryview(v1)[offset : offset + len(block)]
        parts.append(len(block))
        offset += len(block)
    assert offset == len(v1)
    del block
    restored = perf_counter_ns()
    staging = _StagerBatches()
    doc = dense_snapshot.document(wire, keep=staging.keep, batch=staging)
    jobs = _census(doc, staging)
    sections = staging.sections(doc["sections"], policies.planning)
    finished = perf_counter_ns()
    assert jobs.by_id.keys() == legacy.census.by_id.keys()
    assert sections["graph"].edges == legacy.sections["graph"].edges
    assert sections["phases"] == legacy.sections["phases"]
    assert sections["economics"] == legacy.sections["economics"]
    assert sections["incumbent"] == legacy.sections["incumbent"]
    assert sections["qualifications"].requirements == legacy.sections["qualifications"].requirements
    assert sections["durations"].estimates == legacy.sections["durations"].estimates
    return {
        "synthetic": True,
        "scope": "Single-line storage and typed view comparison",
        **provenance(),
        "planning_policy_id": cut.policy_id,
        "zlib_runtime": zlib.ZLIB_RUNTIME_VERSION,
        "codec": dense_snapshot.NAME,
        "source": ctx.run.id,
        "v1_bytes": len(v1),
        "v1_sha256": sha256(v1).hexdigest(),
        "wire_bytes": len(wire),
        "wire_sha256": sha256(wire).hexdigest(),
        "frame_lengths": parts,
        "v1_equal": True,
        "typed_checks_equal": True,
        "jobs": len(jobs.by_id),
        "phases": len(sections["phases"]),
        "edges": len(sections["graph"].edges),
        "peak_rss_kib_including_reference": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "encode_ms": (encoded - started) // 1000000,
        "compare_every_byte_ms": (restored - encoded) // 1000000,
        "decode_and_hydrate_ms": (finished - restored) // 1000000,
    }


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2, sort_keys=True))
