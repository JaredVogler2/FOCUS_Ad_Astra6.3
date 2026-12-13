"""Read synthetic V2 frames incrementally, build V3, independently check every byte.

Only outputs counts and digests. The initial trial stopped before sealing the
journal. This diagnostic cannot store or publish a cut.
"""

from __future__ import annotations

import json
import sys
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from time import monotonic, process_time_ns, sleep

from focus.data import dense_snapshot as d
from focus.data.digest_window import DigestWindow
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance


def check(folder, log):
    start = monotonic()
    pack = DigestWindow()
    read = DigestWindow()
    history = sha256()
    old = sha256(d.START)
    new = sha256(d.SHARED_START)
    size = len(d.SHARED_START)
    previous = len(d.START)
    pos = offset = cpu = 0
    result = None
    while True:
        if monotonic() - start > 1800:
            raise TimeoutError("INCOMPLETE_FRAME_INPUT")
        if log.exists():
            complete = log.read_text().splitlines(keepends=True)
            lines = [json.loads(line) for line in complete if line.endswith("\n")]
            blocks = [line for line in lines if line["phase"] == "block"]
            result = next((line for line in lines if line["phase"] == "total"), None)
        else:
            blocks = []
        if pos >= len(blocks):
            if result:
                break
            sleep(1)
            continue
        before = process_time_ns()
        body = (folder / f"{pos:04d}.frame").read_bytes()
        frame = d._FRAME.fullmatch(body)
        assert frame and int(frame[2]) == offset and blocks[pos]["wire"] == len(body)
        if pos:
            assert offset == pos * d._BLOCK
            new.update(b",")
            old.update(b",")
            size += 1
            previous += 1
        converted = (
            body[: frame.start(1)] + b64encode(pack.pack(d._binary(frame[1]))) + body[frame.end(1) :]
        )
        check_frame = d._FRAME.fullmatch(converted)
        assert check_frame
        raw = d._unpack(check_frame, window=read)
        assert len(raw) == blocks[pos]["size"]
        # d._unpack checks the SHA-256, dictionary, first-use order,
        # decompression limit and every token against the Python reference.
        history.update(raw)
        offset += len(raw)
        old.update(body)
        new.update(converted)
        size += len(converted)
        previous += len(body)
        pos += 1
        del raw, body, converted, frame, check_frame
        cpu += process_time_ns() - before
        print(
            f"Verified {pos} frames, {offset} logical bytes, {size} encoded bytes",
            file=sys.stderr,
            flush=True,
        )
    assert (
        history.hexdigest() == result["sha"]
        and offset == result["logical"]
        and offset <= d._MAX_LOGICAL
    )

    def tail(version):
        return b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":%d}' % (
            offset,
            history.hexdigest().encode(),
            version,
        )

    size += len(tail(3))
    previous += len(tail(2))
    new.update(tail(3))
    old.update(tail(2))
    assert previous == result["wire"]
    return {
        "scope": "Synthetic frame verification only",
        "synthetic": True,
        **provenance(),
        "sources": {
            file: sha256(Path(file).read_bytes()).hexdigest()
            for file in (
                "focus/data/digest_window.py",
                "focus/data/dense_snapshot.py",
                "evidence/30/snapshot50/check_frames.py",
            )
        },
        "frames": pos,
        "logical_bytes": offset,
        "logical_sha256": history.hexdigest(),
        "v2_bytes": previous,
        "v2_sha256": old.hexdigest(),
        "v3_bytes": size,
        "v3_sha256": new.hexdigest(),
        "limit": d._LIMIT,
        "fits": size <= d._LIMIT,
        "verified": True,
        "check_cpu_ms": cpu // 1_000_000,
        "peak_check_rss_mib": peak_rss_mb(),
    }


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1]), Path(sys.argv[2])), indent=2, sort_keys=True))
