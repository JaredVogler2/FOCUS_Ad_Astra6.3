"""Verify the failed full-volume CS722 trial independently of the small successes."""

from hashlib import sha256
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.simulation import snapshot_timing
from focus.simulation.benchmark_receipts import frame_counts_valid, validate_receipt
from focus.simulation.release_window import expected
from focus.simulation.scheduler_benchmark import ACQUISITION_STAGES


def test_interrupted_full_sql_projection_is_not_a_publishable_cut():
    raw = (Path(__file__).parent / "cs722-full/native.failure.json").read_bytes()
    assert sha256(raw).hexdigest() == "ef3e1c2e100817a4edff6f876e595d8d913ca5cf6a9233aa334e8ef458c05e2e"
    d = strict_loads(raw)
    p = d["progress"]
    assert d["kind"] == "benchmark_failure" and not d["dirty"] and d["synthetic"]
    assert d["suite"] == "pipeline" and d["workload"] == "dated-722"
    assert d["aircraft"] == 50 and d["runtime_limit_seconds"] == 900
    assert d["stage"] == p["stage"] == "acquire_admit" and p["sample"] == 0
    assert d["reason"] == "SQL_UNAVAILABLE" and p["sample_failure"] == "BENCHMARK_TIMEOUT"
    assert d["elapsed_ms"] >= p["setup_ms"] + p["elapsed_ms"] >= p["setup_ms"] + 900_000
    assert not p["completed_samples"] and not d["passed"]
    assert d["fleet_counts"] is d["decision_digest"] is d["validity"] is None
    assert all(t is None for t in d["stages_ms"].values())
    with pytest.raises(ValueError):
        validate_receipt(d)
    a = p["acquisition_stages_ms"]
    assert set(a) == set(ACQUISITION_STAGES[:6]) and sum(a.values()) == 386959
    assert p["last_completed_acquisition_stage"] == "complete"
    assert frame_counts_valid(p["source_frame_calls"])
    detail = p["snapshot_storage"]
    assert snapshot_timing.valid(detail, 900_000 - sum(a.values()))
    assert sum(detail["completed_ms"].values()) == 115742 and detail["phase"] == "projections"
    jobs = expected(50, cs722=True, dated=True)
    assert jobs["cs722_position"] == 2
    assert jobs["visible_jobs"] == p["replica_released_jobs"] == 204675
    rows = detail["acknowledged"]
    assert rows["focus.SnapshotJob"]["rows"] == jobs["visible_jobs"]
    assert rows["focus.SnapshotPhase"]["rows"] == 445949
    assert rows["focus.SnapshotEdge"]["rows"] == 930452
    assert rows["focus.SnapshotReworkLink"]["rows"] == jobs["visible_rework"]
    assert rows["focus.SnapshotPartShortage"]["rows"] == 28867
    assert sum(r["rows"] for r in rows.values()) == 1997897
    assert sum(r["driver_ms"] for r in rows.values()) == 335020
    assert sum(r["elapsed_ms"] for r in rows.values()) == 358530
