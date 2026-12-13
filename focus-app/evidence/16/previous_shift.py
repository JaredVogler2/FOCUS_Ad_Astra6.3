"""Seed a fixture accepted head in an empty scenario and admit a separate new cut."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.clock import FixedClock
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.engine.commitments import (
    IncumbentPlan,
    incumbent_assignment,
    production_positions,
    record_accepted_incumbent,
)
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.runtime import build_services


def example():
    """Use synthetic job identities and slots. Deliberately vary the prior promises."""
    with TemporaryDirectory() as directory:
        source, *_ = import_module("evidence.14.fleet_costs").load_cut(Path(directory), 6)
    ctx = EngineContext.from_snapshot(source)
    _, candidate, check = solve(ctx, max_moves=0, solver_enabled=False)
    assert check.valid
    positions = production_positions(ctx)
    selections = []
    # Previous crew availability, updated part release and changed planning horizon.
    for a in candidate.assignments:
        row = incumbent_assignment(ctx, a)
        changes = None
        if row.soi == "DEMO-1301-A1":
            changes = {"crew": ("DEMO-A2-01", *row.crew[1:])}
        elif row.soi == "DEMO-1301-FGI":
            changes = {}
        elif row.soi == "DEMO-1302-FGI":
            changes = {"day": row.day + timedelta(days=3)}
        elif row.soi == "DEMO-1302-B1":
            changes = {"day": row.day + timedelta(days=1)}
        elif row.soi == "DEMO-1302-B2":
            changes = {"day": row.day + timedelta(days=2)}
        elif row.soi == "DEMO-1304-PRE4":
            changes = {"day": row.day - timedelta(days=1)}
        if changes is not None:
            previous = replace(
                row,
                assignment_id=digest_id("ASG", ("prior-shift", row.assignment_id)),
                start_utc_minute=None,
                **changes,
            )
            selections.append((previous, positions[a.phase.id]))
    assignments, offsets = zip(*selections, strict=True)
    return IncumbentPlan(
        digest_id("PLN", "synthetic-prior-shift"),
        source.scope,
        candidate.purpose,
        source.policy_id,
        source.cutoff - timedelta(hours=8),
        "fixture-demo",
        "FIXTURE",
        assignments,
        offsets,
        source.policy.semantic_sha,
    )


def services_for(root):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "app"})
    store = FixtureStore(root / cfg.scenario_id)
    return build_services(
        cfg,
        repositories=RuntimeRepositories(store),
        clock=FixedClock(datetime(2026, 10, 26, 9, 55, tzinfo=UTC)),
    )


def prepare(root):
    previous = example()
    services = services_for(root)
    accepted = record_accepted_incumbent(services, previous)
    folder = root / services.settings.scenario_id
    cut, *_ = import_module("evidence.14.fleet_costs").load_cut(folder, 6)
    assert cut.sections["incumbent"] == {"EXECUTABLE": accepted, "FORECAST": None}
    return services, previous, cut


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    directory = parser.parse_args().root
    if directory.exists() and any(directory.iterdir()):
        parser.error("Use an empty fixture directory.")
    app, prior, snapshot = prepare(directory)
    print(
        canonical_bytes(
            {
                "synthetic": True,
                "source_run": snapshot.source_run_id,
                "policy": snapshot.policy_id,
                "cutoff": snapshot.cutoff,
                "previous_accepted_at": app.clock.now(),
                "snapshot_id": snapshot.id,
                "accepted": snapshot.sections["incumbent"]["EXECUTABLE"],
                "commitments": [
                    {
                        "line": a.line,
                        "job": a.soi,
                        "day": a.day,
                        "shift": a.shift,
                        "local": a.start_local,
                        "assignment_id": a.assignment_id,
                    }
                    for a in prior.assignments
                ],
            }
        ).decode()
    )
