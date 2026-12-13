"""Stage 20 operator status keeps inputs private and leaves durable state untouched."""

from dataclasses import replace
from hashlib import sha256

import pytest

from focus import commands
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import Pipelines
from focus.orchestration import Pipeline
from focus.pipeline_source import create_request
from focus.preflight import preflight
from focus.runtime import build_services


def _digest(root):
    return {
        p.relative_to(root): sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()
    }


def test_status_no_runtime_side_effects(tmp_path, monkeypatch):
    path = tmp_path / "fresh"
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(path))
    first = commands.status([])
    assert first["status"] == "ok" and first["heads"] == {
        "source": None,
        "executable": None,
        "forecast": None,
    }
    assert first["latest_pipeline"] is None
    assert first == commands.status([])
    assert not path.exists()


def test_status_latest_scoped_commit_only(tmp_path, monkeypatch):
    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    svc = build_services(cfg)
    req = create_request(svc, "private-source-key")
    pipeline = Pipeline(svc, req)
    assert pipeline.run_role()["status"] == "ok"
    store = svc.repositories.sources.store
    repo = Pipelines(store)
    report = repo.status(req.scope, req.pipeline_id)
    assert report["source_run_id"]
    # Put forbidden fields outside the small public projection.
    report["objective"] = {"EXECUTABLE": {"private": "private-objective"}}
    report["window"]["raw"] = "private-extra"
    report["engineering"]["raw"] = "private-extra"
    repo.save_status(req.scope, req.pipeline_id, report)
    saved = _digest(tmp_path)
    original = FixtureStore.get

    def read(self, slot):
        assert slot.startswith(("source-head:", "pipelines:")), slot
        return original(self, slot)

    monkeypatch.setattr(FixtureStore, "get", read)
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    result = commands.status([])
    assert (
        result["status"] == "ok"
        and result["heads"]["source"]["source_run_id"] == report["source_run_id"]
    )
    assert result["heads"]["forecast"] is None and result["heads"]["executable"] is None
    summary = result["latest_pipeline"]
    assert summary["state"] == "in_progress" and summary["part"] == "plan"
    assert summary["pipeline_id"] == req.pipeline_id
    assert summary["window"]["within_budget"] is None
    assert summary["window"]["data_cut_utc"] == report["window"]["data_cut_utc"]
    assert summary["engineering"]["within_target"] is None
    assert summary["readiness_gaps"] == report["readiness_gaps"]
    assert b"private-" not in canonical_bytes(result)
    assert result == commands.status([])
    monkeypatch.setenv("FOCUS_SCOPE_KEY", "another-scope")
    assert commands.status([])["latest_pipeline"] is None
    assert commands.status([])["heads"]["source"] is None
    assert _digest(tmp_path) == saved


def test_status_refuses_remapped_report(tmp_path):
    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    svc = build_services(cfg)
    req = create_request(svc, "private-key")
    pipeline = Pipeline(svc, req)
    pipeline.ensure_pipeline()
    assert commands._runtime_status(cfg)["latest_pipeline"]["state"] is None
    with svc.repositories.sources.store.transaction("pipelines:" + req.scope) as doc:
        run = doc["runs"][req.pipeline_id]
        raw = canonical_bytes(
            {"scope": "other", "pipeline_id": req.pipeline_id, "secret": "private-value"}
        )
        run.update(report=raw.hex(), report_sha=sha256(raw).hexdigest())
    result = commands._runtime_status(cfg)
    assert result["status"] == "unavailable" and result["code"] == "STORE_UNAVAILABLE"
    assert "private" not in repr(result)


@pytest.mark.parametrize(
    "role", ["source", "app", "stager", "signer", "evaluator", "gridiron", "retention"]
)
def test_preflight_configured_pipeline_role(role, tmp_path):
    cfg = load_settings({"FOCUS_ROLE": role, "FOCUS_RUNTIME_DIR": str(tmp_path / "fresh")})
    result = preflight(role, settings=cfg)
    assert result.status == "ok"
    check = next(c for c in result.checks if c["name"] == "pipeline_role")
    assert check["expected_sql_role"].startswith("focus_")
    other = preflight("web", settings=cfg)
    assert other.status == "error" and other.code == "ROLE_MISMATCH"
    other = preflight(role, settings=replace(cfg, role="web"))
    assert other.status == "error" and other.code == "ROLE_MISMATCH"
    assert not (tmp_path / "fresh").exists()


def test_preflight_does_not_probe_unapproved_target(monkeypatch):
    values = {
        "FOCUS_ROLE": "app",
        "FOCUS_SQL_HOST": "example.invalid",
        "FOCUS_SQL_USER": "demo",
        "FOCUS_SQL_PASSWORD": "never-print-me",
    }
    from focus.data.connection import SqlConnectionFactory

    monkeypatch.setattr(
        SqlConnectionFactory, "connect", lambda *_: pytest.fail("unexpected connection")
    )
    result = preflight("app", probe_sql=True, settings=load_settings(values))
    assert result.status == "unavailable" and result.code == "SQL_PROBE_UNAVAILABLE"
    assert "never-print-me" not in repr(result.as_dict())
