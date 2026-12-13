"""Role rehearsal safeguards, independent of an installed SQL Server."""

from importlib import import_module
from pathlib import Path
from unittest.mock import Mock, call

import pytest

roles = import_module("evidence.04.check_roles")
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def matrix():
    return roles._matrix(ROOT)


def test_role_matrix_positive_and_negative(matrix):
    _, grants, checks = matrix
    assert len(grants) == 12
    assert len(set(checks)) == len(checks)
    for role, perms in grants.items():
        assert perms
        assert ("focus.usp_AcceptPlan", "EXECUTE", "") in checks
        assert ("focus.usp_FinalizePlanAcceptance", "EXECUTE", "") in checks
        for proc in ("focus.usp_AcceptPlan", "focus.usp_FinalizePlanAcceptance"):
            assert ((proc, "EXECUTE", "") in perms) == (role == "focus_signer")
        assert not any(verb == "ALTER" for _, verb, _ in perms)
    assert ("focus_stage.ProducerReceipt", "INSERT", "") in grants["focus_observation_producer"]
    assert ("gridiron.usp_AdvanceWeek", "EXECUTE", "") in grants["focus_gridiron_worker"]
    assert ("gridiron.usp_ErasePlayerEvidence", "EXECUTE", "") not in grants["focus_gridiron_worker"]
    assert ("gridiron.usp_ErasePlayerEvidence", "EXECUTE", "") in grants["focus_retention"]
    assert ("focus.usp_LoadEconomicRateTable", "EXECUTE", "") in grants["focus_rate_loader"]


def test_web_column_and_procedure_boundaries(matrix):
    _, grants, checks = matrix
    combined = grants["focus_app_reader"] | grants["focus_app_command"]
    for key, expected in (
        (("focus.Snapshot", "SELECT", "CensusJobs"), True),
        (("focus.Snapshot", "SELECT", "PayloadGzip"), False),
        (("focus.WorkerRun", "UPDATE", "CancelRequestedAtUtc"), True),
        (("focus.WorkerRun", "UPDATE", "Status"), False),
        (("focus.PlanStage", "SELECT", ""), False),
        (("focus.usp_StagePlan", "EXECUTE", ""), False),
    ):
        assert key in checks
        assert (key in combined) is expected


def test_reviewed_signer_requirements_are_separate_from_installed_matrix(matrix):
    _, grants, _ = matrix
    perms = grants["focus_signer"].copy()
    assert not roles._signer_gaps(perms)
    perms.add(("focus.usp_ReadPlanStage", "EXECUTE", ""))
    for name in (
        "PlanAssignment",
        "PlanCrewMember",
        "PlanDuty",
        "PlanJobDisposition",
        "PlanAircraftOutcome",
        "PlanProjectionManifest",
        "CommitmentResult",
    ):
        perms.remove(("focus." + name, "SELECT", ""))
    gaps = roles._signer_gaps(perms)
    assert set(gaps) == {"P04-12", "Q03-04"}
    assert len(gaps["Q03-04"]["missing_recovery_select"]) == 7
    perms.remove(("focus.usp_ReadPlanStage", "EXECUTE", ""))
    for obj in gaps["Q03-04"]["missing_recovery_select"]:
        perms.add((obj, "SELECT", ""))
    assert not roles._signer_gaps(perms)


@pytest.mark.parametrize(
    "row",
    [
        ("focus_app_reader", "focus.Snapshot", "SELECT", "PayloadGzip", "G"),
        ("focus_app_reader", "focus.Snapshot", "SELECT", "CensusJobs", "W"),
        ("focus_app_reader", "DATABASE", "CREATE TABLE", "", "G"),
    ],
)
def test_unknown_direct_grant_fails(row):
    cursor = Mock()
    grants = {"focus_app_reader": {("focus.Snapshot", "SELECT", "CensusJobs")}}
    correct = ("focus_app_reader", "focus.Snapshot", "SELECT", "CensusJobs", "G")
    cursor.fetchall.return_value = [correct]
    assert roles._check_direct(cursor, grants) == 1
    for bad in ([], [correct, row]):
        cursor.fetchall.return_value = bad
        with pytest.raises(RuntimeError, match="Direct grant drift"):
            roles._check_direct(cursor, grants)


def test_effective_scope_and_truncated_result():
    checks = [("focus.WorkerRun", "UPDATE", "Status"), ("focus.usp_AcceptPlan", "EXECUTE", "")]
    perms = {("focus.WorkerRun", "UPDATE", "")}
    assert roles._compare("worker", checks, [(1,), (None,)], perms) == {"allowed": 1, "denied": 1}
    for rows in ([(None,), (0,)], [(0,), (0,)], [(1,), (1,)]):
        with pytest.raises(RuntimeError, match="worker"):
            roles._compare("worker", checks, rows, perms)
    with pytest.raises(ValueError):
        roles._compare("worker", checks, [(1,)], perms)


@pytest.mark.parametrize("code", [0, 230, 51615, 51621])
def test_only_procedure_permission_denial_is_evidence(matrix, code):
    catalog, _, _ = matrix
    cursor = Mock()
    cursor.fetchone.side_effect = [(229,), (code,)]
    with pytest.raises(RuntimeError, match="usp_FinalizePlanAcceptance"):
        roles._deny_web(cursor, catalog)


@pytest.mark.parametrize(
    "state",
    [
        ("SHARED", "dbo", 1, 1),
        ("FOCUS_VERIFY", "dbo", 0, 0),
        ("FOCUS_VERIFY", "dbo", 2, 1),
        ("FOCUS_VERIFY", "worker", 1, 1),
        ("FOCUS_VERIFY", "dbo", 1, -1),
    ],
)
def test_no_side_effects_outside_fresh_disposable_session(state, matrix, monkeypatch):
    monkeypatch.setattr(roles, "_matrix", lambda _: matrix)
    conn = Mock()
    cursor = conn.cursor.return_value
    cursor.fetchone.return_value = state
    with pytest.raises(RuntimeError, match="disposable"):
        roles.check_roles(conn, ROOT)
    cursor.execute.assert_called_once_with("SELECT DB_NAME(), USER_NAME(), @@TRANCOUNT, XACT_STATE()")
    conn.rollback.assert_not_called()
    conn.commit.assert_not_called()


def test_failing_role_probe_reverts_and_rolls_back(matrix, monkeypatch):
    monkeypatch.setattr(roles, "_matrix", lambda _: matrix)
    monkeypatch.setattr(roles, "_check_direct", lambda *_: 1)
    conn = Mock()
    cursor = conn.cursor.return_value
    cursor.fetchone.side_effect = [("FOCUS_VERIFY", "dbo", 1, 1), ("focus_rehearsal_0", 0, 1)]
    cursor.fetchall.return_value = [(1,)] * len(matrix[2])
    with pytest.raises(RuntimeError, match="DDL privilege"):
        roles.check_roles(conn, ROOT)
    assert cursor.execute.call_args == call("REVERT")
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
