"""Compare decoded rows to an independent typed manifest and to every input field."""

import json
from importlib import import_module
from itertools import product
from pathlib import Path

import pytest

from focus.codec import encode_plain, strict_loads
from focus.data.phase_projection import EDGE
from focus.data.sql import SqlError
from focus.ids import digest_id

m = import_module("evidence.30.edge_next.compare")
HERE = Path(__file__).parent


def make(day, states):
    sid, run = digest_id("SNP", day), digest_id("RUN", day)
    rows = []
    for k, flag in enumerate(states):
        if flag is None:
            continue
        pred, succ = digest_id("PHS", (k, 0)), digest_id("PHS", (k, 1))
        key = digest_id("EDG", (pred, succ, "FS", 0, "SOURCE_PNET"))
        ref = {
            "dataset_id": digest_id("DS", (run, "pnet_dag")),
            "source_run_id": run,
            "source_timezone": "America/New_York",
            "source_clock": None,
            "revision": None,
            "content_sha": str(day) * 64,
            "query_sha": "a" * 64,
            "schema_sha": "b" * 64,
        }
        evidence = [
            ref | {"ordinal": k + day},
            ref | {"ordinal": k + 7, "revision": "01"},
            ref | {"ordinal": k + day},
        ]
        rows.append(
            (
                sid,
                key,
                pred,
                succ,
                digest_id("JOB", (k, 0)),
                digest_id("JOB", (k, 1)),
                1201 + k,
                "FS",
                0,
                flag,
                "SOURCE_PNET",
                "FINISH <= START",
                "Y" if flag else "N",
                None,
                None,
                encode_plain(evidence).decode(),
            )
        )
    rows.sort()
    data = [dict(zip(m.COLUMNS, r, strict=True)) for r in rows]
    (entry,) = m.projections.projection_manifest({EDGE: data}).tables
    return {"source": run, "snapshot": sid, "digest": entry.sha256, "edges": entry.rows}, rows


def test_all_edits_across_three_slots():
    variants = list(product((None, False, True), repeat=3))
    old = [make(1, v) for v in variants]
    new = [make(2, v) for v in variants]
    for i, a in enumerate(old):
        for j, b in enumerate(new):
            wire = m.pack(a, b)
            restored = m.unpack(a, b[0], wire)
            assert restored == b[1]
            # Hardness can change without changing the digest-based EdgeId.
            expected = sum(
                x is not None and x == y for x, y in zip(variants[i], variants[j], strict=True)
            )
            assert sum(type(body) is int for body, _ in strict_loads(wire)[3]) == expected


@pytest.mark.parametrize(
    "fault",
    [
        "base",
        "sid",
        "negative",
        "bool",
        "bounds",
        "missing",
        "extra",
        "duplicate_same_count",
        "reorder",
        "group",
        "source",
        "ordinal",
        "bool_ordinal",
        "stale",
        "revision",
        "literal",
        "old_column",
        "target_hash",
        "extra_group",
        "missing_ref",
        "bad_order",
    ],
)
def test_must_refuse_corruption(fault):
    old = make(1, [True, False])
    target = make(2, [True, False, False])[0]
    wire = m.pack(old, make(2, [True, False, False]))
    data = strict_loads(wire)
    groups, records = data[2:]
    same = next(item for item in records if type(item[0]) is int)
    added = next(item for item in records if type(item[0]) is list)
    ref = same[1][0]
    if fault == "base":
        data[0] = "a" * 64
    elif fault == "sid":
        data[1] = old[0]["snapshot"]
    elif fault in ("negative", "bool", "bounds"):
        same[0] = {"negative": -1, "bool": False, "bounds": len(old[1])}[fault]
    elif fault == "missing":
        records.pop()
    elif fault == "extra":
        records.append(records[-1])
    elif fault == "duplicate_same_count":
        records[-1] = records[0]
    elif fault == "reorder":
        records.reverse()
    elif fault == "group":
        ref[0] = -1
    elif fault == "source":
        groups[0]["source_run_id"] = old[0]["source"]
    elif fault == "ordinal":
        ref[1] += 1
    elif fault == "bool_ordinal":
        ref[1] = True
    elif fault == "stale":
        groups[0]["content_sha"] = "1" * 64
    elif fault == "revision":
        groups[1]["revision"] = 1
    elif fault == "literal":
        added[0][8] = True
    elif fault == "old_column":
        row = old[1][0]
        old[1][0] = (*row[:8], 15, *row[9:])
    elif fault == "target_hash":
        target["digest"] = "f" * 64
    elif fault == "extra_group":
        groups.append(groups[0])
    elif fault == "missing_ref":
        same[1].pop()
    elif fault == "bad_order":
        same[1][0], same[1][1] = same[1][1], same[1][0]
    else:
        pytest.fail("unknown fault")
    with pytest.raises((ValueError, SqlError)):
        m.unpack(old, target, encode_plain(data))


def test_wrong_types_and_bound(monkeypatch):
    old, new = make(1, [False, True]), make(2, [True, True])
    row = new[1][0]
    new[1][0] = (*row[:9], 1, *row[10:])
    with pytest.raises(SqlError):
        m.pack(old, new)
    new[1][0] = row
    monkeypatch.setattr(m, "LIMIT", 1)
    with pytest.raises(ValueError):
        m.pack(old, new)


def test_reproduce_dense_pair_and_reconcile_previous_sql_counts(tmp_path):
    archived = json.loads((HERE / "receipt.json").read_text())
    produced = m.main(tmp_path)
    for transient in ("pack_ms", "unpack_ms", "peak_kib"):
        assert archived.pop(transient) > 0 and produced.pop(transient) > 0
    assert archived == produced
    sql = json.loads((HERE.parent / "reuse_sql" / "receipt.json").read_text())
    rows = sql["cuts"][1]["study"][EDGE]
    delta = next(r["delta"] for r in rows if r["mode"] == "reuse")
    assert archived["changes"] == {
        "added": delta["added"],
        "removed": delta["removed"],
        "same": delta["copied"],
        "evidence_only": delta["changed"],
    }
    assert archived["shared_structures"] == 22003
    assert archived["binding_groups"] == 4 and archived["refs"] == 17016
    assert (
        sum(
            count
            for group in archived["changed_fields_per_matched_edge"].values()
            for names, count in group.items()
            if "ordinal" in names
        )
        == 191
    )
