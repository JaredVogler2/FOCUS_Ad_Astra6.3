"""A99. Missing evidence is a successful unknown result. Outages are unavailable."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.observation_store import Observations
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.orchestration import Pipeline
from focus.pipeline_evaluate import collect_step, evaluate_step
from focus.pipeline_source import create_request
from focus.runtime import RepositoryUnavailable, UnavailableRepositories, build_services


@pytest.fixture
def evaluator(tmp_path, monkeypatch):
    # Model an explicitly disconnected observation provider. The installed
    # producer path has its own full collection and SQL parity integration tests.
    from focus.performance.actuals import NotProbedObservationReader

    monkeypatch.setattr("focus.performance.collection._reader", lambda *_: NotProbedObservationReader())
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "evaluator"})
    return build_services(cfg)


def test_uncertified_feeds_give_unknown_not_failure(evaluator):
    request = create_request(evaluator, "uncertified", part="evaluate")
    pipeline = Pipeline(evaluator, request)
    result = pipeline.run_role()
    assert result["status"] == "ok" and result["completed"] == ["collect_observations", "evaluate"]
    first, second, week = pipeline.steps()
    assert first.status == second.status == "completed" and week.status == "pending"
    observation, evaluation = strict_loads(first.receipt), strict_loads(second.receipt)
    assert len(observation["feeds"]) == 8
    assert all(
        f["status"] == "NOT_PROBED" and not f["complete"] and f["covered_through_utc"] is None
        for f in observation["feeds"].values()
    )
    assert evaluation["status"] == "UNKNOWN" and evaluation["scoring"] == "NO_CLOSED_GOALS"
    assert evaluation["unknown"] == 5 and evaluation["unknown_unit"] == "required_feeds"
    assert evaluation["reasons"] == {"NOT_PROBED": 5}
    assert evaluation["evaluated"] == evaluation["appended"] == evaluation["unchanged"] == 0
    assert evaluation == pipeline.status()["evaluation"]
    assert pipeline.run_role()["replayed"] and pipeline.steps() == (first, second, week)
    gridiron = replace(evaluator, settings=replace(evaluator.settings, role="gridiron"))
    assert Pipeline(gridiron, request).run_role()["state"] == "completed"
    assert pipeline.status()["evaluation"] == evaluation


def test_collection_survives_head_advance_and_never_creates_a_grade(evaluator, store):
    cfg = replace(evaluator.settings, scope_key=evaluator.settings.scope_key + ":" + uuid4().hex)
    services = build_services(cfg, repositories=RuntimeRepositories(store))
    request = create_request(services, "first", part="evaluate")
    output = collect_step(services, request)
    repo = Observations(store)
    first = repo.read_run(request.scope, output["observation_run_id"])
    assert first.as_of == request.cutoff and repo.head(request.scope) == (1, first)
    assert all(not item.complete and item.covered_through_utc is None for item in first.receipts)
    second = create_request(
        services, "second", part="evaluate", cutoff=request.cutoff + timedelta(hours=8)
    )
    new = collect_step(services, second)
    assert new != output
    assert collect_step(services, request) == output
    assert repo.head(request.scope)[0] == 2
    assert repo.head(request.scope)[1].id == new["observation_run_id"]
    assert evaluate_step(services, request, output)["unknown"] == 5
    for bad_receipt in (new, {**output, "feeds": {}}, {**output, "content_sha": "0" * 64}):
        with pytest.raises(SqlError, match="OBSERVATION_RECEIPT_MISMATCH"):
            evaluate_step(services, request, bad_receipt)


def test_unavailable_is_distinct_from_missing_feeds(evaluator, monkeypatch):
    request = create_request(evaluator, "outage", part="evaluate")
    missing = replace(evaluator, repositories=UnavailableRepositories())
    with pytest.raises(RepositoryUnavailable):
        collect_step(missing, request)
    with pytest.raises(RepositoryUnavailable):
        Pipeline(missing, request)

    def outage(*args):
        raise SqlError("SQL_UNAVAILABLE")

    with monkeypatch.context() as patch:
        patch.setattr(Observations, "head", outage)
        pipeline = Pipeline(evaluator, request)
        with pytest.raises(RepositoryUnavailable):
            pipeline.run_role()
        assert all(step.status == "pending" for step in pipeline.steps())
    assert pipeline.run_role()["status"] == "ok"
    with monkeypatch.context() as patch:
        patch.setattr(Observations, "read_run", outage)
        with pytest.raises(RepositoryUnavailable):
            evaluate_step(evaluator, request, strict_loads(pipeline.steps()[0].receipt))


def test_receipt_bound_to_original_cut_and_evaluator(evaluator, tmp_path):
    stamp = evaluator.clock.now()
    path = tmp_path / "loader.json"
    path.write_bytes(canonical_bytes({"extraction_instant_utc": stamp, "datasets": []}))
    request = create_request(evaluator, "bound", part="evaluate", stage_receipt=path)
    observation = collect_step(evaluator, request)
    path.unlink()
    assert evaluate_step(evaluator, request, observation)["unknown"] == 5
    for change, code in (
        ({"scope_key": "unrelated"}, "SCOPE_MISMATCH"),
        ({"role": "app"}, "ROLE_MISMATCH"),
    ):
        other = replace(evaluator, settings=replace(evaluator.settings, **change))
        with pytest.raises(SqlError, match=code):
            collect_step(other, request)
        with pytest.raises(SqlError, match=code):
            evaluate_step(other, request, observation)
    with pytest.raises(SqlError, match="OBSERVATION_RECEIPT_MISMATCH"):
        evaluate_step(evaluator, replace(request, cutoff=stamp + timedelta(hours=1)), observation)


def test_evaluator_cli_unknown_exit_zero_and_store_outage_exit_three(evaluator, monkeypatch, capsys):
    from focus import pipeline_cli
    from focus.cli import main

    monkeypatch.setattr(pipeline_cli, "load_settings", lambda: evaluator.settings)
    args = ["pipeline", "--key", "evaluation", "--role", "evaluator", "--part", "evaluate"]
    with monkeypatch.context() as patch:
        patch.setattr(pipeline_cli, "fixture_store", lambda settings: None)
        assert main(args) == 3
        missing = strict_loads(capsys.readouterr().out)
        assert missing["status"] == "unavailable" and missing["code"] == "STORE_UNAVAILABLE"
    assert main(args) == 0
    assert strict_loads(capsys.readouterr().out)["completed"] == ["collect_observations", "evaluate"]
    assert main(["pipeline", "--key", "evaluation", "--status"]) == 0
    result = strict_loads(capsys.readouterr().out)
    assert result["evaluation"]["status"] == "UNKNOWN" and result["evaluation"]["unknown"] == 5
