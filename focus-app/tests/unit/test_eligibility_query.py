"""Read admitted projections without inventing crew feasibility or bridging invalid windows."""

from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.data import eligibility_query as query
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from tests.support.eligibility import DAY, build_projection


@pytest.fixture(scope="module")
def abc(tmp_path_factory):
    store = FixtureStore(tmp_path_factory.mktemp("projection") / "case")
    case = build_projection(store, variant="abc")
    jobs = {r["Soi"]: r["JobId"] for r in case.rows["focus.SnapshotJob"]}
    people = {r["BemsId"]: r["PersonId"] for r in case.rows["focus.SnapshotPerson"]}
    return store, case.snapshot.id, jobs, people


def test_partial_qualification_preserves_both_sides_of_revocation(abc):
    store, sid, jobs, people = abc
    job = jobs["DEMO-1301-FGI"]
    who = people["DEMO-A1-01"]
    result = query.job_shifts(store, sid, job, DAY, 1, "EXECUTABLE", False)
    assert result["status"] == "ok" and "diff" not in result
    (shift,) = result["shifts"]
    assert shift["date"] == DAY.isoformat() and shift["shift"] == 1
    assert next(p for p in shift["people"] if p["person"] == who) == {
        "person": who,
        "decision": "QUALIFIED_PART_WINDOW",
        "qualified_intervals": [
            ["2026-10-26T10:00:00Z", "2026-10-26T12:00:00Z"],
            ["2026-10-26T18:00:00Z", "2026-10-26T19:30:00Z"],
        ],
    }
    slots = query.person_slots(store, sid, who)
    summary = next(r for r in slots if r["job_id"] == job)
    assert summary["qualified_shifts"] == 3 and summary["whole_window_shifts"] == 2
    assert summary["forecast_shifts"] == summary["executable_shifts"] == 3
    assert b"DEMO-A1-" not in canonical_bytes([slots, result])


def test_only_individual_superset_in_exact_demand_pool(abc):
    store, sid, jobs, people = abc
    job = jobs["DEMO-1301-A2"]
    shifts = query.job_shifts(store, sid, job, None, 1, "EXECUTABLE", False)["shifts"]
    assert len(shifts) == 3 and all(s["crew_count"] == 2 for s in shifts)
    # One individually qualified person is visible even though two are needed.
    for s in shifts:
        assert [p["person"] for p in s["people"]] == [people["DEMO-A1-07"]]
    other = query.person_slots(store, sid, people["DEMO-B1-02"])
    assert not any(row["job_id"] == job for row in other)


def test_projected_empty_is_distinct_from_outside_horizon(abc):
    store, sid, jobs, _ = abc
    job = jobs["DEMO-1301-A1"]
    (shift,) = query.job_shifts(store, sid, job, DAY, 1, "EXECUTABLE", False)["shifts"]
    assert shift["people"] == []
    missing = query.job_shifts(store, sid, job, DAY + timedelta(days=3), 1, "EXECUTABLE", False)
    assert missing["status"] == "unavailable" and missing["code"] == "ELIGIBILITY_NOT_PROJECTED"
    assert query.job_shifts(store, sid, job, DAY, 1, "EXECUTABLE", True)["code"] == "SQL_REQUIRED"


def test_synthetic_no_requirements_never_executable(abc):
    store, sid, jobs, people = abc
    job = jobs["DEMO-1306-PSC6"]
    (forecast,) = query.job_shifts(store, sid, job, DAY, 1, "FORECAST", False)["shifts"]
    (executable,) = query.job_shifts(store, sid, job, DAY, 1, "EXECUTABLE", False)["shifts"]
    assert len(forecast["people"]) == 10 and executable["people"] == []
    assert {p["decision"] for p in forecast["people"]} == {"NO_REQUIREMENTS"}
    slots = query.person_slots(store, sid, people["VIRTUAL-PSC-S1-01"])
    slot = next(row for row in slots if row["job_id"] == job)
    assert slot["forecast_shifts"] == 3 and slot["executable_shifts"] == 0
    unknown = query.job_shifts(store, sid, jobs["DEMO-1306-TST6B"], None, None, "FORECAST", False)
    assert unknown["shifts"] == []


@pytest.mark.parametrize("change", ["missing", "duplicate", "piece"])
def test_compare_sql_reports_exact_parity_difference(abc, monkeypatch, change):
    store, sid, jobs, _ = abc
    job = jobs["DEMO-1301-A2"]
    expected = next(
        r
        for r in query._fixture_rows(store, sid, job=job, day=DAY, shift=1)
        if r.executable and r.decision == "QUALIFIED_WHOLE_WINDOW"
    )
    observed = {
        "missing": [],
        "duplicate": [expected, expected],
        "piece": [expected._replace(end="2026-10-26T12:00:00Z", decision="QUALIFIED_PART_WINDOW")],
    }[change]

    # Inject a divergent view at the read boundary. The complete SQL path has its own engine test.
    def read(cur, store, snapshot, *, view=False, **filters):
        assert snapshot == sid and filters == {"job": job, "day": DAY, "shift": 1}
        return observed if view else [expected]

    monkeypatch.setattr(query, "_sql_rows", read)
    result = query.job_shifts(
        SimpleNamespace(transaction=nullcontext), sid, job, DAY, 1, "EXECUTABLE", True
    )
    assert result["status"] == "invalid" and result["code"] == "ELIGIBILITY_PARITY_DIFFERENCE"
    assert [r["only_in"] for r in result["diff"]] == {
        "missing": ["projection"],
        "duplicate": ["sql"],
        "piece": ["projection", "sql"],
    }[change]
    assert all(r["person"] == expected.person for r in result["diff"])


def test_malformed_partial_evidence_is_not_collapsed(abc):
    store, sid, jobs, _ = abc
    row = next(r for r in query._fixture_rows(store, sid, job=jobs["DEMO-1301-FGI"]) if r.count == 2)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        row._replace(intervals=None).person_info()
