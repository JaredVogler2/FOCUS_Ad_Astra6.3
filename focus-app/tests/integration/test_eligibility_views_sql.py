"""Exercise all five views, including negative coverage and SQL CLI comparisons."""

import os

import pytest

from focus.cli import main
from focus.codec import canonical_bytes, strict_loads
from focus.data import eligibility_cli
from focus.data.sql_store import SqlStore
from tests.support.eligibility import DAY, ROOT_JOB, build_projection, eligible_people, projected_shifts

pytestmark = pytest.mark.sqlserver
replica = pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="replica required")


def _command(args, capsys, exit_code=0):
    code = main(["eligibility", *args])
    result = strict_loads(capsys.readouterr().out)
    assert code == exit_code, (result.get("status"), result.get("code"))
    return result


def test_projection_matches_authority_parity(store, monkeypatch, capsys):
    case = build_projection(store)
    monkeypatch.setattr(eligibility_cli, "load_settings", lambda: case.settings)
    args = ["--snapshot", case.snapshot.id]
    explanation = _command(
        [
            "explain",
            *args,
            "--person",
            "DEMO-A1-08",
            "--job",
            ROOT_JOB,
            "--start",
            "2026-10-29T10:00:00Z",
            "--end",
            "2026-10-29T12:00:00Z",
        ],
        capsys,
        1,
    )
    assert explanation["reason"] == "missing (B:NOT_HELD OR C:REVOKED)"
    names = {r["PersonId"]: r["BemsId"] for r in case.rows["focus.SnapshotPerson"]}
    expected = eligible_people(case)
    sql = isinstance(store, SqlStore)
    compare = ["--compare-sql"] if sql else []
    shifts = {(shift.start_date.isoformat(), shift.number) for shift in projected_shifts(case)}
    root = []
    for job in case.jobs:
        for purpose in ("EXECUTABLE", "FORECAST"):
            request = ["job", *args, "--job", job, "--purpose", purpose, *compare]
            result = _command(request, capsys)
            assert result["status"] == "ok"
            if sql:
                assert result["diff"] == []
            seen = {}
            for item in result["shifts"]:
                key = item["date"], item["shift"]
                assert key in shifts and key not in seen
                seen[key] = sorted(names[p["person"]] for p in item["people"])
            for item in expected:
                if item["job"] == job:
                    assert seen.get((item["day"], item["shift"]), []) == item[purpose.lower()]
            if job == ROOT_JOB and purpose == "EXECUTABLE":
                assert set(seen) == shifts
                root = [
                    {"date": day, "shift": number, "people": seen[day, number]}
                    for day, number in sorted(seen)
                ]
    assert root[0]["people"] == ["DEMO-A1-05", "DEMO-A1-06", "DEMO-A1-07"]
    if sql:
        # Only synthetic keys go to CI; the CLI envelope contains the full proof.
        with capsys.disabled():
            print(
                "A246 "
                + canonical_bytes(
                    {
                        "job": ROOT_JOB,
                        "purpose": "EXECUTABLE",
                        "diff": [],
                        "shifts": root,
                        "jobs": len(case.jobs),
                        "comparisons": len(case.jobs) * 2,
                        "job_shift_pairs": len(expected),
                        "explain": explanation["reason"],
                    }
                ).decode(),
                flush=True,
            )
    else:
        result = _command(["job", *args, "--job", ROOT_JOB, "--compare-sql"], capsys, 3)
        assert result["code"] == "SQL_REQUIRED"


@replica
def test_a246_views_return_only_supersets_sqlserver(_disposable):
    case = build_projection(_disposable, variant="abc")
    sid = case.snapshot.id
    target = "DEMO-1301-A2"
    with _disposable.transaction() as cur:
        cur.execute(
            "SELECT ShiftDate,ShiftNumber,BemsId,Decision FROM focus.vEligiblePersonJobShift "
            "WHERE SnapshotId=%s AND Soi=%s ORDER BY ShiftDate,ShiftNumber",
            (sid, target),
        )
        assert cur.fetchall() == [
            (shift.start_date, 1, "DEMO-A1-07", "QUALIFIED_WHOLE_WINDOW")
            for shift in projected_shifts(case)
            if shift.number == 1
        ]
        cur.execute(
            "SELECT BemsId,QualifiedShifts,WholeWindowShifts FROM focus.vEligiblePersonJob "
            "WHERE SnapshotId=%s AND Soi=%s",
            (sid, target),
        )
        assert cur.fetchall() == [("DEMO-A1-07", 3, 3)]
        cur.execute(
            "SELECT CrewCount,QualifiedExecutableWhole,ExecutableShortfall,ExecutableCheck "
            "FROM focus.vRoleSlotCoverage WHERE SnapshotId=%s AND Soi=%s AND ShiftDate=%s AND ShiftNumber=1",
            (sid, target, DAY.isoformat()),
        )
        assert cur.fetchall() == [(2, 1, 1, "CREW_UNQUALIFIED")]
        cur.execute(
            "SELECT COUNT(*) FROM focus.vEligiblePersonJobShift WHERE SnapshotId=%s "
            "AND Soi IN ('DEMO-1301-A1','DEMO-1302-B1','DEMO-1302-B2','DEMO-1306-TST6B')",
            (sid,),
        )
        assert cur.fetchone() == (0,)
        cur.execute(
            "SELECT Soi,CertCode,IsHoldable FROM focus.vCertsToJobs WHERE SnapshotId=%s "
            "AND Soi IN ('DEMO-1301-A1','DEMO-1302-B1','DEMO-1302-B2') ORDER BY Soi",
            (sid,),
        )
        assert cur.fetchall() == [
            ("DEMO-1301-A1", "A ", True),
            ("DEMO-1302-B1", "a", True),
            ("DEMO-1302-B2", "X" * 25, False),
        ]
        cur.execute(
            "SELECT QualifiedPieces,QualifiedIntervalsJson FROM focus.vEligiblePersonJobShift "
            "WHERE SnapshotId=%s AND BemsId='DEMO-A1-01' AND Soi='DEMO-1301-FGI' AND ShiftDate=%s",
            (sid, DAY.isoformat()),
        )
        pieces, intervals = cur.fetchone()
        assert pieces == 2 and strict_loads(intervals) == [
            ["2026-10-26T10:00:00Z", "2026-10-26T12:00:00Z"],
            ["2026-10-26T18:00:00Z", "2026-10-26T19:30:00Z"],
        ]
        for view in ("focus.vRoleSlotCoverage", "focus.vEligiblePersonJobShift"):
            cur.execute(
                f"SELECT COUNT(*) FROM {_disposable.resolve(view)} v JOIN focus.SnapshotPool p "
                "ON p.SnapshotId=v.SnapshotId AND p.PoolId=v.PoolId "
                "WHERE v.SnapshotId=%s AND p.EligibilityProjected=0",
                (sid,),
            )
            assert cur.fetchone() == (0,)


@replica
def test_a64_virtual_holdings_union_forecast_only(_disposable):
    case = build_projection(_disposable)
    sid = case.snapshot.id
    with _disposable.transaction() as cur:
        cur.execute(
            "SELECT GroupOrdinal,OptionOrdinal,CertCode FROM focus.vCertsToJobs "
            "WHERE SnapshotId=%s AND Soi='DEMO-1305-ROOT5' ORDER BY GroupOrdinal,OptionOrdinal",
            (sid,),
        )
        assert cur.fetchall() == [(1, 1, "B"), (1, 2, "C"), (2, 1, "A")]
        cur.execute(
            "SELECT CertCode,Status,RevokedAtUtc FROM focus.vCertsToPeople WHERE SnapshotId=%s "
            "AND BemsId='DEMO-A1-08' ORDER BY CertCode",
            (sid,),
        )
        assert [(code, status, stamp is not None) for code, status, stamp in cur.fetchall()] == [
            ("A", "ACTIVE", False),
            ("C", "ACTIVE", True),
        ]
        cur.execute(
            "SELECT CertCode,Applicability,COUNT(*) FROM focus.vCertsToPeople WHERE SnapshotId=%s "
            "AND Namespace='virtual:MHE' GROUP BY CertCode,Applicability",
            (sid,),
        )
        assert cur.fetchall() == [("MHE-OP", "SYNTHETIC_TEAM_UNION", 30)]
        cur.execute(
            "SELECT IsSynthetic,EligibleExecutable,EligibleForecast,COUNT(*) FROM focus.vEligiblePersonJobShift "
            "WHERE SnapshotId=%s AND Soi='DEMO-1306-MHE6' GROUP BY IsSynthetic,EligibleExecutable,EligibleForecast",
            (sid,),
        )
        assert cur.fetchall() == [(True, 0, 1, 90)]
