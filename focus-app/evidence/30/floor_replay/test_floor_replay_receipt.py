"""The 14-day replay is deliberately ineligible for performance comparisons."""

import json
from collections import Counter
from fractions import Fraction
from pathlib import Path


def test_all_shifts_purposes_and_deliveries_are_visible():
    pair = json.loads(Path(__file__).with_name("results.json").read_text())
    assert pair["synthetic"] and pair["hash_seeds"] == [1, 2136]
    assert len(pair["database_sha256"]) == 2 and len(set(pair["database_sha256"])) == 1
    assert len(pair["tables"]) == 68 and sum(t["rows"] for t in pair["tables"].values()) == 207625
    assert pair["verifier"]["commit"].startswith("1580252") and not pair["verifier"]["dirty"]
    calibration, receipt = pair["calibration"], pair["receipt"]
    assert calibration["commit"].startswith("6d7d71b") and not calibration["dirty"]
    assert calibration["grading_policy_sha"] == receipt["policy_sha"]
    assert receipt["profile"]["max_moves"] == receipt["profile"]["max_repairs"] == 0
    assert receipt["repeatable"] and receipt["invalid_plans"] == 0
    assert len(receipt["decision_digests"]) == pair["tables"]["plan_validation"]["rows"] == 84
    assert receipt["shifts"] == len(pair["shifts"]) == 42
    assert calibration["status"] == {"demonstration": 389, "neutral": 913}
    assert calibration["stale_plans"]["late"] == 0
    assert pair["events"]["distinct_jobs"] == 974
    assert sum(pair["events"]["outcomes"].values()) == pair["tables"]["exec_work"]["rows"] == 1645
    assert sum(pair["events"]["approved"].values()) == pair["tables"]["perf_claim"]["rows"] == 230
    assert pair["events"]["offplan"] == 0
    source_jobs = 0
    commitments = Counter()
    for i, (s, obs) in enumerate(zip(pair["shifts"], receipt["release_window"], strict=True)):
        assert s["shift"] == obs["shift_id"]
        source_jobs += sum(obs[k] for k in ("released_baseline", "released_rework", "new_floor_rework"))
        assert source_jobs == obs["source_jobs"]
        for purpose in ("EXECUTABLE", "FORECAST"):
            plan = s[purpose]
            assert plan["mode"] == ("FULL_SOLVE" if i % 3 == 0 else "REPAIR")
            assert sum(plan["dispositions"].values()) == obs["census_jobs"]
            assert (
                obs["census_jobs"] - plan["dispositions"].get("VERIFIED_COMPLETE", 0)
                == obs["source_open"]
            )
            assert plan["priced"] + plan["unknown"] == obs["active_aircraft"]
            assert plan["unknown"] > 0 and plan["fleet_penalty_cents"] is None
            assert (Fraction(plan["priced_penalty_cents"]) > 0) == (plan["late"] > 0)
            commitments.update(plan["commitments"])
        assert "CONDITIONAL" not in s["EXECUTABLE"]["dispositions"]
        assert "SCHEDULED" not in s["FORECAST"]["dispositions"]
    assert commitments.total() == pair["tables"]["plan_commitment"]["rows"] == 48459
    assert commitments == {
        "KEPT": 3687,
        "CREW_CHANGED": 23,
        "MOVED": 3,
        "MERGED": 710,
        "COMPLETED": 1222,
        "UNSAFE": 2646,
        "OUT_OF_HORIZON": 40168,
    }
    assert source_jobs == 974
