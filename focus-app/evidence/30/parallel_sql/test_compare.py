"""Check sequencing, recovery safeguards and paired SQL timing evidence."""

import json
from contextlib import contextmanager
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import pytest

m = import_module("evidence.30.parallel_sql.compare")
ROOT = Path(__file__).parent


class Store:
    def __init__(self, rows):
        self.rows = iter(rows)

    def resolve(self, name):
        assert name == "focus.ReadinessGap"
        return "[focus].[ReadinessGap]"

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, query, params):
        assert query.startswith("SELECT GapSeq,")
        assert query.endswith("WHERE SourceRunId=%s ORDER BY GapSeq") and params == ("run",)

    def fetchone(self):
        return next(self.rows, None)


def test_compare_every_sequence_number_including_duplicates():
    gap = SimpleNamespace(
        code="HOLD",
        scope="JOB",
        effect="INFO",
        detail="pending",
        dataset=None,
        decision_ref=None,
        line=1201,
        entity_key="A",
    )
    row = ("HOLD", "JOB", "INFO", "pending", None, None, 1201, "A")
    a, b = (1, *row), (2, *row)
    m.readback(Store([a, b]), "run", [gap, gap])
    for rows in ([a], [b, a], [a, a], [a, b, b], [a, (2, *row[:-1], "B")]):
        with pytest.raises(ValueError, match="GAP_"):
            m.readback(Store(rows), "run", [gap, gap])


def test_rollback_on_success_and_error(monkeypatch):
    events = []

    @contextmanager
    def connection(_self):
        events.append("begin")
        try:
            yield "cursor"
        except BaseException:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    monkeypatch.setattr(m.SqlStore, "transaction", connection)
    monkeypatch.setattr(m, "_owner", lambda cur: (12, 1, 1))
    store = object.__new__(m.Rollback)
    with pytest.raises(m.Cancel), store.transaction() as cursor:
        assert cursor == "cursor"
    with pytest.raises(KeyError), store.transaction():
        raise KeyError("failure")
    assert events == ["begin", "rollback"] * 2


def test_rollback_timing_receipt():
    data = json.loads((ROOT / "receipt.json").read_bytes())
    assert data["synthetic"] and data["fleet"]["all_jobs"] == 4688
    assert data["readback_ns"] > 0
    for filename, digest in data["files"].items():
        assert sha256((ROOT / filename).read_bytes()).hexdigest() == digest
    trials = data["trials"]
    assert [r["parallel"] for r in trials] == [False, True, True, False]
    assert data["committed"]["table"] == "focus.ReadinessGap"
    for row in trials:
        assert row["remaining"] == 0
        assert row["inputs"] == trials[0]["inputs"] and row["write"] == trials[0]["write"]
        assert row["write"]["batch_bytes"] == data["committed"]["json_bytes"]
        assert row["write"]["rows"] == data["committed"]["rows"] > 10000
        assert row["write"]["inserts"] == data["committed"]["batches"] > 1
        t = row["timing"]
        assert t["wall_ns"] == t["prepare_ns"] + t["write_ns"] - t["overlap_ns"] + t["residual_ns"]
        assert 0 <= t["overlap_ns"] <= min(t["prepare_ns"], t["write_ns"])
        assert bool(t["overlap_ns"]) == row["parallel"]
