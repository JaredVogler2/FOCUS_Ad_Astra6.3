"""Rebuild the two one-line source cuts as independent local fixture captures."""

from dataclasses import replace
from importlib import import_module
from unittest.mock import patch

from focus.data import projections, snapshot_builder
from focus.data.phase_projection import EDGE
from tests.unit import test_fullscale_fixture as fixtures

refresh = import_module("evidence.30.reuse_sql.refresh")


def _dense(ctx):
    return snapshot_builder._admit_readback(
        replace(
            ctx, captures=snapshot_builder._OwnedReadback(ctx.captures), dense=True, shared_digests=True
        )
    )


def cut(root, when):
    fleet = refresh.build_staggered_fixture(1, refresh.SEED, etrac_dates="complete", cutoff=when)
    original = fleet.iter_rows

    def updated(name):
        if when == refresh._SECOND and name in ("master_task_list", "flow_budget", "buyoff_plan"):
            rows = [dict(r) for r in original(name)]
            refresh._changes(name, rows)
            return iter(rows)
        return original(name)

    request = fixtures.AcquireRequest

    def distinct(*args, **kwargs):
        return replace(request(*args, **kwargs), idempotency_key="edge-" + when.date().isoformat())

    with (
        patch.object(fixtures, "admit", _dense),
        patch.object(fixtures, "AcquireRequest", distinct),
        patch.object(fleet, "iter_rows", updated),
    ):
        admission = fixtures._read_and_admit(fleet, root / when.date().isoformat())
    snap = snapshot_builder.build_snapshot(admission)
    rows = projections.projection_rows(snap)[EDGE]
    (entry,) = projections.projection_manifest({EDGE: rows}).tables
    checked = projections._CheckedStream(rows, entry)
    values = list(checked.rows())
    if not checked.verified or not admission.reconciliation.ok:
        raise ValueError("INPUT_REJECTED")
    return {
        "snapshot": snap.id,
        "source": snap.source_run_id,
        "cutoff": when.isoformat(),
        "jobs": len(snap.census.jobs),
        "edges": entry.rows,
        "digest": entry.sha256,
    }, values
