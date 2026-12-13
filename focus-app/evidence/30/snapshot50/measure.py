"""Isolated diagnostics. Stop before creating any snapshot or promoting source."""

import hashlib
import json
import resource
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import focus_native

from focus.codec import canonical_chunks
from focus.data import dense_snapshot as d
from focus.data import snapshot_builder as b
from focus.simulation import benchmark as bench

n = int(sys.argv[1])
root = Path(sys.argv[2]) / str(n)
root.mkdir(exist_ok=False, parents=True)
start = perf_counter()
assert focus_native.PROTOCOL == 3


def write(phase, **kwargs):
    print(
        json.dumps(
            dict(
                phase=phase,
                elapsed=round(perf_counter() - start, 3),
                rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                **kwargs,
            )
        ),
        flush=True,
    )


def deps(*args, **kw):
    return engine(*args, **kw, admission_observer=lambda step, ms: write(step, ms=ms))


class Done(Exception):
    pass


def profile(document, **kwargs):
    write("header", counts=len(document["census"]["jobs"]), sections=list(document["sections"]))
    length = 0
    wire = len(d.START)
    sha = hashlib.sha256()

    def flush(buf):
        nonlocal length, wire
        raw = buf.getvalue()
        frame = d._pack(raw, length, tokenizer=focus_native.digest_tokens)
        sha.update(raw)
        (root / f"{length // d._BLOCK:04d}.frame").write_bytes(frame)
        wire += len(frame) + (1 if length else 0)
        length += len(raw)
        buf.seek(0)
        buf.truncate()
        f = d._FRAME.fullmatch(frame)
        write(
            "block",
            size=len(raw),
            wire=len(frame),
            dictionary=f.end(1) - f.start(1),
            total=length,
            stored=wire,
        )

    with BytesIO() as buf:
        for chunk in canonical_chunks(document):
            while chunk:
                qty = min(d._BLOCK - buf.tell(), len(chunk))
                buf.write(chunk[:qty])
                chunk = chunk[qty:]
                if buf.tell() == d._BLOCK:
                    flush(buf)
        if buf.tell():
            flush(buf)
    wire += len(
        b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":2}' % (length, sha.hexdigest().encode())
    )
    write(
        "total",
        logical=length,
        wire=wire,
        sha=sha.hexdigest(),
        limit=d._LIMIT,
        logical_limit=d._MAX_LOGICAL,
    )
    raise Done


engine = bench.Dependencies
bench.Dependencies = deps
b._snapshot_payload = profile
with TemporaryDirectory() as folder:
    try:
        bench.load_production_cut(
            Path(folder),
            n,
            2601027,
            timings={},
            progress=lambda stage, stages_ms: write(stage, ms=stages_ms),
        )
    except Done:
        pass
