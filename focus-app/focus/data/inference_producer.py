"""Derive labels inside the source cut, then verify the procedure's own readback."""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, timedelta
from time import sleep
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.data.connection import SqlError, sql_error
from focus.data.fixture_store import FixtureStore
from focus.data.registry import REGISTRY
from focus.data.source_sql import require_landing_snapshot
from focus.data.sourcetime import parse_datetime
from focus.data.sql_store import SqlStore
from focus.data.team_inference import (
    ALGORITHM_VERSION,
    InferenceRow,
    inference_window,
    readback_sha,
    reference_inference,
)

_PROCEDURE = "focus.usp_InferMechanicTeams"
_CLOCK = "clock_observations"
_MISMATCH = "DATASET_HASH_MISMATCH: team_inference readback differs from @ResultSha"


def _instant(value):
    if value is None:
        return None
    stamp = parse_datetime(value)
    return stamp.astimezone(UTC) if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)


def _transaction_alive(conn):
    with closing(conn.cursor()) as cursor:
        cursor.execute("SELECT @@TRANCOUNT, XACT_STATE()")
        return cursor.fetchone() == (1, 1)


def _execute(conn, proc, params):
    with closing(conn.cursor()) as cursor:
        cursor.execute(
            f"DECLARE @n int, @sha char(64); EXEC {proc} %s,%s,%s,%s,@n OUTPUT,@sha OUTPUT; "
            "SELECT @n,@sha,@@TRANCOUNT,XACT_STATE()",
            params,
        )
        fields = tuple(col[0] for col in cursor.description or ())
        if fields != REGISTRY["team_inference"].projection:
            raise SqlError("SCHEMA_DRIFT")
        rows = [
            InferenceRow.from_row(dict(zip(fields, values, strict=True)))
            for values in cursor.fetchall()
        ]
        if not cursor.nextset():
            raise SqlError("DATASET_HASH_MISMATCH")
        output = cursor.fetchall()
        if len(output) != 1 or len(output[0]) != 4 or cursor.nextset():
            raise SqlError("DATASET_HASH_MISMATCH")
        count, digest, depth, state = output[0]
        if (depth, state) != (1, 1):
            raise SqlError("SOURCE_SNAPSHOT_REQUIRED")
        return rows, count, digest


def _sql(store, run, local_date, days):
    # This must be the same dedicated transaction that read the clock receipt
    # and its rows. A new connection (even with the same cutoff) is unsafe.
    conn = run.connection
    proc = store.resolve(_PROCEDURE)
    params = (run.run_id, local_date.isoformat(), days, ALGORITHM_VERSION)
    for attempt in range(2):
        try:
            if not _transaction_alive(conn):
                raise SqlError("SOURCE_SNAPSHOT_REQUIRED")
            return _execute(conn, proc, params)
        except Exception as exc:
            if not isinstance(exc, SqlError) and type(exc).__module__.split(".")[0] not in {
                "pymssql",
                "_mssql",
                "pyodbc",
            }:
                raise
            error = sql_error(exc)
        # XACT_ABORT may already have killed the transaction after THROW.
        # Retry once only when this same snapshot remains committable (ST-04).
        if error.number != 51205 or attempt or not _transaction_alive(conn):
            raise error
        sleep(2)


def produce_team_inference(store, run, policy):
    from focus.data.acquisition import DerivedCapture

    status = run.capture_status(_CLOCK)
    if status not in ("ROWS", "CERTIFIED_EMPTY"):
        return DerivedCapture.not_probed(f"DEPENDENCY {_CLOCK} {status}")
    if run.run.status != "CAPTURING":
        raise SqlError("TEAM_INFERENCE_RUN_NOT_CAPTURING", 51204)
    cutoff = run.cutoff_utc
    local_date = cutoff.astimezone(ZoneInfo(site_timezone(policy))).date()
    days = inference_window(policy)
    snapshot = require_landing_snapshot(run.connection) if isinstance(store, SqlStore) else None
    clock = run.read_capture(_CLOCK)
    if clock.status != status:
        raise SqlError("DATASET_READBACK_INVALID")
    try:
        covered = _instant(clock.receipt.get("covered_through_utc"))
        if snapshot is not None:
            rows, count, digest = _sql(store, run, local_date, days)
        elif isinstance(store, FixtureStore):
            # P07-18: HR is an optional procedure-only reference, never a captured dataset.
            rows = reference_inference(
                clock.rows,
                (),
                run.read_capture("dept_team_skill_ref").rows,
                run.read_capture("mech_team_inferred").rows,
                cutoff=cutoff,
                cutoff_local_date=local_date,
                window_days=days,
                covered_through=covered,
            )
            count, digest = len(rows), readback_sha(rows)
        else:
            raise SqlError("REPOSITORY_UNAVAILABLE")
        if (
            len(rows) != count
            or readback_sha(rows) != digest
            or len({row.person_key for row in rows}) != count
            or any(
                row.algorithm_version != ALGORITHM_VERSION
                or row.evidence_covered_through != covered
                or row.window_end != cutoff
                or row.window_start != cutoff - timedelta(days=days)
                for row in rows
            )
        ):
            raise SqlError("DATASET_HASH_MISMATCH")
        data = [row.to_row() for row in rows]
    except SqlError as error:
        if snapshot is not None:
            snapshot.discard = True
        if error.code in {
            "SOURCE_SNAPSHOT_REQUIRED",
            "SQL_UNAVAILABLE",
            "REPOSITORY_UNAVAILABLE",
            "TEAM_INFERENCE_RUN_NOT_FOUND",
            "TEAM_INFERENCE_RUN_NOT_CAPTURING",
        }:
            raise
        return DerivedCapture.failed(_MISMATCH if error.code == "DATASET_HASH_MISMATCH" else error.code)
    except (KeyError, ValueError, TypeError, OverflowError) as error:
        if snapshot is not None:
            snapshot.discard = True
        if str(error) == "TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS":
            return DerivedCapture.failed(str(error))
        return DerivedCapture.failed("SOURCE_VALUE_INVALID")
    return DerivedCapture.rows(
        data,
        receipt={
            "derived": True,
            "procedure": _PROCEDURE,
            "algorithm_version": ALGORITHM_VERSION,
            "algorithm": ALGORITHM_VERSION,
            "rows_written": count,
            "result_sha": digest,
            "cutoff_local_date": local_date.isoformat(),
        },
    )
