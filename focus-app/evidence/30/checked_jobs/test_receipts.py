"""Recheck the paired transaction and interrupted two-cut source evidence."""

from hashlib import sha256
from pathlib import Path

from focus.codec import strict_loads
from focus.data.projections import _keys

HERE = Path(__file__).parent


def load(trial):
    result = strict_loads((HERE / (trial + ".json")).read_bytes())
    assert result["synthetic"] and not result["dirty"]
    assert result["commit"] == "50065a74cdd1fa1797bf92d141bf8b7d5853c0bd"
    return result


def test_read_all_tables_and_remove_every_trial_write():
    s = load("compare")
    assert s["inventory"].keys() == _keys().keys()
    assert len(s["inventory"]) == 35 and sum(s["inventory"].values()) == 78956
    assert s["inventory"]["focus.SnapshotJob"] == s["fleet"]["all_jobs"] == 4688
    order = ["direct", "scalars", "jobs", "jobs_ahead", "readback"]
    assert [t["mode"] for t in s["trials"]] == order + order[::-1]
    for t in s["trials"]:
        assert t["wall_ns"] == t["write_ns"] + t["readback_ns"]
        assert t["write_ns"] >= t["driver_ns"] > 0 and t["cpu_ns"] > 0
        assert t["tables"] == 35 and t["after_rollback"] == 0
        assert t["batches"] == 38 and t["payload_bytes"] == 40700714
        assert t["jobs"]["rows"] == 4688 and t["jobs"]["batches"] == 2


def test_no_partial_head_or_duplicate_on_recovery():
    s = load("recovery")
    assert (
        s["files"]["evidence/30/checked_jobs/recovery.py"]
        == sha256((HERE / "recovery.py").read_bytes()).hexdigest()
    )
    a, b, c = s["observations"]
    assert [t["phase"] for t in (a, b, c)] == ["initial", "interrupt", "retry"]
    assert [t["status"] for t in (a, b, c)] == ["completed", "pending", "completed"]
    assert [t["head"] for t in (a, b, c)] == [1, 1, 2]
    assert [t["attempts"] for t in (a, b, c)] == [1, 1, 2]
    for t in (a, b, c):
        assert t["job_streams"] == 1
        assert t["projection"]["tables"] == t["first_version_check"]["tables_checked"] == 35
        assert t["first_version_check"]["manifest"] == a["projection"]["manifest"]
        assert t["first_version_check"]["rows"] == 78956
        assert t["projection"]["rows"] == (78956 if t is a else 80260)
        assert t["verified_gap_rows"] == (30732 if t is a else 30833)
    assert a["projection"]["replay_insert_count"] == c["projection"]["replay_insert_count"] == 0
    assert all(c[k] == b[k] != a[k] for k in ("pipeline", "source_sha", "source_run"))
    assert all(c["projection"][k] == v for k, v in b["projection"].items())
    assert [(r["at"], r["acknowledged"], r["rows_after"]) for r in b["aborts"]] == [
        ("prepare", 30833, 0),
        ("seal", 30833, 0),
    ]
    assert not c["gaps"] and not ({"capture", "complete"} & c["stages_ms"].keys())
    assert c["cumulative_ms"] > b["cumulative_ms"] > 0
