"""Exercise all eleven workforce tables with the fixture shifts preceding stage 10."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.contracts.runs import SourceRun
from focus.data import projections
from focus.data.capture_journal import persist, read_inputs
from focus.data.datasets import FixtureDatasetReader
from focus.data.pools import build_pools
from focus.data.registry import REGISTRY
from focus.data.repositories import Repositories
from focus.data.snapshot_builder import AdmissionContext, StepResult, admit, build_snapshot
from focus.data.sourcetime import TimezonePolicy
from focus.data.sql import SqlError, bulk_insert
from focus.data.sql_store import SqlStore
from focus.data.workforce import WorkforceStep
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.timebase import from_minute
from tests.support.shifts import Requirements, fixture_shift

pytestmark = pytest.mark.sqlserver
CUT = FIXTURE_CLOCK.now()
DAY = CUT.date()
SHIFTS = tuple(fixture_shift(DAY + timedelta(days=offset), 1) for offset in (0, 2))


class FixturePools:
    name = "fixture_pools"
    order = 11
    requires = ("workforce",)

    def apply(self, ctx):
        pools = build_pools(
            ctx.sections["workforce"],
            SHIFTS,
            SHIFTS[-1].start_date,
            Requirements(),
            ctx.census,
            ctx.policy,
            cutoff=ctx.cutoff,
            run_id=ctx.run.id,
            site=ctx.scope.site,
        )
        return StepResult({"pools": pools}, pools.gaps)


def _capture(repo, run, policy, settings, tz):
    directory = settings.app_root / "fixtures" / "inputs" / "manufacturing_demo"
    reader = FixtureDatasetReader()
    names = (
        "cs_windows",
        "master_task_list",
        "person_team_map",
        "shift_roster",
        "attendance_shift",
        "availability_exceptions",
        "carry_in",
        "ot_authorizations",
    )
    for name in names:
        capture = reader.capture(REGISTRY[name], directory, run.cutoff)
        assert capture.captured
        if name == "shift_roster":
            # One mismatch gives the final conflict table a genuine row.
            rows = tuple(
                {**row, "TEAM": "PROD-A"} if row["PERSON_KEY"] == "DEMO-B1-01" else row
                for row in capture.rows
            )
        elif name == "ot_authorizations":
            # A capped authorization exercises note counts and UTC window readback.
            rows = (
                {
                    "TEAM": "PROD-A",
                    "SHIFT_NUMBER": 1,
                    "DATE_FROM": DAY.isoformat(),
                    "DATE_TO": DAY.isoformat(),
                    "MINUTES": 90,
                    "AUTHORITY": "TEST",
                    "EVIDENCE_REF": "test",
                },
            )
        else:
            rows = capture.rows
        if rows is not capture.rows:
            raw = b"".join(canonical_bytes(row) + b"\n" for row in rows)
            capture = replace(capture, status="ROWS", rows=rows, content_sha=sha256(raw).hexdigest())
        persist(repo, run, capture, policy, tz)
    return read_inputs(repo.read_run(run.id), repo, set(names))


def _shift_row(snapshot, shift, policy):
    start, end = from_minute(shift.start), from_minute(shift.end)
    zone = site_timezone(policy)
    regular = [(from_minute(a), from_minute(b)) for a, b in shift.regular_windows]
    number = str(shift.number)
    protected = [
        (
            start + timedelta(minutes=w["offset"]),
            start + timedelta(minutes=w["offset"] + w["minutes"]),
            w["kind"],
        )
        for w in policy.map("shift.protected_windows")[number]
    ]
    cutoff = shift.regular_cap - policy.int("shift.no_start_buffer_minutes")
    return {
        "SnapshotId": snapshot.id,
        "ShiftId": shift.id,
        "Site": shift.site,
        "ShiftDate": shift.start_date,
        "ShiftNumber": shift.number,
        "TimeZone": zone,
        "StartLocal": start.astimezone(ZoneInfo(zone)).replace(tzinfo=None),
        "StartUtc": start,
        "EndUtc": end,
        "WallMinutes": shift.end - shift.start,
        "NominalRegularMinutes": policy.map("shift.regular_minutes")[number],
        "OpenRegularMinutes": sum(b - a for a, b in shift.regular_windows),
        "RegularCapMinutes": shift.regular_cap,
        "NoStartCutoffCoord": cutoff,
        "NoStartCutoffUtc": regular[-1][1] - timedelta(minutes=shift.regular_cap - cutoff),
        "RegularWindowsJson": canonical_bytes(regular).decode(),
        "ProtectedWindowsJson": canonical_bytes(protected).decode(),
        "OtWindowStartUtc": from_minute(shift.ot_windows[0][0]),
        "OtWindowEndUtc": from_minute(shift.ot_windows[0][1]),
        "OtMaxMinutes": shift.ot_windows[0][1] - shift.ot_windows[0][0],
        "DstAdjusted": False,
    }


@pytest.mark.parametrize("pre_shift", [False, True], ids=["attendance", "scheduled-roster"])
def test_workforce_projection_round_trip_sqlserver(store, pre_shift):
    # The exact same demonstration has 41 visible attendance marks at S1 start,
    # and none at the 20-minute pre-shift cut. Do not add synthetic confirmations.
    cut = CUT - timedelta(minutes=20) if pre_shift else CUT
    settings = load_settings({})
    policies = load_policy_set(settings)
    policy = policies.planning
    repos = Repositories.bind(store, clock=FIXTURE_CLOCK)
    repos.policies.register(policy)
    key = "workforce-" + uuid4().hex
    scope = settings.scope_key
    run = SourceRun(
        digest_id("RUN", (scope, key)), scope, key, "FIXTURE", "CAPTURING", cut, cut, None, (), None
    )
    repos.sources.begin(run, policy_id=policy.policy_id, code_ref="workforce-test", actor="test")
    zone = site_timezone(policy)
    tz = TimezonePolicy.from_settings(None, zone, zone)
    captures = _capture(repos.sources, run, policy, settings, tz)
    ctx = AdmissionContext(
        repos.sources.read_run(run.id), captures, policy, policies, settings, tz, run.cutoff, run.mode
    )
    admission = admit(ctx, steps=(WorkforceStep(), FixturePools()))
    snapshot = build_snapshot(admission)
    rows = projections.projection_rows(snapshot)
    assert set(rows) == {
        "focus.Snapshot" + t
        for t in (
            "Person",
            "TeamAuthority",
            "PersonAssignment",
            "RosterSpan",
            "AttendanceMark",
            "WorkforceConflict",
            "OrgChartEntry",
            "Pool",
            "PoolMember",
            "PoolExclusion",
            "WorkforceNote",
        )
    }
    if pre_shift:
        assert captures["attendance_shift"].status == "CERTIFIED_EMPTY"
        _assert_pre_shift_projection(rows, admission)
    else:
        assert all(rows.values())
        assert {r["Reason"] for r in rows["focus.SnapshotPoolExclusion"]} == {"LEAVE", "ABSENT"}
    assert {r["OtCapMinutes"] for r in rows["focus.SnapshotPoolMember"]} == {0, 60}
    # Only in this test, supply the shift parent normally written by the calendar step.
    rows["focus.SnapshotShift"] = [_shift_row(snapshot, shift, policy) for shift in SHIFTS]
    manifest = projections.projection_manifest(rows)
    repos.sources.put_gaps(run.id, admission.gaps)
    repos.sources.complete(
        run.id,
        canonical_bytes(
            {
                "snapshot": {
                    "content_sha": snapshot.content_sha,
                    "projection_manifest_sha": manifest.sha256,
                }
            }
        ),
        Decimal(0),
    )
    sid = repos.snapshots.insert_with_projections(snapshot, rows, manifest)
    assert repos.snapshots.projection_counts(sid) == {
        entry.table: entry.rows for entry in manifest.tables if entry.rows
    }
    repos.snapshots.verify(sid, manifest)
    assert repos.snapshots.for_run(run.id).payload == snapshot.payload
    if pre_shift:
        assert tuple(repos.sources.read_gaps(run.id)) == admission.gaps
        (attendance,) = (t for t in manifest.tables if t.table == "focus.SnapshotAttendanceMark")
        assert (attendance.rows, attendance.sha256) == (0, sha256(b"").hexdigest())

    if isinstance(store, SqlStore):
        _assert_synthetic_insert_refused(store, rows)
        repos.snapshots.verify(sid, manifest)


def _assert_pre_shift_projection(rows, admission):
    (gap,) = (g for g in admission.gaps if g.code == "ATTENDANCE_FEED_EMPTY")
    assert (gap.scope, gap.dataset, gap.effect) == ("DATASET", "attendance_shift", "INFO")
    assert rows["focus.SnapshotAttendanceMark"] == []
    assert not any(p["InAttendance"] for p in rows["focus.SnapshotPerson"])
    (pool,) = (
        p for p in rows["focus.SnapshotPool"] if p["ShiftId"] == SHIFTS[0].id and p["Team"] == "PROD-A"
    )
    assert pool["IsProductionDay"] and not pool["IsSynthetic"]
    assert (pool["Basis"], pool["UnknownAvailabilityCount"], pool["ExcludedCount"]) == ("ROSTER", 0, 0)
    assert (pool["NExecutable"], pool["CapExecutable"]) == (8, 6)
    members = [m for m in rows["focus.SnapshotPoolMember"] if m["PoolId"] == pool["PoolId"]]
    assert len(members) == 8
    assert all(
        m["MembershipHow"] == "ASSIGNED"
        and m["AvailabilityBasis"] == "SCHEDULED_ROSTER"
        and m["IsExecutable"]
        and m["IsForecast"]
        and not m["AdmittedPresence"]
        for m in members
    )
    # A later absence cannot leak into this cut. At shift start the same
    # fixture excludes that person, as the attendance case above verifies.
    assert not any(r["Reason"] == "ABSENT" for r in rows["focus.SnapshotPoolExclusion"])


def _assert_synthetic_insert_refused(store, rows):
    # A64. Use a distinct synthetic person with both FKs present and no row
    # in either test shift. Only the attempted executable claim is invalid.
    members = rows["focus.SnapshotPoolMember"]
    model = next(m for m in members if m["MembershipHow"] == "SYNTHETIC")
    occupied = {m["PersonId"] for m in members}
    person = next(
        p["PersonId"]
        for p in rows["focus.SnapshotPerson"]
        if p["IsSynthetic"] and p["PersonId"] not in occupied
    )
    attempted = {
        **model,
        "PersonId": person,
        "AvailabilityId": digest_id("AVL", (model["PoolId"], person)),
        "IsExecutable": True,
    }
    with pytest.raises(SqlError) as refused, store.transaction() as cur:
        bulk_insert(cur, store.catalog, "focus.SnapshotPoolMember", [attempted])
        pytest.fail("synthetic member was admitted as executable")
    assert refused.value.number == 547
