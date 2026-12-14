"""Check slack measurements against frozen times and the observed wait totals."""

import json
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from focus.timebase import from_minute

slack = import_module("evidence.30.points_next.slack")
HERE = Path(__file__).parent
ARCHIVE = json.loads((HERE / "slack.json").read_bytes())


def test_slack_boundaries_and_unknowns():
    assert [slack.band(v) for v in (0, 1, 60, 61, 419, 420, None)] == [
        "zero",
        "1_60",
        "1_60",
        "61_419",
        "61_419",
        "420_plus",
        "no_planned_handoff",
    ]
    row = {"shift": "one", "finish": 100, "unknown": False}
    links = [("late", 1540, 1440, "two"), ("first", 150, 0, "one"), ("tight", 170, 65, "one")]
    assert slack.handoff(dict(row, successors=links)) == ("1_60", 105, {"first", "tight"})
    assert slack.handoff(dict(row, successors=links[:1])) == ("no_planned_handoff", None, set())
    assert slack.handoff(dict(row, successors=links, unknown=True)) == ("unknown_graph", None, set())
    with pytest.raises(ValueError, match="INVALID_FS_SLACK"):
        slack.handoff(dict(row, successors=[("bad", 100, 1, "one")]))


def test_cross_team_finish_start_links_use_last_and_first_segments_with_release_lag():
    def edge(succ, lag, typ="FS"):
        return NS(succ=succ, type=typ, lag_minutes=lag)

    def assignment(phase, segment, start, team):
        return NS(
            id=phase + str(segment),
            phase=NS(id=phase, job=NS(line=12)),
            segment=segment,
            start=from_minute(start),
            end=from_minute(start + 10),
            pool=NS(team=team),
            shift_id="one",
        )

    plan = NS(
        assignments=[
            assignment("a", 1, 0, "T"),
            assignment("a", 2, 20, "T"),
            assignment("s", 1, 30, "T"),
            assignment("b", 2, 90, "Q"),
            assignment("b", 1, 45, "Q"),
            assignment("c", 1, 30, "Q"),
        ],
        history=NS(
            goals=[
                NS(
                    team="T",
                    shift_id="one",
                    units=[NS(id=str(i), phase=NS(id="a"), segment=i) for i in (1, 2)],
                )
            ]
        ),
        ctx=NS(
            phases={p: NS(kind="RELEASE" if p == "r" else "WORK", status="OPEN") for p in "asrbc"},
            succs={"a": [edge("s", 0), edge("r", 5), edge("c", 0, "SS")], "r": [edge("b", 10)]},
        ),
    )
    (row,) = slack.capture(plan, "one")
    assert row["unit"] == "2" and row["assignment"] == "a2" and row["finish"] == 30
    assert slack.handoff(row) == ("zero", 30, {"b"})


@pytest.mark.parametrize(
    "arm,units,phases,zero,first_hour,total,external,approved",
    [
        ("baseline", 497, 452, 2379, 2734, 2914, 96, 1481),
        ("pull_stress", 517, 474, 3123, 3581, 4022, 23, 2190),
    ],
)
def test_counts_are_per_phase_and_match_same_shift_records(
    arm, units, phases, zero, first_hour, total, external, approved
):
    sample = ARCHIVE[arm]
    assert ARCHIVE["synthetic"] and ARCHIVE["horizon_minutes"] == 1440
    assert sample["units"] == units
    groups = sample["groups"]
    assert sample["final_phases"] == phases == sum(row["phases"] for row in groups.values())
    assert sum(row["same_shift_link"] for row in groups.values()) == 244
    assert groups["zero"]["team_wait_minutes"] == zero
    assert groups["1_60"]["team_wait_minutes"] + zero == first_hour
    assert groups["61_419"]["team_wait_minutes"] + first_hour == total
    assert sample["cross_team_wait_minutes"] == {"TEAM": total, "EXTERNAL": external}
    outcomes = sample["same_shift_outcomes"]
    assert sum(row["phases"] for row in outcomes.values()) == 244
    assert sum(row["team_wait_minutes"] for row in outcomes.values()) == total
    assert sum(row["external_wait_minutes"] for row in groups.values()) == external
    assert outcomes["approved_miss"]["team_wait_minutes"] == approved
    assert outcomes["approved_miss"]["chosen_skip"] == 0
    assert outcomes["unexcused_miss"]["chosen_skip"] < outcomes["unexcused_miss"]["phases"]
    if arm == "baseline":
        assert outcomes["earned_late"]["perfect_with_team_wait"] == 9
        assert outcomes["earned_late"]["team_wait_minutes"] == 393
        assert groups["zero"]["high_score_miss"] == groups["1_60"]["high_score_miss"] == 1
