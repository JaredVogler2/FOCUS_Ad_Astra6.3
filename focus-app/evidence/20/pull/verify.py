"""Compare all content receipts independently of host-specific counters."""

import json
from pathlib import Path


def verify():
    path = Path(__file__).parent
    baseline = None
    timings = []
    for name in ("original", "revised", "repeat", "checked"):
        sample = json.loads((path / f"{name}.json").read_bytes())
        stages = sample.pop("timings")
        timing = {k: sample.pop(k) for k in ("wall_ns", "cpu_ns", "peak_kib")}
        if baseline is None:
            baseline = sample
        if sample != baseline or len(sample["datasets"]) != 46:
            raise ValueError("Source receipts differ")
        if sum(row[0] for row in sample["datasets"].values()) != 2225310:
            raise ValueError("Source row count mismatch")
        if stages[-1]["stage"] != "decode_and_verify_journal":
            raise ValueError("Journal readback missing")
        timings.append({"name": name, **timing, "readback_ns": stages[-1]["wall_ns"]})
    return timings


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
