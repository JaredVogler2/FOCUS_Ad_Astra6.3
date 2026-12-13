"""Compare QualityStep on one 7,500-job synthetic aircraft in isolated Python processes."""

from __future__ import annotations

import argparse
import copy
import cProfile
import gc
import io
import json
import os
import platform
import pstats
import resource
import subprocess
import sys
import tarfile
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

APP = Path(__file__).resolve().parents[3]
BASE = "4f7a718f3aceffd69ed0b3bd21a4db26912dfb86"
MODIFIED = {
    "focus/codec.py": "5dbba10b5d0ffc2cb59f85e84c4a5e52213049ff4040729fd6eec82f77f1eb42",
    "focus/ids.py": "8b6152a55dceb568cfa9f94483eea50e320c75f4a0406a4b89a830e383e983b6",
}
DIGEST = "28573f1740c573a01379ba42d736da0d7e4999a3ae1eb2cffedf0ca5fb974fc3"


def _measure(root):
    sys.path.insert(0, str(root))
    from focus import codec, ids
    from focus.data.fullscale_fixture import build_production_fixture
    from focus.data.quality import QualityStep
    from tests.unit.test_fullscale_fixture import _read_and_admit

    if Path(codec.__file__).resolve().parents[1] != root:
        raise RuntimeError("Expected temporary source tree")
    fleet = build_production_fixture(1)
    files = (
        *MODIFIED,
        "focus/data/quality.py",
        "focus/data/fullscale_fixture.py",
        "tests/unit/test_fullscale_fixture.py",
    )
    result = {
        "base": BASE,
        "sources_sha256": {p: sha256((root / p).read_bytes()).hexdigest() for p in files},
        "host": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu": Path("/proc/cpuinfo")
            .read_text()
            .partition("model name")[2]
            .splitlines()[0]
            .partition(":")[2]
            .strip(),
            "logical": os.cpu_count(),
            "cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
            "memory_max": Path("/sys/fs/cgroup/memory.max").read_text().strip(),
        },
        "synthetic": {
            "cutoff": fleet.cutoff.isoformat(),
            "spec": json.loads(codec.canonical_bytes(fleet.spec)),
        },
        "samples": [],
    }
    original = QualityStep.apply

    def probe(step, ctx):
        initial = ctx.book
        reference = None
        profile = cProfile.Profile()
        for i in range(4):
            # Start each visit from the pre-quality dispositions and reasons.
            ctx.book = copy.copy(initial)
            ctx.book._final = initial._final.copy()
            ctx.book._reasons = copy.deepcopy(initial._reasons)
            ids._transport_id.cache_clear()
            if hasattr(ids, "_edge_id"):
                ids._edge_id.cache_clear()
            gc.collect()
            if i == 3:
                out = profile.runcall(original, step, ctx)
            else:
                cpu, wall = process_time_ns(), monotonic_ns()
                out = original(step, ctx)
                result["samples"].append(
                    {"cpu_s": (process_time_ns() - cpu) / 1e9, "wall_s": (monotonic_ns() - wall) / 1e9}
                )
            if reference is None:
                c = out.sections
                counts = (
                    len(c["phases"]),
                    len(c["graph"].edges),
                    len(c["inspections"].triggers),
                    len(out.gaps),
                )
                digest = codec.content_sha256(
                    [
                        c["phases"],
                        c["graph"].edges,
                        c["inspections"],
                        c["phase_index"],
                        c["role_demands"],
                        out.gaps,
                    ],
                    stream=True,
                )
                if counts != (13827, 23846, 7500, 0) or digest != DIGEST:
                    raise RuntimeError("Quality output changed")
                result["quality_sha256"] = digest
                result["job_flags_sha256"] = codec.content_sha256(
                    [ctx.book._final, ctx.book._reasons], stream=True
                )
                result["phase_edge_trigger_gap_counts"] = counts
                reference = out, ctx.book._final, ctx.book._reasons
            elif reference != (out, ctx.book._final, ctx.book._reasons):
                raise RuntimeError("Repeat changed the quality facts or disposition book")
            if i != 3:
                del out
        stats = pstats.Stats(profile)
        result["calls"] = {"total": stats.total_calls}
        for (file, _, name), (_, calls, *_) in stats.stats.items():
            if Path(file).name == "codec.py" and name in {
                "_convert",
                "content_sha256",
                "__post_init__",
            }:
                result["calls"][name] = calls
        return out

    QualityStep.apply = probe
    with TemporaryDirectory() as data:
        admission = _read_and_admit(fleet, Path(data))
    if not admission.reconciliation.ok or not result["samples"]:
        raise RuntimeError("Quality admission did not reconcile")
    result["gaps"] = dict(admission.gaps_summary)
    result["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return result


def compare(pair):
    before, after = pair["before"], pair["after"]
    for key in (
        "base",
        "host",
        "synthetic",
        "quality_sha256",
        "job_flags_sha256",
        "phase_edge_trigger_gap_counts",
        "gaps",
    ):
        if before[key] != after[key]:
            raise RuntimeError("Mismatch in " + key)
    if before["base"] != BASE or before["quality_sha256"] != DIGEST:
        raise RuntimeError("Unexpected base or quality digest")
    if after["sources_sha256"] != before["sources_sha256"] | MODIFIED:
        raise RuntimeError("Unexpected source revision")


def run(revision):
    with TemporaryDirectory() as tmp:
        paths = [
            "focus",
            "fixtures",
            "schema",
            "sql",
            "pyproject.toml",
            "tests/unit/test_fullscale_fixture.py",
        ]
        archive = subprocess.check_output(
            ["git", "archive", BASE, *("focus-app/" + p for p in paths)], cwd=APP.parent
        )
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tree:
            tree.extractall(tmp, filter="data")
        root = Path(tmp) / "focus-app"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("FOCUS_", "PYTHON"))}
        env["PYTHONHASHSEED"] = "0"
        pair = {}
        for case in ("before", "after"):
            if case == "after":
                for p, expected in MODIFIED.items():
                    src = (
                        (APP / p).read_bytes()
                        if not revision
                        else subprocess.check_output(
                            ["git", "show", f"{revision}:focus-app/{p}"], cwd=APP.parent
                        )
                    )
                    if sha256(src).hexdigest() != expected:
                        raise RuntimeError("Revised source hash mismatch for " + p)
                    (root / p).write_bytes(src)
            pair[case] = json.loads(
                subprocess.check_output(
                    [sys.executable, "-B", str(Path(__file__).resolve()), "measure"], cwd=root, env=env
                )
            )
        compare(pair)
        print(json.dumps(pair, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "compare", "measure"])
    parser.add_argument("--revision", help="Read revised files from a commit instead of the checkout")
    opts = parser.parse_args()
    if opts.action == "measure":
        print(json.dumps(_measure(Path.cwd().resolve())))
    elif opts.action == "compare":
        compare(json.loads(Path(__file__).with_name("pair.json").read_bytes()))
        print("Quality, dispositions and gaps match.")
    else:
        run(opts.revision)
