"""Every synthetic order can be forecast without authorizing work on an expected part."""

from datetime import date

from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from tests.unit.test_decoder import _admit


def test_forecast_covers_every_released_job_on_a_dated_fleet(tmp_path):
    fleet = build_fleet(
        FleetSpec(
            aircraft=5,
            baseline_tasks=32,
            rework_tasks=16,
            release_lead_days=30,
            horizon_days=65,
            etrac_dates="complete",
        )
    )
    cut = _admit(tmp_path, fleet).snapshot
    orders = {job.key.transport_id for job in cut.census.by_id.values()}
    assert len(orders) == fleet.inventory_summary()["all_jobs"] == 146
    # A past ECD must still be awaiting physical receipt at the cut.
    parts = cut.sections["parts"]
    assert len(parts.shortages) == sum(fleet.affected.values())
    assert any(item.ecd < fleet.cut_date for item in parts.shortages)
    assert any(item.ecd > fleet.cut_date for item in parts.shortages)
    assert all(item.ecd and item.received_at is None for item in parts.shortages)
    assert any(item.line == 1201 and item.ecd == date(2026, 10, 9) for item in parts.shortages)
    for purpose in ("FORECAST", "EXECUTABLE"):
        ctx = EngineContext.from_snapshot(cut, purpose)
        run, plan, check = solve(ctx, max_moves=0, solver_enabled=False)
        assert check.valid and not check.required_skips and not check.violations
        assert not run.validator_rejections and all(check.check_counts[f"V{i}"] for i in range(1, 10))
        decisions = {r["job"]: r for r in plan.dispositions}
        assert decisions.keys() == orders
        first_start = {}
        for assignment in plan.assignments:
            job = assignment.phase.job.transport_id
            first_start[job] = min(first_start.get(job, assignment.start), assignment.start)
        if purpose == "FORECAST":
            assert first_start.keys() == orders
            assert all(
                not d["deferred"] and d["release_minute"] is not None for d in decisions.values()
            )
            assert len(plan.aircraft_outcomes) == 5
            assert all(r["cost"].penalty_cents is not None for r in plan.aircraft_outcomes)
            for release in parts.releases:
                assert release.status == "CONDITIONAL"
                for job in release.scope_keys:
                    assert first_start[job] >= release.forecast_at
        else:
            assert 0 < len(first_start) < len(orders)
            for item in parts.shortages:
                assert item.used_on_job not in first_start
                assert decisions[item.used_on_job]["disposition"] == "BLOCKED"
            assert any(
                d["reason"].startswith("PREDECESSOR_NOT_EXECUTABLE")
                for d in decisions.values()
                if d["reason"]
            )
