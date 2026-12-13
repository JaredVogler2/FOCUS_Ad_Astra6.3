"""Size a first-cut forecast for a single high-volume synthetic aircraft.

No worker lease, staging, authentication, publication, SQL write or live input.
Run in two processes so the read side starts with no scheduling objects in memory.
"""

import gzip
import json
import platform
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from focus.codec import canonical_bytes, strict_loads
from focus.ids import digest_id
from focus.publication.projections import manifest, rows_from_document
from focus.publication.serializer import prepare_plan, read_document
from focus.validation.publication import _MAX_BYTES


def measure(timings, label, function, *args, **kwargs):
    start = perf_counter_ns()
    cpu = process_time_ns()
    result = function(*args, **kwargs)
    timings[label] = {
        "wall_ns": perf_counter_ns() - start,
        "cpu_ns": process_time_ns() - cpu,
        "process_peak_rss_kib": getrusage(RUSAGE_SELF).ru_maxrss,
    }
    return result


def write_wire(root):
    from focus.clock import FixedClock
    from focus.config import load_settings
    from focus.data.fixture_store import FixtureStore
    from focus.data.runtime_store import RuntimeRepositories
    from focus.engine.max.optimizer.orchestrator import plan
    from focus.engine.model import EngineContext
    from focus.runtime import build_services
    from focus.simulation.position_trial import load_position_cut
    from focus.simulation.production_workload import WorkloadProfile

    timings = {}
    profile = WorkloadProfile(
        baseline_tasks=4500, rework_tasks=3000, open_rework_percent=100, network="interwoven"
    )
    snap = measure(timings, "cut", load_position_cut, root, 1, profile=profile)
    services = build_services(
        replace(load_settings({}), role="app"),
        repositories=RuntimeRepositories(FixtureStore(root)),
        clock=FixedClock(snap.cutoff),
    )
    context = measure(timings, "context", EngineContext.from_snapshot, snap, "FORECAST")
    candidate, receipt, _ = measure(
        timings,
        "solve_and_final",
        plan,
        context,
        services,
        budget=180,
        max_moves=0,
        max_repairs=0,
        requested_mode="full",
        solver_enabled=False,
        grading_policy=services.policies.grading,
        worker_run_id=digest_id("WRK", ("size-only", snap.id)),
    )
    if (
        not receipt.valid
        or receipt.required_skips
        or receipt.violations
        or len(candidate.dispositions) != 7500
    ):
        raise ValueError("FORECAST_INVALID")
    raw, binding = measure(timings, "prepare_wire", prepare_plan, candidate, snap)
    if sha256(raw).hexdigest() != binding.content_sha:
        raise ValueError("CONTENT_MISMATCH")
    (root / "forecast").write_bytes(raw)
    doc = strict_loads(raw)
    sizes = {key: len(canonical_bytes(value)) for key, value in doc.items()}
    sections = {key: len(canonical_bytes(value)) for key, value in doc["plan"].items()}
    return {
        "profile": profile.parameters(),
        "purpose": candidate.purpose,
        "snapshot_id": snap.id,
        "snapshot_bytes": len(snap.payload.raw),
        "jobs": len(candidate.dispositions),
        "aircraft": len(candidate.aircraft_outcomes),
        "dispositions": Counter(item["disposition"] for item in candidate.dispositions),
        "edges": len(snap.sections["graph"].edges),
        "candidate_id": candidate.id,
        "receipt_id": receipt.id,
        "violations": len(receipt.violations),
        "required_skips": receipt.required_skips,
        "content_sha": binding.content_sha,
        "publication_uncompressed_limit": _MAX_BYTES,
        "publication_uncompressed_bytes": len(raw),
        "publication_gzip_level6_bytes": len(gzip.compress(raw, compresslevel=6, mtime=0)),
        "candidate_wire_sections_bytes": sections,
        "publication_wire_sections_bytes": sizes,
        "sensitivity_50_times_raw_bytes": 50 * len(raw),
        "timings": timings,
    }


def read_wire(root):
    raw = (root / "forecast").read_bytes()
    timings = {}
    doc = measure(timings, "read_document", read_document, raw)
    projection = measure(timings, "projection", rows_from_document, doc)
    pid = digest_id("PLN", ("size-only", doc["plan"].id))
    counts, digest = measure(timings, "manifest", manifest, pid, projection)
    if counts["PlanJobDisposition"] != 7500 or counts["PlanAircraftOutcome"] != 1:
        raise ValueError("INCOMPLETE_INVENTORY")
    return {
        "content_sha": sha256(raw).hexdigest(),
        "synthetic_plan_id": pid,
        "manifest_sha": digest,
        "row_counts": counts,
        "timings": timings,
    }


def measure_wire():
    with TemporaryDirectory() as root:
        result = {}
        for task in ("write", "read"):
            cmd = [sys.executable, "-m", "evidence.19.manifest.wire", task, root]
            result[task] = json.loads(subprocess.check_output(cmd))
        if result["write"]["content_sha"] != result["read"]["content_sha"]:
            raise ValueError("CONTENT_MISMATCH")
        return {
            "synthetic": True,
            "scope": "One-aircraft FORECAST wire sizing only, with synthetic worker and plan IDs. No staging or publication.",
            "sensitivity": "50 times raw bytes is arithmetic only. No fleet extrapolation of timing, feasibility or compression.",
            "platform": platform.system(),
            "python": platform.python_version(),
            **result,
        }


if __name__ == "__main__":
    if platform.system() != "Linux":
        raise RuntimeError("Requires Linux ru_maxrss")
    if len(sys.argv) == 3:
        output = {"write": write_wire, "read": read_wire}[sys.argv[1]](Path(sys.argv[2]))
    else:
        output = measure_wire()
    print(json.dumps(output, indent=2, sort_keys=True))
