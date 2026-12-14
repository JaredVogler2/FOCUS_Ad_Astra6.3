"""An independent stager may reuse only a freshly authenticated copy of the same snapshot."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data import staging_snapshot
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from tests.bench.test_benchmark_cycle import _stores
from tools import benchmark_stager as m
from tools.benchmark_session import StagerSession

SID = digest_id("SNP", "cut")
PIP = digest_id("PIP", "plan")
FIRST, SECOND = StagerSession.steps


@pytest.fixture
def worker(monkeypatch):
    store = Mock(spec=SqlStore)
    svc = SimpleNamespace(
        settings=SimpleNamespace(scope_key="scope", role="stager", mode="fixture"),
        policies=object(),
        repositories=SimpleNamespace(plans=SimpleNamespace(store=store)),
    )
    rows = [{"CensusJobs": 1}, b"payload", SimpleNamespace(scope="scope"), "policy", b"manifest"]
    # Keep the real equality check over the raw payload and the complete header,
    # using a typed source run in place of SQL Server's columns.
    from focus.contracts.runs import SourceRun

    stamp = FIXTURE_CLOCK.now()
    rows[2] = SourceRun(
        digest_id("RUN", ("scope", "test")),
        "scope",
        "test",
        "FIXTURE",
        "COMPLETE",
        stamp,
        stamp,
        stamp,
        (),
        "0" * 64,
    )
    reads = Mock(side_effect=lambda *_: tuple(rows))
    cut = SimpleNamespace(id=SID, payload=SimpleNamespace(raw=rows[1]))

    def decode(svc, sid):
        assert staging_snapshot._rows(svc.repositories, "scope", sid) == tuple(rows)
        return cut

    loads = Mock(side_effect=decode)
    monkeypatch.setattr(staging_snapshot, "_rows", reads)
    monkeypatch.setattr(staging_snapshot, "load_staging_snapshot", loads)
    return m._Pair(svc, PIP), svc, rows, cut, reads, loads


def test_stager_reads_twice_decodes_once_and_discards(worker):
    pair, svc, _, cut, reads, loads = worker
    for step in (FIRST, SECOND):
        assert pair.read(step, PIP, svc, SID) is cut and pair.timings["reused"] is (step == SECOND)
    assert pair.saved is None and reads.call_count == 2
    loads.assert_called_once_with(svc, SID)
    with pytest.raises(ValueError):
        pair.read(SECOND, PIP, svc, SID)


@pytest.mark.parametrize(
    "change",
    [
        "raw",
        "count",
        "manifest",
        "run",
        "policy",
        "scope",
        "services",
        "role",
        "store",
        "mode",
        "process",
        "policy_object",
        "order",
        "snapshot",
        "pipeline",
        "read_failure",
    ],
)
def test_changed_binding_consumes_staging_pair(worker, monkeypatch, change):
    from dataclasses import replace

    pair, svc, rows, _, reads, loads = worker
    pair.read(FIRST, PIP, svc, SID)
    step, pid, sid = SECOND, PIP, SID
    if change == "raw":
        rows[1] += b"."
    elif change == "count":
        rows[0]["CensusJobs"] = True
    elif change == "manifest":
        rows[4] += b" "
    elif change == "run":
        rows[2] = replace(rows[2], manifest_sha="1" * 64)
    elif change == "policy":
        rows[3] = "changed"
    elif change == "scope":
        svc.settings.scope_key = "elsewhere"
    elif change == "services":
        svc = SimpleNamespace(**vars(svc))
    elif change == "role":
        svc.settings.role = "app"
    elif change == "store":
        svc.repositories.plans.store = Mock(spec=SqlStore)
    elif change == "mode":
        svc.settings.mode = "live"
    elif change == "process":
        monkeypatch.setattr(m.os, "getpid", lambda: pair.pid + 1)
    elif change == "policy_object":
        svc.policies = object()
    elif change == "order":
        step = FIRST
    elif change == "snapshot":
        sid = digest_id("SNP", "other")
    elif change == "pipeline":
        pid = digest_id("PIP", "other")
    elif change == "read_failure":
        reads.side_effect = ValueError("interrupted")
    with pytest.raises(ValueError):
        pair.read(step, pid, svc, sid)
    assert pair.saved is None and pair.index == 2 and loads.call_count == 1
    with pytest.raises(ValueError):
        pair.read(SECOND, PIP, svc, SID)


def test_separate_child_denies_wrong_role_unpaired_and_bad_policy(tmp_path):
    stores = _stores(load_settings({}))
    msg = {
        "scope": "scope",
        "pipeline_id": PIP,
        "cutoff": FIXTURE_CLOCK.now(),
        "start": 123,
        "runtime_dir": str(tmp_path),
        "step": FIRST,
        "through_validation": False,
        "request_sha": "1" * 64,
        "policy_sha": "0" * 64,
        "options": {"resident_stager": True},
    }
    for role, delta in (
        ("stager", {"step": SECOND}),
        ("app", {}),
        ("stager", {"options": {}}),
        ("stager", {"through_validation": True}),
        ("stager", {"replay": False}),
    ):
        with StagerSession(tmp_path) as trial, pytest.raises(ValueError):
            trial.call(stores[role], role, {**msg, **delta}, 5, tmp_path, Mock())
        assert trial.process is None
    with StagerSession(tmp_path) as trial:
        result = trial.call(stores["stager"], "stager", msg, 15, tmp_path, Mock())
    assert result["error"] == "POLICY_MISMATCH" and trial.process.returncode == 0
    assert trial.credential is None and trial.binding is None
