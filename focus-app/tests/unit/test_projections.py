"""Snapshot digests bind exact projection values and explicit deferrals."""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as model
from focus.data.scope import CensusJob, StatusClass
from focus.data.sql import SqlError
from focus.data.work_projection import S05_INSERT_ORDER, census_aircraft, census_jobs
from focus.ids import JobKey

NOTE = "focus.SnapshotWorkforceNote"
ECON = "focus.SnapshotAircraftEconomics"
SNAPSHOT = "SNP-" + "d" * 64
INSTANCE = SimpleNamespace(id=SNAPSHOT, namespace="FIXTURE")


def note(seq=1):
    return {
        "SnapshotId": SNAPSHOT,
        "NoteSeq": seq,
        "DatasetName": "work_progress",
        "Code": "TEST",
        "Occurrences": 2,
        "Detail": "A résumé #野  ",
    }


@pytest.fixture
def fresh(monkeypatch):
    # Local registration cannot enable even a partial table in a later test.
    registry = dict(model._writers())
    monkeypatch.setattr(model, "_writers", lambda: registry)
    return registry


def test_stage_06_registers_census_columns_without_inventing_qa_or_calendar():
    rows = model.projection_rows(INSTANCE)
    assert rows == {}
    manifest = model.projection_manifest(rows)
    assert manifest.tables == ()
    assert len(manifest.deferred_tables) == 35
    assert "focus.TeamInference" not in manifest.deferred_tables
    assert "focus.SnapshotJob" in manifest.deferred_tables
    assert "focus.SnapshotAircraft" in manifest.deferred_tables
    assert manifest.sha256 == sha256(canonical_bytes(manifest)).hexdigest()
    model.verify_projections(rows, SNAPSHOT, manifest)


def test_two_providers_complete_a_table_and_do_not_project_scenarios(fresh):
    writer = model.register_projection(NOTE, ("SnapshotId", "NoteSeq"))

    def first(snapshot):
        return {(snapshot.id, 1): {"Code": "TEST", "Occurrences": 2}}

    def second(snapshot):
        return {(snapshot.id, 1): {"DatasetName": "work_progress", "Detail": note()["Detail"]}}

    model.register_columns(NOTE, first)
    assert model.projection_rows(INSTANCE) == {}
    model.register_columns(NOTE, second)
    assert writer.column_providers == [first, second]
    rows = model.projection_rows(INSTANCE)
    assert list(rows) == [NOTE]
    assert all(rows[NOTE][0][key] == value for key, value in note().items())
    assert model.projection_manifest(rows).tables[0].rows == 1
    assert model.projection_rows(SimpleNamespace(namespace="SCENARIO")) == {}
    with pytest.raises(SqlError, match="DUPLICATE_PROJECTION"):
        model.register_projection(NOTE, writer.key_columns)
    with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_PROVIDER"):
        model.register_columns(NOTE, first)


def test_zero_row_table_needs_explicit_ownership(fresh):
    model.register_projection(NOTE, ("SnapshotId", "NoteSeq"))

    def empty(_):
        return {}

    model.register_columns(NOTE, empty)
    assert model.projection_rows(INSTANCE) == {}
    empty.columns = ("DatasetName", "Code", "Occurrences", "Detail")
    rows = model.projection_rows(INSTANCE)
    assert rows == {NOTE: []}
    digest = model.projection_manifest(rows).tables[0]
    assert digest.rows == 0 and digest.sha256 == sha256().hexdigest()


@pytest.mark.parametrize(
    ("extra", "error"),
    [
        ({(SNAPSHOT, 1): {"Code": "X"}}, "PROJECTION_COLUMN_CONFLICT"),
        ({(SNAPSHOT, 1): {"Other": "X"}}, "PROJECTION_COLUMN_CONFLICT"),
        ({(SNAPSHOT, 2): {"Detail": "X"}}, "PROJECTION_KEY_MISMATCH"),
    ],
)
def test_mappers_cannot_override_columns_or_drop_rows(fresh, extra, error):
    model.register_projection(NOTE, ("SnapshotId", "NoteSeq"))
    model.register_columns(NOTE, lambda _: {(SNAPSHOT, 1): {"Code": "TEST"}})
    model.register_columns(NOTE, lambda _: extra)
    with pytest.raises(SqlError, match=error):
        model.projection_rows(INSTANCE)


def test_census_mappers_preserve_exact_ids_and_all_duplicate_ordinals():
    key = JobKey("DEMO", "787", 1301, " SOI ", None, None, None, None)
    job = CensusJob(key, key.id, 2, StatusClass.UNKNOWN, "QUARANTINED", ("DUPLICATE_SOURCE_KEY",))
    snapshot = SimpleNamespace(
        id=SNAPSHOT,
        site="DEMO",
        program="787",
        master_dataset_id="DS-" + "a" * 64,
        customer_by_line={},
        job_facts={job.job_id: SimpleNamespace(ordinals=(1, 3))},
        census=SimpleNamespace(
            lines=(1301,),
            jobs={key: job},
            model_by_line={},
            excluded={1301: "review"},
            status_counts={1301: {"COMPLETE ": 1, "Complete": 1}},
        ),
    )
    aircraft = census_aircraft(snapshot)[SNAPSHOT, 1301]
    assert aircraft["ScopeAdmission"] == "EXCLUDE" and aircraft["ScopeReason"] == "review"
    assert (aircraft["SourceRows"], aircraft["CensusJobs"], aircraft["DuplicateSourceRows"]) == (
        2,
        1,
        1,
    )
    assert strict_loads(aircraft["StatusCountsJson"]) == snapshot.census.status_counts[1301]
    row = census_jobs(snapshot)[SNAPSHOT, key.id]
    assert row["Soi"] == " SOI "
    assert row["Description"] is row["Team"] is row["SourceStatus"] is None
    assert row["StatusClass"] == "UNKNOWN"
    assert row["SourceEvidenceRef"] == snapshot.master_dataset_id + "#1,3"
    assert set(row) == set(census_jobs.columns)
    assert set(aircraft) == set(census_aircraft.columns)
    assert "Disposition" not in row and "CalendarStatus" not in aircraft


def test_fixture_tokens_and_typed_values_match_whether_or_not_reordered():
    rate = {
        "SnapshotId": SNAPSHOT,
        "LineNumber": 1301,
        "Status": "KNOWN",
        "Authority": "ASSUMED",
        "Curve": "LINEAR",
        "CapPolicy": "UNCAPPED",
        "DueBasis": "CS744",
        "DailyRateCentsDisplay": Decimal("145.2"),
        "MappingRevisionId": UUID(int=2),
        "DueProxyDate": date(2026, 10, 28),
        "DueUtc": datetime(2026, 10, 29, 0, tzinfo=timezone(timedelta(hours=-4))),
    }
    wire = {
        **rate,
        "DailyRateCentsDisplay": "145.20",
        "MappingRevisionId": str(UUID(int=2)),
        "DueProxyDate": "2026-10-28",
        "DueUtc": "2026-10-29T04:00:00Z",
    }
    rows = {NOTE: [note(20), note(1)], ECON: [rate]}
    stored = {ECON: [wire], NOTE: [dict(reversed(note(1).items())), note(20)]}
    manifest = model.projection_manifest(rows)
    encoded = model.projection_fixture_rows(rows)
    assert encoded[ECON][0]["DueUtc"] == "2026-10-29T04:00:00Z"
    assert encoded[ECON][0]["MappingRevisionId"] == str(UUID(int=2))
    model.verify_projections(strict_loads(canonical_bytes(encoded)), SNAPSHOT, manifest)
    assert model.projection_manifest(stored) == manifest
    assert manifest.tables[0].table == ECON
    model.verify_projections(stored, SNAPSHOT, manifest)
    wire["DueUtc"] = datetime(2026, 10, 29, 4, 0, 0, 1, tzinfo=UTC)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        model.verify_projections(stored, SNAPSHOT, manifest)


@pytest.mark.parametrize(
    "damaged",
    [
        {},
        {NOTE: []},
        {NOTE: [note(2)]},
        {NOTE: [note(), note()]},
        {NOTE: [{**note(), "Detail": note()["Detail"].rstrip()}]},
        {NOTE: [{**note(), "Occurrences": None}]},
        {NOTE: [{**note(), "SnapshotId": "SNP-" + "1" * 64}]},
        {NOTE: [note()], ECON: []},
    ],
)
def test_missing_extra_mutated_or_duplicate_rows_never_verify(damaged):
    manifest = model.projection_manifest({NOTE: [note()]})
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        model.verify_projections(damaged, SNAPSHOT, manifest)


def test_manifest_checked_before_any_batch_and_no_retry(monkeypatch):
    rows = {NOTE: [note()]}
    manifest = model.projection_manifest(rows)
    bulk = Mock(side_effect=SqlError("SQL_UNAVAILABLE", 1205))
    monkeypatch.setattr(model, "bulk_insert", bulk)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        model.write_projections(Mock(), SNAPSHOT, {NOTE: [note(4)]}, manifest)
    bulk.assert_not_called()
    with pytest.raises(SqlError, match="SQL_UNAVAILABLE"):
        model.write_projections(Mock(), SNAPSHOT, rows, manifest)
    bulk.assert_called_once()
    assert bulk.call_args.kwargs["common_id"] == SNAPSHOT
    assert bulk.call_args.kwargs["batch_rows"] == 10000


def test_sql_verification_rehashes_every_column_and_checks_deferred_counts():
    manifest = model.projection_manifest({NOTE: [note()]})
    counts = tuple(int(name == NOTE) for name in model._keys())
    record = tuple(note().get(name) for name in model._layout(NOTE)[0])

    class Cursor:
        def __init__(self, *, sha=manifest.sha256, observed=counts, values=record):
            self.answers = iter([(sha, "FIXTURE"), observed])
            self.values = values

        def execute(self, sql, params):
            assert SNAPSHOT not in sql and all(value == SNAPSHOT for value in params)

        def fetchone(self):
            return next(self.answers)

        def __iter__(self):
            return iter([self.values])

    model.verify_projections(Cursor(), SNAPSHOT, manifest)
    for cursor in (
        Cursor(sha="b" * 64),
        Cursor(observed=(1, *counts[1:])),
        Cursor(values=(*record[:-1], "altered")),
        Cursor(values=record[:-1]),
        Cursor(values=(None, *record[1:])),
    ):
        with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
            model.verify_projections(cursor, SNAPSHOT, manifest)


def test_dependencies_and_allowlist():
    tables = tuple(model._keys())
    assert tables[: len(S05_INSERT_ORDER)] == S05_INSERT_ORDER
    assert tables.index("focus.SnapshotRequirementBundle") < tables.index(
        "focus.SnapshotJobRequirement"
    )
    with pytest.raises(SqlError, match="OBJECT_NOT_ALLOWLISTED"):
        model.projection_manifest({"focus.PublishedPlan": []})
    with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_KEY"):
        model.projection_manifest({NOTE: [note(), note()]})


def test_wall_times_keep_clock_readings_without_guessing_a_zone():
    table = "focus.SnapshotShift"
    start = datetime(2026, 11, 1, 1, 30)
    row = {
        "SnapshotId": SNAPSHOT,
        "ShiftId": "DEMO-DST",
        "Site": "DEMO",
        "ShiftDate": start.date(),
        "ShiftNumber": 1,
        "TimeZone": "America/New_York",
        "StartLocal": start,
        "StartUtc": datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
        "EndUtc": datetime(2026, 11, 1, 14, 30, tzinfo=UTC),
        "WallMinutes": 480,
        "NominalRegularMinutes": 480,
        "OpenRegularMinutes": 480,
        "RegularCapMinutes": 480,
        "NoStartCutoffCoord": 460,
        "NoStartCutoffUtc": datetime(2026, 11, 1, 14, 10, tzinfo=UTC),
        "RegularWindowsJson": "[]",
        "ProtectedWindowsJson": "[]",
        "OtMaxMinutes": 0,
        "DstAdjusted": True,
    }
    rows = {table: [row]}
    manifest = model.projection_manifest(rows)
    stored = model.projection_fixture_rows(rows)
    assert stored[table][0]["StartLocal"] == "2026-11-01T01:30:00"
    assert stored[table][0]["StartUtc"] == "2026-11-01T05:30:00Z"
    model.verify_projections(stored, SNAPSHOT, manifest)
    cursor = Mock()
    cursor.fetchone.side_effect = [(1, 1), (1,)]
    model.write_projections(cursor, SNAPSHOT, rows, manifest)
    values = strict_loads(cursor.execute.call_args.args[1][1])[0]
    assert "2026-11-01T01:30:00" in values and "2026-11-01T05:30:00" in values
    row["StartLocal"] = row["StartUtc"]
    with pytest.raises(SqlError, match="INVALID_WALL_TIME"):
        model.projection_manifest(rows)
