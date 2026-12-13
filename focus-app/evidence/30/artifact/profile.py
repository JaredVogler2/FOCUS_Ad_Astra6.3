"""One synthetic neutral decode on the pinned V1 worker, followed by an isolated reader.

Pass a clean d77b36b focus-app directory. This profile never signs or stages.
It uses Linux /proc and a 1 GiB address-space ceiling in each sequential child.
"""

from __future__ import annotations

import gc
import json
import os
import platform
import resource
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, process_time
from types import MappingProxyType

BASE = "d77b36bbfd6d2e6f8ece6a2d2bfb76e4ecf9b6b1"
SEED = 2601027
MIB = 1 << 20
LIMIT = 1024 * MIB
START, CPU = monotonic(), process_time()
SAMPLES = []


def mark(stage, **data):
    sample = {
        "stage": stage,
        "elapsed_s": round(monotonic() - START, 3),
        "cpu_s": round(process_time() - CPU, 3),
        **{
            key.rstrip(":") + "_KiB": int(value)
            for key, value, _ in (
                line.split()
                for line in Path("/proc/self/status").read_text().splitlines()
                if line.startswith(("VmRSS:", "VmHWM:", "VmPeak:", "VmSize:"))
            )
        },
        **data,
    }
    SAMPLES.append(sample)
    print(stage, sample["elapsed_s"], sample["VmRSS_KiB"], file=sys.stderr, flush=True)


def instrument(module, names):
    """Record call boundaries. Always return the unmodified result."""

    def trace(name, fn):
        def call(*args, **kwargs):
            mark(name + "_enter")
            result = fn(*args, **kwargs)
            mark(name + "_exit")
            return result

        return call

    for name in names:
        setattr(module, name, trace(name, getattr(module, name)))


def fields_of(record):
    return {f.name: getattr(record, f.name) for f in fields(record) if f.init}


def sizes(items):
    from focus.codec import canonical_chunks

    return {k: sum(map(len, canonical_chunks(v))) for k, v in items.items()}


def writer(root, purpose):
    from focus.data.payloads import Payload
    from focus.engine import projections
    from focus.engine.max.optimizer import orchestrator as engine
    from focus.engine.model import EngineContext
    from focus.ids import digest_id
    from focus.publication.serializer import prepare_plan
    from focus.simulation.benchmark import load_production_cut
    from focus.validation.plan import _hashes

    mark("imports")
    timings = {}
    snap = load_production_cut(root, 1, SEED, timings=timings)
    gc.collect()
    mark("verified_replay", timings_ms=timings, snapshot=snap.id, jobs=len(snap.census.jobs))
    ctx = EngineContext.from_snapshot(snap, purpose)
    mark("context")
    opt = engine.MaxOptimizer(
        ctx,
        max_moves=0,
        max_repairs=0,
        worker_run_id=digest_id("WRK", "artifact-profile-only"),
        solver_enabled=False,
        grading_policy=snap.grading_policy,
    )
    mark("optimizer")
    started = monotonic()
    decode = opt.decode(engine.PriorityState())
    mark(
        "neutral",
        placements=len(decode.placements),
        deferred=len(decode.deferred),
        duties=len(decode.ledger.all_items()),
    )
    ev = opt.evaluate(decode)
    weights = opt.registry.derive_priority_weights(ev.completions)
    run = engine.MaxRun(ev, ev, weights)
    mark("evaluation", breakdown=dict(Counter(d.disposition for d in ev.dispositions.values())))
    instrument(projections, ("_activities", "_digest", "content_sha256", "CandidatePlan"))
    accepted = opt._admit(run, ev, "neutral_seed")
    assert accepted and len(run.retained) == 1, run.validator_rejections
    path, check = run.retained[0]
    assert check.valid and not check.required_skips and not check.violations
    mark("path_validation", checks=len(check.coverage), required_skips=0, violations=0)
    # Mirror the final projection of the neutral path only. This diagnostic never
    # runs economic redispatch or the optional search. Do not pass it to persist.
    run.first_pass_ms = int((monotonic() - started) * 1000)
    run.stages.append(engine.StageMetric("neutral_seed", run.first_pass_ms, 1, 1, "profile"))
    run.stop_reason = "PROFILE_SINGLE_NEUTRAL"
    opt._finish(run, "DISABLED", "profile")
    run.algorithm_status["planning"]["target_shift"] = engine.planning.target_shift(
        snap.cutoff, snap.policy
    )
    run, candidate, check = engine._finalize(opt, run, snap.cutoff)
    assert check.valid and not check.required_skips and not check.violations
    assert len(candidate.dispositions) == len(snap.census.jobs) == 7500
    assert all(
        getattr(path, k) == getattr(candidate, k) for k in ("assignments", "duties", "dispositions")
    )
    mark(
        "final_validation",
        checks=len(check.coverage),
        required_skips=0,
        violations=0,
        assignments=len(candidate.assignments),
        duties=len(candidate.duties),
        crew=sum(len(a.crew) for a in candidate.assignments),
        dispositions=len(candidate.dispositions),
        decision_digest=candidate.receipt["decision_digest"],
        equal_rows_but_distinct_instances={
            k: sum(a is not b for a, b in zip(getattr(path, k), getattr(candidate, k), strict=True))
            for k in ("assignments", "duties", "dispositions")
        },
    )
    with BytesIO() as stream:
        unsigned, full = _hashes(candidate, payload_stream=stream)
        data = Payload(stream.getvalue())
    assert data.content_sha == candidate.sha == unsigned and check.content_sha == full
    mark(
        "candidate_bytes",
        unsigned_bytes=len(data.raw),
        gzip_bytes=len(data.payload_gzip),
        fields_bytes=sizes(fields_of(candidate)),
        unsigned_sha=unsigned,
        full_sha=full,
    )
    del run, path, opt, ctx, weights, ev, decode, data
    gc.collect()
    mark("release_search")
    raw, binding = prepare_plan(candidate, snap)
    payload = Payload(raw)
    assert binding.content_sha == payload.content_sha
    mark(
        "publication_bytes",
        raw_bytes=len(raw),
        gzip_bytes=len(payload.payload_gzip),
        sha=binding.content_sha,
    )
    (root / "publication").write_bytes(raw)


def main():
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    if len(sys.argv) == 4 and sys.argv[1] in {"writer", "reader", "compact"}:
        resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
        sys.path.insert(0, str(Path.cwd()))
        root = Path(sys.argv[2])
        mark("start")
        if sys.argv[1] == "writer":
            writer(root, sys.argv[3])
        elif sys.argv[1] == "reader":
            reader(root)
        else:
            compact(root)
        print(json.dumps(SAMPLES))
        return
    if len(sys.argv) not in {2, 3} or (len(sys.argv) == 3 and sys.argv[2] != "FORECAST"):
        raise SystemExit("profile.py <d77b36b-focus-app> [FORECAST]")
    purpose = "FORECAST" if len(sys.argv) == 3 else "EXECUTABLE"
    app = Path(sys.argv[1]).resolve()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=app, text=True).strip()

    if git("rev-parse", "HEAD") != BASE or git(
        "status", "--short", "--", "focus", "fixtures", "queries", "schema", "sql"
    ):
        raise SystemExit("Use the clean pinned checkout specified in README.md")
    result = {
        "base": BASE,
        "seed": SEED,
        "python": platform.python_version(),
        "machine": platform.machine(),
        "address_space_limit_bytes": LIMIT,
        "synthetic": True,
        "aircraft": 1,
        "purpose": purpose,
        "search": "PROFILE_SINGLE_NEUTRAL",
        "staged": False,
        "published": False,
    }
    with TemporaryDirectory() as tmp:
        env = {
            "PATH": os.environ["PATH"],
            "PYTHONHASHSEED": "42",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LC_ALL": "C.UTF-8",
        }
        modes = ("writer", "reader", "compact") if purpose == "FORECAST" else ("writer", "reader")
        for mode in modes:
            child = [sys.executable, "-B", str(Path(__file__).resolve()), mode, tmp, purpose]
            output = subprocess.check_output(child, env=env, cwd=app, text=True)
            result[mode] = json.loads(output)
    print(json.dumps(result, indent=2, sort_keys=True))


@dataclass(frozen=True, slots=True, eq=False)
class _Disposition(Mapping):
    """Diagnostic representation. It never enters a candidate or validator."""

    job: str
    disposition: str
    reason: str | None
    release_minute: int | None
    deferred: tuple

    def __len__(self):
        return 5

    def __iter__(self):
        return iter(self.__slots__)

    def __getitem__(self, key):
        if key not in self.__slots__:
            raise KeyError(key)
        return getattr(self, key)


def retained(items):
    """Approximate incremental sizes, first reference wins within each call."""
    seen = set()

    def visit(value):
        if id(value) in seen:
            return 0
        seen.add(id(value))
        n = sys.getsizeof(value)
        if isinstance(value, Mapping):
            if type(value) is MappingProxyType:
                (backing,) = gc.get_referents(value)
                n += sys.getsizeof(backing)
            for k, v in value.items():
                n += visit(k) + visit(v)
        elif isinstance(value, (tuple, list, frozenset)):
            n += sum(visit(v) for v in value)
        elif is_dataclass(value):
            n += sum(visit(getattr(value, f.name)) for f in fields(value))
        return n

    result = {k: visit(v) for k, v in items.items()}
    seen.clear()
    return result


def reader(root):
    from focus.codec import canonical_chunks
    from focus.data.plan_store import _rows
    from focus.data.publication_projections import hash_rows
    from focus.ids import digest_id
    from focus.publication.projections import rows_from_document
    from focus.publication.serializer import read_document
    from focus.validation import decode, publication

    raw = (root / "publication").read_bytes()
    mark("raw", raw_bytes=len(raw), sha=sha256(raw).hexdigest())
    instrument(publication, ("strict_loads", "decode_candidate_object", "_canonical"))
    instrument(decode, ("CandidatePlan",))
    doc = read_document(raw)
    mark("document")
    del raw
    gc.collect()
    mark("decoded_only")
    candidate = doc["plan"]
    model = rows_from_document(doc)
    mark("read_model", counts={k: len(v) for k, v in model.items()})
    prepared = _rows(digest_id("PLN", "artifact-profile-only"), model)
    mark("prepared_rows", projection_digest=hash_rows(prepared))

    # Sizing traversals need a set of visited IDs. Their peak is deliberately
    # separate from the uninstrumented read and projection memory above.
    mark(
        "wire_breakdown",
        fields_bytes=sizes(doc),
        hard_edges=len(doc["hard_edges"]),
        rework_links=len(doc["rework_links"]),
        labels_bytes=sizes(doc["labels"]),
        incumbent_bytes=sizes(fields_of(doc["incumbent"])),
        drafted_goals=len(doc["goal_drafts"]),
    )
    mark(
        "estimate",
        candidate_bytes=retained(fields_of(candidate)),
        document_bytes=retained(doc),
        incremental_bytes=retained({"doc": doc, "model": model, "prepared": prepared}),
    )
    duties = candidate.duties
    assignments = candidate.assignments
    rows = candidate.dispositions
    alternative = tuple(_Disposition(**row) for row in rows)
    assert alternative == rows
    digest = sha256()
    replacement = sha256()
    for chunk in canonical_chunks(rows):
        digest.update(chunk)
    for chunk in canonical_chunks(alternative):
        replacement.update(chunk)
    assert digest.digest() == replacement.digest()
    (backing,) = gc.get_referents(rows[0])
    mark(
        "representation",
        disposition_row_bytes=sys.getsizeof(rows[0]) + sys.getsizeof(backing),
        frozen_mapping_row_bytes=sys.getsizeof(alternative[0]),
        disposition_prototype_sha=digest.hexdigest(),
        original_bytes=retained({"rows": rows})["rows"],
        frozen_mapping_bytes=retained({"rows": alternative})["rows"],
        duty_row_bytes=sys.getsizeof(duties[0]),
        assignment_row_bytes=sys.getsizeof(assignments[0]),
        duty_person_distinct=len({d.person for d in duties}),
        duty_person_objects=len({id(d.person) for d in duties}),
        duty_timestamp_distinct=len({t for d in duties for t in (d.start, d.end)}),
        assignment_pool_distinct=len({a.pool for a in assignments}),
        assignment_pool_objects=len({id(a.pool) for a in assignments}),
        deferred_rows=sum(len(d["deferred"]) for d in rows),
    )


def compact(root):
    """Compare unmodified V1 to two independent representation experiments."""
    from focus.codec import canonical_chunks
    from focus.data import dense_snapshot as codec
    from focus.data.payloads import Payload
    from focus.publication.serializer import read_document
    from focus.validation.bindings import wire_sha
    from focus.validation.decode import decode_candidate

    raw = (root / "publication").read_bytes()
    doc = read_document(raw)
    assert wire_sha(doc) == sha256(raw).hexdigest()

    def trial(label, data):
        # Binary equality of every byte, including nested declaration order.
        logical = b"".join(canonical_chunks(data))
        t0 = process_time()
        wire = codec.encode(data, shared=True)
        t1 = process_time()
        pos = count = 0
        for block in codec.blocks(wire):
            assert logical.startswith(block, pos)
            pos += len(block)
            count += 1
        t2 = process_time()
        assert pos == len(logical)
        mark(
            label,
            logical_bytes=len(logical),
            gzip_bytes=len(Payload(logical).payload_gzip),
            logical_sha=sha256(logical).hexdigest(),
            framed_bytes=len(wire),
            framed_sha=sha256(wire).hexdigest(),
            framed_gzip_bytes=len(Payload(wire).payload_gzip),
            encode_cpu_s=round(t1 - t0, 3),
            expand_cpu_s=round(t2 - t1, 3),
            frames=count,
            exact_roundtrip=True,
        )
        return wire

    plan = doc["plan"]
    unsigned = {k: v for k, v in fields_of(plan).items() if k not in plan.__hash_exclude__}
    assert wire_sha(unsigned) == plan.sha
    packed = trial("unsigned_candidate", unsigned)
    restored = decode_candidate(b"".join(codec.blocks(packed)), candidate_id=plan.id)
    assert restored == plan
    del packed, restored, unsigned
    graph = {k: doc[k] for k in ("hard_edges", "rework_links")}
    refs = {k: {"count": len(rows), "sha256": wire_sha(rows)} for k, rows in graph.items()}
    body = {**doc, **refs, "publication_version": 2}
    # This is a size comparison, never a substitute for independent reconstruction.
    reconstructed = {**body, **graph, "publication_version": 1}
    assert wire_sha(reconstructed) == sha256(raw).hexdigest()
    mark("v1_graph", graph_declarations=refs, raw_bytes=len(raw), sha=wire_sha(reconstructed))
    del raw, doc, graph, reconstructed
    gc.collect()
    trial("graph_bound_document", body)


if __name__ == "__main__":
    main()
