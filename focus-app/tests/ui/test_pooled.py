"""A59 UI parity using stored synthetic evaluations and both live HTTP surfaces."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from focus.web.app import create_app
from tests.integration.test_performance_rollup import DAY, SHIFT, _save, svc
from tests.ui.test_shell import LAYOUTS, _loaded, _serve, browser, page

__all__ = ("browser", "page", "svc")


@pytest.fixture
def pooled_host(svc):
    _save(svc, "PROD-A", b=400, done=200)
    _save(svc, "PROD-B", b=100, done=100)
    # An unscored second shift exposes a leaked day/week filter.
    _save(svc, "PROD-A", number=2, gap=True)
    web = replace(svc, settings=replace(svc.settings, role="web"))
    yield from _serve(create_app(services=web))


def test_pooled_score_matches_shift_and_rollup(page, pooled_host):
    login = page.request.post(
        pooled_host + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
    )
    assert login.status == 303
    params = f"level=business_unit&period=shift&date={DAY.isoformat()}&shift=1&by=shift"
    previous = None
    for layout in LAYOUTS:
        with page.expect_response("**/api/v1/performance?*") as response:
            page.goto(pooled_host + layout + "#performance?shift_id=" + SHIFT)
        detail = _loaded(page, "performance")
        shift = response.value.json()["data"]
        assert shift["shift_id"] == SHIFT and shift["team"] is None
        assert {row["team"]: row["score"] for row in shift["goals"]} == {
            "PROD-A": "50.0",
            "PROD-B": "100.0",
        }
        pooled = shift["pooled"]
        assert pooled["score"] == "60.0"
        assert pooled["components"]["d"] == {"num": 500, "den": 1}
        assert pooled["components"]["cp"] == {"num": 300, "den": 1}
        headline = detail.locator("[data-metric=pooled-score]")
        expect(headline).to_contain_text(pooled["score"])
        expect(headline).not_to_contain_text("75.0")
        expect(detail.locator(".shift-formula").first).to_contain_text("100 × O / B")
        metrics = detail.locator("[data-metric]").all_text_contents()
        with page.expect_response("**/api/v1/performance/rollup?*") as response:
            page.goto(pooled_host + layout + "#rollups?" + params)
        rollup = _loaded(page, "rollups")
        assert parse_qs(urlsplit(response.value.url).query) == parse_qs(params)
        history = response.value.json()["data"]
        assert history["team_shifts"] == 2
        assert history["official"] == pooled
        assert history["policy"]["charge_basis"] == "B"
        expect(rollup.get_by_test_id("promise-coverage")).to_contain_text("unavailable")
        headline = rollup.get_by_test_id("period-result")
        expect(headline).to_contain_text(pooled["score"])
        expect(headline).not_to_contain_text("75.0")
        expect(rollup).to_have_attribute("data-job-state", "ready")
        metrics.extend(rollup.locator("[data-metric]").all_text_contents())
        assert previous is None or metrics == previous
        previous = metrics


@pytest.fixture(params=[(width, layout) for width in (375, 390, 820, 1280) for layout in LAYOUTS])
def period_layout(request, page):
    width, layout = request.param
    page.set_viewport_size({"width": width, "height": 900})
    return layout


def _open_period(page, url, layout):
    assert (
        page.request.post(url + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0).status
        == 303
    )
    page.goto(url + layout + "#rollups?level=business_unit&period=shift&date=2026-10-26&shift=1")
    return _loaded(page, "rollups")


def test_summary_precedes_slow_jobs_and_keeps_filter_edits(page, pooled_host, period_layout):
    waiting = []
    page.route("**/api/v1/performance/jobs?*", lambda route: waiting.append(route))
    with page.expect_request("**/api/v1/performance/jobs?*"):
        view = _open_period(page, pooled_host, period_layout)
    expect(view.locator(".period-value")).to_have_text("60.0")
    expect(view).to_have_attribute("data-job-state", "loading")
    expect(view.get_by_test_id("performance-jobs")).to_have_count(0)
    view.get_by_label("Date", exact=True).fill("2026-10-29")
    waiting.pop().continue_()
    expect(view).to_have_attribute("data-job-state", "ready")
    expect(view.get_by_test_id("performance-jobs")).to_be_visible()
    expect(view.get_by_label("Date", exact=True)).to_have_value("2026-10-29")
    expect(view.get_by_test_id("period-result")).to_contain_text("2026-10-26")


def test_changed_period_cancels_old_job_page(page, pooled_host, period_layout):
    waiting = []
    page.route("**/api/v1/performance/jobs?*", lambda route: waiting.append(route), times=1)
    with page.expect_request("**/api/v1/performance/jobs?*"):
        view = _open_period(page, pooled_host, period_layout)
    expect(view).to_have_attribute("data-job-state", "loading")
    view.get_by_label("Shift", exact=True).select_option("2")
    with page.expect_event("requestfailed", predicate=lambda req: req == waiting[0].request):
        view.get_by_role("button", name="Apply").click()
    expect(view.get_by_test_id("period-result")).to_contain_text("Shift 2")
    expect(view.get_by_test_id("period-result")).to_contain_text("No score")
    expect(view.get_by_test_id("performance-jobs")).to_be_visible()
    expect(view.locator(".period-value, [role=alert]")).to_have_count(0)


def test_job_failure_retains_summary_and_retries_just_details(page, pooled_host, period_layout):
    summaries = []
    page.on("request", lambda req: summaries.append(req) if "/performance/rollup?" in req.url else None)
    page.route(
        "**/api/v1/performance/jobs?*",
        lambda route: route.fulfill(
            status=503, json={"error": {"code": "BUSY", "message": "Try again."}}
        ),
        times=1,
    )
    view = _open_period(page, pooled_host, period_layout)
    expect(view.get_by_role("alert")).to_contain_text("Job outcomes unavailable")
    expect(view.locator(".period-value")).to_have_text("60.0")
    view.get_by_role("button", name="Retry jobs").click()
    expect(view.get_by_test_id("performance-jobs")).to_be_visible()
    expect(view.get_by_role("alert")).to_have_count(0)
    assert len(summaries) == 1


@pytest.mark.parametrize("status,code", [(401, "UNAUTHENTICATED"), (403, "FORBIDDEN")])
def test_lost_access_while_loading_jobs_clears_the_entire_result(
    page, pooled_host, period_layout, status, code
):
    pending = []
    page.route("**/api/v1/performance/jobs?*", lambda route: pending.append(route))
    with page.expect_request("**/api/v1/performance/jobs?*"):
        view = _open_period(page, pooled_host, period_layout)
    expect(view).to_have_attribute("data-job-state", "loading")
    expect(view.locator(".period-value")).to_have_text("60.0")
    assert view.get_attribute("data-revision-stamp")
    assert len(pending) == 1
    pending.pop().fulfill(status=status, json={"error": {"code": code, "message": "Access revoked."}})
    expect(view.get_by_role("alert")).to_contain_text(code)
    expect(view).to_have_attribute("data-job-state", "error")
    assert view.get_attribute("data-revision-stamp") is None
    expect(view.locator("[data-metric], .period-value, table")).to_have_count(0)
    expect(view.get_by_role("button", name="Retry jobs")).to_have_count(0)


@pytest.mark.parametrize("change", ["revision_stamp", "team_shifts", "policy_id"])
def test_changed_jobs_invalidate_the_summary(page, pooled_host, change, period_layout):
    def changed(route):
        result = route.fetch().json()
        if change == "policy_id":
            result["policy_id"] = "changed"
        else:
            result["data"][change] = 3 if change == "team_shifts" else "changed"
        route.fulfill(json=result)

    page.route("**/api/v1/performance/jobs?*", changed)
    view = _open_period(page, pooled_host, period_layout)
    expect(view).to_have_attribute("data-job-state", "stale")
    expect(view).to_contain_text("CURSOR_STALE")
    expect(view.get_by_role("button", name="Refresh")).to_be_visible()
    expect(view.locator("[data-metric], .period-value, table")).to_have_count(0)


def test_period_grade_keeps_approved_dates_and_unknown_coverage(page, svc):
    """An inclusive custom range pools the actual shift owners and exact minutes."""

    _save(svc, "PROD-A", b=400, done=200, note="SPLIT")
    _save(svc, "PROD-B", day=DAY + timedelta(days=5), b=100, done=100)
    _save(svc, "PROD-A", day=DAY + timedelta(days=6), gap=True)
    _save(svc, "PROD-B", day=DAY + timedelta(days=7), b=0, done=0)

    web = replace(svc, settings=replace(svc.settings, role="web"))
    with contextmanager(_serve)(create_app(services=web)) as url:
        assert (
            page.request.post(
                url + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
            ).status
            == 303
        )
        prefix = url + "/dashboard#rollups?level=superintendent&node=SOUTH&period=custom&by=shift&"
        page.goto(prefix + "from=2026-10-26&to=2026-10-31")
        view = _loaded(page, "rollups")
        result = view.get_by_test_id("period-result")
        expect(result).to_contain_text("Superintendent · SOUTH")
        expect(result).to_contain_text("2026-10-26 – 2026-10-31")
        expect(result).to_contain_text("2 team-shifts · 0 unscored")
        expect(result.locator(".period-value")).to_have_text("60.0")
        expect(view.locator(".period-grade:visible")).to_have_count(1)
        expect(view.locator(".score-cell:visible")).to_have_count(0)
        view.get_by_text("Excused minutes and shift ownership", exact=True).click()
        expect(view.get_by_test_id("shift-ownership")).to_contain_text("SPLIT")
        expect(view.get_by_test_id("shift-ownership")).to_contain_text("PROD-A")
        expect(view.get_by_text("Attribution unavailable.")).to_have_count(2)
        view.get_by_label("To", exact=True).fill("2026-11-01")
        # A draft date cannot relabel the loaded result.
        expect(result).to_contain_text("2026-10-26 – 2026-10-31")
        view.get_by_role("button", name="Apply").click()
        expect(result).to_contain_text("No score — unknown")
        expect(result).to_contain_text("1 unscored")
        expect(view.locator(".period-grade,.period-value")).to_have_count(0)
        expect(view.get_by_test_id("priority-review")).to_have_count(0)
        expect(view.get_by_test_id("partial")).to_be_hidden()
        view.get_by_text("Review the partial result", exact=True).click()
        expect(view.get_by_test_id("partial")).to_contain_text("Partial score · 60.0")
        page.goto(prefix + "from=2026-11-02&to=2026-11-02")
        expect(result).to_contain_text("No score — neutral")
        expect(view.locator(".period-grade,.period-value")).to_have_count(0)
        expect(view.get_by_test_id("priority-review")).to_have_count(0)
        expect(view.get_by_test_id("partial")).to_have_count(0)


def _priority_case(svc):
    """Persist a controlled grade with an unexplained MUST miss and eligible extra work."""
    from fractions import Fraction

    from focus.calendar import ShiftPolicy, build_shift
    from focus.codec import content_sha256
    from focus.contracts.planning import EarningUnit, FrozenGoal
    from focus.data.history_store import TeamShift
    from focus.ids import JobKey, PhaseKey, digest_id
    from focus.performance import diagnostics, history, lifecycle, outcomes, score
    from focus.timebase import Interval, from_minute
    from tests.unit.test_lifecycle import event

    shift = build_shift(DAY, 1, ShiftPolicy.from_policy(svc.policies.planning), svc.settings.site)
    start, end = from_minute(shift.start), from_minute(shift.end)
    team, policy = "PROD-A", svc.policies.grading
    pid = digest_id("PLN", "priority")
    gid = digest_id("GOAL", (pid, team, shift.id))
    phases = tuple(
        PhaseKey(
            JobKey(svc.settings.site, "787", 1301, "W-00" + str(i), None, None, None, None), "WORK", 1
        )
        for i in (1, 2, 3)
    )
    units = tuple(
        EarningUnit(
            digest_id("UNIT", (gid, ph.id, None)),
            ph.job,
            ph,
            None,
            Fraction(100),
            None,
            None,
            None,
            None,
            tier,
            "TEST",
            "v1",
        )
        for ph, tier in zip(phases[:2], ("PLAN", "MUST"), strict=True)
    )
    goal = FrozenGoal(
        gid,
        pid,
        team,
        shift.id,
        Interval(start, end),
        None,
        units,
        Fraction(200),
        content_sha256(tuple(u.id for u in units)),
        policy.policy_id,
    )
    plan = lifecycle.PlanHistory(pid, start, (goal,), (DAY,), head_version=1)
    reg = lifecycle.GoalRegistry((plan,), policy)
    events = [event(start + timedelta(minutes=i), phase=ph) for i, ph in enumerate(phases[::2], 1)]
    credits = lifecycle.credit_completions(reg, events, as_of=end)
    facts = lifecycle.unit_facts(reg, goal, credits)
    extra = lifecycle.offplan_facts(
        reg, credits, teams={phases[2]: team}, efforts={phases[2]: Fraction(100)}
    )
    components = score.components(facts, extra, (), policy)
    watch = diagnostics.swap_watch(facts, extra, tiers={u.id: u.tier for u in units})
    assert watch.possible_swap_MUST == 100
    jobs = outcomes.job_rows(units, facts, extra, (), ())
    # This is an isolated reporting projection, with no published SQL plan.
    # Keep the foreign keys absent just as in the other controlled vectors.
    row = TeamShift(
        DAY,
        1,
        start,
        end,
        svc.settings.scope_key,
        "SOUTH",
        None,
        None,
        None,
        jobs,
        loss_by_cause={
            "swap": watch,
            "executability": None,
            "promises": diagnostics.promise_coverage(goal, {phases[0]}),
        },
    )
    evidence = {
        "shift": row,
        "coverage": (),
        "unit_facts": facts,
        "oos": (),
        "offplan": extra,
        "job_names": {},
    }
    evaluation = score.build_evaluation(
        scope_key=svc.settings.scope_key,
        series_key=history.series(svc, "PROD-A", shift.id),
        revision=1,
        supersedes=None,
        goal_id=None,
        team="PROD-A",
        shift_id=shift.id,
        cutoff_utc=end,
        knowledge_time_utc=end,
        policy=svc.policies.grading,
        goal_set_sha=content_sha256(goal),
        evidence_sha=content_sha256(evidence),
        components=components,
        coverage_reasons=(),
    )
    return history.append(svc, evaluation, evidence).evaluation


def test_review_unexplained_must_without_regrading(page, svc):
    _priority_case(svc)
    web = replace(svc, settings=replace(svc.settings, role="web"))
    with contextmanager(_serve)(create_app(services=web)) as url:
        assert (
            page.request.post(
                url + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
            ).status
            == 303
        )
        for layout, width in zip(LAYOUTS, (390, 1280), strict=True):
            page.set_viewport_size({"width": width, "height": 920})
            selection = "level=team&node=PROD-A&period=custom&from=2026-10-26&to=2026-10-31&by=shift"
            page.goto(url + layout + "#rollups?" + selection)
            view = _loaded(page, "rollups")
            expect(view.locator(".period-value")).to_have_text("80.0")
            expect(view.locator(".period-grade")).to_have_text("Grade B")
            counts = view.get_by_test_id("promise-coverage")
            expect(counts).to_contain_text("1 of 2 promised jobs worked")
            expect(counts).to_contain_text("50%")
            expect(counts).to_contain_text("60% throughput / 40% adherence")
            review = view.get_by_test_id("priority-review")
            expect(review).to_contain_text("100 standard min")
            expect(review).to_contain_text("up to 100 min")
            with page.expect_response("**/api/v1/performance/jobs?*") as response:
                review.get_by_role("link", name="Review unexplained MUST misses").click()
            request = parse_qs(urlsplit(response.value.url).query)
            assert request == dict(
                parse_qs(selection.replace("&by=shift", "")),
                outcome=["unexplained_must"],
                group=["job_aircraft"],
            )
            assert [j["soi"] for j in response.value.json()["data"]["jobs"]] == ["W-002"]
            expect(view.get_by_label("Job outcome", exact=True)).to_have_value("unexplained_must")
            expect(view.locator(".period-value")).to_have_text("80.0")
            expect(view.get_by_test_id("performance-jobs")).to_contain_text("W-002")
            expect(view.get_by_test_id("performance-jobs")).not_to_contain_text("W-003")
            expect(review).to_contain_text("Matching jobs")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_manager_can_page_missed_jobs_without_changing_period_or_grade(page, svc):
    for k in range(51):
        _save(svc, "PROD-A", day=DAY + timedelta(days=k // 3), number=k % 3 + 1, soi=f"JOB-{k:03d}")
    web = replace(svc, settings=replace(svc.settings, role="web"))
    with contextmanager(_serve)(create_app(services=web)) as url:
        assert (
            page.request.post(
                url + "/auth/demo-login", form={"persona": "manager"}, max_redirects=0
            ).status
            == 303
        )
        for layout, width in zip(LAYOUTS, (390, 1280), strict=True):
            page.set_viewport_size({"width": width, "height": 900})
            selection = "level=team&node=PROD-A&period=custom&from=2026-10-26&to=2026-11-15&by=week&outcome=missed"
            prefix = url + layout + "#rollups?" + selection
            page.goto(prefix)
            view = _loaded(page, "rollups")
            grade = view.locator(".period-value")
            expect(grade).to_have_text("50.0")
            jobs = view.get_by_test_id("performance-jobs")
            nav = view.get_by_role("navigation", name="Job pages")
            expect(nav).to_contain_text("Page 1 of 2")
            expect(jobs).to_contain_text("JOB-049")
            expect(jobs).not_to_contain_text("JOB-050")
            with (
                page.expect_response("**/api/v1/performance/jobs?*") as response,
                page.expect_request("**/api/v1/performance/rollup?*") as rollup,
            ):
                nav.get_by_role("link", name="Next jobs").click()
            assert "job_page" not in parse_qs(urlsplit(rollup.value.url).query)
            assert parse_qs(urlsplit(response.value.url).query) == dict(
                parse_qs(selection.replace("&by=week", "")), job_page=["2"], group=["job_aircraft"]
            )
            assert [item["soi"] for item in response.value.json()["data"]["jobs"]] == ["JOB-050"]
            expect(grade).to_have_text("50.0")
            expect(nav).to_contain_text("Page 2 of 2")
            expect(jobs).to_contain_text("JOB-050")
            expect(nav.get_by_role("link", name="Next jobs")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            nav.get_by_role("link", name="Previous jobs").click()
            expect(nav).to_contain_text("Page 1 of 2")
            expect(jobs).to_contain_text("JOB-000")
            page.goto(prefix + "&job_page=3")
            expect(nav.get_by_role("link", name="First jobs")).to_be_visible()
            expect(jobs).to_have_count(0)
            expect(grade).to_have_text("50.0")
            nav.get_by_role("link", name="First jobs").click()
            expect(nav).to_contain_text("Page 1 of 2")
            nav.get_by_role("link", name="Next jobs").click()
            expect(nav).to_contain_text("Page 2 of 2")
            view.get_by_label("Job outcome", exact=True).select_option("done")
            expect(nav).to_contain_text("Page 1 of 2")
            expect(grade).to_have_text("50.0")
            assert "job_page" not in page.url
