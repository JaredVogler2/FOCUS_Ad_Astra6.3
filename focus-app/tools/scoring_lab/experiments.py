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
from focus.sim.traits import FloorSpec
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tools.scoring_lab.archetypes import assignments, thirds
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
VERSION = 2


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
        or row.get("database_sha") != database_sha(db)
        or row.get("facts_sha") != facts_sha(db)
    ):
        raise ValueError("LAB_CACHE_MISMATCH")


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
        "options",
        "cache_key",
        "facts_sha",
        "database_sha",
        "synthetic",
        "label",
    }
    return digest({k: v for k, v in row.items() if k not in ignored})


def load_spec(path):
    config = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if (
        not isinstance(config, dict)
        or not 1 <= config["days"] <= 365
        or not set(config["floor"]) <= FLOORS.keys()
        or not set(config["fleets"]) <= FLEETS.keys()
        or not config["seeds"]
        or any(type(x) is not int or x < 0 for x in config["seeds"])
        or len(set(config["seeds"])) != len(config["seeds"])
    ):
        raise ValueError("INVALID_EXPERIMENT")
    return config


def jobs(spec, *, reduced=False):
    from focus.sim.runner import teams

    policies = load_policy_set(load_settings({}))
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
            override = {k: float(v) for k, v in spec.get("floor_overrides", {}).items()}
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
        fingerprint = facts_sha(path)
        if previous and (
            previous["facts_sha"] != fingerprint or previous["measurements"] != plain(summary)
        ):
            raise ValueError("FACTS_SHA_MISMATCH")
        result = plain(
            {
                **row,
                "cache_key": key,
                "facts_sha": fingerprint,
                "database_sha": database_sha(path),
                "wall_ms": elapsed,
                "measurements": summary,
                "options": options,
                "peak_rss_mb": peak_rss_mb(),
                "rerun_verified": bool(previous),
            }
        )
        path.replace(db)
        write(receipt, result)
    return result


def simulate(spec, root, workers=1, *, reduced=False, rerun=False):
    if reduced and spec["id"] not in ("tiny", "smoke"):
        raise ValueError("REDUCED_DIAGNOSTIC_ONLY")
    if not 1 <= workers <= 32:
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
