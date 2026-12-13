"""Missing evaluations must not improve a score or broaden a reader's access."""

import os
from dataclasses import replace
from datetime import timedelta

import pytest

from focus.clock import CLOSED_DEMO_CLOCK, FixedClock
from focus.data.command_reads import CommandReads
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.orchestration import Pipeline
from focus.performance import history, obligations, rollup, score
from focus.performance.collection import collect_observations
from focus.performance.registry import load_registry
from focus.pipeline_source import create_request
from focus.web.envelope import ApiError
from focus.web.performance_api import get_performance, get_performance_jobs, get_performance_rollup
from tests.integration.test_api_pagination import _client, _reply
from tests.integration.test_evaluation_sql import _proposal
from tests.integration.test_performance_rollup import DAY, LATE, LEAD, MANAGER, SHIFT
from tests.integration.test_pipeline_flow import progress, setup, worker
from tests.integration.test_pipeline_sql import _replica_roles
from tests.sql.test_pipeline_grants import principals  # noqa: F401


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_obligations_sql(_disposable, principals, tmp_path):  # noqa: F811
    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "coverage", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    for name in ("source", "app", "stager", "signer"):
        result = Pipeline(roles[name], request).run_role()
        assert result["status"] == "ok", (name, result)

    evaluator = roles["evaluator"]
    reader = replace(
        evaluator,
        clock=CLOSED_DEMO_CLOCK,
        settings=replace(evaluator.settings, role="web"),
        repositories=RuntimeRepositories(principals["reader"]),
    )
    (plan,) = load_registry(evaluator, LATE).finalized_executable
    expected = {g.team for g in plan.goals if g.shift_id == SHIFT and g.units}
    assert "PROD-A" in expected
    missing = obligations.missing(reader, DAY, DAY, 1)
    assert {m.team for m in missing} == expected
    assert all(m.owner_known and m.business_unit == scope for m in missing)
    assert obligations.revision(reader)[1] == 0
    assert [r.team for r in obligations.missing(reader, DAY, DAY, 1, teams=("PROD-A",))] == ["PROD-A"]
    assert obligations.missing(reader, DAY, DAY, 1, teams=("prod-a",)) == ()
    data = get_performance_rollup(reader, MANAGER, date=DAY, shift=1)
    assert data["team_shifts"] == data["unscored"] == len(expected)
    assert "MISSING_EVALUATION" in data["official"]["reasons"]

    e, details, _ = _proposal(evaluator)
    history.append(evaluator, e, details, expected_version=0)
    assert {r.team for r in obligations.missing(reader, DAY, DAY, 1)} == expected - {"PROD-A"}
    assert (
        get_performance_rollup(reader, LEAD, level="team", date=DAY, shift=1)["official"]["score"]
        == e.score
    )


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    ctx = setup(tmp_path_factory.mktemp("coverage"), "coverage")
    progress(ctx, "source", "app", "stager", "signer")
    svc = worker(ctx, "evaluator", clock=CLOSED_DEMO_CLOCK).services
    collect_observations(svc, LATE)
    score.evaluate_shift("PROD-A", SHIFT, LATE, svc)
    return svc


def test_group_cannot_become_visible_while_other_results_are_missing(published, monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("Loaded results before checking the complete set of assigned teams")

    for name in ("rows", "iter_rows", "jobs", "evidence", "revisions", "shift_count"):
        monkeypatch.setattr(history, name, deny)
    for fn in (get_performance_jobs, get_performance_rollup):
        for args in ({}, {"level": "superintendent", "node": rollup.UNASSIGNED}):
            with pytest.raises(ApiError, match="OUT_OF_SCOPE") as denied:
                fn(published, LEAD, date=DAY, **args)
            assert denied.value.http_status == 403
    monkeypatch.setattr(obligations, "missing", deny)
    with pytest.raises(ApiError, match="OUT_OF_SCOPE"):
        get_performance_rollup(published, LEAD, date=DAY, level="team", node="PROD-B")


def test_partial_day_and_shift_preserve_unknowns_and_job_coverage(published):
    client = _client(published)
    day = {"date": DAY.isoformat()}
    result = _reply(client, "performance/rollup", **day, by="shift", repeat_miss_page=1)
    jobs = _reply(client, "performance/jobs", **day)
    assert result["status"] == jobs["status"] == "unknown"
    pooled = result["data"]
    assert pooled["team_shifts"] == jobs["data"]["team_shifts"] == 3
    assert pooled["unscored"] == 2
    assert pooled["revision_stamp"] == jobs["data"]["revision_stamp"]
    assert pooled["diagnostics"]["executability"]["repeat_miss_count"] is None
    totals = jobs["data"]["totals"]
    assert totals["planned_minutes"] is None and totals["missing_evaluations"] == 2
    assert totals["observed"]["planned_minutes"] == {"num": 730, "den": 1}
    (series,) = pooled["series"]
    (node,) = pooled["children"]
    assert series["shift"] == 1 and node["node"] == rollup.UNASSIGNED
    assert node["team_shifts"] == series["team_shifts"] == 3
    shift = _reply(client, "performance", shift_id=SHIFT)["data"]
    assert shift["pooled"] == series["official"] == node["official"] == pooled["official"]
    assert "MISSING_EVALUATION" in pooled["official"]["reasons"]
    assert pooled["official"]["score"] is None and pooled["official"]["components"]["b"] is None
    single = _reply(client, "performance", shift_id=SHIFT, team="PROD-A")["data"]["pooled"]
    assert single["score"] is not None
    assert pooled["partial"]["label"] == "PARTIAL" and pooled["partial"]["scored"] == 1
    assert pooled["partial"]["score"] == single["score"]
    empty = _reply(client, "performance", shift_id=SHIFT, team="PROD-B")
    assert empty["status"] == "unknown" and empty["data"]["goals"] == []
    assert "MISSING_EVALUATION" in empty["data"]["pooled"]["reasons"]
    standings = _reply(client, "arena", period="day")["data"]["standings"]
    assert {r["team"] for r in standings if r["status"] == "unknown"} == {"PROD-B", "QA"}
    with pytest.raises(rollup.RollupError, match="MISSING_EVALUATION"):
        rollup.freeze_period(published, start=DAY, end=DAY, period="shift", shift=1)


def test_closed_credit_window_is_required_and_revision_advances(published, monkeypatch):
    original = FixtureStore._records
    extended = LATE + timedelta(hours=1)

    def with_overtime(self, slot, refs, **kwargs):
        for row in original(self, slot, refs, **kwargs):
            if row.get("team") == "PROD-B" and "deadline" in row:
                row = dict(row, deadline=extended.isoformat())
            yield row

    monkeypatch.setattr(FixtureStore, "_records", with_overtime)
    later = replace(published, clock=FixedClock(extended))
    assert obligations.revision(later) != obligations.revision(published)
    assert get_performance_rollup(published, MANAGER, date=DAY)["team_shifts"] == 2
    assert get_performance_rollup(later, MANAGER, date=DAY)["team_shifts"] == 3
    with pytest.raises(ApiError, match="NOT_FOUND"):
        get_performance(published, MANAGER, shift_id=SHIFT, team="PROD-B")
    with pytest.raises(rollup.RollupError, match="PERIOD_OPEN"):
        rollup.freeze_period(
            published, level="team", node="PROD-B", start=DAY, end=DAY, period="shift", shift=1
        )


def test_new_empty_plan_and_earliest_late_stand_in(published, monkeypatch):
    cutoff = LATE - timedelta(hours=10)

    def finalized(self, as_of, earliest, latest):
        # Even with identical finalization times, head version breaks ties.
        for plan, at, version in (
            ("empty", cutoff, 2),
            ("earlier", cutoff, 1),
            ("after", cutoff + timedelta(hours=2), 3),
        ):
            yield plan, at, version, cutoff, published.policies.planning.policy_id

    def selected(reader, plans, *rest):
        return plans[SHIFT][0]

    monkeypatch.setattr(obligations, "absent", selected)
    monkeypatch.setattr(CommandReads, "finalized", finalized)
    assert obligations.missing(published, DAY, DAY, 1) == "empty"
    cutoff += timedelta(hours=2)
    assert obligations.missing(published, DAY, DAY, 1) == "earlier"


def test_effective_owner_for_missing_team_and_unavailable_retained_roster(published, monkeypatch):
    original = FixtureStore.display_rows
    start = (LATE - timedelta(hours=11)).isoformat()
    boundary = (LATE - timedelta(hours=10)).replace(minute=0).isoformat()

    def with_owners(self, scope, snapshot, table):
        if table == "SnapshotOrgChartEntry":
            yield {"Team": "PROD-B", "Superintendent": "Before", "FromUtc": start, "ToUtc": boundary}
            yield {"Team": "PROD-B", "Superintendent": "After", "FromUtc": boundary, "ToUtc": None}
        elif table != "SnapshotShift" or retained:
            yield from original(self, scope, snapshot, table)

    monkeypatch.setattr(FixtureStore, "display_rows", with_owners)
    retained = True
    args = {"date": DAY, "shift": 1, "level": "superintendent", "node": "After"}
    assigned = get_performance_rollup(published, MANAGER, **args)
    assert assigned["team_shifts"] == assigned["unscored"] == 1
    assert assigned["children"][0]["node"] == "PROD-B"
    assert "Before" not in assigned["choices"]
    retained = False
    with pytest.raises(ApiError, match="ATTRIBUTION_UNAVAILABLE"):
        get_performance_rollup(published, MANAGER, **args)
    with pytest.raises(ApiError, match="OUT_OF_SCOPE"):
        get_performance_rollup(published, LEAD, **args)
    assert get_performance_rollup(published, MANAGER, date=DAY)["children"] == []


def test_amendment_creates_team_obligation_and_refreshes_cached_result(published, tmp_path):
    from shutil import copytree

    from focus.data.observation_store import Observations
    from focus.runtime import build_services
    from tests.integration.test_observations_sql import _amendment

    # Work on a private journal so this test can also evaluate the other teams.
    root = copytree(published.settings.runtime_dir, tmp_path / "amendment")
    svc = build_services(replace(published.settings, runtime_dir=root), clock=CLOSED_DEMO_CLOCK)
    for team in ("PROD-B", "QA"):
        score.evaluate_shift(team, SHIFT, LATE, svc)
    assert not obligations.missing(svc, DAY, DAY, 1)
    client = _client(svc)
    args = {"date": DAY.isoformat(), "shift": 1}
    complete = _reply(client, "performance/rollup", **args)["data"]
    assert complete["team_shifts"] == 3
    assert "MISSING_EVALUATION" not in complete["official"]["reasons"]
    assert (
        get_performance_rollup(svc, MANAGER, date=DAY, shift=1)["official"]
        == rollup.summarize(history.rows(svc, DAY, DAY, shift_id=SHIFT), svc.policies.grading)[
            "official"
        ]
    )

    scope = svc.settings.scope_key
    registry = load_registry(svc, LATE)
    empty = registry.goal_of_record("DEMO-SPARE", SHIFT)
    assert empty and not empty.units
    original = registry.goal_of_record("PROD-A", SHIFT)
    at = original.window.start + timedelta(minutes=5)
    amendment = _amendment(scope, empty, original.units[0], at, "coverage")
    observations = Observations(svc.repositories.plans.store)
    assert observations.append(scope, (amendment,), goal=empty, expected_version=0).inserted == 1
    assert obligations.missing(svc, DAY, DAY, 1, as_of=at - timedelta(minutes=1)) == ()
    assert [r.team for r in obligations.missing(svc, DAY, DAY, 1)] == ["DEMO-SPARE"]
    after = _reply(client, "performance/rollup", **args)["data"]
    assert after["revision_stamp"] != complete["revision_stamp"]
    assert after["team_shifts"] == 4 and after["unscored"] == complete["unscored"] + 1
    assert "MISSING_EVALUATION" in after["official"]["reasons"]
