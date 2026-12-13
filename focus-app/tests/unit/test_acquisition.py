"""Interruptions, missing evidence and replay through the actual fixture repositories."""

from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit, readback
from focus.data.datasets import FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.policy import load_policy_set

CUT = FIXTURE_CLOCK.now()


@pytest.fixture
def pair(tmp_path):
    cfg = load_settings({})
    store = FixtureStore(tmp_path / "run")
    repo = Sources(store, clock=FIXTURE_CLOCK)
    d = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    return AcquireRequest("fixture", cfg.scope_key, CUT, "test-cut"), d


def _reader(change):
    class Fault(FixtureDatasetReader):
        def capture(self, spec, path, cutoff):
            return change(super().capture(spec, path, cutoff))

    return Fault(clock=FIXTURE_CLOCK)


def test_mandatory_failure_never_becomes_head(pair):
    req, deps = pair
    first = acquire_admit(req, deps)

    def timeout(capture):
        if capture.dataset == "flow_budget":
            raise TimeoutError("private text")
        return capture

    next_req = replace(req, idempotency_key="failed")
    failed = acquire_admit(next_req, replace(deps, reader=_reader(timeout)))
    assert failed.reject_code == "MANDATORY_DATASET_FAILED"
    assert "flow_budget: SOURCE_QUERY_FAILED" in failed.reject_detail
    assert "private text" not in failed.reject_detail
    run = deps.repo.read_run(failed.run_id)
    captured = readback(run, deps.repo)
    assert len(captured) == 46 and "flow_budget" in captured
    assert captured["flow_budget"].status == "FAILED"
    assert deps.repo.head(req.scope).run_id == first.run_id
    assert deps.snapshots.for_run(run.id) is None
    assert acquire_admit(next_req, deps) == replace(failed, replayed=True)


@pytest.mark.parametrize("changed", [False, True])
def test_crash_during_capture_then_replay(pair, monkeypatch, changed):
    req, deps = pair
    repo = deps.repo
    seen = []
    store = repo.put_dataset

    def crash(ds, *args, **kwargs):
        store(ds, *args, **kwargs)
        seen.append(ds.name)
        if len(seen) == 10:
            raise RuntimeError("interrupt")

    with monkeypatch.context() as m:
        m.setattr(repo, "put_dataset", crash)
        with pytest.raises(RuntimeError, match="interrupt"):
            acquire_admit(req, deps)
    run_id = digest_id("RUN", (req.scope, req.idempotency_key))
    assert len(repo.read_datasets(run_id)) == 10 and repo.head(req.scope) is None
    if changed:

        def changed_read(c):
            return (
                replace(c, receipt={**c.receipt, "producer_revision": "2"})
                if c.dataset == "master_task_list"
                else c
            )

        deps = replace(deps, reader=_reader(changed_read))
    result = acquire_admit(req, deps)
    assert result.replayed
    if changed:
        assert result.reject_code == "CAPTURE_RESUME_MISMATCH" and repo.head(req.scope) is None
    else:
        assert result.outcome == "PROMOTED" and len(repo.read_datasets(run_id)) == 46


@pytest.mark.parametrize("step", ["insert_with_projections", "verify"])
def test_crash_before_head_then_replay(pair, monkeypatch, step):
    req, deps = pair
    repo = deps.repo
    with monkeypatch.context() as m:
        m.setattr(deps.snapshots, step, Mock(side_effect=RuntimeError("power loss")))
        with pytest.raises(RuntimeError, match="power loss"):
            acquire_admit(req, deps)
    run_id = digest_id("RUN", (req.scope, req.idempotency_key))
    first = repo.read_run(run_id)
    assert repo.head(req.scope) is None and first.status == "COMPLETE"
    deps = replace(deps, reader=Mock(side_effect=AssertionError))
    replay = acquire_admit(req, deps)
    deps.reader.capture.assert_not_called()
    assert replay.replayed and replay.outcome == "PROMOTED"
    assert deps.snapshots.for_run(run_id).id == replay.snapshot_id
    assert repo.read_run(run_id) == first
    done = acquire_admit(req, deps)
    assert done.outcome == "ALREADY_ADMITTED" and done.snapshot_id == replay.snapshot_id
    assert done.head_version == 1 and not done.head_moved


def test_invalid_zone_rejects_before_capture(pair):
    req, deps = pair
    bad = replace(deps.settings, source_timezone_map_json={"cs_windows": "America/NewYork"})
    result = acquire_admit(req, replace(deps, settings=bad))
    assert result.reject_code == "SOURCE_TIMEZONE_POLICY_INVALID"
    assert not deps.repo.read_datasets(result.run_id) and deps.repo.head(req.scope) is None


def test_cutoff_conflict_and_later_head(pair):
    req, deps = pair
    first = acquire_admit(req, deps)
    older = replace(req, cutoff_utc=CUT - timedelta(minutes=1))
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        acquire_admit(older, deps)
    other = acquire_admit(replace(older, idempotency_key="older"), deps)
    assert other.outcome == "SUPERSEDED" and deps.repo.head(req.scope).run_id == first.run_id
    with pytest.raises(SqlError, match="UNPROTECTED_CODE_REF"):
        acquire_admit(replace(req, mode="live"), deps)


def test_foreign_run_evidence_stops_admission(pair, monkeypatch):
    req, deps = pair
    original = deps.repo.read_datasets

    def altered(run_id, **filters):
        rows = original(run_id, **filters)
        for i, item in enumerate(rows):
            if item.dataset.name == "cs_windows":
                receipt = strict_loads(item.receipt)
                receipt["source_run_id"] = "RUN-" + "f" * 64
                rows[i] = replace(item, receipt=canonical_bytes(receipt))
        return rows

    monkeypatch.setattr(deps.repo, "read_datasets", altered)
    result = acquire_admit(req, deps)
    assert result.reject_code == "DATASET_FOREIGN_RUN" and deps.repo.head(req.scope) is None


def test_certified_empty_differs_from_unavailable(pair):
    req, deps = pair

    def empty(c):
        if c.dataset != "inspection_holds":
            return c
        return replace(
            c,
            rows=(),
            content_sha=sha256(b"").hexdigest(),
            status="CERTIFIED_EMPTY",
            receipt={**c.receipt, "certified_empty": True},
        )

    first = acquire_admit(req, replace(deps, reader=_reader(empty)))
    capture = readback(deps.repo.read_run(first.run_id), deps.repo)["inspection_holds"]
    assert capture.status == "CERTIFIED_EMPTY"

    def missing(c):
        return (
            replace(empty(c), status="FAILED", error_code="RECEIPT_MISSING", receipt={})
            if c.dataset == "inspection_holds"
            else c
        )

    result = acquire_admit(
        replace(req, idempotency_key="missing"), replace(deps, reader=_reader(missing))
    )
    assert result.status == "COMPLETE" and result.gaps_summary["DATASET_FAILED"] == 1
    assert deps.snapshots.get(result.snapshot_id).counts["CensusJobs"] == 19


def test_economics_value_does_not_reject_run(pair, tmp_path):
    from focus.data.datasets import REGISTRY

    req, deps = pair
    spec = REGISTRY["econ_term"]
    row = dict.fromkeys(spec.projection)
    row.update(
        TermId="11111111-1111-1111-1111-111111111111",
        ScenarioRevisionId="22222222-2222-2222-2222-222222222222",
        SelectorType="CUSTOMER_MODEL",
        SelectorLength=2,
        CustomerCode="QR",
        MinorModel=10,
        OriginalSalePrice="0.0000",
        DailyRate="12,5",
        Currency="USD",
        EffectiveFromUtc="2026-10-01T00:00:00Z",
        CreatedAtUtc="2026-10-01T00:00:00Z",
        Provenance="ASSUMED",
        Methodology="synthetic",
        SourceReference="fixture",
        OwnerSubject="fixture",
        TermVersion=1,
    )

    def inject(capture):
        if capture.dataset != spec.name:
            return capture
        doc = {
            "receipt": {**capture.receipt, "certified_empty": False},
            "columns": capture.columns,
            "rows": [row],
        }
        (tmp_path / "econ_term.json").write_bytes(canonical_bytes(doc))
        return FixtureDatasetReader().capture(spec, tmp_path, CUT)

    result = acquire_admit(req, replace(deps, reader=_reader(inject)))
    assert result.status == "COMPLETE"
    gaps = deps.repo.read_gaps(result.run_id)
    assert any(
        g.code == "SOURCE_ROW_INVALID" and "econ_term ordinal 0 column DailyRate" in g.detail
        for g in gaps
    )
    assert deps.snapshots.get(result.snapshot_id).counts["CensusAircraft"] == 6


def test_head_version_conflict_retries_once(pair, monkeypatch):
    req, deps = pair
    real = deps.repo.promote
    calls = []

    def raced(*args):
        calls.append(args)
        if len(calls) == 1:
            raise SqlError("SOURCE_HEAD_VERSION_CONFLICT")
        return real(*args)

    monkeypatch.setattr(deps.repo, "promote", raced)
    result = acquire_admit(req, deps)
    assert result.head_version == 1 and result.head_moved and len(calls) == 2


def test_bad_zone_is_recorded_and_wrong_role_cannot_capture(monkeypatch, tmp_path, capsys):
    from focus.cli import main

    args = ["acquire", "--mode", "fixture", "--idempotency-key", "zone-check"]
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("FOCUS_ROLE", "web")
    assert main(args) == 3 and not list(tmp_path.iterdir())
    capsys.readouterr()
    monkeypatch.setenv("FOCUS_ROLE", "source")
    monkeypatch.setenv("FOCUS_SOURCE_TIMEZONE_MAP_JSON", '{"cs_windows":"America/NewYork"}')
    assert main(args) == 1
    result = strict_loads(capsys.readouterr().out)
    assert result["reject_code"] == "SOURCE_TIMEZONE_POLICY_INVALID"
    repo = Sources(FixtureStore(tmp_path / "manufacturing_demo"))
    assert not repo.read_run(result["run_id"]).datasets


@pytest.mark.parametrize(
    ("kind", "complete", "certified", "published", "coverage", "status", "error"),
    [
        ("MISSING", True, False, 0, None, "FAILED", "RECEIPT_MISSING"),
        ("SNAPSHOT", False, False, 0, None, "FAILED", "RECEIPT_INCOMPLETE"),
        ("SNAPSHOT", True, True, 0, None, "CERTIFIED_EMPTY", None),
        ("SNAPSHOT", True, False, 0, None, "EMPTY_UNCERTIFIED", None),
        ("SNAPSHOT", True, False, 1, None, "FAILED", "RECEIPT_ROWCOUNT_MISMATCH"),
        ("EVENT", True, False, None, CUT, "CERTIFIED_EMPTY", None),
        ("EVENT", True, False, None, CUT - timedelta(seconds=1), "EMPTY_UNCERTIFIED", None),
    ],
)
def test_receipt_driven_statuses(
    monkeypatch, kind, complete, certified, published, coverage, status, error
):
    from contextlib import nullcontext

    from focus.data import datasets

    spec = datasets.REGISTRY["part_events" if kind == "EVENT" else "work_progress"]
    conn = Mock()
    db_stamp = CUT.replace(tzinfo=None)
    receipt = (
        None
        if kind == "MISSING"
        else (
            spec.name,
            kind,
            complete,
            certified,
            "batch",
            published,
            coverage,
            "fixture",
            "1",
            "1",
            db_stamp,
        )
    )
    conn.cursor.return_value.fetchone.return_value = receipt
    monkeypatch.setattr(datasets, "landing_snapshot_transaction", lambda _: nullcontext())
    monkeypatch.setattr(datasets, "open_source_query", lambda *_: nullcontext())
    monkeypatch.setattr(datasets, "describe_result", lambda _: datasets._expected(spec))
    monkeypatch.setattr(datasets, "fetch_batches", lambda *a, **kw: ())
    result = datasets.SqlDatasetReader(clock=FIXTURE_CLOCK).capture(spec, conn, CUT)
    assert (result.status, result.error_code) == (status, error)


@pytest.mark.parametrize(
    ("code", "exit_code"),
    [("SOURCE_LOCK_UNAVAILABLE", 1), ("SQL_UNAVAILABLE", 3), ("IDEMPOTENCY_CONFLICT", 2)],
)
def test_acquisition_cli_error_codes(monkeypatch, tmp_path, code, exit_code):
    from focus.cli import main
    from focus.data import acquire_cli

    monkeypatch.setenv("FOCUS_ROLE", "source")
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(acquire_cli, "acquire_admit", Mock(side_effect=SqlError(code)))
    assert main(["acquire", "--mode", "fixture", "--idempotency-key", "fault"]) == exit_code


def test_plan_reference_replay_never_rereads_an_advanced_head(pair, monkeypatch):
    from focus.data import incumbent_store
    from focus.data.snapshot_builder import rebuild_from_run

    req, deps = pair
    heads = {"EXECUTABLE": digest_id("PLN", "exec"), "FORECAST": digest_id("PLN", "fc")}
    current = Mock(return_value=heads)
    monkeypatch.setattr(incumbent_store, "head_references", current)
    store = deps.snapshots.insert_with_projections
    monkeypatch.setattr(
        deps.snapshots, "insert_with_projections", Mock(side_effect=RuntimeError("stop"))
    )
    with pytest.raises(RuntimeError, match="stop"):
        acquire_admit(req, deps)
    current.assert_called_once_with(deps.repo.store, req.scope)
    current.side_effect = AssertionError("sealed replay consulted mutable heads")
    monkeypatch.setattr(deps.snapshots, "insert_with_projections", store)
    resumed = acquire_admit(req, deps)
    assert resumed.outcome == "PROMOTED"
    snapshot = rebuild_from_run(
        resumed.run_id, deps.repo, deps.policy, req.code_ref, settings=deps.settings
    )
    assert snapshot.id == resumed.snapshot_id
    manifest = strict_loads(deps.repo.read_evidence(resumed.run_id).manifest)
    assert manifest["admission_revision"] == 10
    assert snapshot.sections["incumbent"] == manifest["incumbent"] == heads


def test_snapshot_overflow_stops_before_projection_and_seal(pair, monkeypatch):
    req, deps = pair
    first = acquire_admit(req, deps)
    head = deps.repo.head(req.scope)
    assert head.run_id == first.run_id
    limited = replace(deps, snapshots=Snapshots(deps.repo.store, max_payload_bytes=128))
    next_req = replace(req, idempotency_key="too-large")
    monkeypatch.setattr(
        "focus.data.acquisition.projection_rows", lambda *_: pytest.fail("oversized projection")
    )
    failed = acquire_admit(next_req, limited)
    assert failed.reject_code == "PAYLOAD_TOO_LARGE"
    assert deps.repo.read_run(failed.run_id).status == "REJECTED"
    assert deps.repo.read_evidence(failed.run_id).manifest is None
    assert deps.repo.head(req.scope) == head
    assert deps.snapshots.for_run(failed.run_id) is None
    assert acquire_admit(next_req, deps) == replace(failed, replayed=True)
