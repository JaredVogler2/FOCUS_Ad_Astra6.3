"""The concurrent SQL path checks scope, roles and canonical bytes before completing."""

from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore

RID = "RUN-" + "a" * 64
DOC = {"scope_key": "SITE=DEMO", "mode": "FIXTURE", "run_id": RID}
RAW = canonical_bytes(DOC)


class Stub(SqlStore):
    def __init__(self):
        self.factory = SimpleNamespace(
            settings=SimpleNamespace(scope_key=DOC["scope_key"], mode="fixture", role="source")
        )
        self.events = []

    @contextmanager
    def transaction(self):
        self.events.append("begin")
        try:
            yield self
        except BaseException:
            self.events.append("rollback")
            raise
        else:
            self.events.append("commit")

    def execute(self, sql, args):
        assert sql.startswith("EXEC focus.usp_CompleteSourceRun ")
        assert args == (RID, sha256(RAW).hexdigest(), bytearray(RAW), Decimal(0))
        self.events.append("complete")

    def resolve(self, name):
        return name


@pytest.fixture
def repo(monkeypatch):
    worker = Sources(Stub())

    def inserts(cursor, rid, gaps):
        assert cursor is worker.store and rid == RID and gaps == []
        worker.store.events.append("gaps")

    monkeypatch.setattr(worker, "_store_gaps", inserts)
    return worker


def test_single_owner_commits_both(repo):
    def produce():
        assert repo.store.events == ["begin", "gaps"]
        return RAW, Decimal(0)

    repo.write_and_seal(RID, (), produce)
    assert repo.store.events == ["begin", "gaps", "complete", "commit"]


@pytest.mark.parametrize(
    ("raw", "skew", "error"),
    [
        (RAW + b" ", Decimal(0), "NONCANONICAL_PAYLOAD"),
        (RAW, Decimal(-1), "INVALID_CAPTURE_SKEW"),
        (RAW, Decimal("0.001"), "INVALID_DECIMAL"),
        (RAW, 0, "INVALID_DECIMAL"),
        *[
            (canonical_bytes({**DOC, field: bad}), Decimal(0), "SOURCE_MANIFEST_MISMATCH")
            for field, bad in (
                ("mode", "LIVE"),
                ("run_id", "RUN-" + "b" * 64),
                ("scope_key", "SITE=Demo"),
            )
        ],
    ],
)
def test_both_rollback(repo, raw, skew, error):
    with pytest.raises(SqlError, match=error):
        repo.write_and_seal(RID, (), lambda: (raw, skew))
    assert repo.store.events == ["begin", "gaps", "rollback"]


@pytest.mark.parametrize(
    ("role", "mode", "gaps"),
    [("app", "fixture", ()), ("source", "live", ()), ("source", "fixture", [])],
)
def test_restricted_to_source_fixture_immutable_sequence(repo, role, mode, gaps):
    repo.store.factory.settings.role = role
    repo.store.factory.settings.mode = mode
    with pytest.raises(SqlError, match="DISPOSABLE_REPLICA_REQUIRED"):
        repo.write_and_seal(RID, gaps, lambda: pytest.fail("unexpected write"))
    assert not repo.store.events
