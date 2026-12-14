"""Check the complete scoring replay from reconciled simulation rows, without planning."""

from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads

study = import_module("evidence.30.weights_next.shifts")
HERE = Path(__file__).resolve().parent
DATA = strict_loads((HERE / "shifts.json").read_bytes())
CASES = DATA["simulations"]


def test_archive_binds_all_three_six_shift_runs_and_preserves_controls():
    assert DATA["synthetic"] and tuple(DATA["fields"]) == study.KEYS
    assert DATA["sources"] == {
        name: sha256((HERE.parent / "points_next" / name).read_bytes()).hexdigest()
        for name in ("paired.json", "backfill.json")
    }
    assert set(CASES) == {"baseline", "no_pull", "pull"}
    for key, arm in CASES.items():
        rows = arm["rows"]
        assert len(rows) == 186
        assert sum(r[-1] is None for r in rows.values()) == (97 if key == "baseline" else 95)
        assert study.summarize(rows) == {k: v for k, v in arm.items() if k != "rows"}
        for split, measurement in arm["weights"].items():
            changed = key == "pull" and split != "80/20"
            assert measurement["changed_letters"] == int(changed)
            assert measurement["changed_scores"] == 2 * int(changed)
            assert (
                measurement["pooled"]["production"]
                == {
                    "baseline": "80.7",
                    "no_pull": "58.0",
                    "pull": "58.1",
                }[key]
            )


def test_extra_cases_are_bound_to_their_own_team_shift():
    qa = "DEMO:2026-10-26:S2/QA"
    first, second = "DEMO:2026-10-26:S3/PROD-01", "DEMO:2026-10-27:S1/PROD-01"
    control, pull = CASES["no_pull"], CASES["pull"]
    assert not CASES["baseline"]["extras"]
    assert control["extras"] == {qa: dict.fromkeys(study.POLICIES, "100.0")}
    assert pull["extras"][qa] == control["extras"][qa]
    assert pull["production"] == {
        "must_skip_shifts": 59,
        "other_skip_shifts": 24,
        "extras_with_must_skip": 2,
        "extras_without_must_skip": 0,
    }
    assert set(pull["extras"]) == {qa, first, second}
    assert list(pull["extras"][first].values()) == ["59.3", "59.5", "59.6", "59.8", "60.0"]
    assert list(pull["extras"][second].values()) == ["87.3", "87.7", "88.0", "88.3", "88.7"]
    assert pull["rows"][first][5:8] == ["240", "240", "0"]
    assert pull["rows"][second][5:8] == ["100", "80", "0"]
    assert [control["rows"][k][-1] for k in (first, second)] == ["57.1", "86.7"]
    # A QA surplus affects pooled output even when the team's own shift hit the cap.
    assert [m["pooled"]["QA"] for m in pull["weights"].values()] == [
        "74.9",
        "75.0",
        "75.1",
        "75.2",
        "75.3",
    ]
    for arm in (control, pull):
        assert {k for k, r in arm["rows"].items() if Fraction(r[3])} == set(arm["extras"])
        assert all(r[6:8] == control["rows"][k][6:8] for k, r in arm["rows"].items())
