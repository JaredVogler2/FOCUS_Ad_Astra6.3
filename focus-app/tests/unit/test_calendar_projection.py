"""A19–A24, A74 and A88 on the calendar and station projection path."""

from dataclasses import replace
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from focus.calendar import (
    CalendarService,
    ShiftPolicy,
    admit_line_calendars,
    build_shift,
    shifts_between,
)
from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data import projections
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.calendar_admission import CalendarFacts, StationFacts
from focus.data.calendar_projection import register_calendar_projections, shift_row
from focus.data.cs_windows import build_cs_facts, due_instant, needed_pairs
from focus.data.datasets import CaptureResult
from focus.data.fixture_store import FixtureStore
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.timebase import from_minute, to_minute

CUT = FIXTURE_CLOCK.now()
RUN = "RUN-" + "a" * 64
SNP = "SNP-" + "e" * 64
DATASET = digest_id("DS", (RUN, "cs_windows"))
AIRCRAFT = "focus.SnapshotAircraft"
STATION = "focus.SnapshotControlStationFact"
DAY = "focus.SnapshotCalendarDay"
SHIFT = "focus.SnapshotShift"


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _one(rows, **criteria):
    (record,) = (r for r in rows if criteria.items() <= r.items())
    return record


def _job(line, soi, status="AVAILABLE", station="744"):
    return {
        "LINE_NUMBER": line,
        "SHOP_ORDER_IDENTIFIER": soi,
        "SHOP_ORDER_STATUS": status,
        "CURRENT_CONTROL_STATION": station,
        "TEAM": "PROD-A",
    }


def _day(line, day, status, generation=7):
    return {
        "IS_ACTIVE": True,
        "LOAD_ID": generation,
        "LINE_NUMBER": line,
        "CALENDAR_DATE": day,
        "DAY_STATUS": status,
        "POSITION": "A",
        "LAST_MODIFIED_DT": "2026-10-23",
    }


def _station(line, load=None, unload="2026-10-30", generation=9):
    return {
        "IS_ACTIVE": True,
        "CONTROL_STATION": 744,
        "LINE_NUMBER": line,
        "LOAD_ID": generation,
        "CS_OP_LOAD": load,
        "CS_OP_UNLOAD": unload,
        "MBU": "DEMO",
        "LOAD_REF_POS": "B",
        "LOAD_OFFSET": -2,
        "UNLOAD_REF_POS": "A",
        "UNLOAD_OFFSET": 1,
    }


@pytest.fixture(scope="module")
def inventory(policy):
    jobs = (
        _job(1, "a"),
        _job(1, "b", "COMPLETE"),
        _job(1, "d"),
        _job(1, "d"),
        _job(1, "e", "ON HOLD"),
        _job(2, "f"),
        _job(3, "g", station="0744"),
    )
    census = build_census(
        CaptureResult("master_task_list", "ROWS", jobs),
        ScopeConfig("DEMO", "787", excluded={2: "approved"}),
        policy,
    )
    book = DispositionBook.from_census(census)
    for key in ((1, "a"), (1, "e")):
        book.flag_conditional(census.job_index[key], "TEST")
        book.flag_executable_only(census.job_index[key], "TEST")
    book.seal()
    dates = (
        _day(1, "2026-10-24", "WORKING"),
        _day(1, "2026-10-25", "NONWORKING"),
        _day(1, "2026-10-27", "WEEKEND"),
        _day(1, "2026-10-28", "WORKING"),
        _day(1, "2026-10-29", "WORKING"),
        _day(1, "2026-10-29", "WEEKEND"),
        _day(3, "2026-10-27", "WORKING"),
        _day(3, "2026-10-28", "WORKING", 10),
    )
    calendars = admit_line_calendars(dates, policy, census.lines)
    rules = ShiftPolicy.from_policy(policy)
    shifts = tuple(shifts_between(date(2026, 10, 24), date(2026, 10, 29), rules, "DEMO"))
    service = CalendarService(calendars, rules, "DEMO")
    last = {line: service.last_eligible_end(line, to_minute(CUT)) for line in census.lines}
    calendar = CalendarFacts(
        calendars,
        shifts,
        last,
        {1: "CALENDAR_ENDS_BEFORE_DUE", 2: None, 3: None},
        rules.timezone,
        rules,
    )
    raw = (
        _station(1),
        _station(2, generation=7),
        _station(2, generation=8),
        _station(3, load="2026-10-26"),
    )
    facts = build_cs_facts(raw, needed_pairs(census), {}, policy, rules.timezone, calendars, DATASET)
    due = {line: due_instant(facts[line, "744"], policy) for line in census.lines}
    stations = StationFacts(raw, facts, due)
    return SimpleNamespace(
        source_run_id=RUN,
        namespace="FIXTURE",
        site="DEMO",
        program="787",
        id=SNP,
        census=census,
        customer_by_line={},
        dispositions=book,
        sections={"calendars": calendar, "cs_facts": stations},
    )


def _project(inventory, **changes):
    return projections.projection_rows(
        SimpleNamespace(**{**vars(inventory), "sections": {**inventory.sections, **changes}})
    )


def test_admitted_days_preserve_holes_conflicts_and_shift_decisions(inventory):
    rows = _project(inventory)
    assert set(rows) == {DAY, SHIFT, AIRCRAFT, STATION}
    assert len(rows[DAY]) == 6 and len(rows[SHIFT]) == 18
    by_day = {r["CalendarDate"].day: r for r in rows[DAY]}
    assert by_day[24]["S12Decision"] == by_day[24]["S3Decision"] == "WORKDAY"
    assert by_day[25]["S12Decision"] == "NONWORKING_DAY"
    assert by_day[25]["S3Decision"] == "S3_NEXT_DAY_UNKNOWN"
    hole = by_day[26]
    assert hole["DayStatus"] == "HOLE" and hole["LoadId"] == 7
    assert hole["RawDayStatus"] is hole["LastModifiedDate"] is hole["Position"] is None
    assert by_day[27]["S3Decision"] == "S3_EXCEPTION"
    assert by_day[28]["Position"] == "A" and by_day[28]["LastModifiedDate"] == date(2026, 10, 23)
    assert by_day[29]["DayStatus"] == "UNKNOWN"
    for d in (26, 29):
        assert by_day[d]["S12Decision"] == by_day[d]["S3Decision"] == "CALENDAR_DATE_UNKNOWN"
    with projections.workforce_writers():
        register_calendar_projections()
        register_calendar_projections()
        assert projections.provider_registered(DAY)
    assert not projections.provider_registered(DAY)


def test_dispositions_and_coverage_reconcile_every_aircraft(inventory):
    rows = _project(inventory)[AIRCRAFT]
    assert len(rows) == 3
    first = _one(rows, LineNumber=1)
    assert first["SourceRows"] == 5 and first["CensusJobs"] == 4 and first["DuplicateSourceRows"] == 1
    assert first["VerifiedCompleteJobs"] == first["BlockedJobs"] == first["QuarantinedJobs"] == 1
    assert first["AdmittedOpenJobs"] == first["ConditionalJobs"] == first["ExecutableOnlyJobs"] == 1
    assert first["CalendarHoles"] == first["CalendarConflictDays"] == 1
    assert first["CalendarStatus"] == "ADMITTED" and first["CalendarLoadId"] == 7
    assert first["CoverageGap"] == "CALENDAR_ENDS_BEFORE_DUE"
    assert first["LastEligibleShiftEndUtc"] == from_minute(
        inventory.sections["calendars"].last_eligible[1]
    )
    second = _one(rows, LineNumber=2)
    assert second["ScopeAdmission"] == "EXCLUDE" and second["ExcludedJobs"] == 1
    assert second["CalendarStatus"] == "MISSING" and second["CalendarRevision"] is None
    third = _one(rows, LineNumber=3)
    assert third["CalendarStatus"] == "CONFLICT" and third["CalendarLoadId"] is None


def test_p10_01_missing_load_retains_resolved_unload_but_conflict_has_no_due(inventory):
    rows = _project(inventory)
    station = _one(rows[STATION], LineNumber=1, StationText="744")
    aircraft = _one(rows[AIRCRAFT], LineNumber=1)
    assert station["ReasonCode"] == "CS_EARLIEST_MISSING" and station["FactStatus"] == "GAP"
    assert station["EarliestUtc"] is aircraft["Cs744LoadDate"] is None
    assert aircraft["Cs744UnloadDate"] == date(2026, 10, 30)
    assert aircraft["DueState"] == "KNOWN" and aircraft["DueUnknownReason"] is None
    assert aircraft["DueProxyDate"] == date(2026, 11, 1)
    assert station["DueUtc"] == aircraft["DueUtc"] == datetime.fromisoformat("2026-11-02T05:00:00Z")
    assert station["SourceTimezone"] == "America/New_York" and station["SourceDatasetId"] == DATASET
    assert strict_loads(station["SourceRowOrdinalsJson"]) == [0]
    assert station["LoadOffset"] == -2 and station["UnloadOffset"] == 1
    conflict = _one(rows[AIRCRAFT], LineNumber=2)
    assert conflict["DueUtc"] is None and conflict["DueUnknownReason"] == "CS_LOAD_CONFLICT"
    assert strict_loads(_one(rows[STATION], LineNumber=2)["ActiveLoadIdsJson"]) == [7, 8]
    also = _one(rows[STATION], LineNumber=3, StationText="0744")
    assert also["ControlStation"] == 744 and not also["IsDueStation"] and also["DueUtc"] is None
    assert _one(rows[STATION], LineNumber=3, StationText="744")["IsDueStation"]


def test_unknown_due_without_a_station_is_not_inferred(inventory):
    stations = inventory.sections["cs_facts"]
    facts = dict(stations.cs_facts)
    del facts[3, "744"]
    revised = replace(stations, cs_facts=facts, due={**stations.due, 3: (None, "CS_WINDOW_GAP")})
    row = _one(_project(inventory, cs_facts=revised)[AIRCRAFT], LineNumber=3)
    assert row["DueState"] == "UNKNOWN" and row["DueUnknownReason"] == "CS_WINDOW_GAP"
    assert row["Cs744UnloadDate"] is row["DueUtc"] is None


@pytest.mark.parametrize(
    ("day", "elapsed", "opened", "cap", "cut"),
    [
        (date(2026, 10, 31), 480, 400, 340, "2026-11-01T09:15:00Z"),
        (date(2026, 3, 7), 360, 300, 300, "2026-03-08T09:15:00Z"),
    ],
)
def test_dst_projection_preserves_utc_windows_and_local_start(day, elapsed, opened, cap, cut, policy):
    shift = build_shift(day, 3, ShiftPolicy.from_policy(policy), "DEMO")
    row = shift_row(SimpleNamespace(id=SNP), shift, policy)
    assert row["StartLocal"] == datetime.combine(day, datetime.min.time()).replace(hour=23)
    assert row["WallMinutes"] == elapsed and row["DstAdjusted"]
    assert row["OpenRegularMinutes"] == opened and row["RegularCapMinutes"] == cap
    assert row["NoStartCutoffUtc"] == datetime.fromisoformat(cut)
    assert row["OtWindowStartUtc"] == row["EndUtc"]
    assert all(a.endswith("Z") and b.endswith("Z") for a, b in strict_loads(row["RegularWindowsJson"]))
    protected = strict_loads(row["ProtectedWindowsJson"])
    assert sum(b - a for a, b, _ in shift.protected_windows) == elapsed - opened
    assert ("BREAK" in {kind for _, _, kind in protected}) == (day.month == 10)
    rows = {SHIFT: [row]}
    projections.verify_projections(
        projections.projection_fixture_rows(rows), SNP, projections.projection_manifest(rows)
    )


def test_no_ambiguous_lineage_or_silent_station_aliases(inventory):
    stations = inventory.sections["cs_facts"]
    fact = stations.cs_facts[1, "744"]
    for invalid in (
        replace(fact, source_dataset_id=digest_id("DS", ("some-other-run", "cs_windows"))),
        replace(fact, source_row_ordinals=(len(stations.raw_cs_rows),)),
    ):
        revised = replace(stations, cs_facts={**stations.cs_facts, (1, "744"): invalid})
        with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
            _project(inventory, cs_facts=revised)
    unsupported = replace(fact, date_mode="OTHER")
    revised = replace(stations, cs_facts={**stations.cs_facts, (1, "744"): unsupported})
    with pytest.raises(SqlError, match="CS_CONVERSION_POLICY_MISSING"):
        _project(inventory, cs_facts=revised)
    alias = replace(fact, station_text="744 ", is_due_station=False, due_proxy=None, due_at=None)
    revised = replace(stations, cs_facts={**stations.cs_facts, (1, "744 "): alias})
    with pytest.raises(SqlError, match="PROJECTION_STATION_KEY_COLLISION"):
        _project(inventory, cs_facts=revised)


def test_fixture_cut_rebuilds_and_matches_projection(tmp_path):
    cfg = load_settings({})
    store = FixtureStore(tmp_path / "inventory")
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    req = AcquireRequest("fixture", cfg.scope_key, CUT, "source-calendar")
    result = acquire_admit(req, deps)
    assert result.head_moved
    snapshot = rebuild_from_run(
        result.run_id, repo, deps.policy, req.code_ref, settings=cfg, policy_set=deps.policy_set
    )
    rows = projections.projection_rows(snapshot)
    assert len(rows[AIRCRAFT]) == 6
    assert {(r["LineNumber"], r["StationText"]) for r in rows[STATION]} == set(
        needed_pairs(snapshot.census)
    )
    assert sum(r["IsDueStation"] for r in rows[STATION]) == 6
    assert len(rows[SHIFT]) == 69 and len(rows[DAY]) == 138
    manifest = projections.projection_manifest(rows)
    projections.verify_projections(store.get("artifact:" + snapshot.id)["rows"], snapshot.id, manifest)
    assert _one(rows[AIRCRAFT], LineNumber=1301)["DueUtc"] == datetime.fromisoformat(
        "2026-10-31T04:00Z"
    )
    assert _one(rows[AIRCRAFT], LineNumber=1306)["DueUtc"] == datetime.fromisoformat(
        "2026-11-02T05:00Z"
    )
