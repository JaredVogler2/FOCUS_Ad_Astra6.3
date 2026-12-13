"""Direct protocol-3 test on all synthetic fleet frames. No engine dispatch."""

from __future__ import annotations

import json
import resource
import sys
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from time import monotonic_ns, process_time_ns

import focus_native

from focus.data import dense_snapshot as dense
from focus.data.digest_window import DigestWindow
from focus.native import PROTOCOL
from tests.native.test_token_restore import trial_unpack


def verify(folder):
    reference = Path("evidence/30/snapshot50/checked.json")
    ref = json.loads(reference.read_bytes())
    if not ref["verified"] or ref["frames"] != 47 or focus_native.PROTOCOL != PROTOCOL:
        raise ValueError("invalid reference or native protocol")
    pack = DigestWindow()
    read = DigestWindow()
    expected = sha256(dense.START)
    wire = sha256(dense.SHARED_START)
    logical = sha256()
    offset = 0
    size = len(dense.SHARED_START)
    tokens = 0
    encode_cpu = decode_cpu = 0
    start, cpu = monotonic_ns(), process_time_ns()
    for i in range(ref["frames"]):
        body = (folder / f"{i:04d}.frame").read_bytes()
        frame = dense._FRAME.fullmatch(body)
        if frame is None or int(frame[2]) != offset or offset != i * dense._BLOCK:
            raise ValueError("wrong frame")
        if i:
            expected.update(b",")
            wire.update(b",")
            size += 1
        expected.update(body)
        packed = pack.pack(dense._binary(frame[1]))
        converted = body[: frame.start(1)] + b64encode(packed) + body[frame.end(1) :]
        wire.update(converted)
        size += len(converted)
        revised = dense._FRAME.fullmatch(converted)
        tick = process_time_ns()
        raw = trial_unpack(focus_native, revised, window=read)
        decode_cpu += process_time_ns() - tick
        logical.update(raw)

        def require_native(block):
            nonlocal tokens
            value = focus_native.digest_tokens(block)
            if value is None:
                raise ValueError("native tokenization unavailable")
            tokens += 1
            return value

        tick = process_time_ns()
        recomputed = dense._pack(raw, offset, tokenizer=require_native)
        encode_cpu += process_time_ns() - tick
        if recomputed != body:
            raise ValueError("native tokenization changed frame bytes")
        offset += len(raw)
        del raw, recomputed, body, frame, converted, revised, packed
        print(f"Checked frame {i + 1} / 47", file=sys.stderr, flush=True)

    def tail(version):
        return b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":%d}' % (
            offset,
            logical.hexdigest().encode(),
            version,
        )

    expected.update(tail(2))
    wire.update(tail(3))
    size += len(tail(3))
    observed = {
        "logical_sha256": logical.hexdigest(),
        "logical_bytes": offset,
        "v2_sha256": expected.hexdigest(),
        "v3_sha256": wire.hexdigest(),
        "v3_bytes": size,
        "frames": tokens,
    }
    if any(ref[k] != v for k, v in observed.items()):
        raise ValueError("reference mismatch")
    binary = next(Path(focus_native.__file__).parent.glob("*.so"))
    return {
        **observed,
        "scope": "Synthetic V3 restore and V2 repack only, protocol 3, no publication or dispatch",
        "verified": True,
        "cpu_ms": (process_time_ns() - cpu) / 1e6,
        "wall_ms": (monotonic_ns() - start) / 1e6,
        "v3_unpack_cpu_ms": decode_cpu / 1e6,
        "v2_pack_cpu_ms": encode_cpu / 1e6,
        "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "native_binary_sha": sha256(binary.read_bytes()).hexdigest(),
        "sources": {
            str(p): sha256(p.read_bytes()).hexdigest()
            for p in [
                reference,
                Path("focus/data/dense_snapshot.py"),
                Path("focus/framing.py"),
                Path("focus/data/digest_window.py"),
                Path("tests/native/test_token_restore.py"),
                Path("native/src/tokens.rs"),
                Path("evidence/30/restore/fleet.py"),
            ]
        },
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    print(json.dumps(verify(Path(sys.argv[1])), indent=2, sort_keys=True))
