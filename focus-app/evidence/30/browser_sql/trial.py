"""Isolated SQL Server history and a signed-in Chromium session per trial."""

import json
import sys
from dataclasses import replace
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from uuid import uuid4

from focus.config import load_settings
from focus.data.source_store import Sources
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.engine.benchmark import _hardware
from tools.benchmark_replica import _target

study = import_module("evidence.30.dashboard_jobs.compare")
here = Path(__file__).resolve().parent


def run(pairs):
    if not __debug__ or pairs < 1 or sys.platform != "linux":
        raise ValueError("Linux, positive pair count and assertions required")
    admin = SqlStore(SqlConnectionFactory(_target()))
    fingerprints = {
        p.name: sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            Path(study.__file__),
            here.parent / "dashboard_speed/observe.js",
            Path("focus/data/performance_pages.py"),
            Path("focus/web/serializers.py"),
            Path("focus/web/static/js/views/rollups.js"),
        )
    }
    with TemporaryDirectory() as root, study.quarter.roles(admin) as (writer, reader):
        cfg = load_settings({"FOCUS_RUNTIME_DIR": root, "FOCUS_MODE": "fixture"})
        cfg = replace(cfg, scope_key=cfg.scope_key + ":jobs:" + uuid4().hex)
        svc = study.quarter.service(cfg, "evaluator", writer)
        Sources(admin).register(svc.policies.grading)
        seed_ns = study.seed(writer, svc)
        print("Seed complete", round(seed_ns / 1e9, 2), "s", flush=True)
        from .measure import measure

        fingerprints["measure.py"] = sha256((here / "measure.py").read_bytes()).hexdigest()
        before = getrusage(RUSAGE_SELF).ru_maxrss
        sample = measure(study.quarter.service(cfg, "web", reader), study, pairs)
        return {
            "synthetic": True,
            "pairs": pairs,
            "seed_ns": seed_ns,
            "rows": study.ROWS,
            "shifts": study.SHIFTS,
            "lines": study.LINES,
            "sql_memory_mib": 4096,
            "scope": cfg.scope_key,
            "policy_sha": svc.policies.grading.semantic_sha,
            "sha256": fingerprints,
            "hardware": _hardware(),
            "python_before_kib": before,
            "python_peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
            **sample,
        }


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(json.dumps(run(int(sys.argv[2])), indent=2) + "\n")
