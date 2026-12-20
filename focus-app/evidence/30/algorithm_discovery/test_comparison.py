"""Protect the registered controls, replay evidence and case-specific rejection rules."""

from copy import deepcopy
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import strict_loads

E = import_module("evidence.30.algorithm_discovery.evaluate")
ROOT = Path(__file__).parent
REPORT = strict_loads((ROOT / "pairs-a86bf39.json").read_bytes())
NOISE = strict_loads((ROOT / "controls-a86bf39.json").read_bytes())


def test_all_88_stored_plans_match_external_proofs_and_locked_inputs():
    assert REPORT["decision"] == "RETAIN_INCUMBENT"
    assert REPORT["integrated"] == {"lead": None, "manager": None}
    assert REPORT["profile"] == NOISE["profile"]
    assert REPORT["cells"].keys() == NOISE["controls"].keys()
    for name, cell in REPORT["cells"].items():
        base = NOISE["controls"][name]
        assert base["cut"] == cell["cut"] and base["definition"] == cell["methods"]["control"]
        assert base["noise"] == cell["noise"]
        assert [
            {k: v for k, v in r.items() if k != "independent_final"} for r in cell["samples"][:6]
        ] == base["samples"]
        assert len(cell["samples"]) == 22
        result = E.verdict(cell)
        assert result == cell["result"]
        assert result["screen_pass"] == name.endswith("-executable")
        assert result["economics"]["no_worse"] and result["economics"]["unchanged_decision"]
        assert result["economics"]["controllable_change_cents"] == "0"
        assert result["economics"]["keep"] == "control"
        assert cell["methods"]["control"]["priority_sha"] != cell["methods"]["ratio"]["priority_sha"]
    assert REPORT["cells"]["cold-forecast"]["result"]["timing"]["saved_ns"] < 0


@pytest.mark.parametrize("change", ["lost_case", "order", "hash", "plan", "proof", "time", "noise"])
def test_missing_pair_or_rewritten_sample_cannot_qualify(change):
    cell = deepcopy(REPORT["cells"]["changed-forecast"])
    rows = cell["samples"]
    if change == "lost_case":
        rows.pop(11)
    elif change == "order":
        rows[6], rows[7] = rows[7], rows[6]
    elif change == "hash":
        rows[6]["hashseed"] = "1x"
    elif change == "plan":
        cell["methods"]["ratio"]["trace_sha"] = "0" * 64
    elif change == "proof":
        rows[0]["independent_final"] = None
    elif change == "time":
        rows[6]["elapsed_ns"] = 0
    else:
        cell["noise"] = "0"
    with pytest.raises(ValueError):
        E.verdict(cell)


def test_no_signature_or_aggregate_can_hide_a_lost_individual_commitment():
    cell = REPORT["cells"]["changed-executable"]
    prior = cell["methods"]["control"]
    candidate = deepcopy(prior)
    kept = next(k for k, v in prior["key"]["commitment_outcomes"].items() if v == "KEPT")
    del candidate["key"]["commitment_outcomes"][kept]
    cutoff = E.to_minute(E.datetime.fromisoformat(cell["cut"]["input"]["cutoff"]))
    comparison = E.compare(prior, candidate, cutoff)
    assert not comparison["protected"] and not comparison["no_worse"]
    assert comparison["keep"] == "control"


@pytest.mark.parametrize("case", ("slack", "unmapped", "absent"))
@pytest.mark.parametrize("purpose", ("executable", "forecast"))
def test_each_holdout_requires_all_rechecks_and_preserves_unpriced_lines(case, purpose):
    report = strict_loads((ROOT / "holdout-a86bf39.json").read_bytes())
    assert report["decision"] == "RETAIN_INCUMBENT"
    assert report["profile"] == REPORT["profile"]
    assert report["integrated"] == {"lead": None, "manager": None}
    assert len(report["cells"]) == 6
    cell = report["cells"][case + "-" + purpose]
    assert len(cell["samples"]) == 22
    assert cell["cut"]["case"] == case and cell["cut"]["purpose"] == purpose.upper()
    result = E.verdict(cell)
    assert result == cell["result"]
    assert result["screen_pass"] == (case == "unmapped" and purpose == "forecast")
    economics = result["economics"]
    assert economics["protected"] and economics["unchanged_decision"]
    assert economics["controllable_change_cents"] == "0" and economics["keep"] == "control"
    assert cell["methods"]["control"]["priority_sha"] != cell["methods"]["ratio"]["priority_sha"]
    if case == "absent":
        lines = [1301, 1305, 1306] if purpose == "executable" else [1306]
        unknown = {line: "COMPLETION_UNKNOWN" for line in lines}
        protected = 21 if purpose == "executable" else 29
    else:
        unknown = {1302: "NO_EFFECTIVE_TERM"} if case == "unmapped" else {}
        protected = 0
    for method in cell["methods"].values():
        assert len(method["key"]["commitment_outcomes"]) == protected
        assert {
            line["line"]: line["cost"]["reason"]
            for line in method["aircraft"]
            if line["cost"]["reason"] is not None
        } == unknown
