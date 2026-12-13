"""A141 and P20-12. The same immutable cut travels from the loader to source admission."""

import os
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data import acquisition
from focus.data.runtime_store import Pipelines, RuntimeRepositories, StepDefinition
from focus.data.sql import SqlError
from focus.economics.rate_table_store import RateTableStore
from focus.ids import digest_id
from focus.pipeline_source import acquire_step, create_request, next_cut_utc, with_stage_receipt
from focus.runtime import build_services

CUT = FIXTURE_CLOCK.now() - timedelta(minutes=20)


@pytest.fixture
def source(tmp_path):
    return build_services(load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "source"}))


def staged(path, **updates):
    doc = {
        "extraction_instant_utc": CUT,
        "datasets": [],
        "duration_seconds": "41.2",
        "first_pull_utc": CUT - timedelta(seconds=7),
        **updates,
    }
    path.write_bytes(canonical_bytes(doc))
    return path


def test_source_stage_identity_persists_and_replays(source, tmp_path):
    path = staged(tmp_path / "private-loader-name.json")
    request = create_request(
        source, "shift:1", stage_receipt=path, max_moves=0, solver_enabled=False, budget_seconds=7
    )
    assert request.cutoff == CUT
    assert request.budget_minutes == 20
    assert request.shift_start == FIXTURE_CLOCK.now() and request.shift_number == 1
    assert request.mode == "AUTO"
    body = strict_loads(request.payload)
    assert body["solver_enabled"] is False and body["budget_seconds"] == 7
    assert body["planning"] == "auto" and body["max_moves"] == 0
    assert body["stage_receipt_sha"] == content_sha256(strict_loads(path.read_bytes()))
    repo = source.repositories.sources
    pipelines = Pipelines(repo.store)
    steps = (StepDefinition("acquire_admit", 1, "source"),)
    assert not pipelines.ensure(request, steps)
    stored = pipelines.request(request.scope, request.pipeline_id)
    assert stored == request and stored.stage_receipt_path is None
    assert path.name not in str(request) and path.name.encode() not in stored.payload
    output = acquire_step(source, request)
    assert output["cutoff"] == "2026-10-26T09:40:00Z"
    assert output["first_pull_utc"] == "2026-10-26T09:39:53Z"
    assert output["stage_sources_seconds"] == "41.2"
    assert path.name.encode() not in canonical_bytes(output)
    assert output["source_run_id"] == digest_id("RUN", (request.scope, request.key))
    assert output["head_version"] == 1
    assert output["census"]["rows"] == 19 and output["census"]["lines"] == 6
    assert output["datasets"]["master_task_list"] == {"status": "ROWS", "rows": 19}
    assert output["readiness_gaps"]["PART_NOT_RECEIVED"] > 0
    manifest = strict_loads(repo.read_evidence(output["source_run_id"]).manifest)
    assert manifest["stage_receipt_sha"] == body["stage_receipt_sha"]
    assert output["snapshot_id"] == "SNP-" + manifest["snapshot"]["content_sha"]
    moved = path.rename(tmp_path / "relocated.json")
    replay = with_stage_receipt(stored, moved)
    assert pipelines.ensure(replay, steps)
    assert acquire_step(replace(source, clock=FixedClock(CUT + timedelta(hours=1))), replay) == output
    assert repo.head(request.scope).version == 1


def test_cutoff_mismatch_rejects_run(source, tmp_path):
    prior = acquire_step(source, create_request(source, "prior", cutoff=CUT))
    path = staged(tmp_path / "receipt.json")
    mismatch = create_request(
        source, "mismatch", cutoff="2026-10-26T05:41:00-04:00", stage_receipt=path
    )
    repo = source.repositories.sources
    for _ in range(2):
        with pytest.raises(SqlError, match="CUTOFF_MISMATCH"):
            acquire_step(source, mismatch)
    run = repo.read_run(digest_id("RUN", (mismatch.scope, mismatch.key)))
    assert run.status == "REJECTED" and run.datasets == ()
    assert repo.head(mismatch.scope).run_id == prior["source_run_id"]


def test_receipt_must_match_at_each_read_before_first_write(source, tmp_path, monkeypatch):
    path = staged(tmp_path / "secret.json")
    request = create_request(source, "race", stage_receipt=path)
    staged(path, duration_seconds=42)
    with pytest.raises(SqlError, match="STAGE_RECEIPT_MISMATCH"):
        with_stage_receipt(request, path)
    with pytest.raises(SqlError, match="STAGE_RECEIPT_MISMATCH"):
        acquire_step(source, request)
    staged(path)
    read = acquisition.read_stage_receipt
    monkeypatch.setattr(
        acquisition, "read_stage_receipt", lambda path: dict(read(path), loader_version="replaced")
    )
    with pytest.raises(SqlError, match="STAGE_RECEIPT_MISMATCH"):
        acquire_step(source, request)
    with pytest.raises(SqlError, match="SOURCE_RUN_NOT_FOUND"):
        source.repositories.sources.read_run(digest_id("RUN", (request.scope, request.key)))
    assert source.repositories.sources.head(request.scope) is None


def test_role_scope_and_request_binding_before_capture(source):
    request = create_request(source, "bound")
    for update, code in (
        ({"role": "app"}, "ROLE_MISMATCH"),
        ({"scope_key": "other"}, "SCOPE_MISMATCH"),
        ({"scenario_id": "secret-scenario"}, "IDEMPOTENCY_CONFLICT"),
    ):
        with pytest.raises(SqlError, match=code):
            acquire_step(replace(source, settings=replace(source.settings, **update)), request)
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        acquire_step(source, replace(request, shift_number=2))
    with pytest.raises(SqlError, match="INVALID_PIPELINE_INPUT"):
        acquire_step(source, create_request(source, "eval", part="evaluate"))
    assert source.repositories.sources.head(request.scope) is None


@pytest.mark.parametrize(
    "sha,flag", [("CI_COMMIT_SHA", "CI_COMMIT_REF_PROTECTED"), ("GITHUB_SHA", "GITHUB_REF_PROTECTED")]
)
def test_live_requires_matching_protected_provider_even_with_full_verify(source, tmp_path, sha, flag):
    commit = "1234" * 10
    settings = load_settings(
        {"FOCUS_ROLE": "source", "FOCUS_LIVE_VERIFY": "full", sha: commit, flag: "true"}
    )
    path = staged(tmp_path / "loader.json")
    # Exercise provenance only, with no actual live store, policies or credentials.
    settings = replace(settings, mode="live", stage_receipt=path)
    services = replace(source, settings=settings)
    request = create_request(services, "bound")
    assert request.code_ref == commit and request.cutoff == CUT
    with pytest.raises(SqlError, match="UNPROTECTED_CODE_REF"):
        acquire_step(services, replace(request, code_ref="f" * 40))
    for env in (
        {sha: commit, flag: "false"},
        {sha: commit},
        {flag: "true"},
        {sha: "main", flag: "true"},
        {sha: "0" * 40, flag: "true"},
        {"CI_COMMIT_SHA": commit, "GITHUB_REF_PROTECTED": "true"},
        {sha: commit, flag: "true", "GITHUB_SHA": commit, "CI_COMMIT_SHA": commit},
        {"FOCUS_CI_CODE_REF": commit, "FOCUS_CI_REF_PROTECTED": "true"},
    ):
        cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_LIVE_VERIFY": "full", **env})
        assert not cfg.ci_ref_protected
        other = replace(services, settings=replace(cfg, mode="live"))
        with pytest.raises(SqlError, match="UNPROTECTED_CODE_REF"):
            create_request(other, "live")
        with pytest.raises(SqlError, match="UNPROTECTED_CODE_REF"):
            acquire_step(other, request)


def test_plan_demo_scheduled_and_dst_rollover(source):
    policy = source.policies.planning
    demo = create_request(source, "demo")
    assert demo.cutoff == demo.shift_start == FIXTURE_CLOCK.now()
    for cutoff, date, number, next_cut in (
        ("2026-10-26T09:40:00Z", "2026-10-26", 1, "2026-10-26T18:10:00Z"),
        ("2026-10-26T18:10:00Z", "2026-10-26", 2, "2026-10-27T02:40:00Z"),
        ("2026-11-01T02:40:00Z", "2026-10-31", 3, "2026-11-01T10:40:00Z"),
        ("2026-03-08T03:40:00Z", "2026-03-07", 3, "2026-03-08T09:40:00Z"),
    ):
        request = create_request(source, cutoff, cutoff=cutoff, planning="repair")
        assert request.shift_date.isoformat() == date and request.shift_number == number
        assert request.shift_start - request.cutoff == timedelta(minutes=20)
        assert request.mode == "REPAIR"
        assert next_cut_utc(request, policy) == datetime.fromisoformat(next_cut)


def test_evaluation_targets_last_elapsed_credit_deadline_plus_lag(source):
    for as_of, number, date in (
        ("2026-10-26T19:34:59Z", 3, "2026-10-25"),
        ("2026-10-26T19:35:00Z", 1, "2026-10-26"),
        ("2026-10-27T04:05:00Z", 2, "2026-10-26"),
        ("2026-10-27T11:05:00Z", 3, "2026-10-26"),
    ):
        request = create_request(source, as_of, cutoff=as_of, part="evaluate")
        assert request.shift_number == number and request.shift_date.isoformat() == date


def test_invalid_inputs_fail_closed(source, tmp_path):
    for kwargs, code in (
        ({"cutoff": "2026-10-26T09:41:00"}, "INVALID_CUTOFF"),
        ({"budget_seconds": 99999}, "BUDGET_TOO_LARGE"),
        ({"max_moves": -1}, "INVALID_PIPELINE_INPUT"),
        ({"solver_enabled": "off"}, "INVALID_PIPELINE_INPUT"),
        ({"stage_receipt": tmp_path / "missing"}, "STAGE_RECEIPT_MISSING"),
        (
            {"stage_receipt": staged(tmp_path / "invalid", duration_seconds="-2")},
            "INVALID_STAGE_DURATION",
        ),
    ):
        with pytest.raises(SqlError, match=code):
            create_request(source, "key", **kwargs)


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_disposable_sql_source_retrieval_pipeline(_disposable, tmp_path, source):
    from tests.integration.test_economics_admission import _replica_empty_receipt
    from tests.integration.test_rate_table_sql import _load

    scope = source.settings.scope_key + ":" + uuid4().hex
    rates = RateTableStore(_disposable)
    table = _load(rates, scope)
    rates.activate(scope, table.rate_table_id, 0, "D-31")
    settings = replace(source.settings, scope_key=scope)
    services = build_services(settings, repositories=RuntimeRepositories(_disposable))
    path = _replica_empty_receipt(_disposable, settings, tmp_path / "receipt.json")
    request = create_request(services, "source-sql", stage_receipt=path)
    result = acquire_step(services, request)
    assert result == acquire_step(services, request)
    assert result["cutoff"] == "2026-10-26T09:40:00Z"
    assert result["census"]["lines"] == 6
    assert result["datasets"]["master_task_list"]["rows"] == 19
    assert result["datasets"]["econ_contract_assignment"]["status"] == "CERTIFIED_EMPTY"
    assert services.repositories.sources.head(scope).run_id == result["source_run_id"]


def test_recovery_rejects_unrelated_seal_before_promotion(source, tmp_path, monkeypatch):
    path = staged(tmp_path / "first.json")
    request = create_request(source, "interrupted", stage_receipt=path)
    with monkeypatch.context() as patch:

        def crash(*args):
            raise RuntimeError("simulated worker interruption")

        patch.setattr(acquisition, "_promote", crash)
        with pytest.raises(RuntimeError):
            acquire_step(source, request)
    repo = source.repositories.sources
    run = repo.read_run(digest_id("RUN", (request.scope, request.key)))
    assert run.status == "COMPLETE" and not repo.head(request.scope)
    for replacement in (None, staged(tmp_path / "second.json", loader_version="different")):
        other = create_request(source, request.key, cutoff=request.cutoff, stage_receipt=replacement)
        with pytest.raises(SqlError, match="STAGE_RECEIPT_MISMATCH"):
            acquire_step(source, other)
        assert not repo.head(request.scope)
    with monkeypatch.context() as patch:
        patch.setattr(acquisition, "capture_all", lambda *args, **kwargs: pytest.fail("reacquired"))
        assert acquire_step(source, request)["source_run_id"] == run.id
    assert repo.head(request.scope).version == 1


def test_only_direct_capture_can_supply_its_own_first_pull(source, tmp_path):
    path = tmp_path / "loader.json"
    path.write_bytes(
        canonical_bytes({"extraction_instant_utc": CUT, "datasets": [], "duration_seconds": 42})
    )
    request = create_request(source, "stage-without-pull", stage_receipt=path)
    result = acquire_step(source, request)
    assert result["first_pull_utc"] is None
    assert result["stage_sources_seconds"] == 42
    assert acquire_step(source, request) == result

    direct = acquire_step(source, create_request(source, "direct"))
    assert direct["stage_receipt_sha"] is None
    assert datetime.fromisoformat(direct["first_pull_utc"]) == FIXTURE_CLOCK.now()
