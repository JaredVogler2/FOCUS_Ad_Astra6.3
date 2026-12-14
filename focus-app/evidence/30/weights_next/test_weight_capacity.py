"""Check certificates, denominator, tie bounds, sample completeness and aggregation."""

from fractions import Fraction
from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads

study = import_module("evidence.30.weights_next.capacity")
HERE = Path(__file__).resolve().parent


def test_capacity_loss_preserves_original_obligation_and_bounds_score_ties():
    minutes = {"A": 50, "B": 50, "C": 60}
    costs = {
        frozenset(done): Fraction(value)
        for done, value in [("AB", 0), ("A", 120), ("B", 200), ("C", 20), ("", 500)]
    }
    result = study.evaluate(minutes, costs, 60)
    assert (result["plan"], result["target"], result["choices"]) == ("AB", 100, 4)
    for split in result["splits"].values():
        assert split["highest"] == ["A", "B"]
        assert split["best_regret_cents"] == "100"
        assert split["mean_regret_cents"] == "140"
        assert split["worst_regret_cents"] == "180"
        assert split["counts"]["tie"] == split["counts"]["equal_minutes_tie"] == 1


def test_price_small_sample_again_and_reconcile_summaries():
    for variable, file, n in [(False, "capacity", 48), (True, "variable", 96)]:
        doc = strict_loads((HERE / (file + ".json")).read_bytes())
        assert doc["variable_minutes"] is variable and doc["synthetic"] and doc["aircraft"] == 50
        assert doc["fleet_cases"] == n and doc["combined"]["windows"] == n * 3
        rows = doc["fleet_results"]
        assert [x["seed"] for x in rows] == list(range(doc["first_seed"], doc["last_seed"] + 1))
        assert len(rows) == n
        minutes, costs = study.priced(doc["first_seed"], variable=variable)
        for window in study.WINDOWS:
            case = study.evaluate(minutes, costs, window)
            assert rows[0]["excess_cents"][str(window)] == {
                label: data["mean_regret_cents"] for label, data in case["splits"].items()
            }
        for label, data in doc["combined"]["splits"].items():
            sums = [x["splits"][label] for x in doc["windows"].values()]
            for field, value in data["counts"].items():
                assert value == sum(row["counts"].get(field, 0) for row in sums)
            cents = [Fraction(s[label]) for row in rows for s in row["excess_cents"].values()]
            best, mean, worst = (
                Fraction(data["mean_" + k + "_regret_cents"]) for k in ("best", "uniform", "worst")
            )
            assert 0 <= best <= mean == sum(cents) / (n * 3) <= worst


def test_weight_variants_are_isolated_and_results_reconcile():
    from focus.policy import load_policy, policy_hashes

    fresh = load_policy(HERE.parents[2], "grading-demo-v1")
    assert study.POLICIES["80/20"] == fresh
    assert len({p.policy_id for p in study.POLICIES.values()}) == 5
    for label, policy in study.POLICIES.items():
        differences = {k for k, v in policy.values.items() if fresh.values[k] != v}
        assert differences == (
            set() if label == "80/20" else {"score.attainment_weight", "score.adherence_weight"}
        )
        assert policy_hashes(policy.content_document) == (policy.semantic_sha, policy.content_sha)
    result = import_module("evidence.30.weights_next.summary").report()
    assert result == strict_loads((HERE / "summary.json").read_bytes())
    assert (result["fleets"], result["windows"]) == (144, 432)
    for data in result["splits"].values():
        assert data["unequal_cost_pairs"] == 120454
        assert (data["equal_effort_tie"], data["equal_effort_reversed"]) == (2305, 834)
        counts = data["vs_current"]
        assert counts["cheaper"] + counts["dearer"] + counts["same"] == 432
        assert counts["cheaper"] + counts["dearer"] <= 432
    assert result["75_vs_70"]["same"] == 416
