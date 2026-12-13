"""Scope-checked source run headers for reads. Never open captures or the snapshot."""

from focus.data.fixture_store import SOURCE_HEADER_FIELDS, FixtureStore
from focus.ids import require_id


def source_headers(store, scope, run_id):
    require_id(run_id, "RUN")
    if isinstance(store, FixtureStore):
        return store.source_headers(scope, run_id)
    with store.transaction() as cur:
        cur.execute(
            f"SELECT ScopeKey,SourceRunId FROM {store.resolve('focus.SourceRun')} WITH (HOLDLOCK) "
            "WHERE ScopeKey=%s AND SourceRunId=%s",
            (scope, run_id),
        )
        if cur.fetchone() != (scope, run_id):
            return None
        cur.execute(
            "SELECT DatasetName,SourceObject,Mandatory,ReceiptStatus,RowsCaptured,"
            f"FreshnessHours,SourceTimezone FROM {store.resolve('focus.SourceDataset')} "
            "WHERE SourceRunId=%s ORDER BY DatasetName",
            (run_id,),
        )
        datasets = [dict(zip(SOURCE_HEADER_FIELDS, row, strict=True)) for row in cur]
        cur.execute(
            f"SELECT GapCode,COUNT_BIG(*) FROM {store.resolve('focus.ReadinessGap')} "
            "WHERE SourceRunId=%s GROUP BY GapCode",
            (run_id,),
        )
        gaps = dict(cur)
    return {"datasets": datasets, "gap_counts": gaps}
