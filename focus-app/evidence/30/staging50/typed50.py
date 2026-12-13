"""Synthetic 50-aircraft typed hydration only. No source seal, SQL or publication.

Run from the application directory after creating /tmp/ownerV350.wire.
    ulimit -v 4194304
    PYTHONPATH=. .venv/bin/python -B /tmp/typed50.py > /tmp/typed50.log 2>&1
"""

import json
import resource
import sys
import traceback
from collections import Counter
from hashlib import sha256
from pathlib import Path
from time import monotonic, process_time

from focus.config import load_settings
from focus.data import dense_snapshot as d
from focus.data.staging_snapshot import _StagerBatches, _census
from focus.policy import load_policy_set

wire_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/ownerV350.wire")
receipt_path = Path("evidence/30/snapshot50/checked.json")
receipt = json.loads(receipt_path.read_text())
begin = monotonic()
cpu_begin = process_time()
reserve = bytearray(2 << 20)  # release on MemoryError solely for fault reporting
seen = 0
offset = 0
unpack_s = 0.0
batch_s = 0.0
current = "init"
batch_counts = Counter()
hydrate_start = None
original_unpack = d._unpack
original_read = d._Reader.read


def mark(phase, **detail):
    status = dict(
        (k.rstrip(":"), int(v))
        for k, v, _ in (
            row.split()
            for row in Path("/proc/self/status").read_text().splitlines()
            if row.startswith(("VmSize:", "VmRSS:", "VmPeak:"))
        )
    )
    print(
        json.dumps(
            {
                "phase": phase,
                "reader": current,
                "frames": seen,
                "logical": offset,
                "elapsed_s": round(monotonic() - begin, 3),
                "cpu_s": round(process_time() - cpu_begin, 3),
                "unpack_s": round(unpack_s, 3),
                "batch_s": round(batch_s, 3),
                "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "rss_kib": status["VmRSS"],
                "vm_kib": status["VmSize"],
                "vm_peak_kib": status["VmPeak"],
                **detail,
            },
            sort_keys=True,
        ),
        flush=True,
    )


def observe_unpack(frame, **kw):
    global seen, offset, unpack_s
    started = monotonic()
    assert int(frame[2]) == offset
    mark("unpack_start", frame=seen + 1)
    raw = original_unpack(frame, **kw)
    unpack_s += monotonic() - started
    seen += 1
    offset += len(raw)
    mark("unpack_done", unpack_duration_s=round(monotonic() - started, 3))
    return raw


def observe_read(self, path=()):
    global current
    previous = current
    current = ".".join(path) if path else "root"
    watch = (
        path in self.paths
        or path in (("census", "jobs"), ("census",))
        or (len(path) == 2 and path[0] == "sections")
    )
    if watch:
        mark("collection_start")
    value = original_read(self, path)
    if watch:
        mark(
            "collection_done",
            typed=batch_counts.get(current),
            count=len(value) if isinstance(value, (list, dict)) else None,
        )
    current = previous
    return value


class MonitoredBatches(_StagerBatches):
    def __call__(self, path, batch):
        global batch_s
        count = len(batch)
        started = monotonic()
        super().__call__(path, batch)
        batch_s += monotonic() - started
        batch_counts[".".join(path)] += count


def run():
    global current, hydrate_start
    limit = resource.getrlimit(resource.RLIMIT_AS)[0]
    assert 0 < limit <= (4 << 30)
    assert receipt["synthetic"] and receipt["verified"] and receipt["fits"]
    sources = {
        f: sha256(Path(f).read_bytes()).hexdigest()
        for f in (
            "focus/data/staging_snapshot.py",
            "focus/data/dense_snapshot.py",
            "focus/data/digest_window.py",
            "focus/codec.py",
            "evidence/30/snapshot50/checked.json",
        )
    }
    policies = load_policy_set(load_settings({}))
    mark(
        "start",
        synthetic=True,
        scope="Typed stager model only, no source seal or publication",
        address_space_limit=limit,
        sources=sources,
        python=sys.version.split()[0],
        script_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
        planning_policy_id=policies.planning.policy_id,
    )
    wire = wire_path.read_bytes()
    assert len(wire) == receipt["v3_bytes"] <= d._LIMIT and wire.startswith(d.SHARED_START)
    digest = sha256(wire).hexdigest()
    assert digest == receipt["v3_sha256"]
    assert wire.endswith(
        b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":3}'
        % (receipt["logical_bytes"], receipt["logical_sha256"].encode())
    )
    mark(
        "wire_verified",
        wire_bytes=len(wire),
        wire_sha256=digest,
        logical_sha256=receipt["logical_sha256"],
    )
    d._unpack = observe_unpack
    d._Reader.read = observe_read
    hydrate_start = monotonic()
    batches = MonitoredBatches()
    body = d.document(wire, keep=batches.keep, batch=batches)
    assert seen == receipt["frames"] and offset == receipt["logical_bytes"]
    current = "census"
    mark(
        "document_verified",
        typed_counts=dict(batch_counts),
        known_ids=len(batches.identities),
        labels=len(batches.labels),
    )
    jobs = _census(body, batches)
    mark(
        "census_done",
        jobs=len(jobs.by_id),
        aircraft=len(jobs.lines),
        complete=len(jobs.verified_complete),
    )
    current = "sections"
    sections = batches.sections(body["sections"], policies.planning)
    assert not batches.values
    loaded = monotonic()
    mark("sections_done", hydrate_elapsed_s=round(loaded - hydrate_start, 3))
    current = "checks"
    assert len(jobs.lines) == 50 and len(jobs.by_id) == len(jobs.job_index) == 375_000
    assert len(jobs.by_id) - len(jobs.verified_complete) == 270_000
    assert set(jobs.lines) == sections["economics"].keys()
    assert not any(p.job not in jobs.by_id for p in sections["phases"])
    assert len(sections["graph"].edges) == batch_counts["sections.graph.edges"]
    assert len(sections["phases"]) == batch_counts["sections.quality.phases"]
    assert (
        len(sections["qualifications"].requirements)
        == batch_counts["sections.qualifications.requirements"]
    )
    assert len(sections["durations"].estimates) == batch_counts["sections.durations.estimates"]
    assert len(sections["workforce"].people) == batch_counts["sections.workforce.people"]
    assert (
        len(sections["inspections"].triggers) == batch_counts["sections.quality.inspections.triggers"]
    )
    mark(
        "verified",
        synthetic=True,
        wire_verified=True,
        full_typed_hydration=True,
        source_sealed=False,
        aircraft=len(jobs.lines),
        jobs=len(jobs.by_id),
        verified_complete=len(jobs.verified_complete),
        open_jobs=len(jobs.by_id) - len(jobs.verified_complete),
        typed_counts=dict(batch_counts),
        hydrate_elapsed_s=round(loaded - hydrate_start, 3),
        wire_sha256=digest,
        logical_sha256=receipt["logical_sha256"],
    )


try:
    run()
except BaseException as exc:
    reserve = None
    mark(
        "failed",
        exception=type(exc).__name__,
        typed_counts=dict(batch_counts),
        traceback=[
            {"file": Path(t.filename).name, "line": t.lineno, "function": t.name}
            for t in traceback.extract_tb(exc.__traceback__)
        ],
    )
    raise
