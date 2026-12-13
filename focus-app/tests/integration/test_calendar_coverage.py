"""Stage 10 exercises immutable source replay and controlled variants of the same six lines."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit, readback
from focus.data.fixture_store import FixtureStore
from focus.data.projections import projection_manifest, projection_rows
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    cfg = load_settings({})
    store = FixtureStore(tmp_path_factory.mktemp("calendar-cut"))
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    request = AcquireRequest(
        "fixture", cfg.scope_key, FIXTURE_CLOCK.now() - timedelta(minutes=20), "coverage-10"
    )
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED"
    run = repo.read_run(result.run_id)
    zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone}
    tz = TimezonePolicy.from_settings(zones, site_timezone(deps.policy))
    ctx = AdmissionContext(
        run, readback(run, repo), deps.policy, deps.policy_set, cfg, tz, run.cutoff, run.mode
    )
    return ctx, Snapshots(store), result


def _variant(ctx, name, rows):
    item = ctx.captures[name]
    changed = replace(item, rows=tuple(rows))
    return replace(ctx, captures={**ctx.captures, name: changed})


def test_snapshot_projection_matches_payload(cut):
    ctx, store, result = cut
    snapshot = build_snapshot(admit(ctx))
    assert snapshot.id == result.snapshot_id
    document = strict_loads(snapshot.payload.raw)["sections"]
    assert len(document["calendars"]["shifts"]) == 69
    assert len(document["cs_facts"]["cs_facts"]) == 12
    assert len(document["cs_facts"]["raw_cs_rows"]) == 6
    rows = projection_rows(snapshot)
    assert len(rows["focus.SnapshotCalendarDay"]) == 138
    assert len(rows["focus.SnapshotControlStationFact"]) == 12
    assert len(rows["focus.SnapshotShift"]) == 69
    assert len(rows["focus.SnapshotAircraft"]) == 6
    for row in rows["focus.SnapshotAircraft"]:
        line = row["LineNumber"]
        pair = (line - 1301) // 2
        expected = (
            datetime(2026, 10, 31, 4, tzinfo=UTC),
            datetime(2026, 11, 1, 4, tzinfo=UTC),
            datetime(2026, 11, 2, 5, tzinfo=UTC),
        )[pair]
        assert row["CalendarStatus"] == "ADMITTED" and row["CalendarLoadId"] == 7001
        assert row["Cs744UnloadDate"] == date(2026, 10, 28 + pair)
        assert row["DueProxyDate"] == date(2026, 10, 30) + timedelta(days=pair)
        assert row["DueUtc"] == expected
        assert row["DueState"] == "KNOWN" and row["DueUnknownReason"] is None
        assert document["cs_facts"]["due"][str(line)] == [
            expected.isoformat().replace("+00:00", "Z"),
            None,
        ]
    manifest = projection_manifest(rows)
    stored = store.get(snapshot.id)
    assert stored.projection_manifest_sha == manifest.sha256
    store.verify(snapshot.id, manifest)
    assert snapshot.sections["pools"].book.pool_rows
    assert not any(m.admitted_presence for m in snapshot.sections["pools"].book.member_rows)
    assert len(document["pools"]["book"]["member_rows"]) == 2790


def test_calendar_coverage_gaps(cut):
    ctx, _, _ = cut

    def limited():
        for row in ctx.captures["cday_op_plan"].rows:
            line = row["LINE_NUMBER"]
            day = str(row["CALENDAR_DATE"])
            if line == 1301 and day >= "2026-10-25":
                continue
            if line == 1302 and day > "2026-10-28":
                continue
            if line == 1303 and day == "2026-10-28":
                continue
            if line == 1304:
                yield {**row, "LOAD_ID": 7002}
            if line != 1305:
                yield row

    admission = admit(_variant(ctx, "cday_op_plan", limited()))
    cal = admission.sections["calendars"]
    assert cal.coverage[1301] == "CALENDAR_NO_DAYS_LEFT"
    assert cal.coverage[1302] == "CALENDAR_ENDS_BEFORE_DUE"
    assert cal.calendars[1302].max_date == date(2026, 10, 28)
    assert cal.calendars[1303].holes == (date(2026, 10, 28),)
    assert cal.calendars[1304].status == "CONFLICT"
    assert cal.calendars[1305].status == "MISSING"
    assert cal.coverage[1306] is None
    for ident, job in admission.census.by_id.items():
        if ident in admission.census.verified_complete:
            assert admission.book[ident] == "VERIFIED_COMPLETE"
        elif job.key.line in {1301, 1304, 1305}:
            assert admission.book[ident] == "BLOCKED"
        elif job.key.line in {1302, 1303}:
            assert admission.book[ident] == "ADMITTED"


def test_no_calendar_creates_no_capacity(cut):
    ctx, _, _ = cut
    result = admit(_variant(ctx, "cday_op_plan", ()))
    assert result.gaps_summary["HORIZON_UNKNOWN"] == 1
    assert result.gaps_summary["CALENDAR_MISSING"] == 6
    assert not result.sections["calendars"].shifts
    assert not result.sections["pools"].book.pool_rows


def test_due_and_station_block_independent(cut):
    ctx, _, _ = cut

    def stations():
        for row in ctx.captures["cs_windows"].rows:
            line = row["LINE_NUMBER"]
            if line == 1301:
                yield {**row, "CS_OP_LOAD": None}
            elif line == 1302:
                yield {**row, "CS_OP_UNLOAD": None}
            elif line == 1303:
                yield row
                yield {**row, "LOAD_ID": 7777}
            elif line != 1304:
                yield row

    result = admit(_variant(ctx, "cs_windows", stations()))
    facts = result.sections["cs_facts"]
    assert facts.due[1301] == (datetime(2026, 10, 31, 4, tzinfo=UTC), None)
    assert facts.due[1302] == (None, "CS_UNLOAD_MISSING")
    assert facts.due[1303] == (None, "CS_LOAD_CONFLICT")
    assert facts.due[1304] == (None, "CS_WINDOW_GAP")
    assert result.gaps_summary["DUE_UNKNOWN"] == 3
    assert result.gaps_summary["CS_EARLIEST_MISSING"] == 2
    assert result.gaps_summary["CS_LOAD_CONFLICT"] == 2
    assert result.gaps_summary["CS_WINDOW_GAP"] == 2
    for ident, job in result.census.by_id.items():
        if ident in result.census.verified_complete:
            continue
        if job.key.line in {1301, 1303, 1304}:
            assert result.book.final(ident) == "BLOCKED"
        if job.key.line == 1302:
            assert result.book.final(ident) == "ADMITTED"


def test_cs_live_open_decision_executable_only(cut):
    ctx, _, _ = cut
    # Only exercise the admission rule on synthetic evidence. No live connection.
    run = replace(ctx.run, mode="LIVE")
    live = admit(replace(ctx, mode="LIVE", run=run))
    for ident in live.census.by_id:
        assert ("CS_DATE_SEMANTICS_UNCONFIRMED" in live.book.reasons(ident, "executable_only")) == (
            ident not in live.census.verified_complete
        )
        assert "CS_DATE_SEMANTICS_UNCONFIRMED" not in live.book.reasons(ident)


def test_older_admission_does_not_gain_calendars(cut):
    ctx, _, _ = cut
    previous = admit(replace(ctx, admission_revision=3))
    assert "durations" in previous.sections
    assert {"calendars", "cs_facts", "pools"}.isdisjoint(previous.sections)
    assert "focus.SnapshotShift" not in projection_rows(build_snapshot(previous))
