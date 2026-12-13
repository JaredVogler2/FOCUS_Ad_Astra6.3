"""Compare bounded Python encoders on synthetic, typed inventory sections."""

import cProfile
import importlib.util
import json
import os
import platform
import pstats
import resource
import subprocess
import sys
import tracemalloc
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

from focus import codec
from focus.contracts.runs import Edge, Phase, RoleDemand
from focus.data.pools import PoolMember
from focus.data.workforce import Person
from focus.ids import JobKey, PersonKey, PhaseKey, digest_id

ROOT = Path(__file__).resolve().parents[3]
BASE = "d77b36bbfd6d2e6f8ece6a2d2bfb76e4ecf9b6b1"
N = 2048
PAIRS = 8


def baseline():
    raw = subprocess.check_output(["git", "show", f"{BASE}:focus-app/focus/codec.py"], cwd=ROOT)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "codec.py"
        path.write_bytes(raw)
        spec = importlib.util.spec_from_file_location("focus._prior_chunks", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module.__name__] = module
        spec.loader.exec_module(module)
    return module, sha256(raw).hexdigest()


def inventory():
    jobs, phases, edges, people, members = [], [], [], [], []
    start = datetime(2026, 10, 26, 10, tzinfo=UTC)
    for i in range(N):
        team = f"TEAM-{i % 12}"
        key = JobKey("DEMO", "787", 1301, f"TASK-{i:06}", None, "10", None, None)
        jobs.append(
            {
                "job_id": key.id,
                "line": key.line,
                "soi": key.native_id,
                "disposition": "ADMITTED",
                "reasons": (),
                "conditional": (),
                "executable_only": (),
                "team": team,
                "station": "700",
                "earliest": start,
                "actual_start": None,
                "actual_complete": None,
            }
        )
        pk = PhaseKey(key, "WORK", 0)
        phases.append(
            Phase(
                pk,
                pk.id,
                key.id,
                key.line,
                "WORK",
                0,
                0,
                15,
                30,
                15,
                (RoleDemand(team, "MECHANIC", 2, None),),
                "OPEN",
                None,
                None,
                False,
                None,
                None,
                None,
                None,
                f"Work {i} • 任务",
            )
        )
        for lag in (1, 2, 3):
            if i >= lag:
                pred = phases[i - lag].id
                identity = digest_id("EDG", (pred, pk.id, "FS", 0, "SOURCE_PNET"))
                edges.append(
                    Edge(
                        identity,
                        pred,
                        pk.id,
                        "FS",
                        0,
                        True,
                        "TEMPLATE",
                        "SOURCE_PNET",
                        "FS",
                        "Y",
                        None,
                        None,
                        (),
                    )
                )
        person = PersonKey(f"DEMO-{i:06}", "fixture-demo")
        people.append(
            Person(
                person.id,
                person,
                person.native_id,
                person.namespace,
                "FIXTURE",
                True,
                "BOTH",
                frozenset({"ROSTER", "TEAM"}),
            )
        )
        members.append(
            PoolMember(
                person.id,
                digest_id("POOL", (team, 1)),
                "DEMO:S1",
                digest_id("AVL", (person.id, "S1")),
                "ROSTER",
                "REGULAR",
                True,
                True,
                True,
                ((10, 120), (140, 300), (320, 460)),
                400,
                None,
                0,
                "OFFICIAL",
            )
        )
    return {
        "census": jobs,
        "phases": tuple(phases),
        "edges": tuple(edges),
        "people": tuple(people),
        "members": tuple(members),
        "nested": {
            j["job_id"]: {
                "team": j["team"],
                "evidence": (j["line"], j["soi"], None, False),
                "windows": m.regular_windows,
            }
            for j, m in zip(jobs, members, strict=True)
        },
    }


def digest(module, section):
    h = sha256()
    for part in module.canonical_chunks(section):
        h.update(part)
    return h.hexdigest()


def profile(module, section):
    profiler = cProfile.Profile()
    profiler.runcall(digest, module, section)
    stats = pstats.Stats(profiler)
    return {
        "calls": stats.total_calls,
        "top_self_ms": [
            [k[2], v[1], round(v[2] * 1000, 3)]
            for k, v in sorted(stats.stats.items(), key=lambda item: -item[1][2])[:8]
        ],
    }


def measure(section, old):
    modules = {"before": old, "after": codec}
    expected = codec.canonical_bytes(section)
    size = len(expected)
    reference = sha256(expected).hexdigest()
    old_chunks = tuple(old.canonical_chunks(section))
    assert b"".join(old_chunks) == expected
    assert tuple(codec.canonical_chunks(section)) == old_chunks
    chunks = len(old_chunks)
    del old_chunks, expected
    elapsed = {k: {"cpu_ns": [], "wall_ns": []} for k in modules}
    for trial in range(PAIRS):
        for name in reversed(modules) if trial % 2 else modules:
            wall, cpu = monotonic_ns(), process_time_ns()
            actual = digest(modules[name], section)
            elapsed[name]["cpu_ns"].append(process_time_ns() - cpu)
            elapsed[name]["wall_ns"].append(monotonic_ns() - wall)
            assert actual == reference
    for name, module in modules.items():
        elapsed[name]["median_cpu_ns"] = median(elapsed[name]["cpu_ns"])
        elapsed[name]["median_wall_ns"] = median(elapsed[name]["wall_ns"])
        tracemalloc.start()
        try:
            assert digest(module, section) == reference
            elapsed[name]["peak_traced_bytes"] = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    return {"sha256": reference, "bytes": size, "chunks": chunks, "records": len(section), **elapsed}


def run():
    old, before_hash = baseline()
    data = inventory()
    cases = {name: measure(section, old) for name, section in data.items()}
    profiles = {name: profile(module, data) for name, module in (("before", old), ("after", codec))}
    return {
        "synthetic": True,
        "scope": "canonical_chunks and SHA-256, batch 256",
        "git_base": BASE,
        "baseline_codec_sha256": before_hash,
        "source_sha256": {
            s: sha256((ROOT / s).read_bytes()).hexdigest()
            for s in (
                "focus/codec.py",
                "focus/contracts/runs.py",
                "focus/data/pools.py",
                "focus/data/workforce.py",
                "focus/ids.py",
                "evidence/30/chunks/compare.py",
            )
        },
        "pairs": PAIRS,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "hashseed": os.environ.get("PYTHONHASHSEED"),
        "cases": cases,
        "profile": profiles,
        "process_peak_rss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Parity assertions must be enabled")
    print(json.dumps(run(), indent=2, sort_keys=True))
