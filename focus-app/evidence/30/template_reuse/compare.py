"""PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/template_reuse/compare.py

Isolate instantiate_template on synthetic cut-local minor-model dependencies.
Compare the full archived implementation against the candidate, preserving
the callback order and all returned data. No scheduling or publication.
"""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from dataclasses import replace
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

BASE = "7d742ac76e29f0650886bb48b05c121ebe5ab256"
APP = Path(__file__).resolve().parents[3]
FILE = "focus/data/graph_template.py"
SEED = 2601027
MODELS = (8, 9, 10) * 6
PAIRS = 5


def inputs(temp):
    paths = ["focus", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock"]
    data = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(temp, filter="data")
    sys.path.insert(0, str(temp))


def modules(root):
    from focus.data import graph_template

    if Path(graph_template.__file__).resolve() != root / FILE:
        raise RuntimeError("Wrong baseline")
    spec = spec_from_file_location("candidate", APP / FILE)
    candidate = module_from_spec(spec)
    sys.modules[spec.name] = candidate
    spec.loader.exec_module(candidate)
    return {"before": graph_template, "after": candidate}


def census(policy, master):
    from focus.data.datasets import CaptureResult
    from focus.data.scope import ScopeConfig, build_census

    capture = CaptureResult("master_task_list", "ROWS", tuple(master))
    return build_census(capture, ScopeConfig("DEMO", "787"), policy)


def job(line, soi, model, *, rework=False, parent=None, opened=True):
    return {
        "LINE_NUMBER": line,
        "SHOP_ORDER_IDENTIFIER": soi,
        "TEAM": "PROD",
        "MINOR_MODEL_IDENT": str(model) if model is not None else None,
        "IS_REWORK": rework,
        "PARENT_SOI": parent,
        "SHOP_ORDER_STATUS": "AVAILABLE" if opened else "COMPLETE",
    }


def workload(policy, shared):
    from focus.simulation.production_workload import WorkloadProfile, build_workload

    tasks = build_workload(
        {1201 + i: m for i, m in enumerate(MODELS)}, WorkloadProfile(seed=SEED, network="interwoven")
    )

    def name(soi):
        if shared and soi is not None and soi.startswith("B-"):
            return "B-" + soi.rsplit("-", 1)[-1]
        return soi

    def master():
        for t in tasks.iter_jobs():
            yield job(
                t.line,
                name(t.native_id),
                t.model,
                rework=t.rework,
                parent=name(t.parent_soi),
                opened=t.open,
            )

    cut = census(policy, master())
    rows = tuple(tasks.iter_pnet_rows())
    for row in rows:
        for key in ("PREDECESSOR_SOI", "SUCCESSOR_SOI"):
            row[key] = name(row[key])
    return cut, rows


def reference_rows(size, tag):
    from focus.contracts.runs import EvidenceRef
    from focus.ids import digest_id

    run = digest_id("RUN", ("template-reuse", tag))
    dataset = digest_id("DS", (run, "pnet_dag"))
    return tuple(EvidenceRef(dataset, i, None, *("a" * 64,) * 3, None, None, run) for i in range(size))


def measure(modules, cut, policy, rows, tag, *, mode="FIXTURE", pairs=PAIRS):
    from focus.data.readiness import DispositionBook

    refs = reference_rows(len(rows), tag)
    timings = {name: {"cpu_s": [], "elapsed_s": []} for name in modules}
    control = None
    for i in range(pairs):
        for name in reversed(modules) if i % 2 else modules:
            book = DispositionBook(cut)
            order = []

            def evidence(dataset, ordinal, trace=order):
                if dataset != "pnet_dag":
                    raise RuntimeError("Unexpected evidence source")
                trace.append(ordinal)
                return refs[ordinal]

            gc.collect()
            cpu, start = process_time_ns(), monotonic_ns()
            edges, notes, counts = modules[name].instantiate_template(
                cut, policy, mode, rows, book, evidence
            )
            timings[name]["elapsed_s"].append((monotonic_ns() - start) / 1e9)
            timings[name]["cpu_s"].append((process_time_ns() - cpu) / 1e9)
            reasons = {
                j: (book[j], book.reasons(j))
                for j in book
                if book[j] != cut.by_id[j].disposition or book.reasons(j)
            }
            current = edges, notes, counts, reasons, order
            if control is None:
                control = current
            if current != control:
                raise RuntimeError(f"Changed ordered dependencies, diagnostics or evidence on {tag}")
            del current, edges, notes, counts, book, reasons, order, evidence
    edges, notes, counts, reasons, order = control
    fingerprint = sha256()
    for e in edges:
        if cut.by_id[e.pred_job].key.line != e.line or cut.by_id[e.succ_job].key.line != e.line:
            raise RuntimeError("Cross-line edge")
        if e.rule == "SOURCE_PNET" and e.raw_type == "FINISH <= START" and e.type != "FS":
            raise RuntimeError("Incorrect finish-to-start relation")
        fingerprint.update(
            repr(
                (
                    e.pred_job,
                    e.succ_job,
                    e.line,
                    e.type.value,
                    e.lag_minutes,
                    e.hard,
                    e.rule,
                    e.raw_type,
                    e.raw_hard,
                    e.concurrency_mode,
                    e.bridged_task_count,
                    tuple(r.ordinal for r in e.evidence),
                )
            ).encode()
        )
        fingerprint.update(b"\n")
    for variant in timings.values():
        variant["median_cpu_s"] = median(variant["cpu_s"])
        variant["median_elapsed_s"] = median(variant["elapsed_s"])
    result = {
        "inventory": {
            "jobs": len(cut.jobs),
            "lines": len(cut.lines),
            "input_rows": len(rows),
            "output_edges": len(edges),
        },
        "counts": counts,
        "edge_fields_and_ordinals_sha256": fingerprint.hexdigest(),
        "diagnostics": len(notes),
        "jobs_with_reasons_or_changes": len(reasons),
        "evidence_lookups": len(order),
        "equivalent": True,
    }
    if pairs > 1:
        result["timings"] = timings
    return result


def exceptional(modules, policy):
    def row(a, b, kind="FINISH <= START", hard="Y", lag=0, model=None):
        return {
            "PREDECESSOR_SOI": a,
            "SUCCESSOR_SOI": b,
            "RELATIONSHIP_TYPE": kind,
            "IS_HARD": hard,
            "OFFSET_MINUTES": lag,
            "SUC_MINOR_MODEL": model,
            "PRED_MINOR_MODEL": model,
        }

    master = [
        job(i, c, m)
        for i, (m, names) in enumerate(
            [
                (8, "ABCD"),
                (9, "ABCD"),
                (10, "ABCD"),
                (9, "ACD"),
                (9, "AD"),
                (9, "AABCD"),
                (None, "ABCD"),
                (8, "ABCD"),
                (10, "ABCD"),
            ],
            1,
        )
        for c in names
    ]
    master.extend([job(1, "R", 8, rework=True, parent="B"), job(2, "R", 9, rework=True, parent="A")])
    cut = census(policy, master)
    rows = [
        row("A", "B", lag=-3),
        row("B", "C", lag=13),
        row("C", "D", lag=2),
        row("B", "D", model="10"),
        row("D", "D"),
        row("A", "D", hard="N"),
        row("A", "D"),
        row("A", "D", lag=2**31),
        row("A", "D", hard="?"),
        row("A", "D", kind="FINISH <= START ", hard="N"),
        row("A", "R"),
        row("R", "B"),
        row("X", "D", kind="CONCURRENT"),
        row("A", "E"),
        row("C", "D", kind="NON-CONCURRENT"),
    ]
    results = {}
    for mandatory in (False, True):
        key = "edges.advisory_mandatory"
        setting = replace(
            policy, values={**policy.values, key: replace(policy.raw(key), value=mandatory)}
        )
        for mode in ("FIXTURE", "LIVE"):
            tag = f"{mode}_{mandatory}"
            results[tag] = measure(modules, cut, setting, rows, tag, mode=mode, pairs=1)
    return results


def run(root):
    variants = modules(root)
    from focus.config import load_settings
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from focus.policy import load_policy_set

    policy = load_policy_set(load_settings({})).planning
    results = {"exceptional": exceptional(variants, policy)}
    for tag, shared in (("model_specific_soi", False), ("common_soi", True)):
        cut, rows = workload(policy, shared)
        results[tag] = measure(variants, cut, policy, rows, tag)
        del cut, rows
        gc.collect()
    return {
        "scope": "SYNTHETIC_TEMPLATE_INSTANTIATION_ONLY",
        "base": BASE,
        "host": _hardware(),
        "policy_sha": policy.semantic_sha,
        "source_sha256": {
            k: sha256(Path(v.__file__).read_bytes()).hexdigest() for k, v in variants.items()
        },
        "config": {
            "seed": SEED,
            "pythonhashseed": 42,
            "models": MODELS,
            "timed_pairs": PAIRS,
            "baseline_per_line": 4500,
            "rework_per_line": 3000,
            "network": "interwoven",
        },
        "results": results,
        "peak_rss_kib_including_setup": _peak_rss_kib(),
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    resource.setrlimit(resource.RLIMIT_AS, (600 << 20, 600 << 20))
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        inputs(root)
        print(json.dumps(run(root), indent=2, sort_keys=True))
