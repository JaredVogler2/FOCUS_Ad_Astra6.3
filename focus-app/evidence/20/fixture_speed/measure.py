"""Compare fixture projection kernels on the same synthetic, verified cut."""

from __future__ import annotations

import gc
import json
import os
import platform
import resource
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import fixture_store as storage
from focus.data import projections
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import require_id
from focus.policy import load_policy_set
from focus.simulation.production_workload import WorkloadProfile

LIMIT = 850_000_000
LINES = 4
PROFILE = WorkloadProfile(300, 200, open_rework_percent=100, network="interwoven")


def _cut(root):
    from dataclasses import replace

    source = import_module("evidence.20.dynamic.source").source
    cfg = load_settings({"FOCUS_ROLE": "app"})
    assert cfg.mode == "fixture" and not cfg.sql_configured
    policies = load_policy_set(cfg)
    fx = source(LINES, PROFILE, policies.planning, rotate=0, mechanics=8)
    req = AcquireRequest("fixture", cfg.scope_key, fx.cutoff, "fixture-speed-v1", scenario="mini")
    fx.write(root / "fixtures" / "inputs" / req.scenario)
    store = storage.FixtureStore(root / "journal")
    repo = Sources(store, clock=FixedClock(fx.cutoff))
    snapshots = Snapshots(store)
    deps = Dependencies(replace(cfg, app_root=root), policies, repo, snapshots)
    del fx
    result = acquire_admit(req, deps)
    assert result.outcome == "PROMOTED"
    snap = snapshots.replay_scoped(
        cfg.scope_key, result.snapshot_id, repo, settings=cfg, policies=policies
    )
    rows = projections.projection_rows(snap)
    manifest = projections.projection_manifest(rows)
    assert (
        manifest.sha256
        == strict_loads(repo.read_evidence(result.run_id).manifest)["snapshot"][
            "projection_manifest_sha"
        ]
    )
    snapshots.verify(snap.id, manifest)
    return store, rows, snap.id, len(snap.payload.raw), manifest


# The original algorithms below use the current unchanged SQL scalar validators,
# ordered SQL keys and SQL readback wire. They do not import a second checkout.
def _original_typed(table, row, snapshot_id=None):
    names, convert = projections._layout(table)
    if row.keys() - set(names):
        raise SqlError("COLUMN_NOT_ALLOWLISTED")
    if snapshot_id is not None and row.get("SnapshotId") != snapshot_id:
        raise SqlError("PROJECTION_READBACK_MISMATCH")
    return {name: cast(row.get(name)) for name, cast in zip(names, convert, strict=True)}


def _original_rows(rows):
    if rows.keys() - projections._keys().keys():
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    stored = {}
    for table, records in rows.items():
        names, _ = projections._layout(table)
        stored[table] = [
            dict(
                zip(
                    names,
                    strict_loads(projections._wire(_original_typed(table, row).values())),
                    strict=True,
                )
            )
            for row in records
        ]
    return stored


def _original_manifest(rows):
    if rows.keys() - projections._keys().keys():
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    snapshot_id = None
    digests = []
    for table in sorted(rows):
        records = rows[table]
        digest = sha256()
        if records and snapshot_id is None:
            snapshot_id = require_id(records[0]["SnapshotId"], "SNP")
        ordered = sorted(records, key=lambda r: projections._key(table, r))
        previous = None
        for row in ordered:
            typed = _original_typed(table, row, snapshot_id)
            key = projections._key(table, typed)
            if previous is not None and key <= previous:
                raise SqlError("DUPLICATE_PROJECTION_KEY")
            previous = key
            digest.update(projections._wire(typed.values()))
        digests.append(projections.TableDigest(table, len(records), digest.hexdigest()))
    deferred = tuple(sorted(projections._keys().keys() - rows.keys()))
    return projections.ProjectionManifest(tuple(digests), deferred)


def _original_revision(scope, version, prior, state):
    return canonical_bytes(
        {
            "schema": "FixtureRevision",
            "schema_version": 1,
            "payload": {"scope": scope, "version": version, "previous": prior, "state": state},
        }
    )


def _first_insert(scope, state, original):
    before = canonical_bytes({}) if original else None
    storage._validate(state)
    if original:
        assert canonical_bytes(state) != before
        return _original_revision(scope, 1, None, state)
    assert state
    return storage._revision(scope, 1, None, state)


def _pair(original, current, reference, *, revision=None):
    samples = []
    for i in range(4):
        order = (("original", original), ("current", current))
        orders = order if i % 2 == 0 else reversed(order)
        for variant, operation in orders:
            # Use the exact same committed revision, headers and SHA even on
            # the old read path. Only the revision encoder changed.
            with patch.object(
                storage,
                "_revision",
                _original_revision if variant == "original" and revision else storage._revision,
            ):
                gc.collect()
                start = perf_counter_ns()
                cpu = process_time_ns()
                actual = operation()
                samples.append(
                    {
                        "variant": variant,
                        "cpu_us": (process_time_ns() - cpu) // 1000,
                        "elapsed_us": (perf_counter_ns() - start) // 1000,
                    }
                )
            if isinstance(reference, bytes):
                assert actual == reference
            else:
                assert canonical_bytes(actual) == canonical_bytes(reference)
            del actual
    return samples


def run(root):
    store, rows, sid, nbytes, manifest = _cut(root)
    scope = "artifact:" + sid
    state = store.get(scope)
    fixture = state["rows"]
    raw = storage._revision(scope, 1, None, state)
    assert strict_loads((store._folder(scope) / "HEAD").read_bytes())["sha"] == sha256(raw).hexdigest()
    samples = {
        "fixture_rows": _pair(
            lambda: _original_rows(rows), lambda: projections.projection_fixture_rows(rows), fixture
        ),
        "typed_manifest": _pair(
            lambda: _original_manifest(rows), lambda: projections.projection_manifest(rows), manifest
        ),
        "stored_manifest": _pair(
            lambda: _original_manifest(fixture),
            lambda: projections.projection_manifest(fixture),
            manifest,
        ),
        "first_insert_encoding": _pair(
            lambda: _first_insert(scope, state, True), lambda: _first_insert(scope, state, False), raw
        ),
        "committed_read": _pair(
            lambda: store.get(scope), lambda: store.get(scope), state, revision=True
        ),
    }
    return {
        "scope": "synthetic fixture components only",
        "python": platform.python_version(),
        "lines": LINES,
        "baseline_per_line": PROFILE.baseline_tasks,
        "rework_per_line": PROFILE.rework_tasks,
        "snapshot_id": sid,
        "snapshot_v1_bytes": nbytes,
        "projection_rows": sum(t.rows for t in manifest.tables),
        "projection_manifest_sha": manifest.sha256,
        "revision_bytes": len(raw),
        "revision_sha": sha256(raw).hexdigest(),
        "address_limit": LIMIT,
        "process_peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "measurements": samples,
    }


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    if os.nice(0) < 15:
        os.nice(15 - os.nice(0))
    with TemporaryDirectory() as temp:
        print(json.dumps(run(Path(temp)), indent=2))
