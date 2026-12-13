"""P-03. Test actual database permissions independently of the role generator."""

import os

import pytest

from tests.sql.test_pipeline_grants import _denied, principals  # noqa: F401


@pytest.mark.sqlserver
@pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL required")
def test_canonical_inputs_and_procedure_only_changes(principals):  # noqa: F811
    worker = principals["gridiron"]
    with worker.transaction() as cur:
        for view in (
            "vCanonicalCrewMembership",
            "vCanonicalDefectFeedCoverage",
            "vCanonicalDefectOrigin",
            "vCanonicalGoalOfRecord",
            "vCanonicalGoalUnit",
            "vCanonicalJobOutcome",
            "vCanonicalTeamAuthority",
            "vCanonicalTeamShift",
            "vEvaluateWatermark",
        ):
            cur.execute(f"SELECT TOP (0) * FROM gridiron.{view}")
            assert not cur.fetchall()
        for name in (
            "UpsertFranchise",
            "AddRosterEntry",
            "EndRosterEntry",
            "AdvanceWeek",
            "ReviseWeekRatings",
            "CheckGameResult",
        ):
            cur.execute("SELECT HAS_PERMS_BY_NAME(%s,'OBJECT','EXECUTE')", ("gridiron.usp_" + name,))
            assert cur.fetchone() == (1,)
        for table, col in (
            ("League", "RetiredAtUtc"),
            ("Player", "RetiredAtUtc"),
            ("Season", "ClosedAtUtc"),
        ):
            cur.execute(
                "SELECT HAS_PERMS_BY_NAME(%s,'OBJECT','UPDATE',%s,'COLUMN')", ("gridiron." + table, col)
            )
            assert cur.fetchone() == (1,)
        for table in ("StandingRow", "WeekRun"):
            cur.execute("SELECT HAS_PERMS_BY_NAME(%s,'OBJECT','UPDATE')", ("gridiron." + table,))
            assert cur.fetchone() == (1,)

    for statement in (
        "INSERT gridiron.Franchise DEFAULT VALUES",
        "INSERT gridiron.RosterEntry DEFAULT VALUES",
        "UPDATE gridiron.Franchise SET Version=2 WHERE 1=0",
        "UPDATE gridiron.Week SET State='OPEN' WHERE 1=0",
        "UPDATE gridiron.League SET Title=N'Other' WHERE 1=0",
        "UPDATE gridiron.Season SET SeasonCode='Other' WHERE 1=0",
        "UPDATE gridiron.Player SET Alias=N'Other' WHERE 1=0",
        "DELETE gridiron.Enrollment WHERE 1=0",
        "SELECT TOP(0) * FROM focus.JobOutcome",
        "SELECT TOP(0) * FROM focus.RecognitionEvent",
        "SELECT TOP(0) * FROM focus.PlanCrewMember",
        "EXEC gridiron.usp_ErasePlayerEvidence",
        "EXEC gridiron.usp_PurgeGameReplays",
        "EXEC gridiron.usp_PurgePlayerEvidence",
    ):
        _denied(worker, statement)
    _denied(principals["reader"], "SELECT TOP(0) * FROM gridiron.vCanonicalTeamShift")
    _denied(principals["reader"], "SELECT TOP(0) * FROM gridiron.vCanonicalCrewMembership")
