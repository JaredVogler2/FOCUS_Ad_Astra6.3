"""D-21/D-24/D-25. Retention must preserve authoritative history and scoped heads."""

import re
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.projections import _keys
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.retention import run
from focus.runtime import build_services

ROOT = Path(__file__).resolve().parents[2]


def _services(tmp_path):
    return build_services(
        load_settings({"FOCUS_ROLE": "retention", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    )


def test_static_purge_statements_follow_reverse_projection_order():
    # Static access preserves SQL ownership chaining under the restricted role.
    text = (ROOT / "sql/programmability/09_retention.sql").read_text()
    expected = list(reversed(_keys()))
    for operation in ("DELETE x", "SELECT @eligible\\+=COUNT_BIG\\(\\*\\)"):
        assert re.findall(operation + r" FROM (focus\.Snapshot\w+) x JOIN #snapshots", text) == expected
    assert "sp_executesql" not in text


def test_history_safe_preview_grace_and_recovery(tmp_path):
    services = _services(tmp_path)
    scope = services.settings.scope_key
    store = services.repositories.plans.store
    now = services.clock.now()
    long_ago = (now - timedelta(days=120)).isoformat()
    recent = (now - timedelta(minutes=5)).isoformat()
    old_enough = (now - timedelta(minutes=61)).isoformat()
    with store.transaction("publication:" + scope) as doc:
        doc["models"] = {}
        doc["plans"] = {}
        doc["stages"] = {}
        for key in ("head", "recent", "expired", "accepted"):
            doc["plans"][key] = {
                "id": key,
                "accepted_at": recent if key == "accepted" else long_ago,
                "stage_id": key,
                "projection_manifest_sha": "a",
            }
            doc["stages"][key] = {"source": key}
            doc["models"][key] = {
                "manifest": {"sha": "a"},
                "rows": {
                    "PlanAssignment": [1],
                    "PlanDuty": [2],
                    "PlanAircraftOutcome": [3],
                    "CommitmentResult": [4],
                },
            }
        doc["heads"] = {"EXECUTABLE": {"plan_id": "head", "version": 3, "accepted_at": long_ago}}
        doc["history"] = {
            "EXECUTABLE": [
                {"previous_plan_id": "recent", "finalized_at": recent},
                {"previous_plan_id": "expired", "finalized_at": old_enough},
            ]
        }
        doc["goals"] = {"keep": {"goal_id": "keep"}}
    with store.transaction("twin:" + scope) as doc:
        doc["builds"] = {"t": {"built_at": long_ago}, "active": {"built_at": long_ago}}
        doc["cells"] = {
            "a": {"built_at": long_ago, "twin_key": "t"},
            "b": {"built_at": recent, "twin_key": "active"},
        }
    with store.transaction("history:" + scope) as doc:
        doc["evidence"] = {k: {"purge_after": old_enough, "created": long_ago} for k in ("1", "2")}
        doc["evaluations"] = {k: {"value": {"kind": "GOAL", "evidence_sha": k}} for k in ("1", "2")}
        doc["jobs"] = {"1": {"1": {"outcome": "done"}}}
    with store.transaction("source-head:" + scope) as doc:
        doc["head"] = {"run_id": "source"}
    for source in ("head", "accepted", "expired", "source"):
        sid = digest_id("SNP", source)
        with store.transaction("snapshot-index:" + scope) as doc:
            doc.setdefault("snapshots", {})[sid] = {"source": source, "created": long_ago}
        with store.transaction("artifact:" + sid) as data:
            data.update(
                scope=scope,
                fields={"Namespace": "FIXTURE", "SourceRunId": source},
                gzip="kept",
                rows={"focus.SnapshotAircraft": [1]},
            )
    preview = run(services)
    assert preview.eligible == 6 and preview.deleted == 0
    assert dict(preview.excluded_legacy_days)["source_rows"] == 400
    assert len(preview.receipts) == 6 and all(not r.applied for r in preview.receipts)
    assert [r.kind for r in preview.receipts[-2:]] == ["GRIDIRON_REPLAY", "GRIDIRON_PLAYER_EVIDENCE"]
    assert store.get("publication:" + scope)["models"]["expired"]["rows"]["PlanAssignment"] == [1]
    applied = run(services, apply=True, key="current")
    assert applied.eligible == applied.deleted == 6
    assert applied == run(
        replace(services, clock=FixedClock(now + timedelta(days=1))), apply=True, key="current"
    )
    assert run(services, apply=True, key="next").deleted == 0
    doc = store.get("publication:" + scope)
    assert "keep" in doc["goals"]
    for key, model in doc["models"].items():
        assert bool(model["rows"]["PlanAssignment"]) == (key != "expired")
        assert model["rows"]["PlanAircraftOutcome"] == [3] and model["rows"]["CommitmentResult"] == [4]
        assert bool(model["manifest"].get("purged_at")) == (key == "expired")
    assert set(store.get("twin:" + scope)["builds"]) == {"active"}
    assert set(store.get("history:" + scope)["evidence"]) == {"2"}
    for source in ("head", "accepted", "expired", "source"):
        data = store.get("artifact:" + digest_id("SNP", source))
        assert bool(data["rows"]) == (source != "expired") and data["gzip"] == "kept"
    assert canonical_bytes(preview) != canonical_bytes(applied)


def test_forbidden_requests_leave_no_receipts(tmp_path):
    app = _services(tmp_path)
    for cfg, code in (
        (replace(app.settings, role="app"), "RETENTION_ROLE_REQUIRED"),
        (replace(app.settings, mode="live"), "DISPOSABLE_REPLICA_REQUIRED"),
    ):
        with pytest.raises(SqlError, match=code):
            run(replace(app, settings=cfg), apply=True)
    for kind in ("SOURCE_ROWS", "TEAM_INFERENCE", "DURATION_EVIDENCE", "CANDIDATE"):
        with pytest.raises(SqlError, match="INVALID_RETENTION_REQUEST"):
            run(app, kind, True)
    wrong = replace(app.settings, sql_host="example.invalid", sql_database="FOCUS_VERIFY")
    store = SqlStore(SqlConnectionFactory(wrong))
    with pytest.raises(SqlError, match="DISPOSABLE_REPLICA_REQUIRED"):
        run(replace(app, repositories=RuntimeRepositories(store)), apply=True)
    assert not app.repositories.plans.store.path.exists()
