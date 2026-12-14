"""Compare the two generic V3 readers over the same 50-aircraft envelope, one process per arm."""

import json
import resource
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns, process_time_ns

import focus_native

from focus import frame_kernel
from focus.codec import content_sha256
from focus.data import dense_snapshot
from focus.native import PROTOCOL
from focus.simulation.benchmark_receipts import provenance

HERE = Path(__file__).resolve().parent


def run(path, mode):
    source = HERE.parent / "snapshot50/checked.json"
    ref = json.loads(source.read_bytes())
    if (
        mode not in ("control", "trial")
        or focus_native.PROTOCOL != PROTOCOL
        or not ref["synthetic"]
        or not ref["verified"]
        or ref["frames"] != 47
        or path.stat().st_size != ref["v3_bytes"]
    ):
        raise ValueError("WRONG_PROFILE")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != ref["v3_sha256"]:
        raise ValueError("WRONG_ENVELOPE")
    stats = provenance()
    checker = focus_native if mode == "trial" else None
    with (
        frame_kernel.enabled(focus_native) as calls,
        dense_snapshot._discarded_ascii_trial(checker) as discarded,
    ):
        start, cpu = perf_counter_ns(), process_time_ns()
        retained = dense_snapshot.document(raw, keep=set())
        interval = {"cpu_ns": process_time_ns() - cpu, "wall_ns": perf_counter_ns() - start}
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    jobs = retained["census"]["jobs"]
    counts = Counter(job["disposition"] for job in jobs)
    if (
        len(jobs) != 375000
        or counts["VERIFIED_COMPLETE"] != 105000
        or len({job["job_id"] for job in jobs}) != len(jobs)
        or sorted({job["line"] for job in jobs}) != retained["census"]["lines"]
        or len(retained["census"]["lines"]) != 50
        or calls["window"] != ref["frames"]
        or calls["restore"] != ref["frames"]
        or calls["python_window"]
        or calls["python_restore"]
        or bool(discarded["entries"]) != (mode == "trial")
    ):
        raise ValueError("WRONG_INVENTORY")
    return {
        **stats,
        **interval,
        "scope": "V3 generic document validation only, no seal, typed staging or publication",
        "synthetic": True,
        "mode": mode,
        "peak_read_rss_kib": peak,
        "dispositions": counts,
        "retained_sha256": content_sha256(retained, stream=True),
        "calls": calls,
        "fragments": discarded,
        "wire_sha256": ref["v3_sha256"],
        "logical_sha256": ref["logical_sha256"],
        "logical_bytes": ref["logical_bytes"],
        "module_sha256": sha256(Path(focus_native.focus_native.__file__).read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]), sys.argv[2]), indent=2, sort_keys=True))
