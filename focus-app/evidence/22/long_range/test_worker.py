"""Real temporary fixture histories. No synthetic projection patches except explicit fault injection."""

import itertools
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from threading import Event

import pytest

from focus.config import load_settings
from focus.performance import history, rollup, score
from focus.runtime import build_services
from focus.web.security import DEMO_PERSONAS
from tests.integration.test_performance_rollup import _save

from .worker import DAY, Assignment, ReportStopped, report, windows

FIRST = date(2023, 1, 1)
LAST = date(2026, 12, 31)
MANAGER = DEMO_PERSONAS["manager"]
LEAD = DEMO_PERSONAS["lead-prod-a"]


@pytest.fixture
def svc(tmp_path):
    s = build_services(load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "evaluator"}))
    s.repositories.sources.register(s.policies.grading)
    return s


def planned(svc, *days):
    return tuple(Assignment("PROD-A", "SOUTH", svc.settings.scope_key, d, d, (1,)) for d in days)


@pytest.mark.parametrize("days", [1, 92, 400, 401, 1461])
def test_real_history_exact_and_nonoverlapping(svc, days):
    last = FIRST + (days - 1) * DAY
    periods = list(windows(FIRST, last, svc.policies.grading))
    assert periods[0][0] == FIRST and periods[-1][1] == last
    assert all((end - start).days < 400 for start, end in periods)
    assert all(a[1] + DAY == b[0] for a, b in itertools.pairwise(periods))
    unique = sorted({day for pair in periods for day in pair})
    saved = [_save(svc, day=d, done=i * 20 + 10, unplanned=i % 3 * 10) for i, d in enumerate(unique)]
    reference = score.aggregate(saved, svc.policies.grading)
    events = []
    result = report(svc, LEAD, planned(svc, *unique), FIRST, last, level="team", progress=events.append)
    assert result["expected"] == len(saved) and result["missing"] == 0
    assert result["summary"]["official"] == rollup.result_data(reference)
    assert result["summary"]["team_shifts"] == len(saved)
    assert [e["through"] for e in events] == [last for first, last in periods]


def test_correction_during_run_restarts_against_new_generation(svc):
    _save(svc, day=FIRST)
    _save(svc, day=LAST, b=100, done=100)
    roster = planned(svc, FIRST, LAST)
    before = report(svc, MANAGER, roster, FIRST, LAST)
    assert before["summary"]["official"]["score"] == 60
    events = []

    def change(event):
        events.append(event)
        if len(events) == 1:
            _save(svc, day=FIRST, done=300)

    after = report(svc, MANAGER, roster, FIRST, LAST, progress=change)
    assert after["attempts"] == 2 and after["revision"] != before["revision"]
    assert events[1]["event"] == "restart" and events[1]["days"] == 0
    assert after["summary"]["official"]["score"] == 80
    assert after["summary"]["team_shifts"] == 2
    assert len(history.revisions(svc, "PROD-A")) == 3
    assert report(svc, MANAGER, roster, FIRST, LAST)["summary"] == after["summary"]


def test_final_window_drift_and_cancellation_never_return_stale_data(svc):
    _save(svc, day=FIRST)
    roster = planned(svc, FIRST)

    def change(e):
        if e.get("through") == LAST:
            _save(svc, day=FIRST, done=300)

    with pytest.raises(ReportStopped, match="REVISION_DRIFT"):
        report(svc, MANAGER, roster, FIRST, LAST, max_restarts=0, progress=change)
    cancel = Event()
    events = []

    def stop(event):
        events.append(event)
        cancel.set()

    with pytest.raises(ReportStopped, match="CANCELLED"):
        report(svc, MANAGER, roster, FIRST, LAST, cancel=cancel, progress=stop)
    assert len(events) == 1 and events[0]["days"] == 400
    assert report(svc, MANAGER, roster, FIRST, LAST)["summary"]["official"]["score"] == 75


def test_denied_membership_in_final_window_prevents_any_performance_read(svc, monkeypatch):
    _save(svc, day=FIRST)
    _save(svc, "PROD-B", day=LAST)
    monkeypatch.setattr(history, "iter_rows", lambda *a, **k: pytest.fail("unauthorized row read"))
    with pytest.raises(ReportStopped, match="OUT_OF_SCOPE"):
        report(svc, LEAD, planned(svc, FIRST), FIRST, LAST)
    with pytest.raises(rollup.RollupError, match="OUT_OF_SCOPE"):
        report(svc, LEAD, planned(svc, FIRST), FIRST, LAST, level="team", node="PROD-B")


def test_absent_differs_from_present_withheld_and_policy_change(svc, monkeypatch):
    _save(svc, day=FIRST)
    roster = planned(svc, FIRST, LAST)
    missing = report(svc, MANAGER, roster, FIRST, LAST)
    assert missing["missing"] == 1 and missing["summary"] is None
    assert missing["covered_only"]["team_shifts"] == 1
    _save(svc, day=LAST, gap=True)
    withheld = report(svc, MANAGER, roster, FIRST, LAST)["summary"]
    assert withheld["official"]["score"] is None and withheld["partial"]["label"] == "PARTIAL"
    assert withheld["partial"]["missing"] == 1
    original = history.iter_rows

    def changed_policy(*args, **kwargs):
        for row in original(*args, **kwargs):
            if row.shift.production_day == LAST:
                row = row._replace(evaluation=replace(row.evaluation, policy_sha="d" * 64))
            yield row

    monkeypatch.setattr(history, "iter_rows", changed_policy)
    mixed = report(svc, MANAGER, roster, FIRST, LAST)["summary"]
    assert "MIXED_POLICY" in mixed["official"]["reasons"] and mixed["official"]["score"] is None


def test_no_duplicate_members_or_overlapping_rosters(svc, monkeypatch):
    _save(svc, day=FIRST)
    roster = planned(svc, FIRST)
    with pytest.raises(ReportStopped, match="AMBIGUOUS_ROSTER"):
        report(svc, MANAGER, roster * 2, FIRST, LAST)
    (row,) = history.rows(svc)
    monkeypatch.setattr(history, "iter_rows", lambda *a, **k: iter((row, row)))
    with pytest.raises(ReportStopped, match="DUPLICATE_TEAM_SHIFT"):
        report(svc, MANAGER, roster, FIRST, LAST)


def test_concurrent_reports_have_identical_pins_and_totals(svc):
    _save(svc, day=FIRST)
    _save(svc, day=LAST)
    roster = planned(svc, FIRST, LAST)
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda _: report(svc, MANAGER, roster, FIRST, LAST), range(8)))
    assert all(r == replies[0] for r in replies)
    assert replies[0]["summary"]["team_shifts"] == 2
