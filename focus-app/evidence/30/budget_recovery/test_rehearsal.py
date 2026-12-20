"""The controlled process loss must not cause remeasurement or a weaker recommendation."""

from copy import deepcopy
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.simulation.budget_checkpoint import check_row
from focus.simulation.budget_study import doubling_rule

r = import_module("evidence.30.budget_recovery.rehearse")
ROOT = Path(__file__).parent
RECOVERED, FRESH, FIRST, PROOF = (
    strict_loads((ROOT / (name + ".json")).read_bytes())
    for name in ("resumed", "fresh", "first", "proof")
)


def test_all_64_independent_proofs_and_first_result_retained():
    assert PROOF["abrupt_exit"] == -9 and PROOF["altered_rates_exit"] == 2
    expected = {k: v for k, v in PROOF.items() if k not in {"altered_rates_exit", "abrupt_exit"}}
    assert expected == strict_loads(canonical_bytes(r.verify(RECOVERED, FRESH, FIRST)))
    for report in (RECOVERED, FRESH):
        cuts = {(f["fleet"], f["seed"]): f for f in report["fleets"]}
        assert report["decision"] == strict_loads(
            canonical_bytes(doubling_rule(report["runs"], report["fleets"]))
        )
        for row in report["runs"]:
            check_row(row, cuts[r.key(row)[:2]], r.key(row))
        assert report["decision"]["executable_budget_seconds"] is None
        assert report["decision"]["forecast_budget_seconds"] is None


@pytest.mark.parametrize("change", ["missing", "duplicate", "reset", "stale", "skip", "deadline"])
def test_recovery_rejects_changed_history_and_incomplete_coverage(change):
    bad = deepcopy(RECOVERED)
    rows = bad["runs"]
    if change == "missing":
        rows.pop()
    elif change == "duplicate":
        rows[1] = rows[2]
    elif change == "reset":
        bad["checkpoint"]["sessions"][1]["from"] = 0
    elif change == "stale":
        rows[-1]["decision_digest"] = "1" * 64
    elif change == "deadline":
        rows[-1]["stop_reason"] = "DEADLINE"
    else:
        rows[-1]["validation"]["required_skips"] = 1
    with pytest.raises(ValueError, match="RECOVERY_PROOF_MISMATCH"):
        r.verify(bad, FRESH, FIRST)
