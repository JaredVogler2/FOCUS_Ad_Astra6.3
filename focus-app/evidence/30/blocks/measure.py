"""Measure one dictionary-heavy block using the same synthetic V2 frame in each process."""

import json
import resource
import sys
from hashlib import sha256
from pathlib import Path
from time import monotonic_ns, process_time_ns

from focus.data import dense_snapshot as d

frame = Path(sys.argv[1]).read_bytes()
task = sys.argv[2]
match = d._FRAME.fullmatch(frame)
assert match is not None
if task == "pack":
    # Extract through the reference decompressor in another process before measurement.
    raw = Path(sys.argv[3]).read_bytes()
    assert sha256(raw).hexdigest().encode() == match[5]
wall = monotonic_ns()
start = process_time_ns()
if task == "unpack":
    raw = d._unpack(match)
elif task == "pack":
    assert d._pack(raw, int(match[2])) == frame
else:
    raise ValueError(task)
cpu = process_time_ns() - start
elapsed = monotonic_ns() - wall
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
assert sha256(raw).hexdigest().encode() == match[5]
if task == "unpack" and len(sys.argv) > 3:
    Path(sys.argv[3]).write_bytes(raw)
print(
    json.dumps(
        {
            "task": task,
            "synthetic": True,
            "module_sha": sha256(Path(d.__file__).read_bytes()).hexdigest(),
            "raw_sha": match[5].decode(),
            "offset": int(match[2]),
            "wire_sha": sha256(frame).hexdigest(),
            "wire_bytes": len(frame),
            "raw_bytes": len(raw),
            "peak_rss_kib": peak,
            "cpu_ms": cpu // 1000000,
            "elapsed_ms": elapsed // 1000000,
        }
    )
)
