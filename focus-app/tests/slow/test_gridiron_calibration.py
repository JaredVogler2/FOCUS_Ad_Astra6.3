"""A106. Full deterministic sample, one game resident at a time."""

from pathlib import Path

from focus.gridiron.policy import GridironPolicy
from focus.gridiron.sim import calibrate, calibration_markdown
from focus.policy import load_policy


def test_calibration_report():
    policy = GridironPolicy.from_policy(load_policy(Path(__file__).resolve().parents[2], "gridiron-v1"))
    report = calibrate(policy, 10000, 2601027)
    assert report["games_total"] == 50000
    assert report["passed"], calibration_markdown(report)
    buckets = report["buckets"]
    assert [b["home_adv10"] for b in buckets] == [-151, -51, 0, 51, 151]
    assert all(b["home_adv10"] == -b["away_adv10"] for b in buckets)
    wins = [b["counts"]["wins"] for b in buckets]
    assert 0 < wins[0] < wins[1] < wins[2] < wins[3] < wins[4]
    assert buckets[-1]["counts"]["losses"] > 0
    for bucket in buckets:
        counts = bucket["counts"]
        assert counts["games"] == counts["wins"] + counts["ties"] + counts["losses"] == 10000
        assert counts["dropbacks"] == counts["sacks"] + counts["attempts"]
        assert bucket["guard_hits"] == 0
        assert 14 <= counts["points"] / 20000 <= 26
        assert 140 <= counts["plays"] / 10000 <= 220
        assert 55 * counts["attempts"] <= 100 * counts["completions"] <= 68 * counts["attempts"]
        assert 3 * counts["dropbacks"] <= 100 * counts["sacks"] <= 8 * counts["dropbacks"]
        assert (
            70 * counts["field_goals"] <= 100 * counts["field_goals_made"] <= 90 * counts["field_goals"]
        )
        assert 10000 <= counts["turnovers"] <= 30000
        assert counts["ties"] <= 500
        assert counts.get("higher_seed", 0) <= 200
        assert counts.get("overtime_rounds", 0) <= 3 * counts["ties"]
    totals = report["pooled"]["counts"]
    print(calibration_markdown(report))
    assert totals["two_point_attempts"] and totals["overtime_rounds"]
