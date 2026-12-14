"""Validate query differences, ordered pairs and the source worker's readback evidence."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median

import pytest

from focus.codec import strict_loads

study = import_module("evidence.30.index_next.compare")
ROOT = Path(__file__).parent


@pytest.mark.parametrize("name", study._TABLES)
def test_only_allowlisted_key_or_lock_changes(name):
    layout = study._Layout(study.p._catalog(), name)
    original = study.BASE(layout.target, layout.fields, shared=True)
    prefix = "INSERT INTO " + layout.target
    assert original.startswith(prefix)
    for mode in set(study.MODES):
        command = study.variant(layout, mode)(layout.target, layout.fields, shared=True)
        if mode in ("table", "both"):
            assert command.startswith(prefix + " WITH (TABLOCK)")
            command = command.replace(" WITH (TABLOCK)", "", 1)
        if mode in ("order", "both"):
            suffix = " ORDER BY " + layout.fields[1].quoted
            assert command.endswith(suffix + "; SELECT @@ROWCOUNT;")
            command = command.replace(suffix, "", 1)
        assert command == original
    with pytest.raises(ValueError):
        study.variant(layout, "other")
    with pytest.raises(ValueError):
        study.variant(layout, "order")(layout.target, layout.fields, shared=False)


def test_paired_order_trials():
    doc = strict_loads((ROOT / "results.json").read_bytes())
    assert doc["synthetic"] and doc["seed"] == 2601027
    assert doc["study_sha256"] == sha256((ROOT / "compare.py").read_bytes()).hexdigest()
    assert doc["fleet"]["all_jobs"] == 4688
    modes = ("direct", "order", "table", "both")
    assert study.MODES == modes + modes[::-1]
    assert doc["tables"].keys() == study._TABLES.keys()
    committed = {i["table"]: i for i in doc["committed_tables"]}
    assert committed.keys() == study._TABLES.keys()
    assert sum(study._TABLES.values()) == 36940
    for name, series in doc["tables"].items():
        assert tuple(r["mode"] for r in series) == study.MODES
        assert len({r["sha256"] for r in series}) == 1
        assert len(bytes.fromhex(series[0]["sha256"])) == 32
        for row in series:
            assert row["rows"] == committed[name]["rows"] == study._TABLES[name]
            ends = row["batch_ends"]
            assert ends == series[0]["batch_ends"]
            assert ends[-1] == [row["rows"], committed[name]["json_bytes"]]
            assert len(ends) == committed[name]["batches"]
            prev_n, prev_size = 0, 0
            for count, size in ends:
                assert 0 < count - prev_n <= 10000 and 0 < size - prev_size <= 4 << 20
                prev_n, prev_size = count, size
            assert 0 < row["driver_ns"] <= row["wall_ns"]
            assert row["cpu_ns"] > 0 and row["verify_ns"] > 0 and row["rollback_ns"] > 0
            assert row["after_rollback"] == 0
    totals = [sum(r["wall_ns"] for r in rows) for rows in zip(*doc["tables"].values(), strict=True)]
    assert [round(median([totals[i], totals[-1 - i]]) / 1e9, 3) for i in range(4)] == [
        6.150,
        5.194,
        4.412,
        4.520,
    ]
