"""Exact cache identity and compact census boundaries on large admitted snapshots."""

from dataclasses import FrozenInstanceError

import pytest

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data import dense_snapshot as dense
from focus.data.staging_snapshot import _census, _CensusRow, _StagerBatches
from focus.ids import JobKey


def test_census_full_batch_persists_only_typed_rows_and_preserves_late_binding(monkeypatch):
    monkeypatch.setattr(dense, "_BATCH", 2)
    monkeypatch.setattr(dense, "_READ", 256)
    rows = []
    for n in range(4):
        key = JobKey("DEMO", "787", 1301 + n % 2, f"JOB {n // 2} ", None, None, None, None)
        rows.append(
            {
                "job_id": key.id,
                "line": key.line,
                "soi": key.native_id,
                "team": "PROD-A",
                "disposition": "ADMITTED",
                "conditional": ["CHECK"],
                "executable_only": [],
                "reasons": [],
                "station": "0744",
                "earliest": "2026-10-29T09:05:00Z",
                "actual_start": None,
                "actual_complete": None,
            }
        )
    logical = {"census": {"lines": [1301, 1302], "jobs": rows}, "site": "DEMO", "program": "787"}
    batches = _StagerBatches()
    doc = dense.document(dense.encode(logical), keep=batches.keep, batch=batches)
    compact = doc["census"]["jobs"]
    assert len(compact) == 4 and all(type(row) is _CensusRow for row in compact)
    assert compact[0].conditional == ("CHECK",) and not hasattr(compact[0], "__dict__")
    assert canonical_bytes(compact) == canonical_bytes(rows) and not batches.values
    with pytest.raises(FrozenInstanceError):
        compact[0].soi = "JOB"
    with pytest.raises(KeyError):
        compact[0]["nonsense"]
    assert _census(doc, batches) == _census(strict_loads(canonical_bytes(logical)))
    assert all(row is None for row in compact)


def test_member_windows_are_reused_only_after_exact_wire_validation():
    path = ("sections", "pools", "book", "member_rows")
    b = _StagerBatches()
    member = {
        "person": "P1",
        "pool_id": "POOL1",
        "shift_id": "SHIFT1",
        "availability_id": "A1",
        "how": "ASSIGNED",
        "basis": "SCHEDULED_ROSTER",
        "admitted_presence": False,
        "executable": True,
        "forecast": True,
        "regular_windows": [[1, 10], [15, 30]],
        "regular_cap": 24,
        "ot_window": None,
        "ot_cap": 0,
        "evidence": "TEST1",
    }
    b(path, [member])
    b(
        path,
        [dict(member, person="P2", evidence="TEST2"), dict(member, regular_windows=[[1, 9], [15, 30]])],
    )
    a, c, d = b.values["member_rows"]
    assert a.regular_windows is c.regular_windows and c.evidence == "TEST2" and c.person == "P2"
    assert d.regular_windows != c.regular_windows
    with pytest.raises(CodecError):
        b(path, [dict(member, regular_windows=[[True, 10], [15, 30]])])
    assert len(b.values["member_rows"]) == 3


def test_raw_counts_preserve_names_nulls_zero_and_evidence():
    path = ("sections", "quality", "inspections", "triggers")
    b = _StagerBatches()
    row = {
        "job_id": "J1",
        "has_buyoff_row": True,
        "final_required": False,
        "ip_required": False,
        "other_buyoffs": [],
        "ip_holds": [],
        "ip_hold_status": None,
        "raw_counts": {"x": 0, "y": None},
        "evidence": [],
    }
    b(path, {"J1": row})
    b(
        path,
        {
            "J2": dict(row, job_id="J2"),
            "J3": dict(row, job_id="J3", raw_counts={"x": None, "y": 0}),
            "J4": dict(row, job_id="J4", raw_counts={"x": 0}),
        },
    )
    rows = b.values["triggers"]
    assert rows["J1"].raw_counts is rows["J2"].raw_counts
    assert rows["J1"].raw_counts != rows["J3"].raw_counts
    assert rows["J1"].raw_counts != rows["J4"].raw_counts
    with pytest.raises(TypeError):
        rows["J2"].raw_counts["x"] = 1
    with pytest.raises(CodecError):
        b(path, {"J5": dict(row, job_id="J5", raw_counts={"x": False, "y": None})})
    assert "J5" not in rows


def test_label_saturation_does_not_disable_later_evidence_and_roster_sharing():
    b = _StagerBatches()
    b.share([str(i) for i in range(19000)])
    assert len(b.labels) == 16384
    for text in ["0" * 64, "RUN-" + "a" * 64, "DS-" + "b" * 64, "PER-" + "c" * 64, "POOL-" + "d" * 64]:
        copy = text.encode().decode()
        assert copy is not text and b.share(text) is b.share(copy)
    b.finish_collection(("sections", "graph", "edges"), [])
    assert not b.labels and len(b.evidence) == 3 and len(b.resources) == 2
    assert not _StagerBatches().evidence
