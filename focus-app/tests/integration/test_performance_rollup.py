"""A59/A85/A86. Real fixture history reads, scoped aggregation and an accepted shift."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction as F

import pytest

from focus.calendar import ShiftPolicy, build_shift
from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.contracts.evaluation import Components
from focus.data.history_store import JobOutcome, TeamShift
from focus.data.performance_store import StoredJob
from focus.performance import details, history, rollup, score
from focus.performance.collection import collect_observations
from focus.runtime import build_services
from focus.timebase import from_minute
from focus.web.envelope import ApiError
from focus.web.performance_api import (
    get_performance,
    get_performance_history,
    get_performance_jobs,
    get_performance_rollup,
)
from focus.web.security import DEMO_PERSONAS, Scope
from tests.integration.test_pipeline_flow import progress, setup
from tests.integration.test_publication_service import role

DAY = date(2026, 10, 26)
LATE = datetime(2026, 10, 26, 20, tzinfo=UTC)
SHIFT = "DEMO:2026-10-26:S1"
MANAGER = DEMO_PERSONAS["manager"].scope
LEAD = DEMO_PERSONAS["lead-prod-a"].scope
BOTH = Scope(False, frozenset(("PROD-A", "PROD-B")), None, "Both")


@pytest.fixture
def svc(tmp_path):
    settings = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "evaluator"})
    services = build_services(settings, clock=FixedClock(datetime(2027, 1, 1, tzinfo=UTC)))
    services.repositories.sources.register(services.policies.grading)
    return services


def _save(
    svc,
    team="PROD-A",
    *,
    day=DAY,
    number=1,
    sup="SOUTH",
    note=None,
    b=400,
    done=200,
    unplanned=0,
    gap=False,
    soi="COMMON",
):
    """Controlled projection vectors independent of the full-cycle test below."""
    shift = build_shift(day, number, ShiftPolicy.from_policy(svc.policies.planning), svc.settings.site)
    jobs = []
    for outcome, minutes in (("done", done), ("missed", b - done), ("unplanned", unplanned)):
        if minutes:
            jobs.append(
                JobOutcome(
                    soi,
                    None,
                    outcome,
                    F(minutes),
                    False,
                    1301,
                    causes="MATERIAL" if outcome == "missed" else None,
                )
            )
    start, end = from_minute(shift.start), from_minute(shift.end)
    row = TeamShift(day, number, start, end, svc.settings.scope_key, sup, note, None, None, tuple(jobs))
    coverage = ("COVERAGE_ACTUAL_INTERVALS_BEHIND",) if gap else ()
    evidence = {
        "shift": row,
        "coverage": coverage,
        "unit_facts": (),
        "oos": (),
        "offplan": (),
        "job_names": {soi: "Test job"},
    }
    e = score.build_evaluation(
        scope_key=svc.settings.scope_key,
        series_key=history.series(svc, team, shift.id),
        revision=1,
        supersedes=None,
        goal_id=None,
        team=team,
        shift_id=shift.id,
        cutoff_utc=end,
        knowledge_time_utc=end,
        policy=svc.policies.grading,
        goal_set_sha=content_sha256((team, shift.id, b)),
        evidence_sha=content_sha256(evidence),
        components=Components(F(b), F(b), F(), F(b), F(done), F(unplanned), F(unplanned), F(), F(), ()),
        coverage_reasons=coverage,
    )
    return history.append(svc, e, evidence).evaluation


def test_real_signed_shift_readback_and_expiry(tmp_path):
    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager", "signer")
    svc = replace(role(ctx[0], "evaluator"), clock=FixedClock(LATE))
    collect_observations(svc, LATE)
    e = score.evaluate_shift("PROD-A", SHIFT, LATE, svc)
    reader = role(svc, "app")
    result = get_performance(reader, LEAD, shift_id=SHIFT)
    assert set(result) == {"shift_id", "team", "goals", "pooled", "diagnostics", "policy"}
    (goal,) = result["goals"]
    assert goal["goal_id"] == e.goal_id and goal["components"]["b"] == 730
    assert goal["score"] == e.score and e.status == "demonstration"
    assert len(goal["units"]) == 5 and any(u["verified_at"] for u in goal["units"])
    assert result["policy"] == {"policy_id": e.policy_id, "status": "DEMONSTRATION"}
    assert set(result["diagnostics"]["swap"]["D"]) == {"exact", "display"}
    assert result["diagnostics"]["swap"]["D"]["exact"] == str(e.components.D)
    assert b'"rank"' not in canonical_bytes(result)
    args = {"level": "team", "date": DAY}
    period = get_performance_rollup(reader, LEAD, **args)
    jobs = get_performance_jobs(reader, LEAD, **args)
    assert period["diagnostics"] == result["diagnostics"]
    assert "NO_REASON_ON_RECORD" in result["pooled"]["reasons"]
    for key in ("status", "grade", "score", "components"):
        assert period["official"][key] == result["pooled"][key]
    assert jobs["totals"]["planned_minutes"] == e.components.B
    assert jobs["totals"]["excused"] == e.components.E
    assert jobs["totals"]["done"] == e.components.Cp
    assert jobs["totals"]["unplanned"] == e.components.U
    assert (
        details.retention(role(svc, "retention"), apply=True, as_of=LATE + timedelta(days=91))[
            "deleted"
        ]
        == 1
    )
    after = get_performance(reader, LEAD, shift_id=SHIFT)
    assert after["goals"][0]["details"] == "DETAILS_EXPIRED"
    assert after["goals"][0]["units"] is None
    assert after["pooled"] == result["pooled"]
    assert get_performance_rollup(reader, LEAD, **args) == period
    assert get_performance_jobs(reader, LEAD, **args) == jobs


def test_superintendent_week_rollup_strict_and_partial(svc):
    first = _save(svc)
    other = _save(svc, "PROD-B", b=100, done=100)
    gap = _save(svc, number=2, b=100, done=20, gap=True)
    args = {"level": "superintendent", "node": "SOUTH", "period": "week", "date": DAY, "by": "shift"}
    result = get_performance_rollup(svc, MANAGER, **args)
    assert result["team_shifts"] == 3 and result["unscored"] == 1
    assert result["official"]["status"] == "unknown"
    assert result["official"]["score"] is None
    assert "SHIFTS_NOT_SCORED: 1 of 3" in result["official"]["reasons"]
    assert result["partial"]["label"] == "PARTIAL"
    assert result["partial"]["score"] == Decimal("60.0")
    assert (result["partial"]["scored"], result["partial"]["missing"]) == (2, 1)
    assert result["series"][0]["official"]["score"] == 60
    assert result["series"][1]["official"]["score"] is None
    assert result["spread"]["teams"][0]["score"] is None
    assert result["spread"]["teams"][1]["score"] == 100
    assert result["spread"]["grades"] == {"A": 1}
    assert result["spread"]["at_or_above_target"] == 1
    mixed = replace(other, policy_sha="a" * 64)
    unknown = replace(gap, components=replace(gap.components, Uc=None))
    summary = rollup.summarize((first, mixed, unknown), svc.policies.grading)
    assert {"MIXED_POLICY", "COMPONENT_UNKNOWN"} <= set(summary["official"]["reasons"])
    assert summary["partial"]["score"] is None


def test_rollup_periods_use_production_days(svc):
    sunday = date(2026, 11, 1)
    _save(svc, day=sunday, number=3)
    _save(svc, day=sunday + timedelta(days=1), number=1, b=100, done=100)
    data = get_performance_rollup(svc, MANAGER, period="week", date=sunday, by="day")
    assert data["period"] == {"start": DAY, "end": sunday, "kind": "week"}
    assert data["team_shifts"] == 1 and data["series"][0]["period"]["start"] == sunday
    assert data["official"]["score"] == 50
    policy = svc.policies.grading
    first, last = rollup.period_bounds("rolling30", sunday, policy=policy)
    assert (last - first).days == 29 and last == sunday
    assert rollup.period_bounds("quarter", sunday, policy=policy) == (
        date(2026, 10, 1),
        date(2026, 12, 31),
    )
    assert rollup.period_bounds("month", "2024-02-29", policy=policy) == (
        date(2024, 2, 1),
        date(2024, 2, 29),
    )
    assert rollup.period_bounds("year", "2024-02-29", policy=policy) == (
        date(2024, 1, 1),
        date(2024, 12, 31),
    )
    end = DAY + timedelta(days=399)
    assert rollup.period_bounds("custom", start=DAY, end=end, policy=policy) == (DAY, end)
    with pytest.raises(ApiError, match="PERIOD_TOO_LONG"):
        get_performance_rollup(
            svc, MANAGER, period="custom", **{"from": DAY, "to": end + timedelta(days=1)}
        )
    assert get_performance_rollup(svc, MANAGER, period="week", date=DAY, shift=1)["team_shifts"] == 0


def test_every_level_and_period_equals_the_pooled_canonical_evaluation(svc):
    rows = (
        _save(svc),
        _save(svc, "PROD-B", b=100, done=100),
        _save(svc, number=2, b=0, done=0, unplanned=20),
    )
    for period in rollup.periods(svc.policies.grading):
        params = {"from": DAY, "to": DAY} if period == "custom" else {"date": DAY}
        if period == "shift":
            params.update(shift="S1")
        for level, node in (("team", "PROD-A"), ("superintendent", "SOUTH"), ("business_unit", None)):
            result = get_performance_rollup(
                svc, MANAGER, level=level, node=node, period=period, by="week", **params
            )
            selected = [
                r
                for r in rows
                if (level != "team" or r.team == node) and (period != "shift" or r.shift_id == SHIFT)
            ]
            reference = score.aggregate(selected, svc.policies.grading)
            assert result["official"] == rollup.result_data(reference)
            assert result["series"][0]["official"] == result["official"]
            assert result["team_shifts"] == len(selected)
            if level != "team":
                spread = result["spread"]
                assert spread["range"] == spread["highest"] - spread["lowest"]
                assert spread["at_or_above_target"] == 1
                assert result["official"]["score"] == (60 if period == "shift" else Decimal("63.2"))
            if level == "business_unit":
                assert result["children"][0]["official"] == result["official"]


def test_aggregate_freeze_and_correction_superintendent_fixed_at_first_write(svc):
    first = _save(svc, note="SPLIT")
    _save(svc, "PROD-B", b=100, done=100)
    args = {"start": DAY, "end": DAY, "period": "day", "level": "superintendent", "node": "SOUTH"}
    initial = rollup.freeze_period(svc, **args)
    assert initial.appended and initial.evaluation.score == 60
    assert initial.evaluation.series_key == "AGG:superintendent:SOUTH:day:2026-10-26:2026-10-26"
    assert not rollup.freeze_period(svc, **args).appended
    revision = _save(svc, sup="NORTH", done=300)
    assert revision.revision == 2 and revision.supersedes == first.evaluation_id
    second = rollup.freeze_period(svc, **args)
    assert second.version == 2 and second.evaluation.supersedes == initial.evaluation.evaluation_id
    assert second.evaluation.score == 80 and second.evaluation.kind == "AGGREGATE"
    assert len(history.rows(svc)) == 2 and not history.rows(svc, superintendent="NORTH")
    assert history.rows(svc)[0].shift.superintendent_note == "SPLIT"
    series = get_performance_history(svc, LEAD)["series"]
    assert [(s["revision"], s["score"]) for s in series] == [(2, 75), (1, 50)]
    assert rollup.freeze_period(
        svc, start=DAY, end=DAY, period="shift", shift=1
    ).evaluation.series_key.endswith(":S1:shift:2026-10-26:2026-10-26")
    with pytest.raises(rollup.RollupError, match="PERIOD_OPEN"):
        rollup.freeze_period(replace(svc, clock=FixedClock(LATE)), **args)


def test_authorize_all_members_before_performance_rows_or_evidence(svc, monkeypatch):
    _save(svc)
    _save(svc, "PROD-B", sup=None)
    _save(svc, "PROD-C", sup="WEST")
    assert get_performance_rollup(svc, LEAD, date=DAY, level="superintendent", node="SOUTH")[
        "choices"
    ] == ("SOUTH",)
    valid = get_performance_rollup(svc, BOTH, date=DAY, level="superintendent", node=rollup.UNASSIGNED)
    assert valid["team_shifts"] == 1 and valid["children"][0]["node"] == "PROD-B"

    def deny(*args, **kwargs):
        pytest.fail("Performance repository read outside scope")

    for name in ("rows", "iter_rows", "jobs", "evidence", "revisions", "shift_count"):
        monkeypatch.setattr(history, name, deny)
    for fn in (get_performance_jobs, get_performance_rollup):
        with pytest.raises(ApiError, match="OUT_OF_SCOPE") as exc:
            fn(svc, BOTH, date=DAY)
        assert exc.value.http_status == 403
        with pytest.raises(ApiError, match="OUT_OF_SCOPE"):
            fn(svc, LEAD, level="superintendent", node=rollup.UNASSIGNED, date=DAY)
    monkeypatch.setattr(history, "membership", deny)
    for fn in (get_performance_jobs, get_performance_rollup):
        with pytest.raises(ApiError, match="OUT_OF_SCOPE"):
            fn(svc, LEAD, level="team", node="PROD-B", date=DAY)
    with pytest.raises(ApiError, match="OUT_OF_SCOPE"):
        get_performance(svc, LEAD, team="PROD-B", shift_id=SHIFT)
    with pytest.raises(ApiError, match="OUT_OF_SCOPE"):
        get_performance_history(svc, LEAD, team="PROD-B")
    with pytest.raises(ApiError, match="TEAM_REQUIRED"):
        get_performance_history(svc, BOTH)


def test_api_returns_components_beside_every_grade(svc, monkeypatch):
    _save(svc)
    _save(svc, "PROD-B", b=100, done=100)

    def no_details(*args, **kwargs):
        pytest.fail("Unexpected per-unit read")

    monkeypatch.setattr(history, "evidence", no_details)
    data = get_performance_rollup(svc, MANAGER, date=DAY, by="shift", target="50")
    assert set(data) == {
        "level",
        "node",
        "choices",
        "team_shifts",
        "unscored",
        "official",
        "partial",
        "children",
        "series",
        "spread",
        "diagnostics",
        "attribution_notes",
        "period",
    }
    assert data["spread"]["at_or_above_target"] == 2
    for record in [
        data["official"],
        data["series"][0]["official"],
        data["children"][0]["official"],
        *data["spread"]["teams"],
    ]:
        assert (
            record["grade"]
            and {"base", "final", "attainment_a", "adherence_h"} <= record["components"].keys()
        )
    assert len(canonical_bytes(data)) < 50_000
    series = get_performance_history(svc, LEAD)["series"]
    assert len(series) == 1 and set(series[0]) == {"score", "status", "revision", "shift_id"}
    assert get_performance_jobs(svc, MANAGER, date=DAY)["jobs"][0]["description"] == "Test job"


def test_legacy_incomplete_details_do_not_replace_the_stored_result(svc, monkeypatch):
    e = _save(svc)
    evidence = history.evidence(svc, e)
    del evidence["offplan"]
    monkeypatch.setattr(history, "evidence", lambda *_: evidence)
    data = get_performance(svc, LEAD, shift_id=SHIFT)
    assert data["pooled"] == rollup.result_data(e)
    (goal,) = data["goals"]
    assert goal["details"] == "DETAILS_UNAVAILABLE"
    assert goal["units"] is goal["offplan"] is goal["oos"] is None


def test_job_patterns_stream_causes_and_keep_open_or_unknown_distinct():
    def item(soi, line, status, minutes, oos=False, cause=None):
        job = JobOutcome(
            soi, None, status, None if minutes is None else F(minutes), oos, line, causes=cause
        )
        return StoredJob("E", "PROD-A", SHIFT, DAY, "SOUTH", job, None)

    rows = (
        item("A", 1, "done", 20),
        item("A", 1, "missed", 10, True, "PART,TOOL"),
        item("A", 2, "excused", 90, False, "PART"),
        item("A", 2, "unplanned", 100),
        item("B", 2, "open", 20),
        item("B", 2, "done", 80),
        item("C", 2, "unplanned", None),
        item("C", 2, "no_plan", 50),
    )
    report = rollup.job_patterns(iter(rows), limit=1)
    (first,) = report["jobs"]
    assert first["causes"] == {"PART": 2, "TOOL": 1}
    assert first["adherence"] == F(2, 3) and first["planned_minutes"] == 120
    assert report["totals"]["planned_minutes"] == 220 and report["totals"]["groups"] == 3
    assert report["totals"]["unplanned"] is None
    assert report["totals"]["no_plan"] == 50
    assert rollup.job_patterns(rows, outcome="open")["jobs"][0]["adherence"] is None
    flagged = rollup.job_patterns(rows, outcome="out_of_sequence", group="job_aircraft")["jobs"]
    assert len(flagged) == 1 and flagged[0]["line"] == 1 and flagged[0]["done"] == 20
    assert flagged[0]["out_of_sequence"] == 10


def test_one_pass_range_does_not_retain_evaluation_rows(svc, monkeypatch):
    """One projection stream drives notes, diagnostics, children, spread and subtotals."""
    from types import SimpleNamespace
    from weakref import WeakSet

    class Projection(SimpleNamespace):
        __hash__ = object.__hash__

    _save(svc, note="SPLIT")
    (base,) = history.rows(svc)
    live = WeakSet()
    calls = []

    def stream(*args, **kwargs):
        calls.append(kwargs)
        for offset in range(400):
            day = DAY + timedelta(days=offset)
            sid = f"DEMO:{day}:S1"
            row = Projection(
                shift=replace(base.shift, production_day=day),
                evaluation=replace(base.evaluation, shift_id=sid),
                team=base.team,
                shift_id=sid,
            )
            live.add(row)
            assert len(live) <= 3
            yield row

    monkeypatch.setattr(history, "iter_rows", stream)
    monkeypatch.setattr(history, "rows", lambda *a, **kw: pytest.fail("Materialized period"))
    data = get_performance_rollup(
        svc, MANAGER, period="custom", by="shift", **{"from": DAY, "to": DAY + timedelta(days=399)}
    )
    assert len(calls) == 1 and data["team_shifts"] == 400
    assert data["official"]["components"]["cp"] == 80000
    assert data["children"][0]["team_shifts"] == 400
    assert data["spread"]["teams"][0]["score"] == 50
    assert len(data["series"]) == 400
    assert data["attribution_notes"] == [
        {"team": "PROD-A", "superintendent": "SOUTH", "note": "SPLIT", "team_shifts": 400}
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"period": "shift", "date": DAY},
        {"shift": True},
        {"by": "team"},
        {"period": "rolling"},
        {"target": "101"},
        {"target": "nan"},
        {"level": "person"},
        {"date": "2026-02-29"},
        {"period": "custom", "from": DAY, "to": "2026-01-01"},
        {"date": DAY, "to": "2026-01-01"},
    ],
)
def test_invalid_rollup_filters(svc, params):
    with pytest.raises(ApiError) as error:
        get_performance_rollup(svc, MANAGER, **params)
    assert error.value.http_status == 400


def test_ie_repeat_misses_use_full_scoped_window_only_on_request(svc):
    # Same SOI, two days for A and a third team-shift for B. The fourth
    # observation is on the day just before this window.
    _save(svc, day=DAY - timedelta(days=14))
    _save(svc, day=DAY - timedelta(days=13))
    _save(svc)
    _save(svc, team="PROD-B")
    reader = role(svc, "web")
    args = {"date": DAY, "period": "day"}
    original = get_performance_rollup(reader, MANAGER, **args)
    assert original["diagnostics"]["executability"] is None
    result = get_performance_rollup(reader, MANAGER, **args, repeat_miss_page=1)
    assert result["official"] == original["official"]
    diagnostic = result["diagnostics"]["executability"]
    assert diagnostic["repeat_miss_jobs"] == ["COMMON"]
    assert diagnostic["repeat_miss_count"] == diagnostic["repeat_miss_pages"] == 1
    assert diagnostic["repeat_miss_start"] == DAY - timedelta(days=13)
    assert diagnostic["repeat_miss_end"] == DAY
    scoped = get_performance_rollup(reader, LEAD, **args, level="team", repeat_miss_page=1)
    assert scoped["diagnostics"]["executability"]["repeat_miss_jobs"] == []
    empty = get_performance_rollup(reader, MANAGER, date=DAY + timedelta(days=14), repeat_miss_page=1)
    assert empty["diagnostics"]["executability"]["repeat_miss_jobs"] is None


def test_ie_repeat_misses_have_bounded_pages(svc, monkeypatch):
    def jobs(*args, **kwargs):
        for i in range(103):
            for n in range(3):
                job = JobOutcome(f"SOI{i:03}", None, "missed", F(1), False, 1301)
                yield StoredJob("test", "PROD-A", str(n), DAY, "SOUTH", job, None)

    monkeypatch.setattr(history, "jobs", jobs)
    diagnostic = get_performance_rollup(svc, MANAGER, date=DAY, repeat_miss_page=3)["diagnostics"]
    page = diagnostic["executability"]
    assert page["repeat_miss_jobs"] == ["SOI100", "SOI101", "SOI102"]
    assert page["repeat_miss_count"] == 103
    assert page["repeat_miss_pages"] == page["repeat_miss_page"] == 3


def test_unexplained_must_filter_binds_all_three_facts_to_one_unit():
    def row(line, outcome, tier, reason, minutes=20):
        job = JobOutcome("W", None, outcome, F(minutes), False, line, causes=reason, priority_tier=tier)
        return StoredJob("E", "PROD-A", SHIFT, DAY, "SOUTH", job, None)

    missing = "NO_REASON_ON_RECORD"
    rows = [
        row(1, "done", "MUST", None),
        row(1, "missed", "FILL", missing),
        row(2, "missed", "MUST", "LATE_PART"),
        row(2, "missed", "PLAN", missing),
        row(3, "excused", "MUST", missing),
        row(4, "missed", None, missing),
        row(5, "missed", "MUST", "NOT_NO_REASON_ON_RECORD"),
        row(6, "missed", "MUST", missing + ",WITHDRAWN_WORK_STAYS_IN_B0"),
        row(6, "done", "FILL", None, 60),
        row(7, "missed", "MUST", missing),
    ]
    result = rollup.job_patterns(iter(rows), group="job_aircraft", outcome="unexplained_must", limit=1)
    (first,) = result["jobs"]
    assert first["line"] == 6 and first["adherence"] == F(3, 4)
    assert first["planned_minutes"] == 80 and first["causes"][missing] == 1
    assert result["totals"]["groups"] == 2 and result["totals"]["missed"] == 40
    assert result["totals"]["planned_minutes"] == 100
    assert rollup.job_patterns(rows)["totals"]["groups"] == 1


@pytest.mark.parametrize("outcome", ["all", "unexplained_must", "missed", "done"])
def test_aggregate_and_all_attempts_are_independent_of_job_page(outcome):
    def records():
        for line in range(1, 311):
            for result in ("done", "missed") if line % 3 else ("done",):
                job = JobOutcome(
                    "W-001",
                    None,
                    result,
                    F(10),
                    False,
                    line,
                    priority_tier="MUST" if line % 2 else "PLAN",
                    causes="NO_REASON_ON_RECORD" if result == "missed" else None,
                )
                yield StoredJob("E", "PROD-A", SHIFT, DAY, "SOUTH", job, None)

    def read(page, limit):
        return rollup.job_patterns(
            records(), group="job_aircraft", outcome=outcome, limit=limit, job_page=page
        )

    all_rows = read(1, 500)
    seen = []
    for page in range(1, 9):
        section = read(page, 50)
        assert section["totals"] == all_rows["totals"] and len(section["jobs"]) <= 50
        seen.extend(section["jobs"])
    assert seen == all_rows["jobs"]
    assert not section["jobs"] and all(r["done"] == 10 for r in seen)
    if outcome == "unexplained_must":
        assert len(seen) == 103 and all(r["line"] % 2 and r["line"] % 3 for r in seen)
        assert all(r["adherence"] == F(1, 2) for r in seen)


@pytest.mark.parametrize("invalid", [False, True, -1, 0, 1.0, 1_000_001, None, "", "1"])
def test_invalid_job_page_rejected_before_streaming(invalid):
    def records():
        pytest.fail("Invalid page attempted to read history")
        yield

    with pytest.raises(rollup.RollupError, match="INVALID_PAGE"):
        rollup.job_patterns(records(), job_page=invalid)


def test_job_page_selects_only_authorized_history(svc):
    _save(svc, "PROD-A", soi="A")
    _save(svc, "PROD-A", soi="C", number=2)
    _save(svc, "PROD-B", soi="B")
    reader = role(svc, "app")
    for page in (2, "2"):
        result = get_performance_jobs(
            reader, LEAD, level="team", node="PROD-A", period="day", date=DAY, job_page=page, limit=1
        )
        assert [r["soi"] for r in result["jobs"]] == ["C"]
        assert result["team_shifts"] == result["totals"]["groups"] == 2
