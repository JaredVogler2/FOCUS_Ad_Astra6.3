"""A131. Read a real synthetic projection without writing a result or exposing identities."""

from datetime import UTC, date, datetime

from focus.codec import strict_loads
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_all
from tests.integration.test_pipeline_flow import progress, setup, worker
from tools import calibrate_scores as calibration
from tools import right_work_score as right
from tools.scoring_lab.stored import read_store


def test_right_work_tool_reproduces_the_canonical_score_at_todays_settings(
    tmp_path, monkeypatch, capsys
):
    ctx = setup(tmp_path, "score-lab")
    progress(ctx, "source", "app", "stager", "signer")
    services = worker(ctx, "evaluator").services
    at = datetime(2026, 10, 26, 20, tzinfo=UTC)
    collect_observations(services, at)
    evaluations = evaluate_all(services, at)
    assert len(evaluations) >= 3
    store = services.repositories.plans.store
    slot = "history:" + services.settings.scope_key
    before = store.revision_id(slot)
    assert before
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("FOCUS_ROLE", "web")
    day = date(2026, 10, 26)
    dates = ["--from", day.isoformat(), "--to", day.isoformat()]
    data, _ = read_store(day, day)
    assert {r.stored.evaluation for r in data} == set(evaluations)
    capsys.readouterr()
    for argv in (
        ["--variant", "dec33", "--rho", "0.60", "--flat-tiers"],
        ["--variant", "must-only", "--w-m", "0.60"],
    ):
        assert right.main(dates + argv) == 0
        text = capsys.readouterr().out
        result = strict_loads(text)
        assert result["team_shifts"] == result["same_display_and_status"] == len(evaluations)
        assert result["changes"]["grade_changes"] == 0
        assert "PROD-" not in text
    assert calibration.main(["store", *dates]) == 0
    text = capsys.readouterr().out
    assert all(s not in text for s in ("PROD-", "EVL-", "PER-", "GOAL-"))
    assert strict_loads(text)["team_shifts"] == len(evaluations)
    key = tmp_path / "sample-key"
    key.write_bytes(b"test-only-blinded-seed")
    assert calibration.main(["store", *dates, "--blind-sample", "--blind-key-file", str(key)]) == 0
    sample = strict_loads(capsys.readouterr().out)
    assert set(sample) == {"team_week_tokens", "question", "response_choices"}
    assert all(len(t) == 64 for t in sample["team_week_tokens"])
    assert store.revision_id(slot) == before
