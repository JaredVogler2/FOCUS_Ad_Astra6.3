"""Audit the two-cut insert comparison without a running server."""

import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path

HERE = Path(__file__).resolve().parent
study = import_module("evidence.30.write_sql.compare")


def test_only_hint_changes():
    for table in study.TABLES:
        target = "[focus].[" + table.split(".")[1] + "]"
        fields = study.projections._fields(table)
        normal = study.BASE(target, fields, shared=True)
        hinted = study.statement(table, target)(target, fields, shared=True)
        assert hinted.count(" WITH (TABLOCK)") == 1
        assert hinted.replace(" WITH (TABLOCK)", "") == normal


def test_isolation_and_replay():
    doc = json.loads((HERE / "receipt.json").read_text())
    assert (
        doc["synthetic"] and doc["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    )
    first, second = doc["cuts"]
    assert first["snapshot"] != second["snapshot"]
    assert [c["head_version"] for c in doc["cuts"]] == [1, 2]
    assert [c["fleet"]["open_jobs"] for c in doc["cuts"]] == [4688, 4875]
    for c in doc["cuts"]:
        assert c["audit"]["tables_checked"] == 35 and c["replay_inserts"] == 0
        assert c["intentional_stop"]["acquire_admit"] == "completed"
        assert set(c["study"]) == study.TABLES
    for key in ("manifest", "tables_checked", "rows"):
        assert doc["retained_first"][key] == first["audit"][key]
    for table, rows in second["study"].items():
        assert tuple(s["mode"] for s in rows) == study.MODES
        assert len({(s["sha256"], s["transferred_bytes"], s["batches"]) for s in rows}) == 1
        kind = "edges" if table == study.EDGE else "phases"
        for sample in rows:
            assert sample["sent"] == sample["rows"] == second["fleet"][kind]
            assert sample["prior_rows"] == first["study"][table]["rows"] == first["fleet"][kind]
            assert sample["remaining"] == sample["visible_new_rows"] == 0
            assert min(sample[k] for k in ("wall_ns", "prior_read_ns", "verify_ns", "rollback_ns")) > 0
