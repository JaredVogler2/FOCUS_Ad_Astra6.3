"""Small synthetic studies shared by the floor and lab readers."""

import pytest

from focus.data.fullscale_fixture import FleetSpec
from focus.sim.runner import simulate


@pytest.fixture(scope="session")
def simulation_pair(tmp_path_factory):
    return simulate_pair(tmp_path_factory.mktemp("sim-pair"))


def simulate_pair(root, *, grading_policy_id=None):
    files = root / "a.db", root / "b.db"
    fleet = FleetSpec(
        aircraft=3, team_count=6, baseline_tasks=16, rework_tasks=8, seed=3, horizon_days=38
    )
    receipts = [
        simulate(
            path,
            days=2,
            fleet=fleet,
            seed=3,
            max_moves=0,
            max_repairs=0,
            grading_policy_id=grading_policy_id,
        )
        for path in files
    ]
    assert receipts[0] == receipts[1]
    return files
