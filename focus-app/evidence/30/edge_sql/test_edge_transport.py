"""Independent reconstruction and safety checks for the restricted one-batch dictionary."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median

import pytest

from focus.codec import require_hashes, strict_loads

driver = import_module("evidence.30.edge_sql.compare")
HERE = Path(__file__).parent


def recover(text):
    templates, rows = strict_loads(text)
    assert [t[0] for t in templates] == list(range(len(templates)))
    for row in rows:
        raw, slot, ordinal = row[-3:]
        if slot is not None:
            assert raw is None and 0 <= slot < len(templates)
            _, before, after = templates[slot]
            raw = before + str(ordinal) + after
        else:
            assert ordinal is None
        yield tuple(row[:-3] + [raw])


def edge(i, text):
    return (
        str(i),
        "A",
        "B",
        None,
        "J1",
        1201,
        "FS",
        0,
        True,
        "PART_RELEASE",
        None,
        None,
        None,
        None,
        text,
    )


@pytest.mark.parametrize("cap,limit", [(1, 1024), (3, 350), (10000, 4 << 20)])
def test_batch_boundaries_ordinals_fallback_and_unicode(cap, limit):
    refs = [
        '["O\'Hara"]',
        "[]",
        '[{"a":"世界🌐","ordinal":0,"b":"x"}]',
        '[{"a":"世界🌐","ordinal":1,"b":"x"}]',
        '[{"a":"世界🌐","ordinal":999999999999999999,"b":"x"}]',
        '[{"a":"X","ordinal":9999999999999999999,"b":"x"}]',
        '[{"a":1,"ordinal":2,"b":0},{"a":2,"ordinal":1,"b":0}]',
        '[{"a":1,"ordinal":-8,"b":" "}]',
        '[{"a":1,"ordinal":1.0,"b":0}]',
    ]
    rows = [edge(i, t) for i, t in enumerate(refs * 2)]
    trace, actual = [], []
    for count, size, text in driver.batches(iter(rows), cap, limit, None, None, trace=trace):
        assert text.isascii() and len(text) == size <= limit
        assert len(list(recover(text))) == count <= cap
        actual.extend(recover(text))
    assert rows == actual and sum(item[1] for item in trace) == 6
    if cap == 10000:
        assert len(trace) == trace[0][2] == 1


def test_too_many_distinct_templates_send_the_remaining_text_literally():
    rows = [edge(i, f'[{{"a":{i},"ordinal":0,"z":0}}]') for i in range(300)]
    trace = []
    ((_, _, text),) = driver.batches(rows, 10000, 4 << 20, None, None, trace=trace)
    assert trace[0][1:3] == (256, 256)
    assert list(recover(text)) == rows


def test_row_and_batch_limits():
    with pytest.raises(driver.sql.SqlError, match="ROW_TOO_LARGE"):
        list(driver.batches([edge(0, '["' + "a" * 300 + '"]')], 1, 300, None, None, trace=[]))
    for count, size in [(0, 100), (10001, 100), (10000, (4 << 20) + 1)]:
        with pytest.raises(ValueError):
            list(driver.batches([], count, size, None, None, trace=[]))


def test_only_scoped_typed_edge_batches_and_authenticated_rpc():
    layout = driver.base._Layout(driver.p._catalog(), driver.EDGE)
    for bad in ("focus.SnapshotPhase", "focus.SnapshotJob"):
        with pytest.raises(ValueError):
            driver.variant(driver.base._Layout(driver.p._catalog(), bad), "shared")
    for mode in driver.ORDER:
        statement, bind, limit = driver.variant(layout, mode)
        assert bind is driver.base.VALUES and limit == 10000
        if mode.startswith("shared"):
            with pytest.raises(ValueError):
                statement(layout.target, layout.fields, shared=True)
        with driver.sql.binary_insert_trial():
            for kwargs in ({}, {"shared": True, "compressed": True}):
                with pytest.raises(ValueError):
                    statement(layout.target, layout.fields, **kwargs)
            command = statement(layout.target, layout.fields, shared=True)
            assert command.count("%s") == 2 and "CONVERT(varchar(80),%s)" in command
            assert ("ORDER BY [EdgeId]" in command) is mode.endswith("ordered")
            assert ("LEFT HASH JOIN" in command) is mode.startswith("shared")
            for i, field in enumerate(layout.fields[1:]):
                assert f"{field.quoted} {field.sql_type} 'strict $[{i}]'" in command


def test_cancellation_stops_preparation_before_another_batch():
    from threading import Event

    stop = Event()
    rows = [edge(i, "[]") for i in range(16)]
    trace = []
    stream = driver.batches(iter(rows), 3, 512, None, stop, trace=trace)
    assert next(stream)[0] == 3
    stop.set()
    assert list(stream) == [] and len(trace) == 1


def test_checked_edge_insert_archive():
    doc = strict_loads((HERE / "receipt.json").read_bytes())
    assert doc["synthetic"] is True and doc["seed"] == 2601027
    assert doc["study_sha256"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert doc["base_sha256"] == sha256((HERE.parent / "typed_sql/compare.py").read_bytes()).hexdigest()
    baseline = strict_loads((HERE.parent / "typed_sql/receipt.json").read_bytes())
    assert doc["fleet"] == baseline["fleet"]
    assert doc["committed_binary"]["rows"] == 109688
    assert doc["committed_binary"]["inserts"] == 45
    committed = doc["committed_edges"]
    assert committed["table"] == driver.EDGE and committed["rows"] == 22004
    trials = doc["trials"]
    assert tuple(t["mode"] for t in trials) == driver.MODES and len(trials) == 16
    assert len({t["sha256"] for t in trials}) == 1
    require_hashes(trials[0]["sha256"])
    for start in range(0, 16, 4):
        assert {t["mode"] for t in trials[start : start + 4]} == set(driver.ORDER)
    for row in trials:
        assert row["rows"] == 22004 and row["after_rollback"] == 0
        assert 0 < row["driver_ns"] <= row["wall_ns"]
        assert min(row[k] for k in ("verify_ns", "cpu_ns", "rollback_ns")) > 0
        shared = row["mode"].startswith("shared")
        templates = row["templates"]
        assert len(templates) == (len(row["batch_ends"]) if shared else 0)
        prior_count = prior_size = 0
        for k, (n, size) in enumerate(row["batch_ends"]):
            assert 0 < n - prior_count <= 10000 and 0 < size - prior_size <= 4 << 20
            if shared:
                count, matched, groups, sent = templates[k]
                assert count == n - prior_count and sent == size - prior_size
                assert 0 < groups <= 256 and groups <= matched <= count
            prior_count, prior_size = n, size
        assert prior_count == row["rows"]
        if not shared:
            assert prior_size == committed["json_bytes"]
    times = []
    for mode in driver.ORDER:
        series = [r for r in trials if r["mode"] == mode]
        assert len(series) == 4 and all(r["batch_ends"] == series[0]["batch_ends"] for r in series)
        times.append(round(median(t["wall_ns"] for t in series) / 1e9, 3))
        if mode.startswith("shared"):
            for t in series:
                assert sum(item[1] for item in t["templates"]) == 16256
                assert t["batch_ends"][-1] == [22004, 9595008] and len(t["batch_ends"]) == 3
        else:
            assert series[0]["batch_ends"][-1] == [22004, 18344928]
    assert times == [2.356, 2.809, 2.352, 2.523]
