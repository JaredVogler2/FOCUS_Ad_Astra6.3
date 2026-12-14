"""Offline checks on the three archived acquisitions. Never connect to SQL Server."""

import re
from datetime import datetime, timedelta
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.data import projections
from focus.simulation import snapshot_timing
from focus.simulation.benchmark_pipeline import _check_binary_source
from focus.simulation.benchmark_receipts import frame_counts_valid
from focus.simulation.release_window import expected
from focus.simulation.scheduler_benchmark import ACQUISITION_STAGES

ROOT = Path(__file__).parent
GAP = "focus.ReadinessGap"
MIB = 1 << 20
ARMS = ("small", "plain", "compressed")
SIZES = {"small": 1, "plain": 5, "compressed": 5, "capacity_pilot": 1, "capacity": 50}


def read(arm):
    return strict_loads((ROOT / f"{arm}.json").read_bytes())


def test_experiment_scope():
    pilot, plain, compressed = docs = [read(arm) for arm in ARMS]
    for d in docs:
        assert d["synthetic"] is True and d["cs722"] is False and d["seed"] == 2601027
        assert d["schedule_produced"] is False and d["end_to_end_ms"] is None
        assert d["server"] == "16.0.4335.5" and d["adr"] is True and d["recovery"] == "SIMPLE"
        assert d["hardware"] == pilot["hardware"] and d["hardware"]["packages"]["pymssql"] == "2.4.7"
        assert d["driver_sha"] == sha256((ROOT / "compare.py").read_bytes()).hexdigest()
        assert d["dirty"] is True and d["commit"] == pilot["commit"]
        assert re.fullmatch("[0-9a-f]{64}", d["source_sha"])
    assert pilot["source_sha"] != plain["source_sha"] == compressed["source_sha"]
    assert [d["compression"] for d in docs] == ["PAGE", "NONE", "PAGE"]
    for key in ("source_run", "snapshot", "source_manifest", "step_sha", "projection_manifest"):
        assert len({d["verified"][key] for d in docs}) == 3
    for key in ("frame_calls", "fleet_counts"):
        assert plain["observed"][key] == compressed["observed"][key]

    def work(d):
        return {i["table"]: (i["rows"], i["json_bytes"], i["batches"]) for i in d["inserts"]}

    assert work(plain) == work(compressed)


@pytest.mark.parametrize("arm", list(SIZES))
def test_released_inventory_and_receipt(arm):
    d = read(arm)
    obs, v = d["observed"], d["verified"]
    size = SIZES[arm]
    release = expected(size, dated=True, cs722=size == 50)
    del release["lines"]
    assert d["release"] == release
    rows = {k: p["rows"] for k, p in d["pages"].items()}
    assert rows["focus.SnapshotReworkLink"] == release["visible_rework"]
    assert rows["focus.SnapshotJob"] == release["visible_jobs"]
    assert rows["focus.SnapshotAircraft"] == size
    assert obs["fleet_counts"] == {
        "aircraft": size,
        "all_jobs": release["visible_jobs"],
        "open_jobs": release["visible_jobs"],
        "edges": rows["focus.SnapshotEdge"],
        "phases": rows["focus.SnapshotPhase"],
        "people": rows["focus.SnapshotTeamAuthority"],
        "virtual_people": rows["focus.SnapshotPerson"] - rows["focus.SnapshotTeamAuthority"],
    }
    assert v["version"] == v["attempts"] == 1 and d["replay_unchanged"] is True
    assert re.fullmatch("RUN-[0-9a-f]{64}", v["source_run"])
    assert obs["pipeline_id"] == "PIP-" + v["source_run"][4:]
    assert re.fullmatch("SNP-[0-9a-f]{64}", v["snapshot"])
    for digest in (
        obs["request_sha"],
        v["source_manifest"],
        v["step_sha"],
        v["stage_sha"],
        v["projection_manifest"],
    ):
        assert re.fullmatch("[0-9a-f]{64}", digest)
    clock = obs["clock_basis"]
    assert clock["timeline"] == "SYNTHETIC_CUT_PLUS_MONOTONIC_ELAPSED"
    assert clock["step_timestamps"] == "SQL_SERVER_UTC"
    assert datetime.fromisoformat(clock["recorded_start_utc"]).utcoffset() == timedelta(0)
    assert v["cutoff"] == "2026-10-26T09:40:00Z"
    cut, pull = map(datetime.fromisoformat, (v["cutoff"], v["first_pull"]))
    lower, upper = map(datetime.fromisoformat, (clock["before_claim_utc"], clock["after_claim_utc"]))
    assert cut < pull <= lower <= upper < cut + timedelta(milliseconds=d["acquire_ms"])
    assert lower - cut == timedelta(microseconds=clock["cut_to_claim_lower_us"])
    assert upper - cut == timedelta(microseconds=clock["cut_to_claim_upper_us"])


@pytest.mark.parametrize("arm", list(SIZES))
def test_transfers_and_target_counts(arm):
    d = read(arm)
    obs, v, inserts, stored = d["observed"], d["verified"], d["inserts"], d["storage"]
    timings = obs["acquisition_stages_ms"]
    assert timings.keys() == set(ACQUISITION_STAGES) and min(timings.values()) > 0
    assert sum(timings.values()) <= d["acquire_ms"]
    assert frame_counts_valid(obs["frame_calls"])
    assert bool(obs["frame_calls"].get("fragment_entries")) == (SIZES[arm] > 1)
    assert stored["phase"] == "stored"
    assert snapshot_timing.valid(stored, timings["store_snapshot"], inserts)
    _check_binary_source(
        {
            "binary_source": obs["binary_source"],
            "table_inserts": {"acquire_admit": inserts},
            "snapshot_storage": stored,
        }
    )
    names = set(projections._keys())
    assert v["tables"] == len(names) == 35
    assert len(inserts) == 36 and {i["table"] for i in inserts} == d["pages"].keys() == names | {GAP}
    assert v["rows"] == sum(d["pages"][name]["rows"] for name in names)
    if SIZES[arm] < 50:
        assert (v["rows"], d["pages"][GAP]["rows"]) == (
            (78956, 30732) if SIZES[arm] == 1 else (280140, 118132)
        )
    for i in inserts:
        table, rows, batches = i["table"], i["rows"], i["batches"]
        assert 0 <= rows == d["pages"][table]["rows"]
        assert i["elapsed_ns"] > 0 and bool(batches) == bool(rows) == bool(i["json_bytes"])
        assert rows <= batches * (5000 if table == GAP else 10000)
        assert 0 <= i["json_bytes"] <= batches * 4 * MIB
        rate = f"{rows * 1_000_000_000 / i['elapsed_ns']:.2f}" if rows else None
        assert i["rows_per_second"] == rate
    assert obs["binary_source"] == {
        "rows": sum(i["rows"] for i in inserts),
        "inserts": sum(i["batches"] for i in inserts),
        "batch_bytes": sum(i["json_bytes"] for i in inserts),
        "upload_bytes": stored["uploaded_bytes"],
        "blocks": (stored["uploaded_bytes"] + MIB - 1) // MIB,
    }


@pytest.mark.parametrize(
    "arm, pages, elapsed, rss, data, temp, used_log, combined",
    [
        ("small", (7150, 13036, 13349), 44303, 575, 200, 48, 244740096, 576),
        ("plain", (45279, 82196, 82501), 116600, 777, 776, 368, 231145472, 1472),
        ("compressed", (28428, 47194, 47501), 125000, 777, 456, 368, 193781760, 1152),
    ],
)
def test_reported_storage_and_sampling(arm, pages, elapsed, rss, data, temp, used_log, combined):
    d = read(arm)
    tables = d["pages"].values()
    assert all(0 <= t["clustered"] <= t["used"] <= t["reserved"] for t in tables)
    assert sum(t["indexes"] for t in tables) == 77
    assert tuple(sum(t[k] for t in tables) for k in ("clustered", "used", "reserved")) == pages
    samples = d["samples"]
    assert samples[-1]["elapsed_ms"] <= d["acquire_ms"] == elapsed
    assert samples[-1]["rows"] == d["verified"]["rows"]
    assert max(s["peak_mib"] for s in samples) == d["peak_mib"] == rss
    assert min(s["free"] for s in samples) > 3 << 30
    for a, b in pairwise(samples):
        assert b["elapsed_ms"] - a["elapsed_ms"] >= 4000
        assert b["rows"] >= a["rows"] and b["peak_mib"] >= a["peak_mib"]
    points = [d["before"], *samples, d["after"]]
    assert all(0 <= p["log_used"] <= p["log"] for p in points)
    assert max(p["log_used"] for p in points) == used_log
    for key, mib in (("data", data), ("tempdb", temp), ("log", 328)):
        assert max(p[key] for p in points) == mib * MIB
    assert max(p["data"] + p["log"] + p["tempdb"] for p in points) == combined * MIB
