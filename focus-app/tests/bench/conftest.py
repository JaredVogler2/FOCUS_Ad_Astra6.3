"""Small synthetic receipts for schema and regression tests."""

import pytest

from focus.simulation.benchmark import run_size


@pytest.fixture(scope="session")
def small_measurement():
    return run_size(5, max_moves=1, max_repairs=0)
