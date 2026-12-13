"""P-05 and R12b-01. Exercise the Python adapter as real SQL principals."""

import os
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from focus.clock import FixedClock
from focus.config import load_settings
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.retention import run
from focus.runtime import build_services
from tests.sql.test_pipeline_grants import principals  # noqa: F401


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_scoped_retention_receipts_before_league_setup(_disposable, principals, tmp_path):  # noqa: F811
    scope = "SITE=" + uuid4().hex
    cfg = load_settings(
        {"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "retention", "FOCUS_SCOPE_KEY": scope}
    )
    services = build_services(cfg, repositories=RuntimeRepositories(principals["retention"]))
    # In the pipeline the source worker registers the planning policy first.
    # A league does not yet need to exist for ALL to produce both receipts.
    RuntimeRepositories(principals["source"]).sources.register(services.policies.planning)
    for name in ("gridiron", "app"):
        wrong = replace(services, repositories=RuntimeRepositories(principals[name]))
        with pytest.raises(SqlError, match="SQL_PERMISSION_DENIED"):
            run(wrong, "GRIDIRON_PLAYER_EVIDENCE", True, key="denied")
    later = replace(services, clock=FixedClock(services.clock.now() + timedelta(days=1)))
    seen = set()
    for apply in (False, True):
        result = run(services, apply=apply, key="test")
        assert result == run(later, apply=apply, key="test")
        assert len(result.receipts) == 6
        assert result.eligible == result.deleted == 0
        for receipt, kind, days in zip(
            result.receipts[-2:],
            ("GRIDIRON_REPLAY", "GRIDIRON_PLAYER_EVIDENCE"),
            (800, 400),
            strict=True,
        ):
            assert receipt.kind == kind and receipt.applied == apply
            assert receipt.policy_id == services.policies.planning.policy_id
            assert (
                receipt.details["gridiron_policy_id"] == "GPO-" + services.policies.gridiron.content_sha
            )
            assert receipt.details["keep_days"] == days
            assert len(receipt.details["request"]) == 64
            assert receipt.cutoff_utc == services.clock.now() - timedelta(days=days)
            seen.add(receipt.id)
    assert len(seen) == 4
    with _disposable.transaction() as cur:
        cur.execute(
            """
            SELECT a.EntityId, a.EventKind, r.Kind, r.Applied
            FROM gridiron.Audit a JOIN focus.RetentionRun r ON r.RetentionRunId=a.RequestId
            WHERE a.ScopeKey=%s AND a.EntityKind='Retention'
        """,
            (scope,),
        )
        rows = cur.fetchall()
    assert len(rows) == 4 and {row[0] for row in rows} == seen
    for _, event, kind, applied in rows:
        name = "REPLAYS" if kind == "GRIDIRON_REPLAY" else "EVIDENCE"
        assert event == name + ("_PURGED" if applied else "_PREVIEW")
