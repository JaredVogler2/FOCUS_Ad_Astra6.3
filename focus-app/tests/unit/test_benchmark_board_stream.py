"""The benchmark can discard unrelated rows only after including them in its digest."""

from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.data.plan_store import _PROJECTION_KEYS, Plans, _rows, projection_sha
from focus.data.sql import SqlCatalog, SqlError
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from tests.sql.test_plan_store import ASSIGNMENT, MODEL, ROOT, SHIFT
from tools import benchmark_board as board

PID = digest_id("PLN", "board-test")
SCOPE = "SITE=TEST"


class _Store(SqlStore):
    """Use the real catalog, SQL digest and repository with single-pass result sets."""

    def __init__(self, extra_actions=2):
        self.catalog = SqlCatalog(ROOT)
        model = {name: list(group) for name, group in MODEL.items()}
        action = model["PlanAssignment"][0] = dict(model["PlanAssignment"][0], Team=board.TEAM)
        member = model["PlanCrewMember"][0] = dict(model["PlanCrewMember"][0], IsSynthetic=False)
        for i in range(extra_actions):
            key = digest_id("ASG", i)
            extra = {"Team": "PROD-02"} if i % 2 else {"ShiftId": SHIFT[:-1] + "2"}
            model["PlanAssignment"].append(dict(action, AssignmentId=key, **extra))
            model["PlanCrewMember"].append(dict(member, AssignmentId=key, IsSynthetic=True))
        self.data = _rows(PID, model)
        self.sha = projection_sha(PID, model)
        self.scope = SCOPE
        self.counts = {name: len(group) for name, group in self.data.items()}
        self.header = [self.sha, canonical_bytes(self.counts), "TEST", bytes(32), "FOCUS_DISPLAY_V1", 1]
        self.groups = []
        self.result = None
        self.transactions = 0

    @contextmanager
    def transaction(self):
        self.transactions += 1
        yield self
        assert self.result is None

    def execute(self, sql, args):
        assert self.result is None and sql.startswith("SELECT ")
        if sql.startswith("SELECT p.ProjectionManifestSha,p.ScopeKey"):
            assert args == (SCOPE, PID)
            self.result = (self.sha, self.scope)
        elif sql.startswith("SELECT ScopeKey, ProjectionManifestSha"):
            assert args == (SCOPE, PID)
            self.result = (self.scope, self.sha, "TEST")
        elif sql.startswith("SELECT ManifestSha, RowCountsJson"):
            assert args == (PID,) and "WITH (HOLDLOCK)" in sql
            self.result = self.header
        else:
            assert args == (PID,)
            (name,) = (n for n in self.data if self.resolve("focus." + n) in sql)
            self.groups.append(name)
            columns = self.catalog.bulk_columns("focus." + name)
            self.result = (tuple(row[c.name] for c in columns) for row in self.data[name])

    def fetchone(self):
        result, self.result = self.result, None
        return result

    def __iter__(self):
        for row in self.result:
            yield tuple(v.replace(tzinfo=None) if isinstance(v, datetime) else v for v in row)
        self.result = None


@pytest.fixture
def store():
    return _Store()


def test_sql_board_matches_filtered_full_repository_rows():
    # Cross both the digest batch boundary and team/shift boundaries.
    store = _Store(extra_actions=257)
    small = board._sql_board_rows(store, SCOPE, PID, SHIFT, store.sha)
    assert store.transactions == 1
    assert store.groups == sorted(_PROJECTION_KEYS)
    full = Plans(store).read_model(SCOPE, PID)
    assert small == {
        name: [r for r in full[name] if r["AssignmentId"] == ASSIGNMENT]
        for name in ("PlanAssignment", "PlanCrewMember")
    }
    assert small["PlanAssignment"][0]["StartUtc"].endswith("Z")
    assert not small["PlanCrewMember"][0]["IsSynthetic"]


@pytest.mark.parametrize("table", _PROJECTION_KEYS)
def test_all_six_tables_remain_in_the_dispatch_gate(store, table):
    if table in ("PlanAssignment", "PlanCrewMember"):
        other = next(r for r in store.data[table] if r["AssignmentId"] != ASSIGNMENT)
        other["AssignmentId"] = digest_id("ASG", "tampered")
    else:
        store.data[table].clear()
    with pytest.raises(SqlError, match="PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"):
        board._sql_board_rows(store, SCOPE, PID, SHIFT, store.sha)


@pytest.mark.parametrize(
    ("index", "value"),
    [(0, "0" * 64), (1, b"{}"), (2, "OTHER"), (3, bytes(31)), (4, "OTHER"), (5, 2)],
)
def test_sql_board_checks_the_published_header(store, index, value):
    store.header[index] = value
    with pytest.raises(SqlError, match="PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"):
        board._sql_board_rows(store, SCOPE, PID, SHIFT, store.sha)


def test_sql_board_rejects_wrong_scope_or_missing_manifest(store):
    store.scope = SCOPE.lower()
    with pytest.raises(SqlError, match="PLAN_NOT_ACCEPTED"):
        board._sql_board_rows(store, SCOPE, PID, SHIFT, store.sha)
    store.scope = SCOPE
    store.header = None
    with pytest.raises(SqlError, match="PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"):
        board._sql_board_rows(store, SCOPE, PID, SHIFT, store.sha)


def test_dispatch_requires_the_exact_signing_receipt_before_any_proofs(store):
    services = SimpleNamespace(
        settings=SimpleNamespace(mode="fixture", role="app", scope_key=SCOPE),
        repositories=SimpleNamespace(plans=Plans(store)),
    )
    report = {
        "scope": SCOPE,
        "forecast_plan_id": None,
        "projection_status": {"EXECUTABLE": "READ_MODEL_VERIFIED"},
        "executable_plan_id": PID,
        "window": {"target_shift_id": SHIFT},
    }
    with pytest.raises(SqlError, match="PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"):
        board.check_dispatch(services, report, {"sign_accept_executable": {"manifest_sha": "0" * 64}})
    assert not store.groups
