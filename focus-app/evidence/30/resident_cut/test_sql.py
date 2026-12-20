"""Replay the six recorded SQL displays. Retain every deadline and decision."""

from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, strict_loads

audit = import_module("evidence.30.resident_cut.audit")
ROOT = Path(__file__).parent


def test_replay_six_receipts_in_study_order():
    rows = audit.study(ROOT / "sql")
    assert canonical_bytes(rows) + b"\n" == (ROOT / "summary.json").read_bytes()
    assert len({r["actions_sha"] for r in rows}) == len({r["goal_sha"] for r in rows}) == 6
    assert len({r["decisions"]["EXECUTABLE"]["decision_digest"] for r in rows}) == 1
    assert len({r["decision_sha"] for r in rows}) == 2
    assert len({r["decisions"]["FORECAST"]["decision_digest"] for r in rows[:4]}) == 1
    assert rows[4]["decision_sha"] == rows[5]["decision_sha"] != rows[3]["decision_sha"]
    for row in rows:
        assert 0 < row["lead_navigation_us"] < row["lead_us"] <= 900_000_000
        assert 0 < row["manager_navigation_us"] < row["manager_us"] <= 900_000_000
        assert row["lead_us"] < row["manager_us"]
        assert row["window"]


@pytest.mark.parametrize(
    ("path", "bad"),
    [
        ("sample.validation.EXECUTABLE.readback.required_skips", 1),
        ("sample.validation.EXECUTABLE.candidate.violations", 1),
        ("sample.validation.FORECAST.serialized.checks.E_ARTIFACT", 0),
        ("sample.validation.FORECAST.detached.vacuous.E_COMMITMENT", ""),
        ("sample.executable_board.counts.unchecked", 1),
        ("sample.executable_board.navigation.rows", 35),
        ("sample.receipts.sign_accept_forecast.current", False),
        ("sample.display.navigation.rows", 49),
        ("sample.display.observed_utc", "2026-10-26T10:20:00Z"),
        ("observations.schedule_forecast.calls.journal_reads", 0),
        ("observations.acquire_admit.producer.target.hits", 101),
        ("sample.window.pipeline_overhead_seconds", 0),
        ("config.max_moves", 399),
    ],
)
def test_reject_incomplete_or_changed_evidence(tmp_path, path, bad):
    doc = strict_loads((ROOT / "sql/3-templates.json").read_bytes())
    parent = doc
    *keys, name = path.split(".")
    for key in keys:
        parent = parent[key]
    assert parent[name] != bad
    parent[name] = bad
    copy = tmp_path / "altered.json"
    copy.write_bytes(canonical_bytes(doc))
    with pytest.raises(ValueError):
        audit.review(copy, "templates")
