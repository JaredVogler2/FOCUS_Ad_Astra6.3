"""Compare row conversion on small samples of the synthetic V2 sizing frames.

Use the 50-aircraft frame folder created by measure.py. Pass --reference-only
with the application from d77b36b to run its existing converter separately.
This reads a bounded prefix for sampling only. It does not validate frames
or admit a snapshot.
"""

from __future__ import annotations

import argparse
import json
import re
import resource
import sys
import zlib
from hashlib import sha256
from pathlib import Path
from time import process_time_ns

from focus.codec import _convert, canonical_bytes
from focus.data.dense_snapshot import _FRAME, _binary
from focus.data.staging_snapshot import _BATCH_SCHEMA, _StagerBatches

# Rows with an outer JOB-id mapping have a key before the record's opening brace.
_SAMPLES = (
    (0, "jobs", '{"actual_complete":', False),
    (2, "estimates", '"JOB-', True),
    (11, "edges", '{"basis":', False),
    (25, "member_rows", '{"admitted_presence":', False),
    (28, "requirements", '"JOB-', True),
    (34, "triggers", '"JOB-', True),
    (39, "phases", '{"actual_end":', False),
)
_ROWS = 256
_REPEATS = 12


def _prefix(root, number):
    frame = _FRAME.fullmatch((root / f"{number:04d}.frame").read_bytes())
    assert frame
    dictionary = _binary(frame[1])
    stream = zlib.decompressobj().decompress(_binary(frame[3]), 1 << 20)

    def replace(match):
        pos = 32 * int.from_bytes(match[1], "little")
        return dictionary[pos : pos + 32].hex().encode()

    return re.sub(rb"\xff(.{3})", replace, stream, flags=re.DOTALL).decode()


def _rows(root, number, marker, mapping):
    text = _prefix(root, number)
    pos = text.index(marker)
    decoder = json.JSONDecoder()
    result = {} if mapping else []
    for _ in range(_ROWS):
        if mapping:
            name, pos = decoder.raw_decode(text, pos)
            assert text[pos] == ":"
            item, pos = decoder.raw_decode(text, pos + 1)
            result[name] = item
        else:
            item, pos = decoder.raw_decode(text, pos)
            result.append(item)
        assert text[pos] == ","
        pos += 1
    assert len(result) == _ROWS
    return result


def measure(root, *, reference_only):
    if not reference_only:
        from focus.data.typed_batches import batch_readers

    started = process_time_ns()
    readers = {} if reference_only else batch_readers(_BATCH_SCHEMA)
    setup_ns = None if reference_only else process_time_ns() - started
    samples = []
    for number, name, marker, mapping in _SAMPLES:
        path = next(path for path in _BATCH_SCHEMA if path[-1] == name)
        schema = _BATCH_SCHEMA[path]
        batch = _StagerBatches().share(_rows(root, number, marker, mapping))

        def original(value, schema=schema):
            return _convert(value, schema, True)

        funcs = (original,) if reference_only else (original, readers[path])
        reference = original(batch)
        wire = canonical_bytes(reference)
        if not reference_only:
            actual = readers[path](batch)
            assert type(reference) is type(actual)
            assert reference == actual and canonical_bytes(actual) == wire
        cpu_ns = [0, 0]
        for trial in range(_REPEATS):
            # Alternate which reader is timed first.
            for idx in (0,) if reference_only else (trial % 2, 1 - trial % 2):
                started = process_time_ns()
                funcs[idx](batch)
                cpu_ns[idx] += process_time_ns() - started
        samples.append(
            {
                "collection": ".".join(path),
                "zero_based_frame": number,
                "reference_cpu_ns": cpu_ns[0],
                "specialized_cpu_ns": None if reference_only else cpu_ns[1],
                "typed_equal": None if reference_only else True,
                "canonical_sha256": sha256(wire).hexdigest(),
            }
        )
    return {
        "synthetic": True,
        "scope": "Warm typed record conversion only. Excludes transport, JSON decoding, sharing and staging checks.",
        "rows_per_sample": _ROWS,
        "repetitions_per_reader": _REPEATS,
        "reader_setup_cpu_ns": setup_ns,
        "samples": samples,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "python": sys.version.split()[0],
        "sources": {
            **{
                file: sha256(Path(file).read_bytes()).hexdigest()
                for file in (
                    "focus/codec.py",
                    "focus/data/staging_snapshot.py",
                    "focus/data/typed_batches.py",
                )
                if not reference_only or not file.endswith("/typed_batches.py")
            },
            "evidence/30/snapshot50/typed30paths.py": sha256(Path(__file__).read_bytes()).hexdigest(),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", type=Path)
    parser.add_argument("--reference-only", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(measure(args.frames, reference_only=args.reference_only), indent=2, sort_keys=True)
    )
