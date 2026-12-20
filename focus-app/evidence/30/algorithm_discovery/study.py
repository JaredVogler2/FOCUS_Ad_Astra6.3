"""Run checks serially on a frozen checkout. Each output slot is append-only."""

import argparse
import os
import subprocess
import sys
from hashlib import sha256
from itertools import product
from pathlib import Path

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.simulation.benchmark_receipts import provenance

from .sources import HOLDOUT, PRIMARY, PURPOSES, freeze, require, write

SEEDS = (1, 2136, 17, 1, 2136)
ROOT = Path(__file__).parent
TIMEOUT = 240


def order(phase):
    if phase == "noise":
        for i, seed in enumerate(SEEDS[:3], 1):
            for side in "ab":
                yield f"noise-{i}{side}", "control", seed, ()
    elif phase == "pairs":
        for i, seed in enumerate(SEEDS, 1):
            pair = ("control", "ratio") if i % 2 else ("ratio", "control")
            for arm in pair:
                yield f"pair-{i}-{arm}", arm, seed, ()
    elif phase == "replay":
        for kind, arm in product(("serial", "warm"), ("control", "ratio")):
            yield f"{kind}-{arm}", arm, 17, ("--" + kind,)
    else:
        raise ValueError("UNKNOWN_PHASE")


def read(path):
    return strict_loads(path.read_bytes())


def _profile():
    data = provenance()
    require(
        data["dirty"] is False and len(os.sched_getaffinity(0)) == 1, "CLEAN_PINNED_WORKER_REQUIRED"
    )
    return {
        **data,
        "synthetic": True,
        "affinity": sorted(os.sched_getaffinity(0)),
        "protocol": sha256((ROOT / "PROTOCOL.md").read_bytes()).hexdigest(),
        "code": {p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(ROOT.glob("*.py"))},
        "hashseeds": SEEDS,
        "timeout_seconds": TIMEOUT,
    }


def _run(out, ref, slot, arm, seed, options):
    dest = out / slot
    receipt = out / (slot + ".json")
    if receipt.exists():
        row = read(receipt)
        require(
            (row["ref"], row["arm"], row["seed"], row["options"]) == (ref, arm, seed, list(options)),
            "CHANGED_SLOT",
        )
        if row["exit"] == 0:
            require(
                sha256((dest / "sample.json").read_bytes()).hexdigest() == row["sample"],
                "CHANGED_SAMPLE",
            )
        return row
    require(not dest.exists(), "INTERRUPTED_SLOT")
    args = [
        sys.executable,
        "-m",
        __package__ + ".worker",
        str(out / "source"),
        ref,
        arm,
        str(dest),
        *options,
    ]
    with (out / (slot + ".log")).open("xb") as log:
        try:
            result = subprocess.run(
                args,
                env={**os.environ, "PYTHONHASHSEED": str(seed)},
                timeout=TIMEOUT,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
            code = result.returncode
        except subprocess.TimeoutExpired:
            code = "TIMEOUT"
    sample = dest / "sample.json"
    row = {
        "slot": slot,
        "ref": ref,
        "arm": arm,
        "seed": seed,
        "options": options,
        "exit": code,
        "sample": sha256(sample.read_bytes()).hexdigest() if sample.exists() else None,
    }
    write(receipt, row)
    print(out.name, slot, code, flush=True)
    return row


def admitted(out, ref, phase):
    failures = []
    values = {}
    for slot, arm, seed, options in order(phase):
        path = out / (slot + ".json")
        if not path.exists():
            failures.append(slot)
            continue
        record = read(path)
        sample = out / slot / "sample.json"
        if record["exit"] != 0 or not sample.exists():
            failures.append(slot)
            continue
        item = read(sample)
        if (
            not item["complete"]
            or item["arm"] != arm
            or item["ref"] != ref
            or item["hashseed"] != str(seed)
            or item["summary_sha"] != content_sha256(item["summary"])
            or record["sample"] != sha256(sample.read_bytes()).hexdigest()
            or item["speculation"] != (1 if "--serial" in options else 3)
        ):
            failures.append(slot)
        values.setdefault(arm, set()).add(item["summary_sha"])
    return not failures and all(len(digests) == 1 for digests in values.values())


def run(root, phase, cases):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(os.environ.get("PYTHONHASHSEED") == "1", "PIN_FREEZE_HASH_SEED")
    profile = _profile()
    receipt = root / "profile.json"
    if receipt.exists():
        require(canonical_bytes(read(receipt)) == canonical_bytes(profile), "PROFILE_CHANGED")
    else:
        write(receipt, profile)
    failures = []
    for name, purpose in product(cases, PURPOSES):
        out = root / (name + "-" + purpose.lower())
        source = out / "source"
        try:
            if phase == "noise" and not source.exists():
                ref = freeze(source, name, purpose)
                write(out / "ref.json", ref)
            else:
                ref = read(out / "ref.json")
            require(content_sha256(read(source / "cut.json")) == ref, "CHANGED_INPUT")
            if phase != "noise":
                require(admitted(out, ref, "noise"), "INCOMPLETE_CONTROL")
            for row in order(phase):
                _run(out, ref, *row)
            require(admitted(out, ref, phase), "UNAVAILABLE_PHASE")
        except (OSError, ValueError) as exc:
            print(out.name, type(exc).__name__, str(exc)[:160], flush=True)
            failures.append(out.name)
    return 2 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("phase", choices=("noise", "pairs", "replay"))
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    sys.exit(run(args.root, args.phase, HOLDOUT if args.holdout else PRIMARY))
