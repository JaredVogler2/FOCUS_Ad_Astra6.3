"""One-frame-at-a-time V2/V3 synthetic replay. No snapshot writer or production dispatch."""

import argparse
import json
import resource
import subprocess
import zlib
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from time import monotonic_ns, process_time_ns

import focus_native

from focus.data import dense_snapshot as dense
from focus.data.digest_window import DigestWindow
from focus.native import PROTOCOL, resolve_engine
from focus.simulation.benchmark_receipts import provenance
from tests.native.test_token_restore import trial_unpack

FILES = (
    "native/Cargo.toml",
    "native/Cargo.lock",
    "native/src/lib.rs",
    "native/src/tokens.rs",
    "native/src/sweep.rs",
    "focus/data/dense_snapshot.py",
    "focus/data/digest_window.py",
    "tests/native/test_token_restore.py",
    "evidence/30/restore/compare.py",
)


def sample(frame, baseline, trial, reverse):
    methods = (
        ("python", dense._unpack, baseline),
        ("trial", lambda f, window: trial_unpack(focus_native, f, window=window), trial),
    )
    record = {
        "encoded_sha256": sha256(frame[0]).hexdigest(),
        "raw_sha256": frame[5].decode(),
        "offset": int(frame[2]),
        "bytes": int(frame[4]),
        "encoded_bytes": frame.end(),
    }
    reference = None
    for name, fn, window in methods[::-1] if reverse else methods:
        cpu, wall = process_time_ns(), monotonic_ns()
        raw = fn(frame, window=window)
        record[name] = {
            "cpu_us": (process_time_ns() - cpu) // 1000,
            "elapsed_us": (monotonic_ns() - wall) // 1000,
        }
        if reference is None:
            reference = raw
        elif raw != reference:
            raise RuntimeError("Restored bytes differ")
    record["identical"] = True
    return record


def read(directory, index):
    body = (directory / f"{index:04d}.frame").read_bytes()
    frame = dense._FRAME.fullmatch(body)
    if frame is None or int(frame[2]) != index * dense._BLOCK:
        raise RuntimeError("Unexpected synthetic frame or offset")
    return frame


def run(directory):
    if type(focus_native.PROTOCOL) is not int or focus_native.PROTOCOL != PROTOCOL or PROTOCOL != 3:
        raise RuntimeError("Unexpected native protocol")
    if resolve_engine("native")["used"] != "python":
        raise RuntimeError("Production dispatch changed")
    report = {
        **provenance(),
        "scope": "Synthetic 50-aircraft input samples. Timed _unpack including Python compression and hash checks.",
        "protocol": PROTOCOL,
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "module_sha256": sha256(Path(focus_native.focus_native.__file__).read_bytes()).hexdigest(),
        "files": {p: sha256(Path(p).read_bytes()).hexdigest() for p in FILES},
    }
    # Alternate the order of measurement. Do not retain raw blocks between visits.
    report["v2"] = {}
    for i, index in enumerate((0, 1, 5, 18, 46)):
        report["v2"][index] = sample(read(directory, index), None, None, bool(i % 2))
    # Convert the first two V2 frames with the same writer. Each V3 reader
    # independently sees the first frame before replaying the second.
    writer = DigestWindow()
    blocks = []
    for index in (0, 1):
        frame = read(directory, index)
        dictionary = dense._binary(frame[1])
        shared = writer.pack(dictionary)
        if index == 1 and len(shared) >= len(dictionary) * 33 // 32:
            raise RuntimeError("Second V3 sample did not reuse any earlier keys")
        shared_frame = frame[0][: frame.start(1)] + b64encode(shared) + frame[0][frame.end(1) :]
        blocks.append(dense._FRAME.fullmatch(shared_frame))
        del frame, dictionary, shared, shared_frame
    del writer
    reference, trial = DigestWindow(), DigestWindow()
    report["v3"] = {}
    for index, frame in enumerate(blocks):
        record = sample(frame, reference, trial, not index)
        if report["v2"][index]["raw_sha256"] != record["raw_sha256"]:
            raise RuntimeError("Raw hash changed during frame conversion")
        report["v3"][index] = record
    report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report["address_space_limit"] = resource.getrlimit(resource.RLIMIT_AS)[0]
    return report


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("directory", type=Path)
    opts = args.parse_args()
    current, hard = resource.getrlimit(resource.RLIMIT_AS)
    if current == resource.RLIM_INFINITY or current > 1 << 30:
        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, hard))
    print(json.dumps(run(opts.directory), indent=2, sort_keys=True))
