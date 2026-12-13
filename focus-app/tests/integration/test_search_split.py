"""A96. The warning uses the exact policy share of each purpose's budget."""

from decimal import Decimal

import pytest

from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from tests.unit.test_engine_context import snapshot as admitted  # noqa: F401


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
@pytest.mark.parametrize("budget", ["30", "0.001"])
def test_receipt_reports_first_pass_and_search(admitted, purpose, budget):  # noqa: F811
    ctx = EngineContext.from_snapshot(admitted, purpose)
    run, plan, check = solve(
        ctx, budget_seconds=Decimal(budget), max_moves=1, max_repairs=0, solver_enabled=False
    )
    assert check.valid and not check.required_skips
    data = plan.receipt
    first, search = data["first_pass_ms"], data["search_ms"]
    assert first == run.first_pass_ms and search == run.search_ms
    assert data["search_share"] == format(Decimal(search) / max(1, first + search), ".6f")
    assert data["moves"] == run.moves and len(data["accepted_moves"]) == len(run.accepted_moves)
    assert data["stop_reason"] == run.stop_reason and type(data["repeatable"]) is bool
    limit = 1000 * Decimal(data["first_pass_budget_share"]) * Decimal(data["budget_seconds"])
    assert ("FIRST_PASS_OVER_BUDGET" in data["warnings"]) == (first > limit)
    if budget == "0.001":
        assert first > limit and data["stop_reason"] == "DEADLINE" and not data["repeatable"]
