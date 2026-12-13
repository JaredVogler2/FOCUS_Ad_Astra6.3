"""Re-run the admission cases with a fresh temporary file store and print sanitized evidence."""

import argparse
import json
from dataclasses import fields, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.datasets import FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.policy import load_policy_set


def _write(directory, name, value):
    path = directory / name
    path.write_bytes(canonical_bytes(value) + b"\n")


def export(directory, store):
    cfg = load_settings({})
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    req = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "gate-06")
    first = acquire_admit(req, deps)
    second = acquire_admit(req, deps)
    if first.outcome != "PROMOTED" or not second.replayed or first.snapshot_id != second.snapshot_id:
        raise RuntimeError("ADMISSION_REPLAY_FAILED")
    manifest = strict_loads(repo.read_evidence(first.run_id).manifest)
    _write(directory, "manifest.json", manifest)
    _write(directory, "projections.json", manifest["projection_manifest"])
    _write(directory, "gaps.json", repo.read_gaps(first.run_id))

    class Timeout(FixtureDatasetReader):
        def capture(self, spec, scenario_dir, cutoff_utc):
            if spec.name == "flow_budget":
                raise TimeoutError
            return super().capture(spec, scenario_dir, cutoff_utc)

    stamp = "2026-10-26T10:00:00Z"
    broken = directory / "generation.json"
    _write(
        directory,
        broken.name,
        {
            "extraction_instant_utc": stamp,
            "loader_version": "test",
            "datasets": [
                {
                    "dataset": "cs_windows",
                    "status": "PUBLISHED",
                    "extraction_instant_utc": stamp,
                    "active_loads": {"1301": -999},
                }
            ],
        },
    )
    outputs = {}
    for case, expected, request, inputs in (
        ("A05", "MANDATORY_DATASET_FAILED", req, replace(deps, reader=Timeout(clock=FIXTURE_CLOCK))),
        ("A06", "CS_GENERATION_MISMATCH", replace(req, stage_receipt_path=broken), deps),
        (
            "A204",
            "SOURCE_TIMEZONE_POLICY_INVALID",
            req,
            replace(
                deps, settings=replace(cfg, source_timezone_map_json={"cs_windows": "America/NewYork"})
            ),
        ),
    ):
        result = acquire_admit(replace(request, idempotency_key=case), inputs)
        if result.reject_code != expected or repo.head(req.scope).run_id != first.run_id:
            raise RuntimeError(case, result.reject_code)
        outputs[case] = {
            **{f.name: getattr(result, f.name) for f in fields(result)},
            "datasets_stored": len(repo.read_run(result.run_id).datasets),
            "head_unchanged": True,
        }
    _write(directory, "rejections.json", outputs)
    print(
        json.dumps(
            {
                "snapshot_id": first.snapshot_id,
                "datasets": len(manifest["datasets"]),
                "replay": second.outcome,
                "verified_rejections": list(outputs),
            }
        )
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as path:
        export(args.out, FixtureStore(Path(path)))


if __name__ == "__main__":
    main()
