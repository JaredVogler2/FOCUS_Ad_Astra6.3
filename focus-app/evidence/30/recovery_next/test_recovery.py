"""Reconcile the two disposable SQL source trials from their archived counters."""

import re
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.data import projections
from focus.ids import require_id
from focus.simulation import snapshot_timing
from focus.simulation.benchmark_receipts import frame_counts_valid
from focus.simulation.release_window import expected
from focus.simulation.scheduler_benchmark import ACQUISITION_STAGES

ROOT = Path(__file__).parent
TABLES = {"focus.SnapshotJob": 21376, "focus.SnapshotPhase": 46465, "focus.SnapshotEdge": 93970}
IDENTITY = ("pipeline", "snapshot", "manifest", "source_manifest")
HASH = re.compile("[0-9a-f]{64}")


def _receipt(label):
    return strict_loads((ROOT / f"{label}.json").read_bytes())


def _storage(doc):
    """Worker monitoring extends through post-step checks. These are sampled file sizes."""
    prior = 0
    points = [doc["before"]]
    for name in ("interrupted", "recovered"):
        arm = doc[name]
        samples = arm["samples"]
        times = [s["elapsed_ms"] for s in samples]
        assert prior < times[0] < arm["cumulative_ms"]
        assert all(b - a >= 4000 for a, b in pairwise(times))
        points.extend([*samples, arm["after"]])
        prior = max(times[-1], arm["cumulative_ms"])
    for s in points:
        assert all(
            type(s[k]) is int and s[k] > 0 and s[k] % 8192 == 0 for k in ("data", "log", "tempdb")
        )
        assert 0 <= s["log_used"] <= s["log"] and s["reuse_wait"]
    return max(s["data"] + s["log"] + s["tempdb"] for s in points)


def _transfers(first, retry):
    storage = retry["storage"]
    assert storage["phase"] == "stored"
    assert snapshot_timing.valid(storage, retry["stages_ms"]["store_snapshot"])
    tables = storage["acknowledged"]
    assert tables.keys() == projections._keys().keys() and len(tables) == 35
    counts = {k: v["rows"] for k, v in tables.items()}
    assert sum(counts.values()) == 280140
    assert {k: counts[k] for k in TABLES} == TABLES
    assert retry["fleet_counts"] == {
        "aircraft": counts["focus.SnapshotAircraft"],
        "all_jobs": counts["focus.SnapshotJob"],
        "open_jobs": counts["focus.SnapshotJob"],
        "phases": counts["focus.SnapshotPhase"],
        "edges": counts["focus.SnapshotEdge"],
        "people": counts["focus.SnapshotTeamAuthority"],
        "virtual_people": counts["focus.SnapshotPerson"] - counts["focus.SnapshotTeamAuthority"],
    }
    assert counts["focus.SnapshotAircraft"] == 5
    assert counts["focus.SnapshotReworkLink"] == expected(5, dated=True)["visible_rework"]
    upload = storage["uploaded_bytes"]
    binary = {
        "rows": sum(counts.values()),
        "inserts": sum(t["batches"] for t in tables.values()),
        "batch_bytes": sum(t["json_bytes"] for t in tables.values()),
        "upload_bytes": upload,
        "blocks": (upload + (1 << 20) - 1) // (1 << 20),
    }
    # Only the first worker creates the gaps. They belong to the completed
    # source run, outside the failed snapshot transaction.
    (gap,) = first["gaps"]
    assert gap["table"] == "focus.ReadinessGap" and gap["rows"] == 118132
    assert gap["batches"] == (gap["rows"] + 4999) // 5000
    assert 0 < gap["elapsed_ns"] < (first["stages_ms"]["complete"] + 1) * 1_000_000
    assert gap["rows_per_second"] == f"{gap['rows'] * 1_000_000_000 / gap['elapsed_ns']:.2f}"
    assert retry["gaps"] == [] and retry["binary"] == binary
    assert first["binary"] == {
        **binary,
        "rows": binary["rows"] + gap["rows"],
        "inserts": binary["inserts"] + gap["batches"],
        "batch_bytes": binary["batch_bytes"] + gap["json_bytes"],
    }


def _read_totals_ns(reads):
    """Sum the same position across all tables before comparing either order."""
    assert reads.keys() == TABLES.keys()
    totals = [0] * 4
    for name, entry in reads.items():
        assert entry["rows"] == TABLES[name] and HASH.fullmatch(entry["sha256"])
        for i, (trial, indexed) in enumerate(
            zip(entry["samples"], (False, True, True, False), strict=True)
        ):
            assert trial["indexed"] is indexed
            assert type(trial["wall_ns"]) is int and trial["wall_ns"] > 0
            totals[i] += trial["wall_ns"]
    return {"binary": [totals[0], totals[3]], "indexed": totals[1:3]}


@pytest.mark.parametrize("label", ["on", "off"])
def test_source_rollback_recovery_and_replay(label):
    doc = _receipt(label)
    # The promoted record is a source head. There is no plan, authorization
    # or production readiness verdict in this experiment.
    assert doc.keys() == {
        "adr",
        "aircraft",
        "before",
        "commit",
        "dirty",
        "end_to_end_ms",
        "files",
        "hardware",
        "interrupted",
        "pymssql",
        "recovered",
        "recovery",
        "released",
        "schedule_produced",
        "seed",
        "server",
        "source_sha",
        "synthetic",
    }
    assert doc["adr"] is (label == "on") and doc["recovery"] == "SIMPLE"
    assert doc["synthetic"] is True and doc["server"].startswith("16.")
    assert doc["schedule_produced"] is False and doc["end_to_end_ms"] is None
    assert doc["aircraft"] == 5 and doc["seed"] == 2601027
    assert doc["released"] == expected(5, dated=True)["visible_jobs"] == TABLES["focus.SnapshotJob"]
    assert doc["dirty"] is True and HASH.fullmatch(doc["source_sha"])
    assert re.fullmatch("[0-9a-f]{40}", doc["commit"])
    assert doc["hardware"]["packages"]["pymssql"] == doc["pymssql"] == "2.4.7"
    files = doc["files"]
    assert files.keys() == {
        "evidence/30/recovery_next/compare.py",
        "focus/data/projections.py",
        "focus/data/source_store.py",
        "focus/data/sql.py",
    }
    assert all(HASH.fullmatch(s) for s in files.values())
    assert (
        files["evidence/30/recovery_next/compare.py"]
        == sha256((ROOT / "compare.py").read_bytes()).hexdigest()
    )

    first, retry = doc["interrupted"], doc["recovered"]
    common = {
        *IDENTITY,
        "after",
        "attempts",
        "binary",
        "cumulative_ms",
        "frame_calls",
        "gaps",
        "peak_mib",
        "promoted",
        "rows",
        "samples",
        "stages_ms",
        "step_status",
        "tables",
    }
    assert first.keys() == common | {"fault_to_failed_step_ms", "rows_after_rollback"}
    assert retry.keys() == common | {"fleet_counts", "reads", "replay_unchanged", "storage", "version"}
    for key in IDENTITY:
        assert first[key] == retry[key]
    require_id(first["pipeline"], "PIP")
    require_id(first["snapshot"], "SNP")
    assert HASH.fullmatch(first["manifest"]) and HASH.fullmatch(first["source_manifest"])
    assert first["attempts"] == 1 and first["step_status"] == "pending"
    assert first["promoted"] is False and first["rows_after_rollback"] == 0
    assert retry["attempts"] == 2 and retry["step_status"] == "completed"
    assert retry["promoted"] is True and retry["version"] == 1 and retry["replay_unchanged"] is True
    for arm in (first, retry):
        assert arm["rows"] == 280140 and arm["tables"] == 35
        assert arm["peak_mib"] > 0 and frame_counts_valid(arm["frame_calls"])
        assert all(type(ms) is int and ms >= 0 for ms in arm["stages_ms"].values())
    assert first["frame_calls"]["json"] > 0
    assert retry["frame_calls"] == {
        k: n for k, n in first["frame_calls"].items() if k not in {"json", "python_json"}
    }
    assert first["stages_ms"].keys() == set(ACQUISITION_STAGES[:6])
    assert retry["stages_ms"].keys() == set(ACQUISITION_STAGES) - {"capture", "complete"}
    fault_ms = first["fault_to_failed_step_ms"]
    assert 0 < fault_ms < first["cumulative_ms"] - sum(first["stages_ms"].values())
    retry_ms = retry["cumulative_ms"] - first["cumulative_ms"]
    assert retry_ms >= sum(retry["stages_ms"].values()) > 0
    _transfers(first, retry)
    assert _storage(doc) > 0
    totals = _read_totals_ns(retry["reads"])
    assert sum(map(sum, totals.values())) == sum(
        s["wall_ns"] for table in retry["reads"].values() for s in table["samples"]
    )


def test_fresh_scopes_with_matching_workloads():
    on, off = _receipt("on"), _receipt("off")
    for key in ("hardware", "server", "files", "seed", "aircraft", "released"):
        assert on[key] == off[key]
    first, second = on["recovered"], off["recovered"]
    assert first["fleet_counts"] == second["fleet_counts"]
    for key in IDENTITY:
        assert first[key] != second[key]
    for name in TABLES:
        assert first["reads"][name]["sha256"] != second["reads"][name]["sha256"]
    assert [r["rows"] for r in on["interrupted"]["gaps"]] == [
        r["rows"] for r in off["interrupted"]["gaps"]
    ]
    for name, entry in first["storage"]["acknowledged"].items():
        assert entry["rows"] == second["storage"]["acknowledged"][name]["rows"]
