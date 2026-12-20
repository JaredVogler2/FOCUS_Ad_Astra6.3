"""Offline timing evidence must fail closed on changed decisions and aborted runs."""

import pytest

from focus.codec import canonical_bytes
from focus.data.scale_fixture import SEED
from focus.engine.benchmark import _schedule
from focus.simulation.benchmark_receipts import PURPOSES
from tests.unit.test_engine_context import snapshot
from tools import compare_decodes as driver

__all__ = ["snapshot"]


def _sample(request, seed, limit):
    trial = request["reuse"]
    return {
        "evidence": {"decision_digest": "one", "snapshot_sha": "cut"},
        "elapsed_ns": dict.fromkeys(PURPOSES, 75 if trial else 100),
        "reuse": {"reuses": 2} if trial else None,
    }


def test_replay_order_different_hash_seeds_and_even_pair_medians(monkeypatch):
    monkeypatch.setattr(driver, "provenance", dict)
    monkeypatch.setattr(driver, "_isolated", _sample)
    report = driver.compare({}, 6, 120)
    assert canonical_bytes(report) and report["complete"]
    assert report["recommendation"] == "RETAIN_INCUMBENT"
    samples = report["samples"]
    assert [s["hash_seed"] for s in samples[:3]] == [1, 2136, 17]
    assert [s["requested_reuse"] for s in samples[3:]] == [False, True, True, False] * 3
    for stats in report["statistics"].values():
        assert stats["faster_beyond_noise"] and stats["pairs_won"] == 6


@pytest.mark.parametrize("error", ["BENCHMARK_TIMEOUT", "REPLAY_MISMATCH", "TRIAL_ARM_MISMATCH"])
def test_failed_pair_preserves_attempt_and_withholds_statistics(monkeypatch, error):
    def broken(request, seed, limit):
        sample = _sample(request, seed, limit)
        if request["reuse"]:
            if error == "BENCHMARK_TIMEOUT":
                raise ValueError(error)
            if error == "REPLAY_MISMATCH":
                sample["evidence"]["decision_digest"] = "different"
            else:
                sample["reuse"] = None
        return sample

    monkeypatch.setattr(driver, "provenance", dict)
    monkeypatch.setattr(driver, "_isolated", broken)
    report = driver.compare({}, 5, 120)
    assert len(report["samples"]) == 5 and report["samples"][-1]["failure"] == error
    assert not report["complete"] and "statistics" not in report


def test_noise_and_pair_majority_both_required():
    def stats(control, trial):
        samples = [{"elapsed_ns": {"p": ns}, "pair": 0, "reuse": None} for ns in (100, 102, 98)]
        for pair, (a, b) in enumerate(zip(control, trial, strict=True), 1):
            samples += [
                {"elapsed_ns": {"p": a}, "pair": pair, "reuse": None},
                {"elapsed_ns": {"p": b}, "pair": pair, "reuse": {}},
            ]
        return driver._stats(samples, "p")["faster_beyond_noise"]

    assert not stats([100] * 5, [96] * 5)
    assert not stats([70, 70, 100, 100, 100], [75, 75, 80, 80, 110])
    assert stats([100] * 5, [95, 95, 95, 100, 101])


def test_trace_is_recomputed_from_candidate(snapshot, monkeypatch):
    from focus.engine import projections

    def run():
        return _schedule(
            snapshot, "FORECAST", False, 0, SEED, template=False, max_repairs=0, audit_trace=True
        )

    plan = run()
    assert plan["elapsed_ns"] // 1_000_000 == plan["elapsed_ms"]
    assert plan["valid"] and len(plan["trace_sha"]) == 64
    monkeypatch.setattr(projections, "decision_digest", lambda _: "incorrect")
    with pytest.raises(ValueError, match="BENCHMARK_DECISION_MISMATCH"):
        run()


def test_trace_binds_rejected_paths_but_ignores_candidate_ids(snapshot, monkeypatch):
    from focus.engine.max.optimizer import orchestrator

    solve = orchestrator.solve
    rejection = {"path": "boost", "violations": 1, "required_skips": 0, "candidate_id": "one"}

    def rejected(*args, **kwargs):
        result = solve(*args, **kwargs)
        result[0].validator_rejections.append(rejection.copy())
        return result

    def trace():
        return _schedule(
            snapshot, "FORECAST", False, 0, SEED, template=False, max_repairs=0, audit_trace=True
        )["trace_sha"]

    monkeypatch.setattr(orchestrator, "solve", rejected)
    original = trace()
    rejection["candidate_id"] = "two"
    assert trace() == original
    rejection["path"] = "delay_repair"
    assert trace() != original


def _pin(monkeypatch, calls):
    monkeypatch.setattr(driver, "provenance", lambda: {"dirty": False, "commit": "a" * 40})

    def measured(request, seed, limit):
        calls.append((seed, request["reuse"]))
        return _sample(request, seed, limit)

    monkeypatch.setattr(driver, "_isolated", measured)
    return measured


def test_restarts_keep_whole_pairs_and_recheck_the_immutable_originals(tmp_path, monkeypatch):
    calls = []
    _pin(monkeypatch, calls)
    expected = driver.compare({"trial": "readiness"}, 5, 120, records=tmp_path)
    assert len(calls) == 13 and expected["complete"]
    assert len(list(tmp_path.glob("group-*.json"))) == 6
    assert "worker_statistics" in expected
    replay = driver.compare({"trial": "readiness"}, 5, 120, records=tmp_path)
    assert len(calls) == 13
    assert replay == expected
    for changed in ({"trial": "combined"}, {"trial": "readiness", "max_moves": 0}):
        with pytest.raises(ValueError, match="CHANGED_EXPERIMENT"):
            driver.compare(changed, 5, 120, records=tmp_path)
    altered = tmp_path / "group-3.json"
    altered.write_bytes(altered.read_bytes().replace(b'"one"', b'"two"'))
    with pytest.raises(ValueError, match="CHANGED_GROUP"):
        driver.compare({"trial": "readiness"}, 5, 120, records=tmp_path)


def test_restart_does_not_pair_a_new_worker_with_an_interrupted_attempt(tmp_path, monkeypatch):
    calls = []
    normal = _pin(monkeypatch, calls)

    def interrupted(*args):
        if len(calls) == 6:
            raise ValueError("BENCHMARK_TIMEOUT")
        return normal(*args)

    monkeypatch.setattr(driver, "_isolated", interrupted)
    result = driver.compare({}, 5, 120, records=tmp_path)
    assert not result["complete"] and len(calls) == 6
    assert result["samples"][-1]["failure"] == "BENCHMARK_TIMEOUT"
    assert not (tmp_path / "group-2.json").exists()
    monkeypatch.setattr(driver, "_isolated", normal)
    assert driver.compare({}, 5, 120, records=tmp_path)["complete"]
    assert len(calls) == 14 and calls[5] == calls[6]


def test_no_records_from_dirty_or_unknown_study(tmp_path, monkeypatch):
    monkeypatch.setattr(driver, "provenance", lambda: {"dirty": True, "commit": "b" * 40})
    with pytest.raises(ValueError, match="CLEAN_REFERENCE_REQUIRED"):
        driver.compare({}, 5, 120, records=tmp_path)
    with pytest.raises(ValueError, match="UNKNOWN_DECODE_TRIAL"):
        driver._scope({"reuse": True, "trial": "unavailable"})
    with driver._scope({"reuse": True, "trial": "readiness"}) as trial:
        assert trial.receipt()["limit"] == 64 << 20
    with driver._scope({"reuse": True, "trial": "combined"}) as trial:
        assert "limit" not in trial.receipt()
