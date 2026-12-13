"""One synthetic dense cut. Separate fresh workers compare strict and replay-only reads."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

_MODULE = "evidence.20.replay_optimization.measure"


def _prepare(root):
    from dataclasses import replace

    from focus.clock import FixedClock
    from focus.config import load_settings
    from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
    from focus.data.fixture_store import FixtureStore
    from focus.data.snapshot_store import Snapshots
    from focus.data.source_store import Sources
    from focus.policy import load_policy_set
    from focus.simulation.position_trial import build_position_fixture
    from focus.simulation.production_workload import WorkloadProfile

    cfg = load_settings({})
    policies = load_policy_set(cfg)
    profile = WorkloadProfile(
        baseline_tasks=4500, rework_tasks=3000, open_rework_percent=100, network="interwoven"
    )
    fx = build_position_fixture(1, profile=profile)
    store = FixtureStore(root / "journal")
    repo = Sources(store, clock=FixedClock(fx.cutoff))
    snapshots = Snapshots(store)
    scenario = "positions_1"
    request = AcquireRequest("fixture", cfg.scope_key, fx.cutoff, "replay-opt-one", scenario=scenario)
    fx.write(root / "fixtures" / "inputs" / scenario)
    del fx
    deps = Dependencies(replace(cfg, app_root=root), policies, repo, snapshots)
    result = acquire_admit(request, deps)
    if result.outcome != "PROMOTED":
        raise ValueError("ADMISSION_FAILED", result.reject_code)
    return {
        "run_id": result.run_id,
        "snapshot_id": result.snapshot_id,
        "code_ref": request.code_ref,
        "scope": cfg.scope_key,
        "profile": profile.parameters(),
    }


def _measure(root, path, variant):
    from dataclasses import replace
    from resource import RUSAGE_SELF, getrusage
    from time import perf_counter_ns, process_time_ns

    from focus.config import load_settings
    from focus.data.fixture_store import FixtureStore
    from focus.data.projections import projection_manifest, projection_rows
    from focus.data.snapshot_builder import rebuild_from_run
    from focus.data.snapshot_store import Snapshots
    from focus.data.source_store import Sources
    from focus.policy import load_policy_set

    data = json.loads((root / "receipt.json").read_text())
    scope, run, sid, code = (data[k] for k in ("scope", "run_id", "snapshot_id", "code_ref"))
    cfg = replace(load_settings({}), role="app")
    policies = load_policy_set(cfg)
    store = FixtureStore(root / "journal")
    sources = Sources(store)
    snapshots = Snapshots(store)
    start = perf_counter_ns()
    cpu = process_time_ns()
    if variant == "strict":
        if path != "verified":
            stored = snapshots.for_run(run) if path == "run" else snapshots.get_scoped(scope, sid)
            if not stored or stored.scope != scope or stored.policy_id != policies.planning.policy_id:
                raise ValueError("WRONG_SOURCE")
            code = sources.read_evidence(stored.source_run_id).code_ref
        snap = rebuild_from_run(
            run, sources, policies.planning, code, settings=cfg, policy_set=policies
        )
        if path == "verified":
            manifest = projection_manifest(projection_rows(snap))
            stored = snapshots.get_verified(snap.id, manifest)
        if not stored or snap.payload.raw != stored.payload.raw:
            raise ValueError("SNAPSHOT_REBUILD_MISMATCH")
    elif path == "run":
        snap = snapshots.replay_run(scope, run, sources, settings=cfg, policies=policies)
    elif path == "scoped":
        snap = snapshots.replay_scoped(scope, sid, sources, settings=cfg, policies=policies)
    elif path == "verified":
        snap = snapshots.replay_verified(run, sources, code, settings=cfg, policies=policies)
    else:
        raise ValueError("UNKNOWN_PATH")
    metrics = {
        "wall_ns": perf_counter_ns() - start,
        "cpu_ns": process_time_ns() - cpu,
        "peak_rss_kib": getrusage(RUSAGE_SELF).ru_maxrss,
    }
    if (
        snap.id != sid
        or snap.scope != scope
        or snap.source_run_id != run
        or snap.counts["CensusJobs"] != 7500
        or snap.counts["CensusAircraft"] != 1
    ):
        raise ValueError("IDENTITY_OR_INVENTORY_MISMATCH")
    return dict(
        path=path,
        variant=variant,
        **metrics,
        snapshot_id=snap.id,
        bytes=len(snap.payload.raw),
        counts=dict(snap.counts),
        source_manifest_sha=snap.source_manifest_sha,
    )


def _isolated(*args):
    return json.loads(subprocess.check_output([sys.executable, "-m", _MODULE, *map(str, args)]))


def main():
    if sys.platform != "linux":
        raise RuntimeError("Use Linux for KiB ru_maxrss")
    if len(sys.argv) > 1:
        root = Path(sys.argv[1])
        result = _prepare(root) if len(sys.argv) == 2 else _measure(root, *sys.argv[2:])
        print(json.dumps(result))
        return
    with TemporaryDirectory() as tmp:
        receipt = _isolated(tmp)
        (Path(tmp) / "receipt.json").write_text(json.dumps(receipt))
        runs = []
        # Alternate order so the replay path is not always second.
        for path in ("scoped", "run", "verified"):
            order = ("replay", "strict") if path == "run" else ("strict", "replay")
            for variant in order:
                row = _isolated(tmp, path, variant)
                runs.append(row)
                print(path, variant, row["wall_ns"], row["peak_rss_kib"], file=sys.stderr, flush=True)
        if any(
            len({json.dumps(r[k], sort_keys=True) for r in runs}) != 1
            for k in ("snapshot_id", "source_manifest_sha", "counts", "bytes")
        ):
            raise ValueError("REPLAY_MISMATCH")
        print(
            json.dumps(
                {
                    "python": platform.python_version(),
                    "system": platform.system(),
                    "input": receipt,
                    "reads": runs,
                },
                indent=2,
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    main()
