"""Open the configured fixture repository and authorize its identity before reading a payload."""

from focus.config import Settings
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore


def fixture_store(cfg: Settings) -> FixtureStore | SqlStore | None:
    if cfg.mode != "fixture":
        return None
    if cfg.sql_configured:
        if (cfg.sql_host, cfg.sql_port, cfg.sql_database) != ("127.0.0.1", 16393, "FOCUS_VERIFY"):
            return None
        return SqlStore(SqlConnectionFactory(cfg))
    return FixtureStore(cfg.runtime_dir / cfg.scenario_id)


def in_scope(store, scope, identity, *, snapshot):
    if isinstance(store, FixtureStore):
        if snapshot:
            return store.get("artifact:" + identity).get("scope") == scope
        return store.get("source:" + identity).get("run", {}).get("scope") == scope
    source = store.resolve("focus.SourceRun")
    sql = f"SELECT r.ScopeKey FROM {source} r "
    if snapshot:
        sql += f"JOIN {store.resolve('focus.Snapshot')} s ON s.SourceRunId=r.SourceRunId WHERE s.SnapshotId=%s "
    else:
        sql += "WHERE r.SourceRunId=%s "
    with store.transaction() as cur:
        cur.execute(sql + "AND r.ScopeKey=%s AND r.Mode='FIXTURE'", (identity, scope))
        return cur.fetchone() == (scope,)
