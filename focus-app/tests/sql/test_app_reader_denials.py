"""P26-02. Prove the physical payload boundary under the actual web reader grants."""

import os

import pytest

from focus.data.sql import SqlError
from tests.sql.test_pipeline_grants import principals  # noqa: F401

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL only"),
]


def test_app_reader_cannot_select_payload_columns(principals):  # noqa: F811
    assert_payload_denials(principals["reader"])


def assert_payload_denials(reader):
    for table in ("Snapshot", "CandidatePlan", "PlanStage", "SourceDataset"):
        with pytest.raises(SqlError) as caught, reader.transaction() as cur:
            cur.execute(f"SELECT TOP (1) PayloadGzip FROM {reader.resolve('focus.' + table)}")
            cur.fetchone()
        number = 229 if table == "PlanStage" else 230
        assert caught.value.number == number, (table, caught.value)
        print("WEB_READER_DENIED", table, number)


def test_only_signer_can_execute_both_acceptance_steps(principals):  # noqa: F811
    """A98. Procedure-level denial must precede validation of an absent synthetic plan."""
    statements = {
        "usp_AcceptPlan": (
            "EXEC focus.usp_AcceptPlan 'PLN-x','STG-x','VAL-x',N'x','EXECUTABLE','x',"
            "'FOCUS_PLAN_V1','k',0x01,'x',N'x',0x7B,NULL,NULL,N'[]',N'[]','2026-10-26'"
        ),
        "usp_FinalizePlanAcceptance": (
            "DECLARE @n bigint; EXEC focus.usp_FinalizePlanAcceptance "
            "'PLN-x',0,'2026-10-26T00:00:00',@n OUTPUT"
        ),
    }
    assert {"app", "reader", "command", "signer", "stager"} <= principals.keys()
    for procedure, statement in statements.items():
        for name, principal in principals.items():
            if name == "signer":
                with principal.transaction() as cur:
                    cur.execute(
                        "SELECT HAS_PERMS_BY_NAME(%s,'OBJECT','EXECUTE')", ("focus." + procedure,)
                    )
                    assert cur.fetchone() == (1,)
                continue
            with pytest.raises(SqlError) as caught, principal.transaction() as cur:
                cur.execute(statement)
            assert caught.value.number == 229, (name, procedure, caught.value.number)
        print("SIGNER_ONLY", procedure, sorted(principals.keys() - {"signer"}), 229)
