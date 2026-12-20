"""Offline fixed-work trial. An interrupted group restarts with two fresh processes."""

import os
import subprocess
import sys
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from uuid import uuid4

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.simulation.benchmark_receipts import provenance
from focus.validation.plan import REQUIRED_CHECKS
from tools.trial_records import PairRecords

from .sample import CAP, GUARD, require

CASES = [(p, w) for p in ("EXECUTABLE", "FORECAST") for w in ("ordinary", "framed")]
SEEDS = ("42", "171", "2136")
PAIRS = 5
ARMS = ("reference", "capture")


def group(index):
    if not index:
        return [(ARMS[0], seed) for seed in SEEDS]
    return [(arm, SEEDS[index % len(SEEDS)]) for arm in ARMS[:: 1 if index % 2 else -1]]


def checked(row, study, arm, seed):
    doc = row["sample"]
    p = study["purpose"]
    require(
        doc["synthetic"] is True
        and doc["fixed_valid"] is True
        and doc["arm"] == arm
        and doc["hash_seed"] == seed
        and doc["wire"] == study["wire"]
        and doc["purpose"] == p
        and doc["cap_bytes"] == CAP
        and doc["origin"] == {k: study[k] for k in ("commit", "dirty", "source_sha", "hardware")}
        and doc["jobs"] == 19
        and doc["aircraft"] == 6
        and doc["config"]["max_moves"] == 400
        and doc["config"]["max_repairs"] == 20
        and doc["config"]["budget_seconds"][p] == GUARD
        and doc["config"]["planning"] == "full"
        and doc["config"]["solver"] == "off"
    )
    proof, fixed, m = doc["proof"], doc["fixed"], doc["measurements"]
    calls, size, search = m["calls"], m["bytes"], fixed["search"]
    require(
        proof["valid"] is True
        and proof["violations"] == proof["required_skips"] == 0
        and len(fixed["costs"]) == 6
        and sum(fixed["dispositions"].values()) == 19
        and fixed["purpose"] == p
        and fixed["coverage"].keys() == set(REQUIRED_CHECKS)
        and fixed["coverage"]["E_INVENTORY"]["items"] == doc["jobs"]
        and fixed["coverage"]["E_ECONOMICS"]["items"] == doc["aircraft"]
        and all(
            v["required"]
            and (
                v["status"] == "CHECKED" and v["items"] > 0 or v["status"] == "VACUOUS" and v["reason"]
            )
            for v in fixed["coverage"].values()
        )
        and search["stop_reason"] == "MOVE_LIMIT"
        and search["repeatable"] is True
        and search["moves"] == search["max_moves"] == 400
        and calls["PATH"] == search["validated"] == 402
        and calls["FINAL"] == 1
        and calls["persist/PATH"] == fixed["paths"] > 0
        and all(
            calls[k] == fixed["paths"] + 1
            for k in ("put_candidate", "read_candidate", "record_validation", "validation")
        )
        and calls.get("hit", 0) == int(arm == "capture")
        and calls.get("persist/FINAL", 0) == int(arm == "reference")
        and calls.get("fallback", 0) == 0
        and size["read_candidate"] == size["put_candidate"] >= size["winner"] > 0
        and size.get("live_while_retaining_paths", 0) == (size["winner"] if arm == "capture" else 0)
        and row["process_ns"] >= m["through_review_ns"] >= m["worker_wall_ns"] > 0
        and m["peak_with_review_mib"] >= m["peak_mib"] > 0
        and m["worker_cpu_ns"] > 0
        and m["fixture_file_bytes"] > 0
    )
    return content_sha256((fixed, doc["config"], doc["experiment"], proof["validator_version"]))


def compare(samples):
    require(len(samples) == 3 + 2 * PAIRS)
    noise = samples[:3]
    pairs = samples[3:]
    # Pair order alternates so the same member of each tuple is always the reference.
    ordered = [pairs[i : i + 2][:: 1 if i % 4 == 0 else -1] for i in range(0, len(pairs), 2)]
    control, capture = map(median, zip(*ordered, strict=True))
    wins = sum(b < a for a, b in ordered)
    spread = max(noise) - min(noise)
    return {
        "reference_median": control,
        "capture_median": capture,
        "noise_range": spread,
        "capture_wins": wins,
        "faster_beyond_noise": control - capture > spread and wins > PAIRS // 2,
    }


def review(study, groups):
    require(len(groups) == 1 + PAIRS and study["dirty"] is False and study["synthetic"] is True)
    signatures = set()
    entries = []
    for index, rows in enumerate(groups):
        for row, (arm, seed) in zip(rows, group(index), strict=True):
            signatures.add(checked(row, study, arm, seed))
            entries.append(row)
    require(len(signatures) == 1)
    metrics = [row["sample"]["measurements"] for row in entries]
    report = {
        k: compare([m[k] for m in metrics])
        for k in (
            "worker_cpu_ns",
            "worker_wall_ns",
            "stored_recheck_ns",
            "peak_mib",
            "fixture_file_bytes",
        )
    }
    report["process_ns"] = compare([row["process_ns"] for row in entries])
    # Disjoint measurements for the encoding saved and the capture guard's extra passes.
    report["persist_encode_cpu_ns"] = compare([m["cpu_ns"].get("persist/FINAL", 0) for m in metrics])
    report["capture_guard_cpu_ns"] = compare(
        [sum(m["cpu_ns"].get(k, 0) for k in ("start", "bind", "take")) for m in metrics]
    )
    return {
        "commit": study["commit"],
        "purpose": study["purpose"],
        "wire": study["wire"],
        "fixed_sha": signatures.pop(),
        "workers": len(entries),
        "matches": sum(m["calls"].get("hit", 0) for m in metrics),
        "max_live_bytes": max(m["bytes"].get("live_while_retaining_paths", 0) for m in metrics),
        "max_guard_list_bytes": max(m["bytes"].get("guard_list", 0) for m in metrics),
        "measurements": report,
        "recommendation": "RETAIN_INCUMBENT",
    }


def observe(root, study, arm, seed):
    path = root / (uuid4().hex + ".json")
    started = perf_counter_ns()
    command = [
        sys.executable,
        "-m",
        "evidence.30.final_capture.sample",
        str(path),
        arm,
        study["purpose"],
        study["wire"],
    ]
    subprocess.run(command, check=True, env={**os.environ, "PYTHONHASHSEED": seed}, timeout=GUARD * 2)
    return {"process_ns": perf_counter_ns() - started, "sample": strict_loads(path.read_bytes())}


def run(root):
    origin = provenance()
    require(origin["dirty"] is False and Path.cwd() not in root.resolve().parents)
    temporary = root / "attempts"
    temporary.mkdir(mode=0o700, parents=True, exist_ok=True)
    failures = []
    for purpose, wire in CASES:
        study = {
            **origin,
            "synthetic": True,
            "purpose": purpose,
            "wire": wire,
            "pairs": PAIRS,
            "cap": CAP,
            "guard": GUARD,
            "affinity": sorted(os.sched_getaffinity(0)),
        }
        key = purpose.lower() + "-" + wire
        records = PairRecords(root / key, study)
        groups = []
        try:
            for index in range(1 + PAIRS):
                rows = records.read(index)
                if rows is None:
                    rows = [observe(temporary, study, *case) for case in group(index)]
                    for row, case in zip(rows, group(index), strict=True):
                        checked(row, study, *case)
                    records.write(index, rows)
                    print(key, index, "recorded", flush=True)
                groups.append(rows)
            result = canonical_bytes(review(study, groups))
            report = root / key / "review.json"
            if report.exists():
                require(report.read_bytes() == result)
            else:
                with report.open("xb") as stream:
                    stream.write(result)
        except (ValueError, KeyError, subprocess.SubprocessError) as exc:
            failures.append(key)
            print(key, type(exc).__name__, flush=True)
    require(not failures)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
