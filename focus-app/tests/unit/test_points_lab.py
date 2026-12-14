"""The preview uses the service's exact demonstration results and the offline SP-B3 control."""

import json
from dataclasses import replace
from decimal import Decimal

import pytest

from tools.scoring_lab import points


@pytest.fixture(scope="module")
def rows():
    data = points.examples()
    assert json.loads(json.dumps(data)) == data == points.examples()
    assert data["synthetic"] and not data["approved"]
    assert data["planned"] == data["must"] + data["plan"] == 400 and data["must"] == 100
    assert (data["attainment_percent"], data["adherence_percent"]) == (80, 20)
    assert data["proposal_percent"] == 30 and data["sequence_percent"] == 10
    assert len(data["cases"]) == 9
    return {case["id"]: case for case in data["cases"]}


def test_frozen_handoff_substitution_cases_match_sp_b3_examples(rows):
    # Reference 15 §6.3. These are comparisons on a single team-shift, never pooled averages.
    assert {key: (row["score"], row["shadow"]) for key, row in rows.items()} == {
        "full": ("100.0", "100.0"),
        "missed": ("75.0", "75.0"),
        "swap": ("95.0", "82.5"),
        "ordinary": ("95.0", "95.0"),
        "kit": ("100.0", "100.0"),
        "effort": ("75.0", "75.0"),
        "offsequence": ("75.0", "75.0"),
        "sequence": ("97.5", "97.5"),
        "unknown": (None, None),
    }
    assert rows["swap"]["missed_must"] == 100
    assert rows["ordinary"]["missed_must"] == rows["kit"]["missed_must"] == 0
    kit = rows["kit"]
    assert kit["excused"] == 100 and kit["earned"] == kit["expected"] == 300


def test_actual_clock_time_cannot_create_completion_credit(rows):
    effort = rows["effort"]
    assert effort["extra_worked"] == 100
    assert effort["extra_verified"] == effort["extra_eligible"] == 0
    swapped = rows["swap"]
    assert swapped["extra_verified"] == swapped["extra_eligible"] == 100
    for case in points._CASES:
        altered = points._example(replace(case, extra_worked=250), points.grading())
        assert altered == dict(rows[case.key], extra_worked=250)


def test_sequence_charge_or_lost_credit_never_both_and_unknown_propagates(rows):
    outside = rows["offsequence"]
    assert outside["extra_verified"] == 100 and outside["extra_eligible"] == 0
    assert outside["charge_points"] == "0.0"
    inside = rows["sequence"]
    assert inside["earned"] == 400 and inside["affected"] == 100
    assert inside["charge_points"] == "2.5"
    for key, row in rows.items():
        assert row["expected"] + row["excused"] == 400
        pieces = [row[name] for name in ("attainment_points", "adherence_points", "charge_points")]
        if key == "unknown":
            assert row["status"] == "unknown" and row["affected"] is None
            assert pieces == [None, None, None]
            assert row["earned"] == 400
        else:
            assert row["status"] == "demonstration"
            output, adherence, charge = map(Decimal, pieces)
            assert Decimal(row["score"]) == output + adherence - charge


def test_preview_refuses_to_relabel_an_approved_policy(monkeypatch):
    monkeypatch.setattr(points.score, "policy_status", lambda _: "OFFICIAL")
    with pytest.raises(ValueError, match="EXPECTED_DEMONSTRATION_POLICY"):
        points.examples()


@pytest.mark.parametrize(
    "key,value",
    [
        ("score.right_work_proposal", "ADOPTED"),
        ("score.sp_part_b_adopted", ("SP-B3",)),
    ],
)
def test_preview_rejects_a_changed_proposal_baseline(monkeypatch, key, value):
    current = points.grading()
    changed = replace(current, values={**current.values, key: replace(current.raw(key), value=value)})
    monkeypatch.setattr(points, "grading", lambda: changed)
    with pytest.raises(ValueError, match="EXPECTED_DEMONSTRATION_POLICY"):
        points.examples()
