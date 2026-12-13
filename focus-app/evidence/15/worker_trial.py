"""Run a fresh 50-aircraft synthetic collection and check the stored schedule independently.

Use python -m evidence.15.worker_trial [--export /tmp/dir] from the application root.
The optional export contains synthetic details for review in a spreadsheet.
"""

import argparse
import os
import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, decode_canonical, strict_loads
from focus.config import load_settings
from focus.contracts.planning import CandidatePlan
from focus.data.fixture_store import FixtureStore
from focus.data.plan_store import Plans
from focus.economics.types import Completion, LineCost
from focus.engine.projections import decision_digest
from focus.policy import load_policy_set
from focus.simulation.scheduler_benchmark import assert_template_plan, load_cut
from focus.validation.plan import REQUIRED_CHECKS, validate


def export_files(folder, snap, raw, result):
    folder.mkdir(exist_ok=True, parents=True)
    keys = {
        "jobs": {
            ident: {
                "line": j.key.line,
                "native_id": j.key.native_id,
                "team": j.team,
                "station": j.station,
                "customer": j.customer,
                "model": j.model,
            }
            for ident, j in snap.census.by_id.items()
        },
        "phases": {p.id: {"job": p.job, "kind": p.kind} for p in snap.sections["phases"]},
        "people": {k: v.bems_id for k, v in snap.sections["workforce"].people.items()},
        "economics": {str(k): v for k, v in snap.sections["economics"].items()},
        "shifts": {
            s.id: {"date": s.start_date, "number": s.number} for s in snap.sections["calendars"].shifts
        },
        "cutoff": snap.cutoff,
    }
    (folder / "s15workplan.json").write_bytes(raw)
    (folder / "s15workreceipt.json").write_bytes(canonical_bytes(result))
    (folder / "s15workkeys.json").write_bytes(canonical_bytes(keys))


def run(root, export=None):
    started = perf_counter_ns()
    cfg = load_settings({})
    policy = load_policy_set(cfg).planning
    folder = root / cfg.scenario_id
    capture = {}
    snap = load_cut(folder, 50, timings=capture)
    plans = Plans(FixtureStore(folder))
    acquired = perf_counter_ns()
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "focus.cli",
            "schedule",
            "--source-run",
            snap.source_run_id,
            "--policy",
            snap.policy_id,
            "--purpose",
            "EXECUTABLE",
            "--budget-seconds",
            "120",
            "--max-moves",
            "3",
            "--solver",
            "off",
        ],
        env={"PATH": os.environ["PATH"], "FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "app"},
        stdout=subprocess.PIPE,
        check=False,
        timeout=300,
    )
    result = strict_loads(proc.stdout)
    assert proc.returncode == 0 and result["status"] == "ok", result.get("code")
    finished = perf_counter_ns()
    cid = result["candidate_id"]
    raw = plans.read_candidate(snap.scope, cid)
    digest = sha256(raw).hexdigest()
    assert cid == "CND-" + digest
    candidate = decode_canonical(
        canonical_bytes({**strict_loads(raw), "id": cid, "sha": digest}), CandidatePlan
    )
    stored = plans.validation(snap.scope, result["validation"]["id"])
    assert stored.valid and stored.plan_sha == digest and stored.candidate_id == cid
    check = validate(snap, policy, candidate, purpose="EXECUTABLE", kind="DETACHED")
    assert check.valid and not check.violations and not check.required_skips
    assert all(check.check_counts[k] > 0 for k in REQUIRED_CHECKS)
    # The storage contract deliberately leaves outcome records untyped. Rehydrate
    # them for the independent template assertions and check canonical equality.
    typed = replace(
        candidate,
        aircraft_outcomes=tuple(
            {
                **row,
                "completion": decode_canonical(canonical_bytes(row["completion"]), Completion),
                "cost": decode_canonical(canonical_bytes(row["cost"]), LineCost),
            }
            for row in candidate.aircraft_outcomes
        ),
    )
    assert canonical_bytes(typed) == canonical_bytes(candidate)
    assert_template_plan(snap, typed)
    assert decision_digest(candidate) == result["decision_digest"]
    assert result["objective"]["rate_known"] == 50 and len(result["model_rate_estimates"]) == 10
    assert not plans.head(snap.scope, "EXECUTABLE")
    end = perf_counter_ns()
    if export:
        export_files(export, snap, raw, result)
    return {
        "scope": "SYNTHETIC_TEMPLATE_EXECUTABLE_CANDIDATE_ONLY",
        "capture_ms": capture,
        "through_cut_ms": (acquired - started) // 1000000,
        "schedule_cli_ms": (finished - acquired) // 1000000,
        "extra_verification_ms": (end - finished) // 1000000,
        "elapsed_ms": (end - started) // 1000000,
        "raw_bytes": len(raw),
        "crew_count": len({c.person for a in candidate.assignments for c in a.crew}),
        "detached": check,
        **{
            k: result[k]
            for k in (
                "source_run_id",
                "snapshot_id",
                "candidate_id",
                "decision_digest",
                "worker_run_id",
                "policy_id",
                "objective",
                "stop_reason",
                "repeatable",
                "jobs",
                "phases",
                "assignments",
                "duties",
                "disposition_counts",
                "validated",
                "timings_ms",
                "validation",
                "model_rate_estimates",
                "stages",
                "baseline_comparison",
                "accepted_moves",
                "moves",
                "max_moves",
                "validator_rejections",
            )
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        print(canonical_bytes(run(Path(temp), args.export)).decode())
