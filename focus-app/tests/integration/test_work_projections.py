"""Rebuild sealed cuts and verify calendar, station, shift, pool, job and material projections."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import projections
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.datasets import FixtureDatasetReader, SqlDatasetReader
from focus.data.duration_projection import EPISODES, STATISTICS
from focus.data.fixture_store import FixtureStore
from focus.data.graph_projection import MILESTONE, REWORK, SHORTAGE
from focus.data.phase_projection import EDGE, PHASE
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.data.work_projection import (
    COLUMNS,
    S05_INSERT_ORDER,
    project_work,
)
from focus.data.work_projection import manifest as work_manifest
from focus.ids import digest_id
from focus.policy import load_policy_set

pytestmark = pytest.mark.sqlserver

AIRCRAFT = "focus.SnapshotAircraft"
DATES = "focus.SnapshotCalendarDay"
STATIONS = "focus.SnapshotControlStationFact"
SHIFTS = "focus.SnapshotShift"
POOLS = "focus.SnapshotPool"
MEMBERS = "focus.SnapshotPoolMember"
TABLES = (AIRCRAFT, DATES, STATIONS, SHIFTS, POOLS, MEMBERS, "focus.SnapshotPoolExclusion")
DUE = {
    1301: ("2026-10-28", "2026-10-30", "2026-10-31T04:00:00Z"),
    1302: ("2026-10-28", "2026-10-30", "2026-10-31T04:00:00Z"),
    1303: ("2026-10-29", "2026-10-31", "2026-11-01T04:00:00Z"),
    1304: ("2026-10-29", "2026-10-31", "2026-11-01T04:00:00Z"),
    1305: ("2026-10-30", "2026-11-01", "2026-11-02T05:00:00Z"),
    1306: ("2026-10-30", "2026-11-01", "2026-11-02T05:00:00Z"),
}


def _variant(monkeypatch, store):
    """Vary only captured demo rows, before sealing. Leave the replica and fixture files intact."""
    reader = SqlDatasetReader if isinstance(store, SqlStore) else FixtureDatasetReader
    original = reader.capture

    def capture(self, spec, *args, **kwargs):
        result = original(self, spec, *args, **kwargs)
        if spec.name == "cday_op_plan":
            rows = [
                r
                for r in result.rows
                if not (
                    (r["LINE_NUMBER"] == 1302 and r["CALENDAR_DATE"] == "2026-11-03")
                    or (r["LINE_NUMBER"] == 1306 and r["CALENDAR_DATE"] > "2026-10-31")
                )
            ]
        elif spec.name == "cs_windows":
            rows = []
            for row in result.rows:
                if row["LINE_NUMBER"] == 1301:
                    row = dict(row, CS_OP_LOAD=None)
                if row["LINE_NUMBER"] == 1303:
                    row = dict(row, LOAD_OFFSET=-3, UNLOAD_OFFSET=-1)
                rows.append(row)
                if row["LINE_NUMBER"] == 1304:
                    rows.append(dict(row, LOAD_ID=7002))
        else:
            return result
        data = b"".join(canonical_bytes(r) + b"\n" for r in rows)
        return replace(result, rows=tuple(rows), content_sha=sha256(data).hexdigest())

    monkeypatch.setattr(reader, "capture", capture)


def _stored_rows(store, sid, tables):
    if isinstance(store, FixtureStore):
        stored = store.get("artifact:" + sid)["rows"]
        return {name: stored[name] for name in tables}
    result = {}
    with store.transaction() as cur:
        for name in tables:
            columns = store.catalog.bulk_columns(name)
            fields = ",".join(c.quoted for c in columns)
            cur.execute(f"SELECT {fields} FROM {store.resolve(name)} WHERE SnapshotId=%s", (sid,))
            result[name] = [
                {
                    c.name: v.isoformat()
                    if c.name.endswith("Local") and isinstance(v, datetime)
                    else v.replace(tzinfo=UTC)
                    if isinstance(v, datetime)
                    else v
                    for c, v in zip(columns, row, strict=True)
                }
                for row in cur.fetchall()
            ]
    return strict_loads(canonical_bytes(result))


def _store_and_verify(store, request, cfg, tables=TABLES):
    policies = load_policy_set(cfg)
    repo = Sources(store, clock=FIXTURE_CLOCK)
    snapshots = Snapshots(store)
    deps = Dependencies(cfg, policies, repo, snapshots)
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED", result.reject_code
    snapshot = rebuild_from_run(
        result.run_id, repo, deps.policy, request.code_ref, settings=cfg, policy_set=policies
    )
    assert snapshots.get(snapshot.id).payload.raw == snapshot.payload.raw
    rows = projections.projection_rows(snapshot)
    manifest = projections.projection_manifest(rows)
    seal = strict_loads(repo.read_evidence(result.run_id).manifest)
    assert manifest.sha256 == seal["snapshot"]["projection_manifest_sha"]
    assert canonical_bytes(manifest) == canonical_bytes(seal["projection_manifest"])
    snapshots.verify(snapshot.id, manifest)
    expected = projections.projection_fixture_rows({name: rows[name] for name in tables})
    actual = _stored_rows(store, snapshot.id, tables)
    for table in tables:
        assert sorted(actual[table], key=canonical_bytes) == sorted(
            expected[table], key=canonical_bytes
        ), table
    if tables == S05_INSERT_ORDER:
        stored = projections.projection_manifest(actual)
        assert stored.tables == tuple(d for d in manifest.tables if d.table in COLUMNS)
        assert work_manifest(project_work(snapshot)) == {
            d.table: (d.rows, d.sha256) for d in stored.tables
        }
    return actual, strict_loads(snapshot.payload.raw)


def _check_shifts(rows):
    shifts = {r["ShiftId"]: r for r in rows[SHIFTS]}
    assert len(shifts) == 69
    normal = shifts["DEMO:2026-10-26:S1"]
    assert normal["StartLocal"] == "2026-10-26T06:00:00"
    assert normal["NoStartCutoffUtc"] == "2026-10-26T17:45:00Z"
    assert normal["OtWindowEndUtc"] == "2026-10-26T19:30:00Z"
    night = shifts["DEMO:2026-10-31:S3"]
    assert night["StartUtc"] == "2026-11-01T03:00:00Z"
    assert night["EndUtc"] == "2026-11-01T11:00:00Z"
    assert night["NoStartCutoffUtc"] == "2026-11-01T09:15:00Z"
    assert night["DstAdjusted"] and (
        night["WallMinutes"],
        night["OpenRegularMinutes"],
        night["RegularCapMinutes"],
    ) == (480, 400, 340)
    pools = {r["PoolId"]: r for r in rows[POOLS]}
    assert len(pools) == 384 and len(rows[MEMBERS]) == 2788
    assert Counter(r["Reason"] for r in rows["focus.SnapshotPoolExclusion"]) == {
        "LEAVE": 1,
        "ABSENT": 1,
    }
    for purpose in ("Executable", "Forecast"):
        counts = Counter(m["PoolId"] for m in rows[MEMBERS] if m["Is" + purpose])
        for ident, pool in pools.items():
            assert pool["N" + purpose] == counts[ident]
            assert pool["Cap" + purpose] == counts[ident] * 85 // 100
    for member in rows[MEMBERS]:
        pool = pools[member["PoolId"]]
        shift = shifts[pool["ShiftId"]]
        assert member["RegularCapMinutes"] == shift["RegularCapMinutes"]
        assert member["ShiftDate"] == pool["ShiftDate"] == shift["ShiftDate"]
        assert member["ShiftNumber"] == pool["ShiftNumber"] == shift["ShiftNumber"]
        assert not member["OtCapMinutes"]


@pytest.mark.parametrize("variant", [False, True], ids=["demo", "gaps"])
def test_snapshot_projection_matches_payload(store, monkeypatch, variant, capsys, tmp_path):
    scope = "SITE=DEMO;PROGRAM=" + uuid4().hex
    cfg = replace(load_settings({}), scope_key=scope)
    request = AcquireRequest("fixture", scope, FIXTURE_CLOCK.now(), "work")
    if variant:
        _variant(monkeypatch, store)
    rows, payload = _store_and_verify(store, request, cfg)
    _check_shifts(rows)
    aircraft = {r["LineNumber"]: r for r in rows[AIRCRAFT]}
    stations = {(r["LineNumber"], r["StationText"]): r for r in rows[STATIONS]}
    dates = {(r["LineNumber"], r["CalendarDate"]): r for r in rows[DATES]}
    assert len(aircraft) == 6 and len(stations) == 12
    assert len(dates) == (123 if variant else 138)
    assert sum(r["CensusJobs"] for r in aircraft.values()) == 19
    assert dates[1301, "2026-10-24"]["S3Decision"] == "WORKDAY"
    assert dates[1301, "2026-10-25"]["S3Decision"] == "S3_EXCEPTION"
    assert dates[1301, "2026-10-31"]["S3Decision"] == "S3_NONWORKING"
    assert dates[1301, "2026-11-02"]["S3Decision"] == "S3_EXCEPTION"
    raw = payload["sections"]["cs_facts"]["raw_cs_rows"]
    assert len(raw) == (7 if variant else 6)
    for line, (gate, proxy, due) in DUE.items():
        plane = aircraft[line]
        fact = stations[line, "744"]
        job = stations[line, "0744"]
        assert plane["CalendarStatus"] == "ADMITTED" and plane["CalendarLoadId"] == 7001
        assert job["DueUtc"] is None and not job["IsDueStation"] and fact["IsDueStation"]
        assert job["ControlStation"] == fact["ControlStation"] == 744
        assert fact["SourceDatasetId"] == digest_id("DS", (payload["source_run_id"], "cs_windows"))
        assert strict_loads(fact["SourceRowOrdinalsJson"]) == [
            i for i, r in enumerate(raw) if r["LINE_NUMBER"] == line
        ]
        assert job["SourceRowOrdinalsJson"] == fact["SourceRowOrdinalsJson"]
        if variant and line == 1304:
            assert (
                fact["ReasonCode"]
                == job["ReasonCode"]
                == plane["DueUnknownReason"]
                == "CS_LOAD_CONFLICT"
            )
            assert strict_loads(fact["ActiveLoadIdsJson"]) == [7001, 7002]
            assert plane["DueState"] == "UNKNOWN" and plane["DueUtc"] is None
            continue
        assert fact["SourceTimezone"] == "America/New_York"
        assert plane["Cs744UnloadDate"] == job["GateDate"] == fact["GateDate"] == gate
        assert plane["DueProxyDate"] == fact["DueProxyDate"] == proxy
        assert payload["sections"]["cs_facts"]["due"][str(line)] == [due, None]
        assert plane["DueState"] == "KNOWN" and plane["DueUtc"] == fact["DueUtc"] == due
        assert fact["HardLatestUtc"] is None
        if variant and line == 1301:
            assert fact["EarliestUtc"] is None and fact["ReasonCode"] == "CS_EARLIEST_MISSING"
            assert plane["BlockedJobs"] == 3
        else:
            assert job["EarliestUtc"] == fact["EarliestUtc"] == "2026-10-26T04:00:00Z"
            assert job["FactStatus"] == fact["FactStatus"] == "ADMITTED"
    if variant:
        assert aircraft[1302]["CalendarHoles"] == 1
        assert dates[1302, "2026-11-02"]["S3Decision"] == "S3_NEXT_DAY_UNKNOWN"
        hole = dates[1302, "2026-11-03"]
        assert hole["DayStatus"] == "HOLE" and hole["RawDayStatus"] is None
        assert hole["S12Decision"] == hole["S3Decision"] == "CALENDAR_DATE_UNKNOWN"
        fact = stations[1303, "0744"]
        assert (fact["LoadOffset"], fact["UnloadOffset"]) == (-3, -1)
        assert aircraft[1306]["CoverageGap"] == "CALENDAR_ENDS_BEFORE_DUE"
        assert aircraft[1306]["CalendarMaxDate"] == "2026-10-31"
        assert (1306, "2026-11-01") not in dates
    else:
        assert all(p["CoverageGap"] is None for p in aircraft.values())
        assert all(p["LastEligibleShiftEndUtc"] == "2026-11-14T12:00:00Z" for p in aircraft.values())
    if isinstance(store, SqlStore):
        # Same source-run identity in an isolated file store. The enclosing
        # snapshot also binds source-specific receipts, so compare row facts.
        mirror = FixtureStore(tmp_path / "mirror")
        if variant:
            _variant(monkeypatch, mirror)
        files, _ = _store_and_verify(mirror, request, cfg)

        def facts(records):
            return sorted(
                canonical_bytes({name: value for name, value in row.items() if name != "SnapshotId"})
                for row in records
            )

        for name in TABLES:
            assert facts(files[name]) == facts(rows[name]), name
        report = {
            "file_sql_rows_equal": True,
            "variant": "gaps" if variant else "demo",
            "rows": {name: len(records) for name, records in rows.items()},
            "due": {str(k): v["DueUtc"] for k, v in aircraft.items()},
        }
        with capsys.disabled():
            print("A226 " + canonical_bytes(report).decode(), flush=True)


def _blank_used_on(monkeypatch, store):
    reader = SqlDatasetReader if isinstance(store, SqlStore) else FixtureDatasetReader
    original = reader.capture

    def capture(self, spec, *args, **kwargs):
        result = original(self, spec, *args, **kwargs)
        if spec.name != "etracs_active":
            return result
        unresolved = dict(
            result.rows[0], LINE_NUMBER=1306, USED_ON="  ", ETRAC_ECD=None, RECORD_ID=50502
        )
        rows = (*result.rows, unresolved)
        data = b"".join(canonical_bytes(r) + b"\n" for r in rows)
        return replace(result, rows=rows, content_sha=sha256(data).hexdigest())

    monkeypatch.setattr(reader, "capture", capture)


JOB = "focus.SnapshotJob"


@pytest.mark.parametrize("variant", [False, True], ids=["demo", "unresolved_used_on_1306"])
def test_projection_rows_match_payload(store, monkeypatch, variant, capsys):
    scope = "SITE=DEMO;PROGRAM=" + uuid4().hex
    cfg = replace(load_settings({}), scope_key=scope)
    request = AcquireRequest("fixture", scope, FIXTURE_CLOCK.now(), "graph")
    if variant:
        _blank_used_on(monkeypatch, store)
    rows, payload = _store_and_verify(store, request, cfg, (JOB, REWORK, MILESTONE, SHORTAGE))
    graph = payload["sections"]["graph"]
    jobs = {row["Soi"]: row for row in rows[JOB]}
    assert len(jobs) == len(payload["census"]["jobs"]) == 19
    for record in payload["census"]["jobs"]:
        job = jobs[record["soi"]]
        assert (job["JobId"], job["Disposition"]) == (record["job_id"], record["disposition"])
        assert strict_loads(job["ReasonsJson"]) == record["reasons"]
        assert strict_loads(job["ExecutableOnlyReasonsJson"]) == record["executable_only"]
        assert strict_loads(job["ConditionalReasonsJson"]) == record["conditional"]
        assert bool(job["ExecutableEligible"]) == (
            record["disposition"] == "ADMITTED" and not record["executable_only"]
        )
    links = {r["ChildJobId"]: r for r in rows[REWORK]}
    assert len(links) == len(graph["rework_links"]) == 2
    for link in graph["rework_links"]:
        child = link["child_job"]
        row = links[child]
        job = jobs[link["child_soi"]]
        assert row["LineNumber"] == link["line"] == 1303
        assert row["RootJobId"] == link["root_job"] == jobs["DEMO-1303-ROOT3"]["JobId"]
        assert row["ReworkClass"] == job["ReworkClass"] == link["rework_class"]
        assert row["DefectOriginTeam"] == job["DefectOriginTeam"] == link["defect_origin_team"]
        assert row["EvidenceRef"] == graph["classification_refs"][child] == link["child_soi"]
        assert row["LinkStatus"] == link["link_status"] == "LINKED"
        assert row["InjectionBasis"] == link["injection_basis"] == "REWORK_INJECTED"
        assert strict_loads(row["ReasonsJson"]) == link["reasons"]
    (milestone,) = rows[MILESTONE]
    (release,) = graph["release_milestones"]
    assert milestone["MilestoneId"] == release["id"]
    assert milestone["ReleaseStatus"] == release["status"] == "CONDITIONAL"
    assert milestone["FloorPrecision"] == release["precision"] == "DATE"
    assert milestone["ForecastFloorUtc"] == release["forecast_at"] == "2026-10-28T04:00:00Z"
    assert milestone["ReadyAtUtc"] is None
    assert strict_loads(milestone["ReasonCodesJson"]) == release["reasons"]
    assert strict_loads(milestone["EvidenceRefsJson"]) == release["evidence"]
    child = jobs["DEMO-1305-CHILD5"]
    root = jobs["DEMO-1305-ROOT5"]
    assert child["RootSoi"] == root["Soi"]
    assert (
        strict_loads(milestone["ScopeJobIdsJson"])
        == release["scope_keys"]
        == [child["JobId"], root["JobId"]]
    )
    shortages = {row["RecordId"]: row for row in rows[SHORTAGE]}
    source = payload["sections"]["parts"]["shortages"]
    assert len(shortages) == len(source) == (2 if variant else 1)
    for ordinal, row in enumerate(source):
        part = shortages[row["record_id"]]
        assert part["ShortageStatus"] == row["status"]
        assert part["ReleaseMilestoneId"] == row["release_id"]
        assert part["RootJobId"] == row["root_job"]
        assert part["UsedOnJobId"] == row["used_on_job"]
        assert part["ScopeJobCount"] == len(row["scope_keys"])
        assert part["SourceEvidenceRef"] == row["evidence"]["dataset_id"] + f"#{ordinal}"
        assert strict_loads(part["ReasonCodesJson"]) == row["reasons"]
    assert shortages[50501]["ReleaseMilestoneId"] == release["id"]
    assert shortages[50501]["RootJobId"] == root["JobId"]
    assert shortages[50501]["UsedOnJobId"] == child["JobId"]
    for job in (child, root, jobs["DEMO-1305-NEXT5"]):
        assert not job["ExecutableEligible"]
        assert strict_loads(job["ConditionalReasonsJson"])
    if variant:
        assert shortages[50502]["ShortageStatus"] == "UNRESOLVED_USED_ON"
        assert shortages[50502]["ReleaseMilestoneId"] is None
    for job in jobs.values():
        if job["LineNumber"] == 1306:
            assert ("MATERIAL_SCOPE_UNRESOLVED" in job["ExecutableOnlyReasonsJson"]) == variant
    if isinstance(store, SqlStore):
        with pytest.raises(SqlError) as caught, store.transaction() as cur:
            cur.execute(
                f"UPDATE {store.resolve(MILESTONE)} SET ReleaseStatus='CONFIRMED', "
                "FloorPrecision='TIMESTAMP' WHERE SnapshotId=%s AND MilestoneId=%s",
                (milestone["SnapshotId"], release["id"]),
            )
            pytest.fail("SQL allowed a confirmed release without receipt time")
        assert caught.value.number == 547
        report = {
            "variant": "unresolved_used_on_1306" if variant else "demo",
            "rows": {name: len(records) for name, records in rows.items()},
            "missing_receipt_check": caught.value.number,
            "manifest_verified": True,
        }
        with capsys.disabled():
            print("A229-A232 " + canonical_bytes(report).decode(), flush=True)


def _full_work(store):
    scope = "SITE=DEMO;PROGRAM=" + uuid4().hex
    cfg = replace(load_settings({}), scope_key=scope)
    request = AcquireRequest("fixture", scope, FIXTURE_CLOCK.now(), "quality")
    return _store_and_verify(store, request, cfg, S05_INSERT_ORDER)


def test_work_projection_round_trip(store, capsys):
    rows, payload = _full_work(store)
    sections = payload["sections"]
    graph = sections["graph"]
    quality = sections["quality"]
    calendar = sections["calendars"]
    assert {name: len(records) for name, records in rows.items()} == {
        AIRCRAFT: len(payload["census"]["lines"]),
        STATISTICS: len(sections["durations"]["statistics"]),
        JOB: len(payload["census"]["jobs"]),
        PHASE: len(quality["phases"]),
        EDGE: len(graph["edges"]),
        REWORK: len(graph["rework_links"]),
        MILESTONE: len(graph["release_milestones"]),
        SHORTAGE: len(sections["parts"]["shortages"]),
        EPISODES: len(sections["durations"]["episodes"]),
        DATES: sum(
            len(c["days"]) + len(c["holes"])
            for c in calendar["calendars"].values()
            if c["status"] == "ADMITTED"
        ),
        SHIFTS: len(calendar["shifts"]),
        STATIONS: len(sections["cs_facts"]["cs_facts"]),
    }
    jobs = {r["JobId"]: r for r in rows[JOB]}
    phases = {r["PhaseId"]: r for r in rows[PHASE]}
    edges = {r["EdgeId"]: r for r in rows[EDGE]}
    for aircraft in rows[AIRCRAFT]:
        group = [job for job in jobs.values() if job["LineNumber"] == aircraft["LineNumber"]]
        assert (
            len(group)
            == aircraft["CensusJobs"]
            == (
                aircraft["AdmittedOpenJobs"]
                + aircraft["VerifiedCompleteJobs"]
                + aircraft["BlockedJobs"]
                + aircraft["QuarantinedJobs"]
                + aircraft["ExcludedJobs"]
            )
        )
        assert aircraft["SourceRows"] == len(group) + aircraft["DuplicateSourceRows"]
    for ident, job in jobs.items():
        qa = quality["inspections"]["triggers"][ident]
        assert job["FinalQaRequired"] == qa["final_required"]
        assert job["InProcessQaRequired"] == qa["ip_required"]
        assert job["IpHoldStatus"] == qa["ip_hold_status"]
        assert strict_loads(job["OtherBuyoffsJson"]) == qa["other_buyoffs"]
        start, finish = phases[job["StartPhaseId"]], phases[job["FinishPhaseId"]]
        assert start["JobId"] == ident == finish["JobId"]
        assert finish["PhaseKind"] == "RELEASE" and finish["RoleCode"] == "NONE"
        if job["Disposition"] == "VERIFIED_COMPLETE":
            assert start is finish and finish["Status"] == "COMPLETE"
        else:
            assert (start["PhaseKind"], start["SequenceInJob"]) == ("WORK", 0)
    for p in quality["phases"]:
        row = phases[p["id"]]
        job = jobs[p["job"]]
        assert row["JobId"] == p["job"] and row["PhaseKind"] == p["kind"]
        assert row["BlockedReasonsJson"] == job["ReasonsJson"]
        assert row["ConditionalReasonsJson"] == job["ConditionalReasonsJson"]
        assert row["HoldEvidenceRef"] == p["hold_evidence"]
        assert row["HoldAfterWorkMinutes"] == p["hold_after_work_minutes"]
        demands = quality["role_demands"][p["id"]]
        expected = (0, "NONE", None)
        if demands:
            (demand,) = demands
            expected = demand["count"], demand["role"], demand["team"]
        assert (row["CrewDemand"], row["RoleCode"], row["DemandTeam"]) == expected
    for e in graph["edges"]:
        row = edges[e["id"]]
        assert (row["Basis"], row["EdgeType"], row["LagMinutes"]) == (
            e["rule"],
            e["type"],
            e["lag_minutes"],
        )
        assert (row["FromNodeId"], row["ToNodeId"], row["IsHard"]) == (e["pred"], e["succ"], e["hard"])
        assert row["ToJobId"] == phases[e["succ"]]["JobId"]
        if e["rule"] == "PART_RELEASE":
            assert row["FromJobId"] is None and e["pred"] == rows[MILESTONE][0]["MilestoneId"]
        else:
            assert row["FromJobId"] == phases[e["pred"]]["JobId"]
        assert row["RawIsHard"] == e["raw_hard"] and row["RawRelationshipType"] == e["raw_type"]
        assert strict_loads(row["EvidenceRefsJson"]) == e["evidence"]
    if isinstance(store, SqlStore):
        with capsys.disabled():
            print(
                "A237 "
                + canonical_bytes(
                    {
                        "snapshot_id": rows[AIRCRAFT][0]["SnapshotId"],
                        "source_run_id": payload["source_run_id"],
                        "manifest": projections.projection_manifest(rows).tables,
                    }
                ).decode(),
                flush=True,
            )


def test_phase_projection_checks(store, capsys):
    rows, _ = _full_work(store)
    phase_by_kind = {p["PhaseKind"]: p for p in rows[PHASE]}
    cases = [("IP_QA", "CrewDemand", 2), ("RELEASE", "CrewDemand", 1), ("WORK", "Status", "COMPLETE")]
    for kind, column, bad in cases:
        row = phase_by_kind[kind]
        assert row[column] != bad
        if isinstance(store, SqlStore):
            # New identities rule out accidental rejection by the PK or (job, kind, ordinal).
            forged = dict(
                row, PhaseId=digest_id("PHS", (kind, "invalid")), Ordinal=1000, **{column: bad}
            )
            with pytest.raises(SqlError) as caught, store.transaction() as cur:
                projections.bulk_insert(cur, store.catalog, PHASE, [forged])
                pytest.fail(f"SQL accepted an invalid {kind} phase")
            assert caught.value.number == 547
    if isinstance(store, SqlStore):
        with capsys.disabled():
            print("A236 " + canonical_bytes({kind: 547 for kind, _, _ in cases}).decode(), flush=True)
