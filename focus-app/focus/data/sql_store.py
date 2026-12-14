"""Isolated SQL transactions. Only scoped dashboard reads can reuse an idle connection."""

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from threading import get_ident
from typing import Any

from focus.codec import canonical_bytes
from focus.data.sql import SqlCatalog, SqlConnectionFactory, SqlError, sql_error


class _ReadSession:
    """One idle slot. No sharing between requests, threads, stores or nested transactions."""

    def __init__(self, store):
        self.store = store
        self.thread = get_ident()
        self.idle = None


_session: ContextVar[_ReadSession | None] = ContextVar("focus_dashboard_sql", default=None)


@contextmanager
def dashboard_reads(store):
    """Reuse successful connections for sequential reads in one synchronous dashboard operation."""
    if not isinstance(store, SqlStore):
        yield
        return
    scope = _ReadSession(store)
    token = _session.set(scope)
    try:
        yield
    finally:
        _session.reset(token)
        scope.store = None
        if scope.idle is not None:
            with suppress(Exception):
                scope.idle.close()
            scope.idle = None


class SqlStore:
    """A failure during COMMIT may have an unknown outcome. Reconcile by immutable key."""

    def __init__(self, factory: SqlConnectionFactory, catalog: SqlCatalog | None = None) -> None:
        self.factory = factory
        if factory.settings.sql_driver != "pymssql":
            # This repository layer currently uses only the %s binding convention.
            raise SqlError("SQL_DRIVER_UNSUPPORTED")
        self.catalog = catalog or SqlCatalog(factory.settings.app_root, factory.settings.sql_placement)

    def resolve(self, name: str) -> str:
        return self.catalog.resolve(name)

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        scope = _session.get()
        if scope is not None and (scope.store is not self or scope.thread != get_ident()):
            scope = None
        if scope is not None and scope.idle is not None:
            conn, scope.idle = scope.idle, None
        else:
            conn = self.factory.connect()
        reuse = False
        cursor = None
        try:
            cursor = conn.cursor()
            cursor.execute("SET NOCOUNT ON; SET XACT_ABORT ON")
            yield cursor
            conn.commit()
            reuse = True
        except BaseException as exc:
            # A THROW may already have rolled back the outer transaction.
            with suppress(Exception):
                conn.rollback()
            if isinstance(exc, SqlError) or not isinstance(exc, Exception):
                raise
            if type(exc).__module__.split(".")[0] not in ("pymssql", "_mssql", "pyodbc"):
                raise
            failure = sql_error(exc)
        else:
            return
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:  # noqa: BLE001 - discard the session on cleanup failure
                    reuse = False
            if reuse and scope is not None and scope.store is self and scope.idle is None:
                scope.idle = conn
            else:
                with suppress(Exception):
                    conn.close()
        raise failure


def require_exact_scope(
    cur,
    store: SqlStore,
    table: str,
    scope: str,
    *,
    purpose: str | None = None,
    series_key: str | None = None,
    dedupe_keys: tuple[str, ...] | None = None,
) -> None:
    """Reject collation aliases before a scoped write, including the first writer race.

    Take the same key-range update lock as the versioned operation in this
    transaction. An equality predicate alone can match case or padding variants.
    """
    if table not in {
        "focus.SourceHead",
        "focus.PlanHead",
        "focus.ObservationHead",
        "focus.EvaluationHead",
        "focus.Event",
    }:
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    if table == "focus.Event":
        # Seek only the incoming dedupe keys. A full history scan would retain
        # locks on unrelated events for the duration of every ingestion.
        if dedupe_keys is None:
            raise SqlError("INVALID_EVENT_KEYS")
        cur.execute(
            f"SELECT TOP (1) 1 FROM {store.resolve(table)} e WITH (UPDLOCK,HOLDLOCK) "
            "JOIN OPENJSON(%s) WITH (DedupeKey varchar(256) '$') d ON e.DedupeKey=d.DedupeKey "
            "WHERE e.ScopeKey=%s AND (CONVERT(varbinary(256),e.ScopeKey)<>%s "
            "OR CONVERT(varbinary(256),e.DedupeKey)<>CONVERT(varbinary(256),d.DedupeKey))",
            (canonical_bytes(dedupe_keys).decode(), scope, bytearray(scope.encode("utf-16-le"))),
        )
        if cur.fetchone() is not None:
            raise SqlError("SCOPE_MISMATCH")
        return
    columns = "ScopeKey"
    predicate = "ScopeKey=%s"
    key = (scope,)
    if table == "focus.PlanHead":
        if purpose not in ("EXECUTABLE", "FORECAST"):
            raise SqlError("PURPOSE_NOT_PUBLISHABLE")
        columns += ",Purpose"
        predicate += " AND Purpose=%s"
        key += (purpose,)
    elif table == "focus.EvaluationHead":
        if series_key is None:
            raise SqlError("INVALID_SERIES_KEY")
        columns += ",SeriesKey"
        predicate += " AND SeriesKey=%s"
        key += (series_key,)
    cur.execute(
        f"SELECT {columns} FROM {store.resolve(table)} WITH (UPDLOCK,HOLDLOCK) WHERE {predicate}",
        key,
    )
    row = cur.fetchone()
    if row is not None and row != key:
        raise SqlError("SCOPE_MISMATCH")
