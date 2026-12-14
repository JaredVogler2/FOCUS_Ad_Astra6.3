"""Check the saved same-cut comparison and exercise its rejection conditions."""

import json
from collections import Counter, namedtuple
from datetime import timedelta
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus.simulation.release_window import _day
from focus.validation.plan import REQUIRED_CHECKS

Duty = namedtuple("Duty", "kind start end")
trial = import_module("evidence.30.tail_next.compare")
SOURCE = trial.REFERENCE.read_bytes()
BASE = json.loads(SOURCE)
RAW = Path(__file__).with_name("comparison.json").read_bytes()
RESULT = json.loads(RAW)
CUTS = RESULT["cuts"]


def test_reference_and_validation():
    assert sha256(RAW).hexdigest() == "ba5b2c267e52a6e4c70017b51b7be2f7533c722e77a8561bcc11b08d465806fc"
    assert RESULT["synthetic"] and RESULT["status"] == "UNPUBLISHED_RESEARCH_ONLY"
    assert RESULT["run_id"] == BASE["run_id"]
    assert RESULT["reference_sha256"] == sha256(SOURCE).hexdigest()
    assert (
        RESULT["reference_sha256"] == "3857b6cfc80cd27a2c8b2ffa26e5cd127bf6fe397feab9170a6bfc529ad20849"
    )
    assert len(CUTS) == len({cut["plan_id"] for cut in CUTS}) == 6
    assert len({cut["snapshot_sha"] for cut in CUTS}) == 6
    assert sum("pinned" in c for c in CUTS) == 4
    for cut, row in zip(BASE["shifts"], CUTS, strict=True):
        assert row["shift_id"] == cut["shift_id"]
        forecast = cut["plans"]["FORECAST"]
        for key in ("decision_digest", "mode"):
            assert row["original"][key] == forecast[key]
        assert row["original_priced"] == forecast["known_finish"]
        assert row["assignments"] == forecast["assignments"]
        assert row["known_releases"] == forecast["dispositions"]["CONDITIONAL"] + forecast[
            "dispositions"
        ].get("VERIFIED_COMPLETE", 0)
        n = forecast["dispositions"].get("DEFERRED", 0)
        keys = ("original", "ordinary", "pinned") if n else ("original",)
        for key in keys:
            receipt = row[key]
            assert receipt["kind"] == "FINAL"
            assert set(receipt["coverage"]) == set(REQUIRED_CHECKS)
            assert set(receipt["coverage"].values()) <= {"CHECKED", "VACUOUS"}
            assert receipt["violations"] == receipt["required_skips"] == 0
            if key != "original":
                assert set(receipt["coverage"].values()) == {"CHECKED"}
                assert receipt["mode"] == "REPAIR" and receipt["incumbent_id"] == row["plan_id"]
        if n:
            assert row["added_jobs"] == n
            assert row["added_assignments"]["WORK"] > 0
            assert row["added_duties"]["WORK"] >= row["added_assignments"]["WORK"]
            assert sum(row["commitments"].values()) == row["assignments"]
            assert set(row["commitments"]) <= {"KEPT", "MERGED", "OUT_OF_HORIZON"}
            assert row["pinned"]["assignments_lost"] == row["pinned"]["releases_changed"] == 0
            assert row["pinned"]["duties_lost"] == {}
        else:
            assert not {"ordinary", "pinned", "added_jobs"} & row.keys()


def test_retention_and_unknowns():
    rates = trial._prices(trial.SEED, trial.LINES)
    assert [r["priced"] for r in CUTS] == [50, 49, 50, 49, 49, 49]
    assert sum(r.get("added_jobs", 0) for r in CUTS) == 671
    for cut, row in zip(BASE["shifts"], CUTS, strict=True):
        costs = []
        for line, prior, finish in zip(
            trial.LINES, cut["finish_minutes_utc"], row["finish_minutes_utc"], strict=True
        ):
            assert prior is None or prior == finish
            if finish is not None:
                due = trial._midnight(_day(3 + 34 * (line - 1201) // 49) + timedelta(days=3))
                costs.append(rates[line][-1] * max(0, finish - due) / 1440)
        assert len(costs) == row["priced"]
        assert Fraction(row["known_subtotal_cents"]) == sum(costs)
        if cut["forecast_unplaced"].get("PART_RELEASE_UNKNOWN"):
            assert len(costs) < 50 and row["fleet_cents"] is None
        else:
            assert len(costs) == 50 and Fraction(row["fleet_cents"]) == sum(costs)


def test_consistent_coverage_and_qa():
    dates = zip(*(r["finish_minutes_utc"] for r in CUTS), strict=True)
    assert {line for line, finishes in zip(trial.LINES, dates, strict=True) if None in finishes} == {
        1205,
        1247,
    }
    assert sum((Counter(r.get("added_assignments", {})) for r in CUTS), Counter()) == {
        "WORK": 792,
        "FINAL_QA": 119,
        "IP_QA": 111,
    }
    assert sum((Counter(r.get("added_duties", {})) for r in CUTS), Counter()) == {
        "WORK": 1203,
        "TRAVEL": 451,
    }


def test_normal_repair_is_insufficient():
    assert [r.get("ordinary", {}).get("assignments_lost", 0) for r in CUTS] == [0, 0, 0, 2, 0, 0]
    losses = [Counter(r.get("ordinary", {}).get("duties_lost", {})) for r in CUTS]
    assert losses == [{}, {}, {}, {"WORK": 2, "TRAVEL": 3}, {"TRAVEL": 1}, {}]


@pytest.mark.parametrize(
    "edit",
    [
        {"assignments": ("A",)},
        {"duties": ()},
        {"dispositions": ({"job": "J", "release_minute": 51},)},
    ],
)
def test_reject_change_even_if_one_copy_survives(edit):
    before = {
        "assignments": ("A", "A"),
        "duties": (Duty("TRAVEL", 10, 15),),
        "dispositions": ({"job": "J", "release_minute": 50},),
    }
    with pytest.raises(ValueError, match="PRIOR_WORK_CHANGED"):
        trial.verify_extension(SimpleNamespace(**before), SimpleNamespace(**(before | edit)), set())


def test_reject_unrelated_deferrals():
    def held(reason):
        return SimpleNamespace(
            dispositions=(
                {
                    "job": "J",
                    "disposition": "DEFERRED",
                    "release_minute": None,
                    "deferred": (("P", reason),),
                },
            ),
            commitment_results=(SimpleNamespace(outcome="UNSAFE", phase="P", reason=trial.ROOT),),
        )

    assert trial.deferred_jobs(held(trial.ROOT)) == {"J"}
    with pytest.raises(AssertionError):
        trial.deferred_jobs(held("PART_RELEASE_UNKNOWN"))
