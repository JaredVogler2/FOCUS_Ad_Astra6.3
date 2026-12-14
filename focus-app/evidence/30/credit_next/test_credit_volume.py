"""Reproduce a small fleet and independently check archived old/new comparisons."""

from collections import Counter
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads
from tools.scoring_lab.facts import grading

m = import_module("evidence.30.credit_next.replay")
ROOT = Path(__file__).parent


def test_repeated_job_numbers_and_source_revisions():
    policy = grading()
    plan, facts = m.fixture(3000, policy)
    registry = m.lifecycle.GoalRegistry((plan,), policy)
    credits = m.lifecycle.credit_completions(registry, reversed(facts.events), as_of=m.CLOSED)
    goals, relief = m.evaluation._shift_inputs(registry, facts, m.CLOSED, credits)
    seen = set()
    for goal in plan.goals:
        rows, *_ = goals[goal.id]
        for unit, fact in zip(goal.units, rows, strict=True):
            key = unit.job
            i = int(key.native_id.split("-")[1]) * 50 + key.line - 1201
            assert i not in seen
            seen.add(i)
            assert fact.unit_id == unit.id
            if i % 11 == 0:
                assert fact.status == "MISSED" and fact.approved and unit.id in relief
                assert fact.reasons == ()
            elif not i % 17 or not i % 101:
                assert fact.status == "MISSED" and not fact.approved
                assert fact.reasons == ("NO_REASON_ON_RECORD",)
            else:
                assert fact.status == "EARNED" and not fact.approved
                assert fact.event_id == m.digest_id("EVT", (f"work-{i}", "1"))
    assert seen == set(range(3000))
    sample = m.run(3000)
    assert sample["facts_sha"] == m.content_sha256(goals)
    assert sample["counts"] == {"earned": 2541, "missed": 186, "relieved": 273}


def test_recorded_pairs_and_score():
    pairs = strict_loads((ROOT / "pairs.json").read_bytes())
    assert len(pairs) == 3
    all_runs = [r for pair in pairs for r in (pair["baseline"], pair["revised"])]
    assert len({r["facts_sha"] for r in all_runs}) == len({r["score_sha"] for r in all_runs}) == 1
    assert (
        len(bytes.fromhex(all_runs[0]["facts_sha"]))
        == len(bytes.fromhex(all_runs[0]["score_sha"]))
        == 32
    )
    expected = Counter()
    event_count = 0
    for i in range(375000):
        if not i % 11:
            expected["relieved"] += 1
        elif not i % 17 or not i % 101:
            event_count += 2
            expected["missed"] += 1
        else:
            event_count += 1
            expected["earned"] += 1
    assert event_count == 364138
    for row in all_runs:
        assert row["units"] == row["lines"] * 7500 == 375000 and row["teams"] == 30
        assert row["synthetic"] and row["policy"] == grading().policy_id
        assert row["counts"] == expected and row["events"] == event_count
        assert row["score"] == "93.2"
        assert row["elapsed_ns"] == sum(row[k] for k in ("credit_ns", "review_ns", "score_ns"))
        assert min(row[k] for k in ("fixture_ns", "credit_ns", "review_ns", "score_ns", "peak_kib")) > 0
        assert row["files"]["replay.py"] == sha256((ROOT / "replay.py").read_bytes()).hexdigest()
    for pair in pairs:
        old, new = pair["baseline"]["files"], pair["revised"]["files"]
        assert old["score.py"] == new["score.py"]
        assert {name for name in old if old[name] != new[name]} == {
            "disruption.py",
            "diagnostics.py",
            "lifecycle.py",
            "evaluation.py",
        }
        assert old == pairs[0]["baseline"]["files"] and new == pairs[0]["revised"]["files"]
