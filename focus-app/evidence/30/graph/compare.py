"""Run from focus-app with PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/graph/compare.py.

Compare EngineContext._init_graph alone, using synthetic in-memory records.
No acquisition, schedule generation, validation or publication is included.
Four alternating timed pairs and one separate tracemalloc pair use the same
input objects. Live and peak allocations exclude graph inputs and imports.
"""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
import tracemalloc
from collections import namedtuple
from dataclasses import astuple
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory
from time import process_time_ns
from types import MappingProxyType, SimpleNamespace

BASE = "567eb50c459f9336a71efe071cd69c9abf5e8b3d"
APP = Path(__file__).resolve().parents[3]
MODEL = "focus/engine/model.py"
SEED = 2601027
JOBS = 20_000
Phase = namedtuple("Phase", "id job line kind sequence_in_job status elapsed_minutes")
Edge = namedtuple("Edge", "id pred succ hard type lag_minutes")


class Dispositions:
    def __init__(self, complete, notes):
        self.complete = complete
        self.notes = notes

    def __getitem__(self, job):
        return "VERIFIED_COMPLETE" if job in self.complete else "ADMITTED"

    def reasons(self, job, which=None):
        return self.notes.get(job, ()) if which == "conditional" else ()


def fixture():
    jobs, phases, starts, ends = {}, {}, {}, {}
    complete, notes, facts = set(), {}, {}
    edges, releases = [], []

    def add(pred, succ, kind="FS", hard=True):
        i = len(edges)
        edges.append(Edge(f"E{i:08d}", pred, succ, hard, kind, (i % 13) - 3))

    for i in range(JOBS):
        job, line = f"J{i:08d}", 1201 + i // 2000
        jobs[job] = SimpleNamespace(key=SimpleNamespace(line=line))
        if i % 6 == 0:
            complete.add(job)
            facts[job] = SimpleNamespace(actual_complete=None)
        elif i % 23 == 0:
            notes[job] = ("PART_PENDING",)
        kinds = []
        if job not in complete:
            kinds.append("WORK")
            if i % 29 == 0:
                kinds.append("QA")
        kinds.append("RELEASE")
        previous = None
        for seq, kind in enumerate(kinds):
            pid = f"P{len(phases):08d}"
            status = "COMPLETE" if job in complete else "OPEN"
            phases[pid] = Phase(pid, job, line, kind, seq, status, 10 if kind != "RELEASE" else 0)
            if previous is None:
                starts[job] = pid
            else:
                add(previous, pid)
            previous = pid
        ends[job] = previous
        # Restart the synthetic dependency network on every aircraft.
        for k in range(min(i % 2000, 2 + (i % 3 == 1))):
            add(ends[f"J{i - k - 1:08d}"], starts[job], ("FS", "SS", "FF", "SF")[i % 4])
        if i % 2000 > 10 and i % 85 == 0:
            add(ends[f"J{i - 8:08d}"], starts[job], "CONCURRENT" if i % 2 else "NONCONCURRENT")
        if i % 2000 > 10 and i % 77 == 0:
            add(ends[f"J{i - 7:08d}"], starts[job], hard=False)
        if i % 43 == 0:
            release = SimpleNamespace(id=f"R{i}", kind="PART", status="UNKNOWN", label="KIT")
            releases.append(release)
            add(release.id, starts[job])

    Random(SEED).shuffle(edges)
    sections = {
        "graph": SimpleNamespace(edges=tuple(edges), release_milestones=tuple(releases)),
        "phase_index": SimpleNamespace(start_node=starts.__getitem__, finish_node=ends.__getitem__),
    }
    snapshot = SimpleNamespace(
        sections=sections, census=SimpleNamespace(verified_complete=complete), job_facts=facts
    )
    return {
        "snapshot": snapshot,
        "phases": MappingProxyType(phases),
        "jobs": MappingProxyType(jobs),
        "purpose": "EXECUTABLE",
        "dispositions": Dispositions(complete, notes),
        "cutoff_minute": 100,
    }


def inputs(root):
    paths = ["focus", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock"]
    data = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(root, filter="data")
    sys.path.insert(0, str(root))


def modules(root):
    from focus.engine import model

    if Path(model.__file__).resolve() != root / MODEL:
        raise RuntimeError("Wrong baseline graph")
    spec = spec_from_file_location("candidate_model", APP / MODEL)
    after = module_from_spec(spec)
    sys.modules[spec.name] = after
    spec.loader.exec_module(after)
    return {"before": model, "after": after}


def measure(library, cut, *, trace=False):
    ctx = library.EngineContext.__new__(library.EngineContext)
    vars(ctx).update(cut)
    gc.collect()
    if trace:
        tracemalloc.start()
    start = process_time_ns()
    ctx._init_graph()
    elapsed = (process_time_ns() - start) / 1e9
    if trace:
        memory = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        return ctx, memory
    return elapsed


def compare(before, after):
    verified = []
    for name in (
        "job_phases",
        "job_chain",
        "preds",
        "succs",
        "partners",
        "tails",
        "_anchors",
        "_release_floors",
        "releases",
        "_placeability",
    ):
        first, second = getattr(before, name), getattr(after, name)
        if tuple(first) != tuple(second):
            raise RuntimeError(f"Graph keys changed for {name}")
        for key in first:
            a, b = first[key], second[key]
            if name == "_placeability":
                # The dataclass belongs to independently loaded modules.
                a, b = astuple(a), astuple(b)
            if a != b:
                raise RuntimeError(f"Graph values changed for {name}")
        verified.append(name)
    for name in ("open_phases", "advisory_edges"):
        if getattr(before, name) != getattr(after, name):
            raise RuntimeError(f"Graph sequence changed for {name}")
        verified.append(name)
    return verified


def run(root):
    variants = modules(root)
    from focus.engine.benchmark import _hardware, _peak_rss_kib

    cut = fixture()
    graph = cut["snapshot"].sections["graph"]
    samples = {
        name: {"model_sha256": sha256(Path(lib.__file__).read_bytes()).hexdigest(), "cpu_s": []}
        for name, lib in variants.items()
    }
    for i in range(4):
        for name in variants if i % 2 == 0 else reversed(variants):
            samples[name]["cpu_s"].append(measure(variants[name], cut))
    contexts = []
    for name, lib in variants.items():
        ctx, (live, peak) = measure(lib, cut, trace=True)
        samples[name].update(
            live_bytes=live, peak_bytes=peak, cpu_median_s=median(samples[name]["cpu_s"])
        )
        contexts.append(ctx)
    return {
        "scope": "SYNTHETIC_ENGINE_CONTEXT_INIT_GRAPH_ONLY",
        "base": BASE,
        "host": _hardware(),
        "config": {
            "fixture_seed": SEED,
            "pythonhashseed": 42,
            "timed_pairs": 4,
            "separate_traced_pairs": 1,
            "purpose": cut["purpose"],
        },
        "inventory": {
            "jobs": len(cut["jobs"]),
            "phases": len(cut["phases"]),
            "edges": len(graph.edges),
            "part_releases": len(graph.release_milestones),
        },
        "variants": samples,
        "verified_equal_in_order": compare(*contexts),
        "process_peak_rss_kib_including_setup_and_all_runs": _peak_rss_kib(),
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    resource.setrlimit(resource.RLIMIT_AS, (2**30, 2**30))
    with TemporaryDirectory() as folder:
        directory = Path(folder).resolve()
        inputs(directory)
        print(json.dumps(run(directory), indent=2, sort_keys=True))
