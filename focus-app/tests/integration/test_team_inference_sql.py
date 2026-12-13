"""A08, A241, A242 and ST-04. Read inference only inside its own source cut."""

import os
from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data import inference_producer as producer
from focus.data.acquisition import (
    AcquireRequest,
    Dependencies,
    acquire_admit,
    begin_or_replay,
    capture_all,
    readback,
)
from focus.data.datasets import REGISTRY, CaptureResult, FixtureDatasetReader, SqlDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.data.sql import SqlError, landing_snapshot_transaction
from focus.data.team_inference import ALGORITHM_VERSION, InferenceRow, readback_sha, reference_inference
from focus.policy import load_policy_set

pytestmark = pytest.mark.sqlserver
replica = pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="replica required")
CUT = FIXTURE_CLOCK.now()
CLOCK = "clock_observations"
DERIVED = "team_inference"


def _setup(store, cutoff=CUT):
    cfg = replace(load_settings({}), scope_key="SITE=DEMO;PROGRAM=" + uuid4().hex)
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    return AcquireRequest("fixture", cfg.scope_key, cutoff, "inference"), deps


def _capture(store, cutoff, names):
    request, deps = _setup(store, cutoff)
    run = begin_or_replay(request, cutoff, deps.repo, deps=deps)
    tz = TimezonePolicy.from_settings(None, "America/New_York", "America/New_York")
    reader = SqlDatasetReader(catalog=store.catalog, scope_key=request.scope, clock=FIXTURE_CLOCK)
    captures = capture_all(run, reader, [REGISTRY[name] for name in names], None, tz)
    return run, captures


@pytest.fixture
def contract(_disposable):
    """The SQL smoke test is followed by a clean reinstall. Reuse only its synthetic inputs."""
    path = Path(__file__).resolve().parents[2] / "sql/tests/07_eligibility_test.sql"
    setup = path.read_text().split("INSERT focus_stage.ClockObservation", 1)[1].split("-- guards", 1)[0]
    assert setup.count("INSERT ") == 3
    with _disposable.transaction() as cur:
        cur.execute("INSERT focus_stage.ClockObservation" + setup)
        cur.execute(
            "SELECT BEMS_ID, ACCTG_DEPT_CD, EFFDT, EMPL_STAT_CD FROM IE787.BERT_DAILY "
            "WHERE BEMS_ID IN (7100,7400,7500,7600,7602,7603,7604,7605)"
        )
        columns = [entry[0] for entry in cur.description]
        hr = [dict(zip(columns, row, strict=True)) for row in cur.fetchall()]
    try:
        yield hr
    finally:
        with _disposable.transaction() as cur:
            cur.execute(
                "DELETE FROM focus_stage.ClockObservation WHERE SourceEventKey LIKE 'T07-E%' AND NativeSoi='T07-SOI'"
            )
            cur.execute("DELETE FROM WEB_APP.FOCUS_MECH_TEAM_INFERRED WHERE BEMS_ID=7100")
            cur.execute(
                "DELETE FROM IE787.BERT_DAILY WHERE BEMS_ID IN (7100,7400,7500,7600,7602,7603,7604,7605) AND ACCTG_DEPT_CD IN ('T7D1','T7D9','T7Q1')"
            )
            cur.execute(
                "DELETE FROM WEB_APP.FOCUS_DEPT_TEAM_SKILL_REF WHERE ACCTG_DEPT_CD IN ('T7D1','T7D9','T7Q1')"
            )


@replica
def test_before_first_demo_clock_is_certified_empty(_disposable):
    cutoff = datetime(2026, 10, 25, tzinfo=UTC)
    run, captures = _capture(_disposable, cutoff, (CLOCK, DERIVED))
    assert captures[CLOCK].status == captures[DERIVED].status == "CERTIFIED_EMPTY"
    assert captures[DERIVED].receipt["rows_written"] == 0
    assert captures[DERIVED].receipt["result_sha"] == readback_sha([])
    assert run.read_capture(DERIVED).rows == ()
    run.deps.repo.reject(run.run_id, "TEST_COMPLETE", b"{}")


@replica
def test_a08_inference_contract_sql_equals_reference(_disposable, contract, monkeypatch):
    cutoff = datetime(2026, 10, 26, tzinfo=UTC)
    execute = producer._execute
    repeated = []

    def twice(*args):
        first = execute(*args)
        repeated.append(execute(*args))
        assert first == repeated[-1]
        return first

    monkeypatch.setattr(producer, "_execute", twice)
    run, captures = _capture(
        _disposable, cutoff, (CLOCK, "dept_team_skill_ref", "mech_team_inferred", DERIVED)
    )
    assert len(repeated) == 1
    derived = captures[DERIVED]
    assert derived.status == "ROWS", derived.error_code
    assert derived.receipt["cutoff_local_date"] == "2026-10-25"
    assert derived.receipt["rows_written"] == 12
    rows = [InferenceRow.from_row(row) for row in run.read_capture(DERIVED).rows]
    mirror = reference_inference(
        captures[CLOCK].rows,
        contract,
        captures["dept_team_skill_ref"].rows,
        captures["mech_team_inferred"].rows,
        cutoff=cutoff,
        cutoff_local_date=date(2026, 10, 25),
        window_days=30,
        covered_through=captures[CLOCK].receipt["covered_through_utc"],
    )
    assert readback_sha(rows) == readback_sha(mirror) == derived.receipt["result_sha"]
    assert rows == mirror
    assert not {"7600", "7602", "7603"}.intersection(row.person_key for row in rows)
    run.deps.repo.reject(run.run_id, "TEST_COMPLETE", b"{}")


@replica
def test_a08_department_fallback_labeled_and_persisted(_disposable, contract):
    request, deps = _setup(_disposable)
    result = acquire_admit(request, deps)
    assert result.status == "COMPLETE", result.reject_code
    with _disposable.transaction() as cur:
        cur.execute(
            "SELECT SourceRunId,InferredTeam,Basis,EvidenceCount,TopShare "
            "FROM focus.vTeamInferenceAtHead WHERE ScopeKey=%s AND PersonKey='7500'",
            (request.scope,),
        )
        assert cur.fetchone() == (result.run_id, "QA", "DEPT_FALLBACK", 0, None)
    labels = strict_loads(deps.snapshots.for_run(result.run_id).payload.raw)["sections"]["workforce"][
        "inference"
    ]
    assert labels["7500"]["inferred_team"] == "QA"


@pytest.fixture
def clock(_disposable):
    event = "INFERENCE-" + uuid4().hex
    with _disposable.transaction() as cur:
        cur.execute(
            "SELECT CertifiedEmpty,CoveredThroughUtc FROM focus_stage.ProducerReceipt "
            "WHERE Feed='clock_observations'"
        )
        empty, watermark = cur.fetchone()
        assert not empty
        cur.execute(
            "INSERT focus_stage.ClockObservation (SourceEventKey,SourceRevision,LineNumber,NativeSoi,"
            "PersonKey,Team,StartUtc,EndUtc,IsVoided,ObservedAtUtc) "
            "VALUES (%s,'1',1301,'DEMO-1301-A1','9000001','PROD-A','2026-10-26T08:00:00',"
            "'2026-10-26T09:00:00',0,'2026-10-26T09:15:00')",
            (event,),
        )
        cur.execute(
            "UPDATE focus_stage.ProducerReceipt SET CoveredThroughUtc='2026-10-26T09:30:00' "
            "WHERE Feed='clock_observations'"
        )
    try:
        yield event
    finally:
        with _disposable.transaction() as cur:
            cur.execute(
                "DELETE FROM focus_stage.ClockObservation WHERE SourceEventKey IN (%s,%s)",
                (event, event + "-2"),
            )
            cur.execute(
                "UPDATE focus_stage.ProducerReceipt SET CoveredThroughUtc=%s WHERE Feed='clock_observations'",
                (watermark,),
            )


@replica
def test_a241_inference_is_same_run_and_sealed(_disposable, clock, monkeypatch):
    request, deps = _setup(_disposable)
    repo = deps.repo
    save = repo.put_dataset
    changed = []

    def correct_after_capture(ds, *args, **kwargs):
        save(ds, *args, **kwargs)
        if ds.name != CLOCK:
            return
        with _disposable.transaction() as cur:
            cur.execute(
                "INSERT focus_stage.ClockObservation (SourceEventKey, SourceRevision, LineNumber, NativeSoi,"
                "PersonKey, Team, StartUtc, EndUtc, IsVoided, ObservedAtUtc) "
                "SELECT SourceEventKey,'2',LineNumber,NativeSoi,PersonKey,'PROD-B',StartUtc,EndUtc,"
                "IsVoided,'2026-10-26T09:45:00' FROM focus_stage.ClockObservation WHERE SourceEventKey=%s",
                (clock,),
            )
            cur.execute(
                "UPDATE focus_stage.ProducerReceipt SET CoveredThroughUtc='2026-10-26T10:00:00' "
                "WHERE Feed='clock_observations'"
            )
        changed.append(ds.run_id)

    with monkeypatch.context() as m:
        m.setattr(repo, "put_dataset", correct_after_capture)
        first = acquire_admit(request, deps)
    assert changed == [first.run_id] and first.status == "COMPLETE", first.reject_code
    second = acquire_admit(replace(request, idempotency_key="corrected"), deps)
    assert second.status == "COMPLETE"
    for result, team, covered in (
        (first, "PROD-A", CUT.replace(hour=9, minute=30)),
        (second, "PROD-B", CUT),
    ):
        captures = readback(repo.read_run(result.run_id), repo)
        assert [r["TEAM"] for r in captures[CLOCK].rows if r["SOURCE_EVENT_KEY"] == clock] == [team]
        assert sum(r["EPISODE_KEY"] == "UNION-DEMO" for r in captures[CLOCK].rows) == 5
        rows = reference_inference(
            captures[CLOCK].rows,
            (),
            (),
            (),
            cutoff=CUT,
            cutoff_local_date=CUT.date(),
            window_days=30,
            covered_through=covered,
        )
        actual = [InferenceRow.from_row(row) for row in captures[DERIVED].rows]
        assert actual == rows and len(rows) == 3
        assert {r.person_key for r in rows} == {"9000001", "P1", "P2"}
        assert readback_sha(actual) == captures[DERIVED].receipt["result_sha"]
        doc = strict_loads(deps.snapshots.for_run(result.run_id).payload.raw)
        assert doc["source_run_id"] == result.run_id
        assert doc["sections"]["workforce"]["inference"]["9000001"]["inferred_team"] == team
    with pytest.raises(SqlError) as sealed, _disposable.transaction() as cur:
        cur.execute(
            "DECLARE @n int, @s char(64); EXEC focus.usp_InferMechanicTeams %s,'2026-10-26',30,%s,@n OUTPUT,@s OUTPUT",
            (first.run_id, ALGORITHM_VERSION),
        )
    assert sealed.value.number == 51204
    with pytest.raises(SqlError) as immutable, _disposable.transaction() as cur:
        cur.execute("DELETE FROM focus.TeamInference WHERE SourceRunId=%s", (first.run_id,))
    assert immutable.value.number == 51250


@replica
@pytest.mark.parametrize("defect", ["digest", "count", "ambiguous"])
def test_bad_procedure_readback_never_commits(_disposable, clock, monkeypatch, defect):
    if defect == "ambiguous":
        with _disposable.transaction() as cur:
            cur.execute(
                "INSERT focus_stage.ClockObservation (SourceEventKey, SourceRevision, LineNumber, NativeSoi,"
                "PersonKey, Team, StartUtc, EndUtc, IsVoided, ObservedAtUtc) "
                "SELECT %s,'1',LineNumber,NativeSoi,PersonKey+' ',Team,StartUtc,EndUtc,"
                "IsVoided,ObservedAtUtc FROM focus_stage.ClockObservation WHERE SourceEventKey=%s",
                (clock + "-2", clock),
            )
    else:
        execute = producer._execute

        def mismatch(*args):
            rows, count, digest = execute(*args)
            if defect == "count":
                return rows, count + 1, digest
            return rows, count, "0" * 64

        monkeypatch.setattr(producer, "_execute", mismatch)
    run, captures = _capture(_disposable, CUT, (CLOCK, DERIVED))
    assert captures[DERIVED].status == "FAILED"
    expected = (
        "TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS" if defect == "ambiguous" else "DATASET_HASH_MISMATCH"
    )
    assert captures[DERIVED].error_code == expected
    with _disposable.transaction() as cur:
        cur.execute("SELECT COUNT(*) FROM focus.TeamInference WHERE SourceRunId=%s", (run.run_id,))
        assert cur.fetchone() == (0,)
    run.deps.repo.reject(run.run_id, "TEST_COMPLETE", b"{}")


def test_a241_producer_skipped_without_clock_feed(tmp_path):
    request, deps = _setup(FixtureStore(tmp_path))

    class NoClock(FixtureDatasetReader):
        def capture(self, spec, *args):
            result = super().capture(spec, *args)
            if spec.name == CLOCK:
                return CaptureResult(
                    spec.name,
                    "FAILED",
                    columns=spec.projection,
                    captured_at_utc=result.captured_at_utc,
                    error_code="RECEIPT_MISSING",
                )
            return result

    result = acquire_admit(request, replace(deps, reader=NoClock(clock=FIXTURE_CLOCK)))
    capture = readback(deps.repo.read_run(result.run_id), deps.repo)[DERIVED]
    assert (
        capture.status == "NOT_PROBED"
        and capture.error_detail == "DEPENDENCY clock_observations FAILED"
    )
    assert not capture.rows and result.gaps_summary["DATASET_NOT_PROBED"] >= 1


@pytest.mark.parametrize("state, attempts", [((1, 1), 2), ((0, 0), 1), ((1, -1), 1)])
def test_lock_wait_never_reopens_a_changed_source_cut(monkeypatch, state, attempts):
    conn = Mock(autocommit_state=True)
    cursor = conn.cursor.return_value
    cursor.fetchone.side_effect = [(0, 0), (1, 1), state, state]
    run = SimpleNamespace(run_id="RUN-" + "1" * 64, connection=conn)
    store = Mock()
    execute = Mock(side_effect=SqlError("TEAM_INFERENCE_LOCK_UNAVAILABLE", 51205))
    pause = Mock()
    monkeypatch.setattr(producer, "_execute", execute)
    monkeypatch.setattr(producer, "sleep", pause)
    with (
        pytest.raises(SqlError, match="TEAM_INFERENCE_LOCK_UNAVAILABLE"),
        landing_snapshot_transaction(conn),
    ):
        producer._sql(store, run, CUT.date(), 30)
    assert execute.call_count == attempts
    assert pause.call_count == attempts - 1
    if attempts == 2:
        pause.assert_called_once_with(2)
    statements = [call.args[0] for call in cursor.execute.call_args_list]
    assert statements.count("BEGIN TRANSACTION") == 1 and "COMMIT TRANSACTION" not in statements
    store.factory.connect.assert_not_called()


@replica
def test_aborted_reader_cannot_run_procedure(_disposable):
    with (
        closing(_disposable.factory.connect_reader()) as conn,
        pytest.raises(SqlError, match="SOURCE_SNAPSHOT_REQUIRED"),
        landing_snapshot_transaction(conn),
    ):
        with closing(conn.cursor()) as cur:
            cur.execute("ROLLBACK TRANSACTION")
        run = SimpleNamespace(run_id="RUN-" + "1" * 64, connection=conn)
        producer._sql(_disposable, run, CUT.date(), 30)
