"""Reproducible, cacheable synthetic trials. Independent workers own separate DBs."""

import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import yaml

from focus.config import load_settings
from focus.data.fullscale_fixture import FleetSpec
from focus.policy import load_policy_set
from focus.sim.traits import TRAITS, FloorSpec
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tools.scoring_lab.archetypes import assignments, thirds
from tools.scoring_lab.audit import audit_run
from tools.scoring_lab.environment import require_baseline
from tools.scoring_lab.facts import read_sim
from tools.scoring_lab.report import encode, plain, write

FLEETS = {
    "fleet3": (3, 6, 3),
    "fleet10a": (10, 12, 101),
    "fleet10b": (10, 12, 102),
    "fleet25a": (25, 15, 201),
    "fleet25b": (25, 15, 202),
}
FLOORS = {
    "nominal": {},
    "high_disruption": {"part_slip": 0.30, "late_absence": 0.02},
    "plan_noise": {"duration_sigma": 0.30},
}
VERSION = 3
DESIGNS = {
    "tiny": "fixed",
    "smoke": "fixed",
    "ex1_rescore_grid": "tercile_rotation",
    "ex2_twins": "twin",
    "ex3b_equilibrium": "best_response",
    "ex4_reliability": "shortfall",
    "ex5_fairness": "cause",
    "ex6_safety": "twin",
}
PIPELINE_CASES = {
    "tiny": ("fleet3", 2, ["TB0", "TB2", "TB3", "TB4", "TB8", "TB11"], 0.02),
    "smoke": ("fleet10a", 3, [f"TB{i}" for i in range(12)], 0.01),
}


def digest(data):
    return sha256(encode(data)).hexdigest()


def facts_sha(path):
    h = sha256()
    rows = 0
    for row in read_sim(path):
        h.update(encode(row) + b"\n")
        rows += 1
    if not rows:
        raise ValueError("NO_MEASURABLE_TEAM_SHIFTS")
    return h.hexdigest()


def database_sha(path):
    # Also cover forecast amounts, validation and execution tables outside the grade facts.
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _verify(row, db):
    if (
        row.get("synthetic") is not True
        or row.get("cache_key") != _cache_key(row)
        or "measurements" not in row
        or "audit" not in row
        or row.get("database_sha") != database_sha(db)
        or row.get("facts_sha") != facts_sha(db)
        or row["audit"] != audit_run(db, row, row["measurements"])
        or row.get("rerun_verified") is not bool(row.get("replay"))
        or row.get("replay")
        and (
            row["replay"] != _proof(row)
            or type(row.get("original_wall_ms")) is not int
            or row["original_wall_ms"] < 0
        )
    ):
        raise ValueError("LAB_CACHE_MISMATCH")


def _proof(row):
    """First-pass values retained on a re-execution. No cache hit creates a proof."""
    return {
        "facts_sha": row["facts_sha"],
        "database_sha": row["database_sha"],
        "decision_digests": row["measurements"]["decision_digests"],
        "run_id": row["measurements"]["run_id"],
    }


def _cache_key(row):
    # Include the full run specification, both policy hashes and the source tree.
    # Hardware and elapsed time are metadata, not random inputs.
    ignored = {
        "hardware",
        "commit",
        "dirty",
        "measurements",
        "wall_ms",
        "peak_rss_mb",
        "rerun_verified",
        "audit",
        "replay",
        "original_wall_ms",
        "options",
        "cache_key",
        "facts_sha",
        "database_sha",
        "synthetic",
        "label",
    }
    return digest({k: v for k, v in row.items() if k not in ignored})


def _overrides(spec):
    data = spec.get("floor_overrides", {})
    if (
        not isinstance(data, dict)
        or not data.keys() <= FloorSpec.__dataclass_fields__.keys()
        or any(type(v) not in (str, float, int) for v in data.values())
    ):
        raise ValueError("INVALID_EXPERIMENT")
    return {k: v if k.endswith("_minutes") else float(v) for k, v in data.items()}


def _validate_spec(spec):
    def axis(key, allowed, *, duplicate=False):
        axis = spec.get(key)
        return (
            isinstance(axis, list)
            and axis
            and all(allowed(k) for k in axis)
            and (duplicate or len(set(axis)) == len(axis))
        )

    if not isinstance(spec, dict):
        raise TypeError("INVALID_EXPERIMENT")
    name = spec.get("id")
    workers = spec.get("workers", 1)
    if (
        not isinstance(name, str)
        or name not in DESIGNS
        or spec.get("assignment") != DESIGNS[name]
        or type(spec.get("days")) is not int
        or not 1 <= spec["days"] <= 120
        or type(workers) is not int
        or not 1 <= workers <= 32
        or not axis("floor", lambda f: isinstance(f, str) and f in FLOORS)
        or not axis("fleets", lambda f: isinstance(f, str) and f in FLEETS)
        or not axis("seeds", lambda n: type(n) is int and 0 <= n < 2**63)
        or not axis(
            "archetypes",
            lambda t: isinstance(t, str) and t in TRAITS,
            duplicate=name == "ex3b_equilibrium",
        )
    ):
        raise ValueError("INVALID_EXPERIMENT")
    overrides = _overrides(spec)
    FloorSpec(**overrides)
    if name in PIPELINE_CASES:
        fleet, days, traits, defect = PIPELINE_CASES[name]
        if (
            spec["fleets"] != [fleet]
            or spec["days"] != days
            or spec["archetypes"] != traits
            or spec["floor"] != ["nominal"]
            or overrides != {"defect_found": defect}
            or len(spec["seeds"]) != 1
        ):
            raise ValueError("INVALID_EXPERIMENT")
    if name == "ex6_safety" and (
        spec["archetypes"] != ["TB0", "TB8"]
        or overrides != {"defect_found": 0.02}
        or spec["floor"] != ["nominal"]
    ):
        raise ValueError("INVALID_EXPERIMENT")
    return spec


def load_spec(path):
    return _validate_spec(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def jobs(spec, *, reduced=False):
    from focus.sim.runner import teams

    _validate_spec(spec)
    policies = load_policy_set(load_settings({}))
    require_baseline(policies.grading)
    context = provenance()
    lab_root = Path(__file__).parent
    context["lab_sha"] = digest(
        {p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(lab_root.glob("*.py"))}
    )
    for name in spec["fleets"]:
        n, count, seed = FLEETS[name]
        fleet = FleetSpec(aircraft=n, seed=seed, team_count=count)
        if reduced:
            fleet = replace(fleet, baseline_tasks=16, rework_tasks=8, horizon_days=38)
        sizes = {k: v for k, v in teams(fleet).items() if k in fleet.teams}
        bands = {team: i for i, group in enumerate(thirds(sizes)) for team in group}
        for variant in spec["floor"]:
            override = _overrides(spec)
            floor = FloorSpec(**{**FLOORS[variant], **override})
            for run in spec["seeds"]:
                for arm, traits, designated, disruptions in assignments(spec, sizes, run, seed):
                    row = {
                        "lab_version": VERSION,
                        "spec_sha": digest(spec),
                        "spec": spec,
                        "experiment": spec["id"].split("_")[0],
                        "days": spec["days"],
                        "reduced_diagnostic": reduced,
                        "fleet_name": name,
                        "fleet_seed": seed,
                        "run_seed": run,
                        "fleet": fleet,
                        "floor": floor,
                        "floor_name": variant,
                        "floor_overrides": {**FLOORS[variant], **override},
                        "assignment": traits,
                        "designated": designated,
                        "terciles": bands,
                        "arm": arm,
                        "pair_id": digest((name, variant, run, spec["id"])) if designated else None,
                        "disruptions": disruptions,
                        "policy": {
                            p.policy_key: p.semantic_sha for p in (policies.planning, policies.grading)
                        },
                        **context,
                    }
                    yield row


def _execute(task):
    from focus.sim.runner import simulate

    row, root, rerun = task
    key = _cache_key(row)
    dest = root / row["experiment"] / key
    dest.mkdir(parents=True, exist_ok=True)
    receipt = dest / "receipt.json"
    db = dest / "facts.db"
    previous = None
    if rerun and not receipt.exists():
        _execute((row, root, False))
    if receipt.exists():
        previous = json.loads(receipt.read_bytes())
        _verify(previous, db)
        if previous["cache_key"] != key:
            raise ValueError("LAB_CACHE_MISMATCH")
        if not rerun:
            return previous
    with TemporaryDirectory(dir=dest) as temp:
        path = Path(temp) / "facts.db"
        started = perf_counter_ns()
        options = (
            {"max_moves": 0, "max_repairs": 0, "purposes": ("EXECUTABLE",)}
            if row["reduced_diagnostic"]
            else {}
        )
        summary = simulate(
            path,
            days=row["days"],
            fleet=row["fleet"],
            seed=row["run_seed"],
            floor=row["floor"],
            traits=row["assignment"],
            twin_pair_id=row["pair_id"],
            disruptions=row["disruptions"],
            **options,
        )
        elapsed = (perf_counter_ns() - started) // 1_000_000
        audit = audit_run(path, row, summary)
        fingerprint = facts_sha(path)
        db_sha = database_sha(path)
        if previous and (
            previous["facts_sha"] != fingerprint
            or previous["measurements"] != plain(summary)
            or previous["database_sha"] != db_sha
            or previous["audit"] != audit
        ):
            raise ValueError("FACTS_SHA_MISMATCH")
        result = plain(
            {
                **row,
                "cache_key": key,
                "facts_sha": fingerprint,
                "database_sha": db_sha,
                "audit": audit,
                "replay": _proof(previous) if previous else None,
                "original_wall_ms": previous["wall_ms"] if previous else None,
                "wall_ms": elapsed,
                "measurements": summary,
                "options": options,
                "peak_rss_mb": peak_rss_mb(),
                "rerun_verified": bool(previous),
            }
        )
        if not previous:
            path.replace(db)
        write(receipt, result)
    return result


def simulate(spec, root, workers=1, *, reduced=False, rerun=False):
    if reduced and spec["id"] not in ("tiny", "smoke"):
        raise ValueError("REDUCED_DIAGNOSTIC_ONLY")
    if type(workers) is not int or not 1 <= workers <= 32:
        raise ValueError("INVALID_WORKER_COUNT")
    tasks = [(r, Path(root), rerun) for r in jobs(spec, reduced=reduced)]
    if workers == 1:
        return list(map(_execute, tasks))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_execute, tasks))


def runs(root):
    found = False
    visited = set()
    for path in sorted(Path(root).rglob("receipt.json")):
        row = json.loads(path.read_bytes())
        if row.get("lab_version") != VERSION:
            continue
        db = path.with_name("facts.db")
        _verify(row, db)
        identity = tuple(
            row.get(k) for k in ("experiment", "fleet_name", "floor_name", "run_seed", "arm")
        )
        if identity in visited:
            raise ValueError("DUPLICATE_STUDY_ARM")
        visited.add(identity)
        found = True
        yield row, db
    if not found:
        raise FileNotFoundError("LAB_FACTS_UNAVAILABLE")
