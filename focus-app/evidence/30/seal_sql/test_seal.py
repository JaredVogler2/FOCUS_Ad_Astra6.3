"""Independently verify the recorded two-cut rollback and recovery experiment."""

from hashlib import sha256
from pathlib import Path

from focus.codec import strict_loads

HERE = Path(__file__).parent
RECORD = strict_loads((HERE / "receipt.json").read_bytes())


def test_initial_seal_and_retry():
    a, b, c = RECORD["observations"]
    assert RECORD["synthetic"] and [r["phase"] for r in (a, b, c)] == ["initial", "interrupt", "retry"]
    assert [r["head"] for r in (a, b, c)] == [1, 1, 2]
    assert [r["status"] for r in (a, b, c)] == ["completed", "pending", "completed"]
    assert [r["attempts"] for r in (a, b, c)] == [1, 1, 2]
    assert (
        RECORD["files"]["evidence/30/seal_sql/compare.py"]
        == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    )
    for key in ("source_sha", "source_run", "pipeline"):
        assert a[key] != b[key] == c[key]
    assert all(b["projection"][k] == c["projection"][k] for k in b["projection"])
    for row in (a, b, c):
        earlier = row["first_version_check"]
        assert earlier["manifest"] == a["projection"]["manifest"] != b["projection"]["manifest"]
        assert (
            earlier["tables_checked"] == row["projection"]["tables"] == 35 and earlier["rows"] == 78956
        )
        assert row["verified_gap_rows"] == (30732 if row is a else 30833)
    for row in (a, b):
        (gap,) = row["gaps"]
        assert gap["rows"] == row["verified_gap_rows"] and gap["batches"] == 7
        t = row["seal_ns"]
        assert 0 < t["write_start"] < t["write_end"] < t["sealed"]
    for row in (a, c):
        assert row["projection"]["replay_insert_count"] == 0
        assert (
            row["stop"]["acquire_admit"] == "completed"
            and row["stop"]["schedule_executable"] == "failed"
        )
    assert c["projection"]["rows"] == 80260 and a["projection"]["rows"] == 78956
    assert a["projection"]["fleet"]["all_jobs"] == 4688
    assert (
        c["projection"]["fleet"]["all_jobs"] == 4876 and c["projection"]["fleet"]["open_jobs"] == 4875
    )
    assert (
        not c["seal_ns"] and not c["gaps"] and not {"capture", "complete"}.intersection(c["stages_ms"])
    )
    assert c["cumulative_ms"] > b["cumulative_ms"] > 0


def test_aborted_writes_never_left_rows():
    a, b, c = RECORD["observations"]
    assert not (a["aborts"] or c["aborts"])
    assert b["aborts"] == [
        {
            "at": kind,
            "acknowledged": 30833,
            "rows_after": 0,
            "sealed_inside_transaction": kind == "seal",
        }
        for kind in ("prepare", "seal")
    ]
