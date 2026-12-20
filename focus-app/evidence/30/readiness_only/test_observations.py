"""Check the whole measured pair order, candidate economics and pressure on the ready queue."""

from hashlib import sha256
from pathlib import Path
from statistics import median

from focus.codec import content_sha256, strict_loads

ROOT = Path(__file__).parent


def read(path):
    return strict_loads((ROOT / path).read_bytes())


def test_distinct_measurement_processes_exercise_only_the_initial_counts():
    control, reuse = (read(arm + "-ae327df.json") for arm in ("reference", "reuse"))
    expected = read("control.json")
    for key in ("config", "inventory", "policies", "cutoff", "snapshot_sha"):
        assert expected[key] == control[key] == reuse[key]
    assert control["commit"] == reuse["commit"] and control["commit"].startswith("ae327df")
    assert not control["dirty"] and not reuse["dirty"]
    for record in (control, reuse):
        assert record["script_sha"] == sha256((ROOT / "candidate.py").read_bytes()).hexdigest()
    for name, before in control["purposes"].items():
        after = reuse["purposes"][name]
        assert before["visits"]["_incoming"] - after["visits"]["_incoming"] == 1699
        assert before["visits"]["_outgoing"] == after["visits"]["_outgoing"] == 3386
        assert before["reuse"] is None
        assert after["reuse"]["builds"] == after["reuse"]["reuses"] == 1
        assert after["counts"]["remember"] == after["counts"]["restore"] == 1
        assert min(after["cpu_ns"].values()) > 0
        assert [v["pop_sha"] for v in before["passes"]] == [v["pop_sha"] for v in after["passes"]]
        volatile = {
            "candidate_id",
            "validation_id",
            "assembly_ms",
            "context_ms",
            "elapsed_ms",
            "elapsed_ns",
            "first_pass_ms",
            "final_validation_ms",
            "stages",
        }
        a, b = before["plan"], after["plan"]
        assert set(a) == set(b)
        assert all(a[k] == b[k] for k in set(a) - volatile)
        assert [dict(s, ms=0) for s in a["stages"]] == [dict(s, ms=0) for s in b["stages"]]
        assert a["decision_digest"] == expected["purposes"][name]["plan"]["decision_digest"]


def _check_stats(rows, key, measured):
    controls = [key(r) for r in rows[:3]]
    by_arm = [[key(r) for r in rows[3:] if r["requested_reuse"] is flag] for flag in (False, True)]
    assert len(by_arm[0]) == len(by_arm[1]) == 5
    a, b = map(median, by_arm)
    spread = max(controls) - min(controls)
    wins = sum(new < old for old, new in zip(*by_arm, strict=True))
    assert measured == {
        "control_median_ns": a,
        "reuse_median_ns": b,
        "control_range_ns": spread,
        "pairs_won": wins,
        "faster_beyond_noise": (a - b > spread and wins >= 3),
    }


def verify_groups(file, directory):
    report = read(file)
    assert report["complete"] and report["pairs"] == 5
    assert report["recommendation"] == "RETAIN_INCUMBENT"
    assert report["commit"].startswith("ae327df") and not report["dirty"]
    assert report["request"]["trial"] == "readiness"
    initial = read(directory + "/study.json")
    assert not initial["complete"] and not initial["samples"]
    assert all(report[k] == v for k, v in initial.items() if k not in {"complete", "samples"})
    previous = content_sha256(initial)
    entries = []
    for i in range(6):
        batch = read(directory + f"/group-{i}.json")
        previous = content_sha256((previous, i, batch["rows"]))
        assert previous == batch["digest"]
        for sample in batch["rows"]:
            values = sample.pop("result")
            assert sample["pair"] == i
            assert values.pop("evidence") == report["evidence"]
            assert sample["requested_reuse"] is (values["reuse"] is not None)
            if sample["requested_reuse"]:
                assert values["reuse"]["builds"] == 2 and values["reuse"]["reuses"] >= 2
                assert values["reuse"]["over_budget"] == values["reuse"]["non_fixture"] == 0
            entries.append(sample | values)
    assert entries == report["samples"]
    assert [r["requested_reuse"] for r in entries] == [False] * 3 + [False, True, True, False] * 2 + [
        False,
        True,
    ]
    assert [r["hash_seed"] for r in entries] == [
        1,
        2136,
        17,
        2136,
        2136,
        17,
        17,
        1,
        1,
        2136,
        2136,
        17,
        17,
    ]
    _check_stats(entries, lambda s: s["worker_ns"], report["worker_statistics"])
    for purpose in ("EXECUTABLE", "FORECAST"):
        _check_stats(entries, lambda s, p=purpose: s["elapsed_ns"][p], report["statistics"][purpose])
    return report


def test_zero_move_pairs_do_not_justify_promotion():
    report = verify_groups("zero-ae327df.json", "zero-records")
    assert report["evidence"]["max_moves"] == report["evidence"]["max_repairs"] == 0
    probe = read("reference-ae327df.json")
    for name, summary in report["evidence"]["purposes"].items():
        plan = probe["purposes"][name]["plan"]
        assert all(summary[k] == plan[k] for k in summary if k != "deliveries_sha")
        assert summary["deliveries_sha"] == content_sha256(plan["deliveries"])
        assert not report["statistics"][name]["faster_beyond_noise"]


def test_configured_pairs_have_fixed_work_and_identical_validated_decisions():
    report = verify_groups("full-ae327df.json", "full-records")
    evidence = report["evidence"]
    assert (evidence["max_moves"], evidence["max_repairs"]) == (400, 20)
    assert evidence["fleet_counts"]["all_jobs"] == evidence["fleet_counts"]["open_jobs"] == 700
    assert evidence["fleet_counts"]["aircraft"] == 50
    assert set(evidence["purposes"]) == {"EXECUTABLE", "FORECAST"}
    for name, accepted, wins in (("EXECUTABLE", 15, 1), ("FORECAST", 20, 4)):
        summary = evidence["purposes"][name]
        assert summary["valid"] and summary["inventory_complete"] and summary["coverage_nonzero"]
        assert (
            summary["violations"] == summary["required_skips"] == summary["validator_rejections"] == 0
        )
        assert summary["checks"]["E_INVENTORY"] == 700 and summary["checks"]["E_ECONOMICS"] == 50
        assert summary["checks"]["E_COMMITMENT"] == 0  # No prior plan on this cold fixture.
        assert summary["stop_reason"] == "MOVE_LIMIT" and summary["budget_seconds"] == 3600
        assert summary["moves"] == 400 and summary["accepted_moves"] == accepted
        assert summary["validated"] == 402
        assert report["statistics"][name]["pairs_won"] == wins
        assert not report["statistics"][name]["faster_beyond_noise"]
    assert not report["worker_statistics"]["faster_beyond_noise"]
