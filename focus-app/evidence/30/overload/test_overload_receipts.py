"""Verify the capacity evidence while preserving failed timing and unknown cost."""

import json
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, content_sha256
from focus.validation.plan import REQUIRED_CHECKS

ROOT = Path(__file__).parent
REVIEW = json.loads((ROOT / "review.json").read_bytes())


@pytest.mark.parametrize(
    "label,seats,deferred,counts,prior_assignments,work",
    [
        ("reference", 30, (2008, 2087, 2153), (6200, 6200, 6201), 24098, (166, 132)),
        ("overload", 10, (4871, 4874, 4885), (6200, 6200, 6200), 8494, (59, 39)),
    ],
)
def test_three_complete_cuts_with_unpriced_deliveries(
    label, seats, deferred, counts, prior_assignments, work
):
    doc = json.loads((ROOT / (label + ".json")).read_bytes())
    arm = REVIEW["arms"][label]
    assert REVIEW["synthetic"] and doc["synthetic"] and not doc["source"]["dirty"]
    assert doc["database_sha256"] == arm["database_sha256"]
    assert doc["source"]["commit"] == "6708edec065d67702b67e1fef50b21b6aefd5484"
    assert doc["input"]["crew"] == {"PROD-01": seats, "QA": 4}
    assert doc["receipt"]["status"] == "NONREPEATABLE"
    assert doc["receipt"]["invalid_plans"] == 0
    assert doc["receipt"]["decision_digests"] == [p["decision_digest"] for p in doc["plans"]]
    assert arm["execution"] == {"EARNED": work[0], "MISSED": work[1]}
    assert len(arm["cuts"]) == 3 and len(doc["plans"]) == 6
    assert sum(sum(p["commitments"].values()) for p in doc["plans"]) == prior_assignments
    assert sum(arm["unsafe"].values()) == sum(p["commitments"].get("UNSAFE", 0) for p in doc["plans"])
    for i, cut in enumerate(arm["cuts"]):
        pair = doc["plans"][2 * i : 2 * i + 2]
        assert [p["purpose"] for p in pair] == ["EXECUTABLE", "FORECAST"]
        assert pair[0]["snapshot_sha"] == pair[1]["snapshot_sha"]
        assert pair[0]["jobs"]["SCHEDULED"] == pair[1]["jobs"]["CONDITIONAL"]
        assert "SCHEDULED" not in pair[1]["jobs"] and "CONDITIONAL" not in pair[0]["jobs"]
        assert pair[0]["jobs"]["DEFERRED"] == deferred[i]
        for j, p in enumerate(pair):
            prior = doc["plans"][2 * (i - 1) + j] if i else None
            assert p["shift_id"] == cut["id"] and cut["census"] == counts[i] == sum(p["jobs"].values())
            assert sum(p["deferrals"].values()) == p["jobs"]["DEFERRED"]
            assert p["unplaced"] == p["jobs"]["DEFERRED"] + p["jobs"].get("BLOCKED", 0)
            assert p["jobs"].get("BLOCKED", 0) == sum(
                v for k, v in cut["blocked"].items() if k.startswith(p["purpose"] + "/")
            )
            assert p["mode"] == ("REPAIR" if i else "FULL_SOLVE")
            assert p["stop_reason"] == ("REPAIR" if i else "DEADLINE")
            assert p["repeatable"] == int(bool(i))
            assert p["unknown_finishes"] == 50
            assert p["late_cost_cents"] is p["controllable_late_cost_cents"] is None
            assert p["incumbent_id"] == (prior["plan_id"] if prior else None)
            assert (
                sum(p["commitments"].values())
                == p["coverage"]["E_COMMITMENT"]["items"]
                == (prior["assignments"] if prior else 0)
            )
            assert p["valid"] == 1 and p["violations"] == p["required_skips"] == 0
            assert set(p["coverage"]) == set(REQUIRED_CHECKS)
            for item in p["coverage"].values():
                assert item["required"]
                if item["items"]:
                    assert item["status"] == "CHECKED"
                else:
                    assert item["status"] == "VACUOUS" and item["reason"]
            assert p["validation_id"] == "SIM-FINAL-" + content_sha256(
                (
                    "FINAL",
                    p["snapshot_sha"],
                    p["policy_sha"],
                    p["validator_version"],
                    p["decision_digest"],
                    canonical_bytes(p["coverage"]).decode(),
                    (),
                    0,
                    True,
                )
            )


def test_capacity_changes_exclude_demand_or_prices_at_first_cut_only():
    left, right = (json.loads((ROOT / (s + ".json")).read_bytes()) for s in ("reference", "overload"))
    assert left["source"] == right["source"] and left["hash_seed"] == right["hash_seed"] == "42"
    sources = left["input"]["sources"]
    assert len(sources) == 45 and sources.keys() == right["input"]["sources"].keys()
    assert (
        sorted(k for k, v in sources.items() if v != right["input"]["sources"][k])
        == right["changed_sources"]
        == ["attendance_shift", "mechanic_certs", "person_team_map", "shift_roster"]
    )
    a, b = (REVIEW["arms"][s]["cuts"] for s in ("reference", "overload"))
    assert a[:2] == b[:2] and a[2]["jobs_sha"] != b[2]["jobs_sha"]
    assert a[2]["added"] == 1 and b[2]["added"] == 0
