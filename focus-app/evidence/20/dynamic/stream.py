"""Write one ordinary fixture cut a line at a time. No scheduling or admission."""

from __future__ import annotations

import argparse
import json
import resource
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
from hashlib import file_digest
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from focus.codec import canonical_bytes, canonical_chunks
from focus.config import load_settings
from focus.policy import load_policy_set
from focus.simulation.position_trial import TRIAL_STATIONS, _populate
from focus.simulation.production_workload import WorkloadProfile

from .source import _history, _prepare, source
from .trial import HERE, limits

# These datasets have line-major source order. PNET remains a distinct, model-level input.
PER_LINE = (
    "master_task_list",
    "flow_budget",
    "neo_graph_rework",
    "rework_classification",
    "buyoff_plan",
    "soi_cert_requirements",
    "inspection_holds",
    "etracs_active",
    "part_events",
    "work_progress",
)


class _SharedPNET:
    @staticmethod
    def extend(_):
        """_populate also emits model rows. The shared PNET is emitted exactly once below."""


def _header(doc, empty):
    wire = canonical_bytes({**doc, "rows": [], "receipt": {**doc["receipt"], "certified_empty": empty}})
    if not wire.endswith(b'"rows":[]}'):
        raise ValueError("UNEXPECTED_FIXTURE_DOCUMENT")
    return wire[:-2]


class _Output:
    def __init__(self, stream, doc):
        self.stream = stream
        self.doc = doc
        self.rows = 0

    def emit(self, rows):
        for part in batched(rows, 256):
            self.stream.write(b"," if self.rows else _header(self.doc, False))
            self.stream.write(canonical_bytes(part)[1:-1])
            self.rows += len(part)

    def end(self):
        if not self.rows:
            self.stream.write(_header(self.doc, True))
        self.stream.write(b"]}")


def _emit(path, fx, rows, base, aircraft, templates, targets):
    statuses = Counter()
    lines = []
    counts = {}
    with ExitStack() as files:
        streams = {
            name: _Output(files.enter_context((path / f"{name}.json").open("xb")), fx.datasets[name])
            for name in (*PER_LINE, "pnet_dag")
        }
        streams["pnet_dag"].emit(templates.iter_pnet_rows())
        for line, pair in aircraft.items():
            # Keep the same model graph, member roster and source receipt over the whole fleet.
            # Only the newly generated master and related task rows vary by line.
            single = replace(templates, models={line: pair[1]})
            local = {k: [] for k in PER_LINE}
            local["pnet_dag"] = _SharedPNET()
            _populate(local, base, {line: pair}, single, targets, TRIAL_STATIONS)
            _history(local, base, single, {line: pair}, targets, fx.cutoff)
            for key in PER_LINE:
                streams[key].emit(local[key])
            status = Counter(row["SHOP_ORDER_STATUS"] for row in local["master_task_list"])
            assert (
                sum(status.values())
                == templates.profile.baseline_tasks + templates.profile.rework_tasks
            )
            assert len(local["neo_graph_rework"]) == templates.profile.rework_tasks
            lines.append({"line": line, "model": pair[1], "status": status})
            statuses.update(status)
            del local
        for name, stream in streams.items():
            stream.end()
            counts[name] = stream.rows
    for name, doc in fx.datasets.items():
        if name in streams:
            continue
        records = rows.get(name, doc["rows"])
        updated = {
            **doc,
            "rows": records,
            "receipt": {**doc["receipt"], "certified_empty": not records},
        }
        with (path / f"{name}.json").open("xb") as stream:
            stream.writelines(canonical_chunks(updated))
        counts[name] = len(records)
    assert set(counts) == set(fx.datasets)
    manifest = {}
    for name, count in sorted(counts.items()):
        file = path / f"{name}.json"
        with file.open("rb") as handle:
            digest = file_digest(handle, "sha256").hexdigest()
        manifest[name] = {"rows": count, "bytes": file.stat().st_size, "sha256": digest}
    return {
        "cutoff": fx.cutoff,
        "files": manifest,
        "statuses": statuses,
        "lines": lines,
        "fixture_bytes": sum(info["bytes"] for info in manifest.values()),
    }


def write(directory: Path, n: int, profile: WorkloadProfile, policy, *, rotate=0, mechanics=8):
    """Generate fixture inputs in an absent or empty directory and return a separate manifest."""
    directory = Path(directory)
    if (
        directory.is_symlink()
        or directory.exists()
        and (not directory.is_dir() or any(directory.iterdir()))
    ):
        raise FileExistsError("OUTPUT_DIRECTORY_NOT_EMPTY")
    directory.parent.mkdir(parents=True, exist_ok=True)
    inputs = _prepare(n, profile, policy, rotate=rotate, mechanics=mechanics)
    with TemporaryDirectory(dir=directory.parent) as tmp:
        path = Path(tmp) / "ready"
        path.mkdir()
        result = _emit(path, *inputs)
        path.rename(directory)
    return result


def compare(directory, n, profile, policy, rotate, mechanics):
    """Independently materialize the reference documents for bounded comparisons."""
    expected = source(n, profile, policy, rotate=rotate, mechanics=mechanics)
    assert {p.name for p in directory.iterdir()} == {f"{key}.json" for key in expected.datasets}
    for name, doc in expected.datasets.items():
        assert (directory / f"{name}.json").read_bytes() == canonical_bytes(doc), name


def main():
    limits()
    resource.setrlimit(resource.RLIMIT_AS, (185_000_000, 185_000_000))
    parser = argparse.ArgumentParser()
    parser.add_argument("--lines", type=int, default=4)
    parser.add_argument("--density", choices=("dense", "reduced"), default="reduced")
    parser.add_argument("--mechanics", type=int, default=8)
    parser.add_argument("--rotate", type=int, choices=(0, 1), default=0)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument(
        "--keep", type=Path, help="Retain the source in a fresh or empty fixture directory"
    )
    args = parser.parse_args()
    baseline, repair = (4500, 3000) if args.density == "dense" else (60, 40)
    if args.compare and (baseline + repair) * args.lines > 5000:
        parser.error("Reference materialization capped at 5,000 jobs")
    profile = WorkloadProfile(baseline_tasks=baseline, rework_tasks=repair, open_rework_percent=100)
    policy = load_policy_set(load_settings({})).planning
    (HERE / "tmp").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=HERE / "tmp") as tmp:
        path = args.keep or Path(tmp) / "dynamic"
        started = perf_counter_ns()
        cpu = process_time_ns()
        result = write(path, args.lines, profile, policy, rotate=args.rotate, mechanics=args.mechanics)
        result["measurement"] = {
            "wall_ms": (perf_counter_ns() - started) // 1_000_000,
            "cpu_ms": (process_time_ns() - cpu) // 1_000_000,
            "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
        if args.compare:
            compare(path, args.lines, profile, policy, args.rotate, args.mechanics)
        result.update(
            synthetic=True,
            options={k: v for k, v in vars(args).items() if k != "keep"},
            profile=profile.parameters(),
            reference_exact=True if args.compare else None,
        )
        print(json.dumps(json.loads(canonical_bytes(result)), indent=2))


if __name__ == "__main__":
    main()
